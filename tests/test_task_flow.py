"""主流程：上传 → 排队 → Worker 识别 → 账目 → 修改 → 统计 → 删除。"""

from __future__ import annotations

from conftest import make_png


def test_upload_returns_queued_task(client, user_ids, upload):
    data = upload(user_ids["A"], "a.png", make_png(1))
    assert data["status"] == "queued"
    assert data["duplicate"] is False
    assert data["task_id"] > 0

    task = client.get(f"/tasks/{data['task_id']}?user_id={user_ids['A']}").json()
    assert task["status"] == "queued"
    assert task["receipt"]["merchant"] is None
    assert task["receipt"]["amount"] is None


def test_worker_fills_fields_and_marks_succeeded(client, user_ids, upload, drain_queue):
    data = upload(user_ids["A"], "a.png", make_png(2))
    assert drain_queue() == 1

    task = client.get(f"/tasks/{data['task_id']}?user_id={user_ids['A']}").json()
    assert task["status"] == "succeeded"
    assert task["attempts"] == 1
    assert task["ocr_backend"] == "placeholder"
    receipt = task["receipt"]
    assert receipt["merchant"]
    assert receipt["receipt_date"]
    assert receipt["amount"] > 0
    assert receipt["currency"] == "CNY"
    assert receipt["category"]

    detail = client.get(f"/receipts/{receipt['id']}?user_id={user_ids['A']}").json()
    assert "占位识别器" in detail["ocr_text"]


def test_receipt_image_download(client, user_ids, upload, drain_queue):
    data = upload(user_ids["A"], "a.png", make_png(3))
    drain_queue()
    task = client.get(f"/tasks/{data['task_id']}?user_id={user_ids['A']}").json()
    image_url = task["receipt"]["image_url"]
    response = client.get(image_url)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/png")
    assert len(response.content) > 100


def test_manual_edit_updates_stats(client, user_ids, upload, drain_queue):
    user_id = user_ids["A"]
    data = upload(user_id, "a.png", make_png(4))
    drain_queue()
    receipt_id = data["receipt_id"]

    response = client.patch(
        f"/receipts/{receipt_id}?user_id={user_id}",
        json={
            "amount": 100.5,
            "receipt_date": "2026-11-03",
            "category": "超市",
            "merchant": "全家超市",
            "currency": "cny",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["amount"] == 100.5
    assert body["receipt_date"] == "2026-11-03"
    assert body["category"] == "超市"
    assert body["currency"] == "CNY"
    assert body["edited"] is True

    stats = client.get(f"/stats/monthly?user_id={user_id}&year=2026").json()
    assert stats["months"][10]["total"] == 100.5
    assert stats["months"][10]["count"] == 1
    assert stats["grand_total"] == 100.5
    assert any(item["category"] == "超市" for item in stats["categories"])


def test_receipt_filters(client, user_ids, upload, drain_queue):
    user_id = user_ids["A"]
    first = upload(user_id, "a.png", make_png(5))
    second = upload(user_id, "b.png", make_png(6))
    drain_queue()

    client.patch(
        f"/receipts/{first['receipt_id']}?user_id={user_id}",
        json={"receipt_date": "2026-01-15", "category": "餐饮"},
    )
    client.patch(
        f"/receipts/{second['receipt_id']}?user_id={user_id}",
        json={"receipt_date": "2026-03-20", "category": "交通"},
    )

    by_date = client.get(
        f"/receipts?user_id={user_id}&date_from=2026-03-01&date_to=2026-03-31"
    ).json()
    assert [item["id"] for item in by_date] == [second["receipt_id"]]

    by_category = client.get(f"/receipts?user_id={user_id}&category=%E9%A4%90%E9%A5%AE").json()
    assert [item["id"] for item in by_category] == [first["receipt_id"]]


def test_delete_removes_record_image_and_task(client, user_ids, upload, drain_queue):
    user_id = user_ids["A"]
    data = upload(user_id, "a.png", make_png(7))
    drain_queue()
    image_url = client.get(f"/tasks/{data['task_id']}?user_id={user_id}").json()["receipt"]["image_url"]

    response = client.delete(f"/receipts/{data['receipt_id']}?user_id={user_id}")
    assert response.status_code == 200
    assert response.json()["deleted"] is True
    assert data["task_id"] in response.json()["task_ids"]

    assert client.get(f"/receipts/{data['receipt_id']}?user_id={user_id}").status_code == 404
    assert client.get(f"/tasks/{data['task_id']}?user_id={user_id}").status_code == 404
    assert client.get(image_url).status_code == 404
    assert client.get(f"/tasks?user_id={user_id}").json() == []


def test_duplicate_receipt_is_not_recorded_twice(client, user_ids, upload):
    user_id = user_ids["A"]
    image = make_png(8)
    first = upload(user_id, "a.png", image)
    second = upload(user_id, "a-copy.png", image)

    assert second["duplicate"] is True
    assert second["receipt_id"] == first["receipt_id"]
    assert second["task_id"] == first["task_id"]
    assert len(client.get(f"/receipts?user_id={user_id}").json()) == 1
    assert client.get(f"/health").json()["queued"] == 1


def test_same_image_from_different_users_is_kept_separately(client, user_ids, upload):
    image = make_png(9)
    first = upload(user_ids["A"], "a.png", image)
    second = upload(user_ids["B"], "a.png", image)
    assert second["duplicate"] is False
    assert second["receipt_id"] != first["receipt_id"]
