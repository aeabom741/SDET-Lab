"""本機 AWS 模擬器：moto 加上兩個調整。

moto 的 DynamoDB 在多執行緒下「檢查條件」和「寫入」不是原子的，併發測試會偶爾超賣。
真的 DynamoDB 保證 transaction 原子性，所以這裡用一把鎖讓行為一致。
"""
import threading

from moto.server import DomainDispatcherApplication, create_backend_app
from werkzeug.serving import run_simple

moto_app = DomainDispatcherApplication(create_backend_app)
dynamo_lock = threading.Lock()


def app(environ, start_response):
    if environ.get("HTTP_X_AMZ_TARGET", "").startswith("DynamoDB"):
        with dynamo_lock:
            return list(moto_app(environ, start_response))
    return moto_app(environ, start_response)  # SQS long polling 會等待，不能一起鎖


if __name__ == "__main__":
    run_simple("0.0.0.0", 5555, app, threaded=True)
