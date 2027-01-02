def test_recreate_event_keeps_remaining(api):
    """活動開賣後又被建立一次，已賣出的票不能被還原。"""
    # Given：10 張票的活動，已經賣掉 3 張
    event = api.new_event(capacity=10)
    assert api.order(event, qty=3).status_code == 201
    assert api.remaining(event) == 7

    # When：同一個活動又被建立一次
    response = api.http.post("/events", json={"event_id": event, "capacity": 10, "price": 1000})

    # Then：告訴對方活動已存在，而且剩餘票數不變
    assert response.status_code == 409
    assert api.remaining(event) == 7
