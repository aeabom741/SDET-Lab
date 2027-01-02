"""假的金流商：收我們的請款、讓客人刷卡、再用 webhook 通知結果。只給 lab 用，不會真的扣錢。

它是「別的公司」的系統，所以不共用 app/ 的程式，也碰不到我們的資料庫和佇列。
資料放在記憶體，重啟就清空。
"""
import hashlib
import hmac
import json
import os
import time
import uuid

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

SECRET = os.environ["WEBHOOK_SECRET"]
WEBHOOK_URL = os.environ["WEBHOOK_URL"]
PUBLIC_URL = os.getenv("PROVIDER_PUBLIC_URL", "http://127.0.0.1:8002")
RETRY_WAITS = [1, 2, 4, 8, 16]  # 對方沒回 2xx 就隔幾秒再送，全部失敗才放棄
TEST_CARDS = {"4242424242424242": "succeeded", "4000000000000002": "failed"}  # 公開的測試卡號

app = FastAPI(title="假的金流商")
charges: dict[str, dict] = {}


class ChargeIn(BaseModel):
    order_id: str = Field(min_length=1)
    amount: int = Field(strict=True, gt=0)


class CardIn(BaseModel):
    card_number: str = Field(examples=["4242424242424242"])


def log(level: str, msg: str, trace_id: str, **extra) -> None:
    print(json.dumps({"ts": round(time.time(), 3), "service": "provider", "level": level,
                      "trace_id": trace_id, "msg": msg, **extra}, ensure_ascii=False), flush=True)


def _charge(transaction_id: str) -> dict:
    if transaction_id not in charges:
        raise HTTPException(404, "charge not found")
    return charges[transaction_id]


def notify(charge: dict, trace_id: str) -> None:
    """通知商家付款結果。重送時 payment_event_id 不變，商家才認得出是同一則。"""
    raw = json.dumps({"payment_event_id": f"evt-{uuid.uuid4().hex[:12]}", "transaction_id": charge["transaction_id"],
                      "order_id": charge["order_id"], "amount": charge["amount"], "result": charge["status"]}).encode()
    headers = {"X-Signature": hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest(), "X-Trace-Id": trace_id}
    for attempt, wait in enumerate([*RETRY_WAITS, None], start=1):
        try:
            answer = httpx.post(WEBHOOK_URL, content=raw, headers=headers, timeout=5).status_code
        except httpx.HTTPError as exc:
            answer = type(exc).__name__
        ids = {"transaction_id": charge["transaction_id"], "order_id": charge["order_id"], "attempt": attempt}
        if isinstance(answer, int) and 200 <= answer < 300:
            charge["merchant_notified"] = True
            log("INFO", "merchant notified", trace_id, **ids)
            return
        log("WARN", f"merchant did not accept notification: {answer}", trace_id, **ids)
        if wait is not None:
            time.sleep(wait)
    log("ERROR", "gave up notifying merchant", trace_id, **ids)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/charges", status_code=201)
def create_charge(body: ChargeIn, x_trace_id: str = Header("-")):
    """第 5 步：商家請我們收一筆錢。這時還沒扣款。"""
    transaction_id = f"txn-{uuid.uuid4().hex[:12]}"
    charges[transaction_id] = {"transaction_id": transaction_id, **body.model_dump(), "status": "waiting_for_card",
                               "merchant_notified": False, "pay_url": f"{PUBLIC_URL}/charges/{transaction_id}/card"}
    log("INFO", "charge created", x_trace_id, transaction_id=transaction_id, order_id=body.order_id)
    return charges[transaction_id]


@app.post("/charges/{transaction_id}/card")
def submit_card(transaction_id: str, body: CardIn, tasks: BackgroundTasks, x_trace_id: str = Header("-")):
    """第 6 步：客人輸入卡號，我們扣款，然後通知商家。

    成功：4242424242424242　額度不足被拒絕：4000000000000002　其他卡號一律不收，不要輸入真的卡號。
    """
    charge = _charge(transaction_id)
    if body.card_number not in TEST_CARDS:
        raise HTTPException(422, "only test cards are accepted")
    if charge["status"] != "waiting_for_card":
        raise HTTPException(409, f"charge already {charge['status']}")
    charge["status"] = TEST_CARDS[body.card_number]
    log("INFO", f"card {charge['status']}", x_trace_id, transaction_id=transaction_id, order_id=charge["order_id"])
    tasks.add_task(notify, charge, x_trace_id)
    return dict(charge)


@app.get("/charges/{transaction_id}")
def get_charge(transaction_id: str):
    """商家可以主動查這筆到底扣了沒，對帳時用。"""
    return _charge(transaction_id)
