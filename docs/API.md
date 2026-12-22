# 接口说明（成员 B 交付）

- 服务地址：`http://127.0.0.1:8000`
- 交互式文档：`/docs`（Swagger UI），`/openapi.json`
- 所有接口返回 JSON；业务错误统一为 `{"detail": "可读的中文原因"}`。
- `user_id` 是演示用的测试用户标识（`GET /users` 可查），**不是身份认证**；
  所有账目类查询都必须带 `user_id`，越权访问返回 404。

## 1. 上传票据并创建识别任务

`POST /tasks?user_id={user_id}`，`multipart/form-data`，字段名 `file`。

```powershell
curl.exe -X POST "http://127.0.0.1:8000/tasks?user_id=1" -F "file=@receipt.jpg"
```

成功（HTTP 202）：

```json
{"task_id": 12, "receipt_id": 12, "status": "queued", "duplicate": false, "message": ""}
```

重复上传同一张图（同一用户、`sha256` 相同）时返回已有任务：

```json
{"task_id": 12, "receipt_id": 12, "status": "succeeded", "duplicate": true,
 "message": "该票据此前已上传，返回已有任务，不重复记账"}
```

错误：`404` 用户不存在；`400` 扩展名不是 JPG/PNG、图片无法解析、文件为空；
`413` 超过 8 MB；`503` 数据库繁忙。

## 2. 查询任务状态（页面轮询）

`GET /tasks/{task_id}?user_id={user_id}`

```json
{
  "task_id": 12,
  "receipt_id": 12,
  "user_id": 1,
  "status": "succeeded",
  "attempts": 1,
  "error": null,
  "ocr_backend": "placeholder",
  "created_at": "2026-12-21T05:20:11.123456Z",
  "started_at": "2026-12-21T05:20:11.512345Z",
  "finished_at": "2026-12-21T05:20:11.812345Z",
  "receipt": {
    "id": 12,
    "user_id": 1,
    "original_filename": "receipt.jpg",
    "mime_type": "image/jpeg",
    "file_size": 182734,
    "merchant": "罗森便利店",
    "receipt_date": "2026-11-03",
    "amount": 42.5,
    "currency": "CNY",
    "category": "便利店",
    "ocr_confidence": 0.93,
    "edited": false,
    "created_at": "2026-12-21T05:20:11.123456Z",
    "updated_at": "2026-12-21T05:20:11.812345Z",
    "image_url": "/receipts/12/image?user_id=1"
  }
}
```

失败时 `status="failed"`，`error` 为可读原因（如"Worker 中断，任务未完成，请重新提交"）。
`404` 表示任务不存在或不属于该用户。

## 3. 任务列表

`GET /tasks?user_id={user_id}&status={queued|running|succeeded|failed}&limit=50`

返回数组，元素结构同上。

## 4. 账目列表（按日期/类别筛选）

`GET /receipts?user_id={user_id}&date_from=2026-11-01&date_to=2026-11-30&category=餐饮&limit=100&offset=0`

```powershell
curl.exe "http://127.0.0.1:8000/receipts?user_id=1&date_from=2026-11-01&date_to=2026-11-30"
```

返回 `ReceiptOut` 数组（不含 `ocr_text`，避免列表过大）。

## 5. 账目详情

`GET /receipts/{receipt_id}?user_id={user_id}`，在 `ReceiptOut` 基础上增加 `ocr_text`（OCR 全文）。

## 6. 人工修正识别结果

`PATCH /receipts/{receipt_id}?user_id={user_id}`，JSON 体可只传需要修改的字段：

```powershell
curl.exe -X PATCH "http://127.0.0.1:8000/receipts/12?user_id=1" ^
  -H "Content-Type: application/json" ^
  -d "{\"amount\": 100.50, \"receipt_date\": \"2026-11-03\", \"category\": \"超市\"}"
```

- 每个字段都是可选的，但至少要传一个，否则 `422`；
- `receipt_date` 支持 `2026-11-03`、`2026/11/3`、`2026年11月3日`，入库统一为 `YYYY-MM-DD`；
- `amount` 必须 ≥ 0，入库保留两位小数；
- `currency` 统一为大写代码（`cny` → `CNY`），来源为 A 的币种识别；
- 修改后 `edited=true`，统计接口立即反映新值。

## 7. 删除账目

`DELETE /receipts/{receipt_id}?user_id={user_id}`

```json
{"receipt_id": 12, "deleted": true, "task_ids": [12]}
```

同时删除关联任务、状态时间线和磁盘图片；文件已丢失也视为删除成功。

## 8. 票据原图

`GET /receipts/{receipt_id}/image?user_id={user_id}`，返回图片二进制（`image/jpeg` 或 `image/png`），
可直接作为前端 `<img>`/Streamlit `st.image` 的来源。

## 9. 月度消费统计

`GET /stats/monthly?user_id={user_id}&year=2026`（`year` 省略则取当年）

```json
{
  "year": 2026,
  "months": [{"month": 1, "total": 0.0, "count": 0}, "…", {"month": 11, "total": 100.5, "count": 1}],
  "categories": [{"category": "超市", "total": 100.5, "count": 1}],
  "grand_total": 100.5,
  "receipt_count": 1
}
```

`months` 固定 12 项，前端可直接画柱状图；`categories` 供饼图使用。
统计只覆盖 `amount` 与 `receipt_date` 都不为空且日期落在该年的账目。

## 10. 演示用户列表

`GET /users`

```json
[{"id": 1, "username": "A", "display_name": "测试用户A"},
 {"id": 2, "username": "B", "display_name": "测试用户B"},
 {"id": 3, "username": "C", "display_name": "测试用户C"}]
```

## 11. 健康检查

`GET /health`

```json
{"status": "ok", "database": "ok", "uploads": "ok", "ocr_backend": "placeholder",
 "queued": 0, "running": 0, "upload_dir": "D:\\...\\data\\uploads"}
```

`ocr_backend` 为 `placeholder` 表示还没有接入 A 的 `ocr_extract.py`；为
`ocr_extract.extract_receipt` 之类表示已使用真实 OCR。

## 12. 演示接口

`POST /admin/recover`：把残留的 `running` 任务统一置为 `failed`，返回
`{"recovered": 1, "task_ids": [12]}`。正常部署由 Worker 启动时自动执行，此接口仅用于演示。
