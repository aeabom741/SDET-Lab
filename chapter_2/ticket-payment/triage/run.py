"""分析最近一次測試失敗，輸出 out/triage.md。只給建議，不改程式、不改測試結果。"""
import argparse
import json
import re
from pathlib import Path

from triage.collect import collect
from triage.judge import JUDGES, SYSTEM, render


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--judge", choices=JUDGES, default="rules")
    parser.add_argument("--print-prompt", action="store_true", help="只印出 prompt，可貼到 Claude，不需要 API key")
    parser.add_argument("--save-label", choices=["product_bug", "test_bug", "env_issue", "flaky"],
                        help="把這次的失敗連同你判斷的正確答案存成評測題")
    opts = parser.parse_args()
    cases = collect()
    if not cases:
        print("最近一次測試沒有失敗")
        return
    if opts.print_prompt:
        print(SYSTEM, *[render(c) for c in cases], sep="\n\n")
        return
    if opts.save_label:
        folder = Path("evals/cases")
        for case in cases:
            number = 1 + max((int(p.stem) for p in folder.glob("*.json")), default=0)
            path = folder / f"{number:02d}.json"
            path.write_text(json.dumps({"label": opts.save_label, "case": case}, ensure_ascii=False, indent=2))
            print("saved", path, case["test"])
        return
    lines = [f"# 失敗分析（{opts.judge}）\n"]
    for case in cases:
        result = JUDGES[opts.judge](case)
        lines.append(f"## {re.sub(r'^.*::', '', case['test'])}\n")
        if result.verdict:
            v = result.verdict
            lines += [f"- 分類：**{v.category}**（信心 {v.confidence}）", f"- 原因：{v.root_cause}",
                      f"- 下一步：{v.next_step}", "- 證據：", *[f"  - `{q}`" for q in v.evidence]]
        if result.needs_human:
            lines.append(f"- ⚠ 需要人工確認 {result.note}")
        lines.append("")
    Path("out/triage.md").write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
