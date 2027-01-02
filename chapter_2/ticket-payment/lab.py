"""一個指令管整個 lab（只需要 Docker 和 Python 3，不用裝其他套件）。

python3 lab.py up                      啟動環境，留著慢慢玩
python3 lab.py down                    關閉並清空
python3 lab.py test                    乾淨環境 → 跑測試 → 收集證據 → 關閉
python3 lab.py test --case f3          打開第 3 號案件再跑
python3 lab.py test -- -k duplicate    -- 後面的參數交給 pytest
python3 lab.py triage                  不用 API key：先用規則判斷
python3 lab.py triage -- --judge claude
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "out"
CASES = {"": {}, "f1": {"FAULT": "f1"}, "f2": {"FAULT": "f2"}, "f3": {"FAULT": "f3"},
         "f4": {"RECEIPT_BUCKET": "ticket-lab-receipts-stg"}}


def compose(*args: str, case: str = "", check: bool = True, **kwargs) -> subprocess.CompletedProcess:
    env = {**os.environ, "FAULT": "", "RECEIPT_BUCKET": "ticket-lab-receipts", **CASES[case]}
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, env=env, check=check, **kwargs)


def up(case: str = "") -> None:
    compose("down", "-v", "--remove-orphans", check=False, capture_output=True)
    compose("build", "--quiet")
    compose("up", "-d", "--wait", "provider", "api", "worker", case=case)


def pytest(report: str, *args: str) -> dict:
    path = OUT / report
    path.unlink(missing_ok=True)
    compose("run", "--rm", "-T", "tests", "pytest", "-q", "--json-report",
            f"--json-report-file=out/{report}", *args, check=False)
    if not path.exists():
        raise SystemExit("測試沒有跑起來，請看上面的錯誤訊息")
    return json.loads(path.read_text())


def test(case: str, args: list[str]) -> int:
    OUT.mkdir(exist_ok=True)
    try:
        up(case)
        report = pytest("report.json", *args)
        failed = [t["nodeid"] for t in report["tests"] if t["outcome"] in ("failed", "error")]
        history = {n: [] for n in failed}
        if failed:
            # 重跑只用來收集證據（判斷是否 flaky），不會把紅燈洗成綠燈
            print(f"\n重跑 {len(failed)} 個失敗測試 4 次，收集證據…")
        for i in range(4 if failed else 0):
            for result in pytest(f"rerun{i}.json", "--tb=no", *failed)["tests"]:
                history[result["nodeid"]].append(result["outcome"])
        (OUT / "history.json").write_text(json.dumps(history, indent=2))
    finally:
        for service in ("api", "worker", "provider"):
            with (OUT / f"{service}.log").open("w") as handle:
                compose("logs", "--no-log-prefix", "--no-color", service, check=False, stdout=handle)
        compose("down", "-v", check=False, capture_output=True)
    if failed:
        print("\n先自己看 out/ 的線索，再執行：python3 lab.py triage")
    return report["exitcode"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["up", "down", "test", "triage", "eval"])
    parser.add_argument("--case", default="", choices=list(CASES))
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    opts, extra = parser.parse_args(argv[:split]), argv[split + 1:]
    if opts.command == "test":
        return test(opts.case, extra)
    if opts.command == "up":
        up(opts.case)
        print("我們的 API：http://127.0.0.1:8000/docs\n假的金流商：http://127.0.0.1:8002/docs\n"
              "看 log：docker compose logs -f api worker provider")
    elif opts.command == "down":
        compose("down", "-v")
    else:
        module = "triage.run" if opts.command == "triage" else "triage.evaluate"
        return compose("run", "--rm", "-T", "triage", "python", "-m", module, *extra, check=False).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
