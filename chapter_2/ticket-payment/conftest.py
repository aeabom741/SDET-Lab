import os
import uuid

import pytest

from tests.client import TicketClient


@pytest.fixture
def api(record_property):
    # 每個測試一個 trace_id，之後才能從 log 撈出「這個測試」發生的事
    trace_id = f"t-{uuid.uuid4().hex[:10]}"
    record_property("trace_id", trace_id)
    client = TicketClient(os.getenv("BASE_URL", "http://127.0.0.1:8000"),
                          os.getenv("WEBHOOK_SECRET", "local-only-secret"), trace_id)
    yield client
    client.http.close()
