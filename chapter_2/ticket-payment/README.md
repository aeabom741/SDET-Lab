# 售票付款 Lab

用一個小型售票系統，一次練測試、環境、系統設計和 Claude。架構是 API → SQS → Worker → DynamoDB / S3，再加一個假的金流商。流程圖和每支 API 的說明在 [API.md](API.md)。

需要：Docker Compose **2.20 以上**（用到 `include:`，用 `docker compose version` 確認）和 Python 3。不用 AWS 帳號，也不用另外安裝套件。

## 開始

以下指令都在 `chapter_2/ticket-payment/` 裡執行。

```bash
python3 lab.py up        # 第一次會 build
```

看到 API 文件的網址後，打開 [CASES.md](CASES.md) 從暖身開始。`tests/` 裡沒有現成的測試，要自己寫。

## 常用指令

| 指令 | 用途 |
|---|---|
| `python3 lab.py up` | 啟動環境並留著。我們的 API 在 http://127.0.0.1:8000/docs ，假的金流商在 http://127.0.0.1:8002/docs |
| `docker compose run --rm tests pytest -k duplicate` | 對留著的環境跑部分測試 |
| `docker compose restart api worker provider` | 改完 `app/` 或 `provider/` 之後讓它生效 |
| `python3 lab.py down` | 關閉並清空 |
| `python3 lab.py test --case f1` | 打開案件 1（f1 到 f4） |
| `python3 lab.py triage` | 用規則分析最近一次失敗 |
| `python3 lab.py triage -- --judge claude` | 改用 Claude 分析（需要 `ANTHROPIC_API_KEY`，會產生費用） |
| `python3 lab.py triage -- --print-prompt` | 沒有 API key：印出 prompt，貼到 Claude |
| `python3 lab.py eval -- --judge claude` | 用有標準答案的題目評測 |

## 檔案

| 位置 | 內容 |
|---|---|
| `env/` | 可重用的本機 AWS |
| `app/` | `api.py`、`worker.py`、`resources.py`（建立／刪除資源） |
| `provider/` | 假的金流商：收款、刷卡、送付款通知 |
| `tests/` | 你自己寫的測試；`client.py` 是現成的 API client |
| `tests_seeded/` | 兩個本身有問題的測試 |
| `triage/` | 收集證據、判斷、評測 |
| `evals/cases/` | 評測題，都是真的跑出來的失敗 |
| `out/` | 每次執行的報告和 log |

## 在其他 lab 重用環境

```yaml
include:
  - ../../chapter_2/ticket-payment/env/aws.compose.yml   # 從 chapter_N/<情境>/ 算起
services:
  app:
    environment: {AWS_ENDPOINT_URL: http://aws:5555, AWS_ACCESS_KEY_ID: test,
                  AWS_SECRET_ACCESS_KEY: test, AWS_DEFAULT_REGION: ap-northeast-1}
    depends_on:
      aws: {condition: service_healthy}
```

兩個 lab 不能同時開，因為都用 port 5555。

## 換成真的 AWS（階段 5）

會產生費用，先設好預算警示。這條路徑還沒有在真的帳號上驗證過，第一次請用個人帳號，不要用公司的。

1. `AWS_ENDPOINT_URL` 不要設，改用你自己的 AWS profile，並設定 `WEBHOOK_SECRET`。
2. S3 bucket 名稱全球唯一，先設 `LAB_PREFIX=ticket-lab-你的代號`。
3. `python -m app.resources create` 建立資源，分別啟動 API、Worker，再跑測試。
4. 結束後一定要執行 `python -m app.resources destroy`，再到主控台確認已刪除。

最小權限範例在 `aws/iam-policy.json`，要把 `ACCOUNT_ID` 和前綴換成你的。

## 已知限制

- 模擬器不等於 AWS：IAM 權限、限流和延遲都沒有模擬。
- 遮蔽密鑰只靠幾條規則，不要拿公司的 log 來跑。
- 評測題只有 7 題，看得出方向，不足以代表準確率。
