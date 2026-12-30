"""用有標準答案的題目評測判斷器。改 prompt 或換模型之後都要重跑。"""
import argparse
import json
from pathlib import Path

from triage.judge import JUDGES


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--judge", choices=JUDGES, default="rules")
    judge = JUDGES[parser.parse_args().judge]
    correct = human = 0
    paths = sorted(Path("evals/cases").glob("*.json"))
    for path in paths:
        item = json.loads(path.read_text())
        result = judge(item["case"])
        got = result.verdict.category if result.verdict else "no_answer"
        correct += got == item["label"]
        human += result.needs_human
        print(f"{'✓' if got == item['label'] else '✗'} {path.stem} 正解 {item['label']:<12} 判斷 {got:<12} {item['case']['test']}")
    print(f"\n正確 {correct}/{len(paths)}，轉人工 {human}/{len(paths)}")


if __name__ == "__main__":
    main()
