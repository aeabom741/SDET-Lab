"""把一個失敗測試變成一包證據：錯誤訊息 + 重跑紀錄 + 同一個 trace_id 的服務 log。"""
import json
import re
from pathlib import Path

OUT = Path("out")
SECRETS = [
    (re.compile(r"sk-ant-[\w-]+"), "[API_KEY]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[AWS_KEY]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[EMAIL]"),
    (re.compile(r"local-only-secret"), "[WEBHOOK_SECRET]"),
]


def redact(text: str) -> str:
    """送出去之前先遮。規則不可能完美，所以這個 lab 不要拿公司的 log 來跑。"""
    for pattern, label in SECRETS:
        text = pattern.sub(label, text)
    return text


def _logs(trace_id: str) -> list[str]:
    rows = []
    for name in ("api", "worker"):
        for line in (OUT / f"{name}.log").read_text().splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue  # uvicorn 的訊息或 traceback，不是結構化 log
            if isinstance(row, dict) and row.get("trace_id") == trace_id:
                rows.append((row["ts"], line))
    return [line for _, line in sorted(rows)][:40]


def collect() -> list[dict]:
    report = json.loads((OUT / "report.json").read_text())
    history = json.loads((OUT / "history.json").read_text())
    cases = []
    for test in report["tests"]:
        if test["outcome"] not in ("failed", "error"):
            continue
        phase = next(test[p] for p in ("setup", "call", "teardown")
                     if test.get(p, {}).get("outcome") == "failed")
        props = {k: v for item in test.get("user_properties", []) for k, v in item.items()}
        cases.append({"test": test["nodeid"], "error": redact(phase.get("longrepr", ""))[-4000:],
                      "reruns": history.get(test["nodeid"], []),
                      "logs": [redact(line) for line in _logs(props.get("trace_id", ""))]})
    return cases
