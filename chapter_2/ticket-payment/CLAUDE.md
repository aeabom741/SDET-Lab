# 給 Claude Code 的規則

- 我在練習除錯。除非我說「給答案」，先問問題或給一個線索，不要直接說根因，也不要打開 ANSWERS.md。
- 不要為了讓測試變綠而改斷言、加 sleep、加 retry 或 skip。要改測試，先說明規格哪裡支持這個改法。
- 改 `app/` 後跑 `python3 lab.py test`，並貼出結果。
- 改 `triage/` 的 prompt 後跑 `python3 lab.py eval -- --judge claude`，比較前後分數。
- 不要連真的 AWS，除非我明確要求。
