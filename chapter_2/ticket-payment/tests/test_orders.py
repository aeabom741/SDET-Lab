from concurrent.futures import ThreadPoolExecutor


def test_order_reserves_inventory(api):
    event = api.new_event(capacity=10)
    response = api.order(event, qty=3)
    assert response.status_code == 201
    assert response.json()["status"] == "PENDING"
    assert api.remaining(event) == 7


def test_same_idempotency_key_creates_one_order(api):
    event = api.new_event(capacity=10)
    first, second = api.order(event, qty=2, key=f"k-{event}"), api.order(event, qty=2, key=f"k-{event}")
    assert first.json()["order_id"] == second.json()["order_id"]
    assert api.remaining(event) == 8


def test_concurrent_orders_never_oversell(api):
    event = api.new_event(capacity=3)
    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(lambda _: api.order(event).status_code, range(10)))
    assert codes.count(201) == 3, f"status codes: {sorted(codes)}"
    assert api.remaining(event) == 0


def test_unknown_event_is_404_not_sold_out(api):
    assert api.order("no-such-event").status_code == 404
