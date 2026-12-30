"""測試用的 client 層：測試本身不碰 HTTP 細節。"""
import hashlib
import hmac
import json
import time
import uuid

import httpx


class TicketClient:
    def __init__(self, base_url: str, secret: str, trace_id: str):
        self.secret, self.trace_id = secret, trace_id
        self.http = httpx.Client(base_url=base_url, headers={"X-Trace-Id": trace_id}, timeout=10)

    def new_event(self, capacity: int = 100) -> str:
        event_id = f"evt-{uuid.uuid4().hex[:8]}"
        self.http.post("/events", json={"event_id": event_id, "capacity": capacity}).raise_for_status()
        return event_id

    def order(self, event_id: str, qty: int = 1, key: str | None = None) -> httpx.Response:
        return self.http.post("/orders", json={"event_id": event_id, "qty": qty},
                              headers={"Idempotency-Key": key or uuid.uuid4().hex})

    def pay(self, order_id: str, payment_event_id: str | None = None, secret: str | None = None) -> httpx.Response:
        return self.webhook({"payment_event_id": payment_event_id or f"pay-{uuid.uuid4().hex[:8]}",
                             "order_id": order_id}, secret)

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
