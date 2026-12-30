import json
import time

import pytest

from app.core import DLQ, PREFIX, s3, sqs


def _new_order(api, qty=1) -> str:
    return api.order(api.new_event(), qty=qty).json()["order_id"]


def test_payment_issues_tickets(api):
    order_id = _new_order(api, qty=2)
    assert api.pay(order_id).status_code == 202
    assert api.wait_paid(order_id)["tickets_issued"] == 2


def test_duplicate_webhook_issues_tickets_once(api):
    order_id = _new_order(api, qty=2)
    for _ in range(3):
        assert api.pay(order_id, payment_event_id=f"pay-{order_id}").status_code == 202
    api.wait_paid(order_id)
    time.sleep(1.5)  # 這裡是刻意等待：要證明後續的重複事件「沒有」再發票
    assert api.get_order(order_id)["tickets_issued"] == 2


def test_forged_signature_is_rejected(api):
    order_id = _new_order(api)
    assert api.pay(order_id, secret="attacker").status_code == 401
    assert api.get_order(order_id)["status"] == "PENDING"


def test_signed_but_incomplete_webhook_is_rejected(api):
    assert api.webhook({}).status_code == 422


def test_receipt_is_stored(api):
    order_id = _new_order(api)
    api.pay(order_id)
    api.wait_paid(order_id)
    body = s3.get_object(Bucket=f"{PREFIX}-receipts", Key=f"receipts/{order_id}.json")["Body"].read()
    assert json.loads(body)["order_id"] == order_id


@pytest.mark.slow
def test_poison_message_goes_to_dlq(api):
    """不存在的訂單處理不了，重試 3 次後要進 DLQ，不能一直卡在主佇列。"""
    api.pay("no-such-order")
    url = sqs.get_queue_url(QueueName=DLQ)["QueueUrl"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        for message in sqs.receive_message(QueueUrl=url, WaitTimeSeconds=1).get("Messages", []):
            if api.trace_id in message["Body"]:
                sqs.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
                return
    pytest.fail("message never reached the DLQ")
