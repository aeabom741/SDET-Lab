from concurrent.futures import ThreadPoolExecutor

import pytest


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


def test_buying_more_than_remaining_is_rejected(api):
    """還有票，但不夠他要的張數：整筆拒絕，不能賣一部分，也不能扣成負數。"""
    # Given：只剩 3 張票
    event = api.new_event(capacity=3)

    # When：有人一次要買 4 張
    response = api.order(event, qty=4)

    # Then：售罄，票一張都沒少
    assert response.status_code == 409
    assert api.remaining(event) == 3


@pytest.mark.parametrize("qty", [
    0, -1,             # 型別對，數值不合理
    "abc", 1.5, None,  # 型別就不對
    "3", 3.0, True,    # 能轉成整數，但金流相關只收真正的整數
])
def test_invalid_qty_is_rejected(api, qty):
    """前端會擋，但直接打 API 就繞過去了：後端也要擋，否則買 -1 張會讓庫存變多。"""
    # Given：10 張票的活動
    event = api.new_event(capacity=10)

    # When：直接打 API，送出不合法的張數
    response = api.order(event, qty=qty)

    # Then：輸入不合法，庫存不變
    assert response.status_code == 422
    assert api.remaining(event) == 10


def test_same_key_with_different_qty_is_rejected(api):
    """一個 key 代表按一次購買；內容變了代表前端忘了換 key，要報錯，不能默默回舊訂單。"""
    # Given：用某個 key 買了 3 張
    event = api.new_event(capacity=10)
    key = f"key-{event}"
    assert api.order(event, qty=3, key=key).status_code == 201

    # When：同一個 key，張數卻變成 5
    response = api.order(event, qty=5, key=key)

    # Then：請求內容有誤（409 留給售罄，前端才分得出來），庫存只扣第一次的 3 張
    assert response.status_code == 422
    assert api.remaining(event) == 7
