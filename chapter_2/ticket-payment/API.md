# 流程和 API

## 整條流程

```mermaid
sequenceDiagram
    actor C as 客人
    participant P as 金流商（假的）
    participant A as API
    participant D as 資料庫
    participant Q as SQS
    participant W as Worker
    participant S as S3

    C->>A: 1. 下單 POST /orders
    A->>D: 2. 寫訂單、扣庫存
    A-->>C: 3. 回訂單編號（PENDING）
    C->>A: 4. 按付款 POST /orders/{order_id}/pay
    A->>P: 5. 請收這筆錢 POST /charges
    P-->>A: 交易編號、付款網址
    A-->>C: 交易編號、付款網址
    C->>P: 6. 輸入卡號 POST /charges/{transaction_id}/card
    Note over P: 在這裡扣款
    P->>A: 7. 付款通知 POST /webhooks/payment
    A->>Q: 8. 放進佇列
    A-->>P: 9. 回 202（收到了，還沒出票）
    Q->>W: 10. 取出通知
    W->>S: 11. 寫收據
    W->>D: 12. 改成 PAID、出票
    C->>A: 查結果 GET /orders/{order_id}
```

第 7 步如果沒有收到 2xx，金流商會再送，總共最多 6 次，間隔 1、2、4、8、16 秒。同一則通知重送時，`payment_event_id` 不變。

第 10 到 12 步如果失敗，Worker 會重試，第 3 次還是失敗就移到 DLQ。

## 我們的 API（http://127.0.0.1:8000/docs）

| API | 誰打的 | 用途 | 成功 | 其他回應 |
|---|---|---|---|---|
| `POST /events` | 內部人員 | 建立活動，設定張數和票價 | 201 | 409 活動已存在 |
| `GET /events/{event_id}` | 客人 | 查剩餘張數和票價 | 200 | 404 |
| `POST /orders` | 客人 | 下單，扣庫存。要帶 `Idempotency-Key` | 201 | 404 沒有這個活動、409 票不夠、422 格式錯或 key 重用 |
| `GET /orders/{order_id}` | 客人 | 查訂單狀態、金額、出了幾張票 | 200 | 404 |
| `POST /orders/{order_id}/pay` | 客人 | **新增**。按下付款，請金流商收款 | 201 | 404 沒有這張訂單、409 已付款、502 金流商連不上 |
| `POST /webhooks/payment` | 金流商 | 通知付款結果。要帶 `X-Signature` | 202 | 401 簽章不對、422 格式錯 |

`/pay` 不需要傳金額。金額由後端從訂單取得，所以客人改不了。

## 假的金流商（http://127.0.0.1:8002/docs）

這是「別的公司」的系統，只透過 HTTP 跟我們往來，碰不到我們的資料庫和佇列。

| API | 誰打的 | 用途 | 成功 | 其他回應 |
|---|---|---|---|---|
| `POST /charges` | 我們的 API | 請求收一筆錢，還沒扣款 | 201 | 422 |
| `POST /charges/{transaction_id}/card` | 客人 | 輸入卡號，扣款 | 200 | 404、409 這筆已經刷過、422 不是測試卡號 |
| `GET /charges/{transaction_id}` | 我們 | 查這筆到底扣了沒，對帳用 | 200 | 404 |

測試卡號（只收這兩個，不要輸入真的卡號）：

| 卡號 | 結果 |
|---|---|
| `4242424242424242` | 扣款成功 |
| `4000000000000002` | 被銀行拒絕 |

## 付款通知的內容

| 欄位 | 意思 |
|---|---|
| `payment_event_id` | 這一則通知的編號，重送時不變 |
| `transaction_id` | 這一筆刷卡的編號，收據、退款、對帳用 |
| `order_id` | 付的是哪張訂單 |
| `amount` | 客人實際付的金額（元） |
| `result` | `succeeded` 或 `failed` |

## 跟真實金流的差別

| 項目 | 這個 lab | 真實的做法 |
|---|---|---|
| 刷卡結果 `failed` | **還沒處理，會照樣出票（已知 bug）** | 不出票，讓客人重刷 |
| 退款 | 沒有，只把異常留在 DLQ | 有退款 API 和退款通知 |
| 對帳 | 沒有自動對帳，只能用 `GET /charges` 手動查 | 定期比對金流商紀錄和訂單 |
| 輸入卡號 | 直接打 API | 在金流商的頁面輸入，商家碰不到卡號 |
| 未付款訂單 | 一直佔著庫存 | 逾時取消，票放回去賣 |
| 商家身分 | 金流商不檢查是誰請款 | 要用 API key |
| 幣別 | 沒有，一律當成元 | 每筆都有幣別 |
