import uuid


def test_payment_issues_tickets(api):
    """付款成功後，訂單變成已付款，並給客人買的張數。"""
    # Given：客人買了 2 張，還沒付款
    event = api.new_event(capacity=10)
    order_id = api.order(event, qty=2).json()["order_id"]

    # When：金流商通知付款成功
    response = api.pay(order_id)

    # Then：API 先回「收到了」，背後處理完才會出票
    assert response.status_code == 202
    order = api.wait_paid(order_id)  # 每 0.1 秒查一次，等到 PAID；超過 6 秒就失敗
    assert order["tickets_issued"] == 2
    assert api.remaining(event) == 8  # 下單時已經扣過，付款不能再扣一次


def test_same_notification_three_times_issues_tickets_once(api):
    """同一則付款通知送了 3 次，客人只付一次錢，所以只能出一次票。"""
    # Given：客人買了 2 張，還沒付款
    event = api.new_event(capacity=10)
    order_id = api.order(event, qty=2).json()["order_id"]

    # When：金流商把同一則通知（同一個 payment_event_id）送了 3 次
    for _ in range(3):
        assert api.pay(order_id, payment_event_id=f"pay-{order_id}").status_code == 202

    # Then：訂單是已付款，票一直都是 2 張，不會越發越多
    api.wait_paid(order_id)
    api.assert_tickets_stay(order_id, 2)
    assert api.get_order(order_id)["status"] == "PAID"
    assert api.remaining(event) == 8


def test_forged_notification_is_rejected(api):
    """簽章不對的付款通知是假的：要拒絕，訂單不變，也不出票。"""
    # Given：客人買了 2 張，還沒付款
    event = api.new_event(capacity=10)
    order_id = api.order(event, qty=2).json()["order_id"]

    # When：有人用錯的密鑰假冒金流商，送來「付款成功」
    response = api.pay(order_id, secret="not-the-real-secret")

    # Then：拒絕，而且訂單真的沒被改到
    assert response.status_code == 401
    api.assert_tickets_stay(order_id, 0)
    assert api.get_order(order_id)["status"] == "PENDING"


def test_payment_for_unknown_order_is_kept(api):
    """付款成功但找不到訂單：錢已經收了，這筆異常不能消失，要留下來讓人處理。"""
    # Given：一個不存在的訂單編號
    order_id = f"no-such-order-{uuid.uuid4().hex[:8]}"
    payment_event_id = f"pay-{uuid.uuid4().hex[:8]}"

    # When：金流商送來真的通知，簽章也對
    response = api.pay(order_id, payment_event_id=payment_event_id, amount=2000)

    # Then：先收下；處理失敗後會留在 DLQ，而且查得到是哪筆付款、哪張訂單
    assert response.status_code == 202
    kept = api.wait_dead_letter(payment_event_id)
    assert kept["order_id"] == order_id


def test_paying_twice_issues_once_and_keeps_second_payment(api):
    """客人對同一張訂單付了兩次錢：票只出一次，多收的那筆要留下來，才能退款。"""
    # Given：客人買了 2 張，第一次付款已經成功
    event = api.new_event(capacity=10)
    order_id = api.order(event, qty=2).json()["order_id"]
    api.pay(order_id, payment_event_id=f"pay-1-{order_id}")
    api.wait_paid(order_id)

    # When：客人以為沒成功，又付了一次（另一筆刷卡，通知編號也不同）
    response = api.pay(order_id, payment_event_id=f"pay-2-{order_id}",
                       transaction_id=f"txn-2-{order_id}")

    # Then：還是 2 張票；第 2 筆錢查得到，不會無聲無息消失
    assert response.status_code == 202
    api.assert_tickets_stay(order_id, 2)
    kept = api.wait_dead_letter(f"pay-2-{order_id}")
    assert kept["order_id"] == order_id
    assert kept["transaction_id"] == f"txn-2-{order_id}"  # 退款要靠這個編號


def test_paying_twice_keeps_a_receipt_for_each_payment(api):
    """客人刷了兩次卡：每一筆付款都要有自己的收據，第二張不能蓋掉第一張。"""
    # Given：客人第一次付款成功，已經有一張收據
    order_id = api.order(api.new_event(capacity=10), qty=2).json()["order_id"]
    first, second = f"txn-1-{order_id}", f"txn-2-{order_id}"
    api.pay(order_id, transaction_id=first)
    api.wait_paid(order_id)
    api.wait_receipts(order_id, [first])

    # When：客人以為沒成功，又付了一次
    api.pay(order_id, transaction_id=second)

    # Then：兩張收據都在
    api.wait_receipts(order_id, [first, second])


def test_wrong_amount_gets_no_tickets_and_is_kept_for_refund(api):
    """付的金額跟訂單不符：不能出票，這筆錢要留下來退款，並查清楚原因。"""
    # Given：客人買了 2 張、每張 1000 元，應付 2000 元
    order = api.order(api.new_event(capacity=10, price=1000), qty=2).json()
    order_id, payment_event_id = order["order_id"], f"evt-{uuid.uuid4().hex[:8]}"
    assert order["amount"] == 2000

    # When：金流商的通知是真的，也說付款成功，但金額只有 1 元
    response = api.pay(order_id, payment_event_id=payment_event_id, amount=1)

    # Then：不出票、訂單還是未付款；這 1 元查得到是哪筆刷卡、付了多少
    assert response.status_code == 202
    api.assert_tickets_stay(order_id, 0)
    assert api.get_order(order_id)["status"] == "PENDING"
    kept = api.wait_dead_letter(payment_event_id)
    assert kept["transaction_id"] == f"txn-{payment_event_id}"
    assert kept["amount"] == 1
