"""這兩個測試本身有問題，是給 triage 練習用的，不在正常回歸裡。"""
import time


def test_webhook_ack(api):
    order_id = api.order(api.new_event()).json()["order_id"]
    assert api.pay(order_id).status_code == 200


def test_order_is_paid_after_webhook(api):
    order_id = api.order(api.new_event()).json()["order_id"]
    api.pay(order_id)
    time.sleep(0.16)
    assert api.get_order(order_id)["status"] == "PAID"
