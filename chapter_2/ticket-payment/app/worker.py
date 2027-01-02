"""Worker：從 SQS 取付款事件 → 寫收據到 S3 → 交易式更新訂單。

SQS 標準佇列是「至少送達一次」，所以同一事件可能來很多次，處理必須冪等。
收據一筆付款一張，用 transaction_id 當檔名：同一則通知重送只會重寫同一張，
客人刷兩次卡則是兩張，不會互相蓋掉。
順序也是故意的：收據先寫（重寫無害），最後才 commit 訂單。
反過來的話，commit 成功但收據失敗，重試會被去重擋掉，收據就永遠不見了。
"""
import json
import random
import signal
import time

from botocore.exceptions import ClientError

from app.core import BUCKET, FAULT, QUEUE, TABLE, cancel_codes, dynamo, log, s3, sqs

running = True


def _stop(*_):
    global running
    running = False


def handle(event: dict) -> str:
    order_id, trace = event["order_id"], event["trace_id"]
    s3.put_object(Bucket=BUCKET, Key=f"receipts/{event['transaction_id']}.json",
                  Body=json.dumps({key: event[key] for key in
                                   ("order_id", "transaction_id", "payment_event_id", "amount")}))

    # 訂單金額下單後就不會再變，所以可以先讀再比。對不上就丟錯：不出票，最後進 DLQ 等人退款、查原因
    order = dynamo.get_item(TableName=TABLE, Key={"pk": f"ORDER#{order_id}"}, ConsistentRead=True).get("Item")
    if not order:
        raise ValueError(f"order not found: {order_id}")
    if event["amount"] != order["amount"]:
        raise ValueError(f"amount mismatch: order {order_id} expects {order['amount']}, "
                         f"{event['transaction_id']} paid {event['amount']}")

    update = {"TableName": TABLE, "Key": {"pk": f"ORDER#{order_id}"},
              "UpdateExpression": "SET #s = :paid, tickets_issued = tickets_issued + qty",
              "ConditionExpression": "#s = :pending",
              "ExpressionAttributeNames": {"#s": "status"},
              "ExpressionAttributeValues": {":paid": "PAID", ":pending": "PENDING"}}
    dedupe = {"TableName": TABLE, "ConditionExpression": "attribute_not_exists(pk)",
              "Item": {"pk": f"PAYEVT#{event['payment_event_id']}", "order_id": order_id}}
    if FAULT == "f3":
        update["ConditionExpression"] = "attribute_exists(pk)"
        del update["ExpressionAttributeValues"][":pending"]
        dynamo.transact_write_items(TransactItems=[{"Update": update}])
    else:
        try:
            dynamo.transact_write_items(TransactItems=[{"Put": dedupe}, {"Update": update}])
        except ClientError as exc:
            codes = cancel_codes(exc)
            if codes and codes[0] == "ConditionalCheckFailed":
                log("worker", "INFO", "duplicate payment event ignored", trace, order_id=order_id)
                return "duplicate"
            raise
    log("worker", "INFO", "order paid, tickets issued", trace, order_id=order_id,
        payment_event_id=event["payment_event_id"], transaction_id=event["transaction_id"])
    return "paid"


def main() -> None:
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    url = sqs.get_queue_url(QueueName=QUEUE)["QueueUrl"]
    log("worker", "INFO", "worker started")
    while running:
        try:
            messages = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1,
                                           AttributeNames=["ApproximateReceiveCount"]).get("Messages", [])
        except Exception as exc:  # noqa: BLE001 - 佇列暫時連不到時不要讓 worker 死掉
            log("worker", "ERROR", f"receive failed: {type(exc).__name__}: {exc}")
            time.sleep(1)
            continue
        for message in messages:
            event = json.loads(message["Body"])
            time.sleep(random.uniform(0, 0.3))  # 模擬真實處理時間的抖動
            try:
                handle(event)
            except Exception as exc:  # noqa: BLE001
                # 不刪訊息：過了 visibility timeout 會再送一次，超過次數就進 DLQ
                log("worker", "ERROR", f"processing failed: {type(exc).__name__}: {exc}",
                    event.get("trace_id", "-"), attempt=message["Attributes"]["ApproximateReceiveCount"])
            else:
                sqs.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])


if __name__ == "__main__":
    main()
