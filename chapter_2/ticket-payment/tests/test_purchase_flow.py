def test_customer_buys_tickets_from_order_to_receipt(api):
    """整條流程走一遍：下單、按付款、刷卡、金流商通知、出票、寫收據。"""
    # Given：客人買了 2 張、每張 1000 元，按下付款
    event = api.new_event(capacity=10, price=1000)
    order_id = api.order(event, qty=2).json()["order_id"]
    payment = api.start_payment(order_id)
    assert payment.status_code == 201
    assert payment.json()["amount"] == 2000  # 金額由後端算，不是客人傳的
    assert api.get_order(order_id)["status"] == "PENDING"  # 還沒刷卡，不能出票

    # When：客人在金流商那邊刷卡成功
    transaction_id = payment.json()["transaction_id"]
    assert api.enter_card(transaction_id).json()["status"] == "succeeded"

    # Then：金流商自己會通知我們，接著出票、寫收據，庫存只扣一次
    assert api.wait_paid(order_id)["tickets_issued"] == 2
    api.wait_receipts(order_id, [transaction_id])
    assert api.remaining(event) == 8
