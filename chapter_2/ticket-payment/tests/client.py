"""測試用的 client 層：測試本身不碰 HTTP 細節。"""
import hashlib
import hmac
import json
import os
import time
import uuid

import httpx

from app.core import BUCKET, DLQ, s3, sqs


class TicketClient:
    def __init__(self, base_url: str, secret: str, trace_id: str):
        self.secret, self.trace_id = secret, trace_id
        self.http = httpx.Client(base_url=base_url, headers={"X-Trace-Id": trace_id}, timeout=10)

    def new_event(self, capacity: int = 100, price: int = 1000) -> str:
        event_id = f"evt-{uuid.uuid4().hex[:8]}"
        self.http.post("/events", json={"event_id": event_id, "capacity": capacity,
                                       "price": price}).raise_for_status()
        return event_id

    def order(self, event_id: str, qty: int = 1, key: str | None = None) -> httpx.Response:
        return self.http.post("/orders", json={"event_id": event_id, "qty": qty},
                              headers={"Idempotency-Key": key or uuid.uuid4().hex})

    def pay(self, order_id: str, payment_event_id: str | None = None, transaction_id: str | None = None,
            amount: int | None = None, result: str = "succeeded", secret: str | None = None) -> httpx.Response:
        """假扮金流商送付款通知。沒指定的欄位都用正常值：新的編號、訂單的正確金額、付款成功。"""
        payment_event_id = payment_event_id or f"evt-{uuid.uuid4().hex[:8]}"
        return self.webhook({"payment_event_id": payment_event_id,
                             "transaction_id": transaction_id or f"txn-{payment_event_id}",
                             "order_id": order_id,
                             "amount": self.get_order(order_id)["amount"] if amount is None else amount,
                             "result": result}, secret)

    def start_payment(self, order_id: str) -> httpx.Response:
        """客人按下付款，拿到這一筆刷卡的 transaction_id。"""
        return self.http.post(f"/orders/{order_id}/pay")

    def enter_card(self, transaction_id: str, card_number: str = "4242424242424242") -> httpx.Response:
        """客人在金流商那邊輸入卡號。金流商扣款後會自己通知 API，跟 pay() 直接假造通知不同。"""
        provider = os.getenv("PROVIDER_URL", "http://127.0.0.1:8002")
        return httpx.post(f"{provider}/charges/{transaction_id}/card", json={"card_number": card_number},
                          headers={"X-Trace-Id": self.trace_id}, timeout=10)

    def webhook(self, body: dict, secret: str | None = None) -> httpx.Response:
        raw = json.dumps(body).encode()
        sig = hmac.new((secret or self.secret).encode(), raw, hashlib.sha256).hexdigest()
        return self.http.post("/webhooks/payment", content=raw, headers={"X-Signature": sig})

    def get_order(self, order_id: str) -> dict:
        return self.http.get(f"/orders/{order_id}").raise_for_status().json()

    def remaining(self, event_id: str) -> int:
        return self.http.get(f"/events/{event_id}").raise_for_status().json()["remaining"]

    def wait_paid(self, order_id: str, timeout: float = 6) -> dict:
        """非同步流程用輪詢等結果，不要用固定的 sleep。"""
        deadline = time.monotonic() + timeout
        while True:
            order = self.get_order(order_id)
            if order["status"] == "PAID":
                return order
            assert time.monotonic() < deadline, f"order still {order['status']} after {timeout}s"
            time.sleep(0.1)

    def assert_tickets_stay(self, order_id: str, expected: int, seconds: float = 3) -> None:
        """證明「沒有多出票」：持續觀察一段時間，只要張數一變就立刻失敗。"""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            issued = self.get_order(order_id)["tickets_issued"]
            assert issued == expected, f"應該是 {expected} 張票，卻發了 {issued} 張"
            time.sleep(0.1)

    def wait_dead_letter(self, payment_event_id: str, timeout: float = 20) -> dict:
        """等這則通知進到 DLQ（處理失敗的訊息存放處），回傳當初的內容。"""
        url = sqs.get_queue_url(QueueName=DLQ)["QueueUrl"]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for message in sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10,
                                               WaitTimeSeconds=1).get("Messages", []):
                body = json.loads(message["Body"])
                if body["payment_event_id"] == payment_event_id:
                    sqs.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
                    return body
        raise AssertionError(f"{timeout} 秒內 DLQ 裡都沒有 {payment_event_id}，這筆付款消失了")

    def receipts(self, order_id: str) -> list[str]:
        """這張訂單的每一張收據，各是哪筆刷卡（transaction_id）。看收據內容，不管檔名怎麼取。"""
        found = []
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="receipts/"):
            for item in page.get("Contents", []):
                body = json.loads(s3.get_object(Bucket=BUCKET, Key=item["Key"])["Body"].read())
                if body["order_id"] == order_id:
                    found.append(body["transaction_id"])
        return sorted(found)

    def wait_receipts(self, order_id: str, expected: list[str], timeout: float = 6) -> None:
        """等到收據齊全；時間到了還不對就失敗，並印出實際有哪些。"""
        deadline = time.monotonic() + timeout
        while (found := self.receipts(order_id)) != expected:
            assert time.monotonic() < deadline, f"應該有收據 {expected}，實際只有 {found}"
            time.sleep(0.1)
