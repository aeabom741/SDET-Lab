# 案件簿

規則：先寫下猜測，再看線索，最後才看 `ANSWERS.md`。程式裡搜尋 `FAULT` 會直接爆雷，先忍住。

測試要自己寫。案件 1 到 4 都照這個順序：

1. 在 `tests/` 寫一個能抓到這個症狀的測試。
2. 跑 `python3 lab.py test`，正常環境要是綠的。
3. 加上 `--case` 再跑一次，要變紅。沒變紅，代表測試沒有真的在防這個 bug。

## 暖身：追一張正常的訂單

1. `python3 lab.py up`，打開 http://127.0.0.1:8000/docs。
2. 在 `tests/` 寫第一個測試：下訂單、付款、確認有出票（`api` fixture 的方法在 `tests/client.py`），再跑 `docker compose run --rm tests pytest`。
3. `docker compose logs api worker`，用同一個 `trace_id` 排出這張訂單經過的每一步。
4. 自己畫出流程，再跟大綱文件的時序圖比對。

想一想：為什麼 webhook 不直接改訂單，要先丟進佇列？

## 案件 1：票賣太多

`python3 lab.py test --case f1`

症狀：只有 3 張票，10 個人同時搶，結果賣超過 3 張。

1. log 裡成功了幾張訂單？時間差多少？
2. 如果先查庫存、再扣庫存，兩個動作中間會發生什麼事？
3. 只把 API 改成單執行緒，為什麼在正式環境不算修好？

## 案件 2：不是金流商送的

`python3 lab.py test --case f2`

症狀：簽章錯誤的付款通知也被收下。

1. 測試期望 401，實際拿到什麼？
2. 簽章為什麼要對原始 body 計算，不能先解析 JSON 再組回去？
3. 如果攻擊者錄下一個合法請求再重送，這個系統擋得住嗎？

## 案件 3：兩張變六張

`python3 lab.py test --case f3`

症狀：買兩張票，拿到六張。

1. 同一個 `payment_event_id` 在 log 出現幾次？每次結果一樣嗎？
2. 金流商只送一次的話，這個 bug 還會發生嗎？
3. 去重紀錄和訂單更新，為什麼要放在同一個 transaction？

## 案件 4：付了錢卻沒票

`python3 lab.py test --case f4`

症狀：付款通知都回 202，訂單一直停在 PENDING。

1. API 的 log 正常嗎？下一個該看誰？
2. 同一個訊息被處理幾次？間隔多久？最後去哪了？
3. 這是程式錯，還是環境錯？要找誰修？

## 案件 5：兩個可疑的測試

`python3 lab.py test -- tests_seeded`

1. 兩個測試的重跑結果（`out/history.json`）有什麼不同？
2. 對照 API 規格，是系統錯還是測試錯？
3. 把它們修好。加長 `sleep` 為什麼不是好解法？

## 案件 6：Claude 可以信嗎

1. `python3 lab.py eval`：先看規則判斷錯了哪一題，為什麼？
2. `python3 lab.py eval -- --judge claude`：Claude 有贏嗎？
3. 打開 `triage/judge.py`，把系統規格從 prompt 拿掉再評測一次。哪一類最受影響？
4. 自己弄壞一個東西，用 `python3 lab.py triage -- --save-label 分類` 存成新題目。

## 進階

- 同一張訂單收到兩個不同的 `payment_event_id`（客人重複付款），現在會怎樣？應該怎樣？先寫測試。
- DLQ 裡的事件修好之後，怎麼安全地重新處理？
- 收據寫入成功、訂單更新失敗，重試後會不會出問題？把兩步對調再試一次。
