"""API：收訂單、收付款 webhook。webhook 只驗簽和入列，重的事交給 worker。"""
import hashlib
import hmac
import json
import os
import uuid
from typing import Literal

import httpx
from botocore.exceptions import ClientError
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from app.core import FAULT, QUEUE, TABLE, WEBHOOK_SECRET, cancel_codes, dynamo, log, sqs

PROVIDER_URL = os.getenv("PROVIDER_URL", "http://127.0.0.1:8002")
app = FastAPI(title="Ticket Lab")


class EventIn(BaseModel):
    event_id: str
    capacity: int = Field(gt=0)
    price: int = Field(strict=True, gt=0)  # 一張票多少元


class OrderIn(BaseModel):
    event_id: str
    qty: int = Field(strict=True, gt=0, le=10)  # strict：不自動轉型，否則 true 會變成買 1 張


class PaymentEvent(BaseModel):
    payment_event_id: str = Field(min_length=1)  # 這一則通知的編號，重送時不變
    transaction_id: str = Field(min_length=1)    # 這一筆刷卡的編號，退款和對帳用
    order_id: str = Field(min_length=1)
    amount: int = Field(strict=True)             # 客人實際付了多少元
    result: Literal["succeeded", "failed"]


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/events", status_code=201)
def create_event(body: EventIn):
    try:
        # 檢查和寫入是同一個動作：活動已存在就不寫，否則會把賣掉的票還原
        dynamo.put_item(TableName=TABLE, Item={"pk": f"EVENT#{body.event_id}", "remaining": body.capacity,
                                              "price": body.price},
                        ConditionExpression="attribute_not_exists(pk)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise HTTPException(409, "event already exists") from exc
        raise
    return body


@app.get("/events/{event_id}")
def get_event(event_id: str):
    item = dynamo.get_item(TableName=TABLE, Key={"pk": f"EVENT#{event_id}"}, ConsistentRead=True).get("Item")
    if not item:
        raise HTTPException(404, "event not found")
    return {"event_id": event_id, "remaining": int(item["remaining"]), "price": int(item["price"])}


def _order(order_id: str) -> dict:
    item = dynamo.get_item(TableName=TABLE, Key={"pk": f"ORDER#{order_id}"}, ConsistentRead=True).get("Item")
    if not item:
        raise HTTPException(404, "order not found")
    return {"order_id": order_id, "status": item["status"], "qty": int(item["qty"]),
            "amount": int(item["amount"]),
            "tickets_issued": int(item["tickets_issued"])}


@app.get("/orders/{order_id}")
def get_order(order_id: str):
    return _order(order_id)


@app.post("/orders", status_code=201)
def create_order(body: OrderIn, idempotency_key: str = Header(), x_trace_id: str = Header("-")):
    event = get_event(body.event_id)  # 不存在就回 404，不要誤報成賣完
    order_id = uuid.uuid4().hex[:12]
    reserve = {"TableName": TABLE, "Key": {"pk": f"EVENT#{body.event_id}"},
               "UpdateExpression": "SET remaining = remaining - :q",
               "ExpressionAttributeValues": {":q": body.qty}}
    if FAULT != "f1":
        reserve["ConditionExpression"] = "remaining >= :q"  # 防超賣：檢查和扣庫存是同一個原子動作
    try:
        # 三件事要嘛全成功，要嘛全失敗
        dynamo.transact_write_items(TransactItems=[
            {"Put": {"TableName": TABLE, "ConditionExpression": "attribute_not_exists(pk)",
                     "Item": {"pk": f"IDEM#{idempotency_key}", "order_id": order_id,
                              "event_id": body.event_id, "qty": body.qty}}},
            {"Update": reserve},
            {"Put": {"TableName": TABLE, "Item": {"pk": f"ORDER#{order_id}", "status": "PENDING",
                                                  "qty": body.qty, "tickets_issued": 0,
                                                  "amount": event["price"] * body.qty}}},
        ])
    except ClientError as exc:
        codes = cancel_codes(exc)
        if codes and codes[0] == "ConditionalCheckFailed":  # 同一把 key 重送：回傳原本那張單
            first = dynamo.get_item(TableName=TABLE, Key={"pk": f"IDEM#{idempotency_key}"},
                                    ConsistentRead=True)["Item"]
            if (first["event_id"], int(first["qty"])) != (body.event_id, body.qty):
                log("api", "WARN", "idempotency key reused with different content", x_trace_id,
                    order_id=first["order_id"])
                raise HTTPException(422, "idempotency key already used with different content") from exc
            log("api", "INFO", "idempotent replay", x_trace_id, order_id=first["order_id"])
            return _order(first["order_id"])
        if len(codes) > 1 and codes[1] == "ConditionalCheckFailed":
            log("api", "INFO", "sold out", x_trace_id, event_id=body.event_id)
            raise HTTPException(409, "sold out") from exc
        log("api", "ERROR", f"create order failed: {exc}", x_trace_id)
        raise HTTPException(503, "please retry") from exc
    log("api", "INFO", "order created", x_trace_id, order_id=order_id, qty=body.qty)
    return _order(order_id)


@app.post("/orders/{order_id}/pay", status_code=201)
def start_payment(order_id: str, x_trace_id: str = Header("-")):
    """客人按下付款：請金流商收這張訂單的錢。金額由後端決定，不接受前端傳進來。"""
    order = _order(order_id)
    if order["status"] != "PENDING":
        raise HTTPException(409, f"order is already {order['status']}")
    try:
        charge = httpx.post(f"{PROVIDER_URL}/charges", json={"order_id": order_id, "amount": order["amount"]},
                            headers={"X-Trace-Id": x_trace_id}, timeout=5).raise_for_status().json()
    except httpx.HTTPError as exc:
        log("api", "ERROR", f"payment provider unavailable: {type(exc).__name__}", x_trace_id, order_id=order_id)
        raise HTTPException(502, "payment provider unavailable") from exc
    log("api", "INFO", "payment started", x_trace_id, order_id=order_id, transaction_id=charge["transaction_id"])
    return {key: charge[key] for key in ("order_id", "transaction_id", "amount", "pay_url")}


@app.post("/webhooks/payment", status_code=202)
async def payment_webhook(request: Request, x_signature: str = Header(""), x_trace_id: str = Header("-")):
    raw = await request.body()
    expected = hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, x_signature) and FAULT != "f2":
        log("api", "WARN", "webhook signature mismatch", x_trace_id)
        raise HTTPException(401, "bad signature")
    try:
        event = PaymentEvent.model_validate_json(raw).model_dump()
    except ValidationError as exc:
        raise HTTPException(422, "invalid payment event") from exc
    url = sqs.get_queue_url(QueueName=QUEUE)["QueueUrl"]
    sqs.send_message(QueueUrl=url, MessageBody=json.dumps({**event, "trace_id": x_trace_id}))
    log("api", "INFO", "webhook accepted and enqueued", x_trace_id,
        payment_event_id=event["payment_event_id"], transaction_id=event["transaction_id"],
        order_id=event["order_id"], amount=event["amount"], result=event["result"])
    return {"accepted": True}
