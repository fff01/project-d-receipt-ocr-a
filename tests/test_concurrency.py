"""三用户并发：同时上传、互不串号、每个任务最终成功或明确失败。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from conftest import make_png


def test_three_users_submit_simultaneously(client, user_ids, drain_queue):
    jobs: list[tuple[str, dict]] = []

    def submit(username: str, seed: int) -> tuple[str, dict]:
        response = client.post(
            f"/tasks?user_id={user_ids[username]}",
            files={"file": (f"{username}-{seed}.png", make_png(seed), "image/png")},
        )
        assert response.status_code == 202, response.text
        return username, response.json()

    tasks: list[tuple[str, int, int]] = []
    with ThreadPoolExecutor(max_workers=9) as pool:
        futures = [
            pool.submit(submit, username, 30 + index * 10 + user_ids[username])
            for index in range(3)
            for username in ("A", "B", "C")
        ]
        for future in futures:
            username, payload = future.result()
            jobs.append((username, payload))
            tasks.append((username, payload["task_id"], payload["receipt_id"]))

    task_ids = [task_id for _, task_id, _ in tasks]
    assert len(task_ids) == 9
    assert len(set(task_ids)) == 9, "并发提交出现了重复 task_id"
    assert all(payload["status"] == "queued" for _, payload in jobs)

    drain_queue()

    for username in ("A", "B", "C"):
        own_task_ids = {task_id for name, task_id, _ in tasks if name == username}
        own_receipt_ids = {receipt_id for name, _, receipt_id in tasks if name == username}
        listed = client.get(f"/tasks?user_id={user_ids[username]}").json()
        assert {item["task_id"] for item in listed} == own_task_ids
        assert all(item["status"] == "succeeded" for item in listed)
        assert all(item["receipt"]["user_id"] == user_ids[username] for item in listed)

        receipts = client.get(f"/receipts?user_id={user_ids[username]}").json()
        assert {item["id"] for item in receipts} == own_receipt_ids
        assert all(item["merchant"] and item["amount"] > 0 for item in receipts)

    # 跨用户抽查：任何用户都拿不到别人的任务
    foreign = next(task_id for name, task_id, _ in tasks if name == "A")
    assert client.get(f"/tasks/{foreign}?user_id={user_ids['B']}").status_code == 404


def test_all_queue_items_finish_after_single_worker_drain(client, user_ids, drain_queue):
    uploads: list[tuple[str, dict]] = []
    for index in range(6):
        username = ("A", "B", "C")[index % 3]
        response = client.post(
            f"/tasks?user_id={user_ids[username]}",
            files={"file": (f"{index}.png", make_png(90 + index), "image/png")},
        )
        assert response.status_code == 202
        uploads.append((username, response.json()))

    assert drain_queue() == 6
    for username, payload in uploads:
        task = client.get(f"/tasks/{payload['task_id']}?user_id={user_ids[username]}")
        assert task.status_code == 200
        assert task.json()["status"] == "succeeded"

    statuses = []
    for username in ("A", "B", "C"):
        statuses.extend(item["status"] for item in client.get(f"/tasks?user_id={user_ids[username]}").json())
    assert len(statuses) == 6
    assert all(status == "succeeded" for status in statuses)
    assert client.get("/health").json()["queued"] == 0
