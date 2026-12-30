# 解答（先自己試）

**案件 1：** `app/api.py` 扣庫存時少了 `remaining >= :q` 條件，扣減是原子的，但沒有人擋下負數。條件要和扣減放在同一次寫入。改成單執行緒沒用，因為正式環境會有多台 API。分類：product_bug。

**案件 2：** 簽章比對不符卻沒有拒絕。重新組 JSON 會改變空白或欄位順序，算出來的簽章就不同。重放攻擊：同一個 `payment_event_id` 會被去重擋下，不會多發票；但簽章沒有時間戳，舊請求仍會被收下，實務上會把時間戳一起簽進去。分類：product_bug。

**案件 3：** Worker 沒有寫去重紀錄，也沒有檢查訂單是否還在 PENDING。就算金流商只送一次，SQS 標準佇列也可能重複送達，所以還是會發生。去重和更新分開寫的話，中間當掉會變成「已去重但沒發票」。分類：product_bug。

**案件 4：** Worker 的收據 bucket 設成不存在的名稱，log 是 `NoSuchBucket`。訊息約每 2 秒重送一次，滿 3 次後進 DLQ。API 正常，所以只看 API 監控會以為沒事。要修設定，並補上 DLQ 有訊息就告警。分類：env_issue。

**案件 5：** `test_webhook_ack` 期望 200，規格是 202，每次都失敗：test_bug。`test_order_is_paid_after_webhook` 只等固定 0.16 秒，處理時間會浮動，時過時不過：flaky。用 `api.wait_paid()` 輪詢。加長 sleep 只會讓測試變慢，慢的時候還是會失敗。

**案件 6：** 規則會把 `test_webhook_ack` 判成 product_bug，因為它不知道規格寫 202。這正是需要理解規格的地方。

**進階第 1 題：** 第二個事件的去重會過，但訂單已不是 PENDING，整個 transaction 取消，重試 3 次後進 DLQ。票沒多發，但客人的錢也沒人處理，應該要有退款或告警流程。
