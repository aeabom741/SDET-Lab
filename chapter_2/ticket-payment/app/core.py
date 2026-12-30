"""共用設定、AWS client、JSON log。所有環境差異都只從環境變數進來。"""
import json
import os
import sys
import time

import boto3
from botocore.config import Config

PREFIX = os.getenv("LAB_PREFIX", "ticket-lab")
TABLE = f"{PREFIX}-main"
QUEUE = f"{PREFIX}-payments"
DLQ = f"{PREFIX}-payments-dlq"
BUCKET = os.getenv("RECEIPT_BUCKET", f"{PREFIX}-receipts")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "local-only-secret")
FAULT = os.getenv("FAULT", "")  # 練習用的故障開關，見 README

_cfg = Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=2, read_timeout=5)
# 設了 AWS_ENDPOINT_URL 就連本機的 moto；沒設就連真的 AWS，程式碼不用改。
dynamo = boto3.resource("dynamodb", config=_cfg).meta.client
sqs = boto3.client("sqs", config=_cfg)
s3 = boto3.client("s3", config=_cfg)


def log(service: str, level: str, msg: str, trace_id: str = "-", **extra) -> None:
    line = {"ts": round(time.time(), 3), "service": service, "level": level,
            "trace_id": trace_id, "msg": msg, **extra}
    # 內容和換行一次寫出，否則併發時兩條 log 會黏在同一行
    sys.stdout.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def cancel_codes(exc) -> list[str]:
    """DynamoDB transaction 失敗時，逐一列出是哪個條件沒過。"""
    return [r.get("Code", "None") for r in exc.response.get("CancellationReasons", [])]
