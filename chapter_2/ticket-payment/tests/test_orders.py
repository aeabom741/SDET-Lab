from concurrent.futures import ThreadPoolExecutor


def test_concurrent_buyers_cannot_oversell(api):
    """3 張票、10 個人同時搶，只能賣出 3 張。"""
    # Given：只有 3 張票的活動
    event = api.new_event(capacity=3)

    # When：10 個人同時各買 1 張（每次下單的 key 都不同，代表不同人）
    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(lambda _: api.order(event, qty=1), range(10)))
    codes = [r.status_code for r in responses]

    # Then：3 個人成功、7 個人收到售罄、剩 0 張
    assert codes.count(201) == 3, codes
    assert codes.count(409) == 7, codes
    assert api.remaining(event) == 0


def test_double_click_deducts_once(api):
    """同一個人連點兩次購買，只能算一張訂單、扣一次庫存。"""
    # Given：10 張票的活動
    event = api.new_event(capacity=10)

    # When：同一個人同時送出兩次（key 相同，代表同一次購買）
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: api.order(event, qty=3, key=f"key-{event}"), range(2)))
    codes = [r.status_code for r in responses]

    # Then：兩次拿到同一張訂單，庫存只扣一次
    assert codes == [201, 201]
    assert responses[0].json()["order_id"] == responses[1].json()["order_id"]
    assert api.remaining(event) == 7
