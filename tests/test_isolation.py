"""多用户数据隔离：任何跨用户的读写都必须返回 404，列表里不出现别人的数据。"""

from __future__ import annotations

from conftest import make_png


def _seed(client, user_ids, username: str, seed: int) -> dict:
    response = client.post(
        f"/tasks?user_id={user_ids[username]}",
        files={"file": (f"{username}.png", make_png(seed), "image/png")},
    )
    assert response.status_code == 202
    return response.json()


def test_each_user_only_sees_own_records(client, user_ids, drain_queue):
    a = _seed(client, user_ids, "A", 11)
    b = _seed(client, user_ids, "B", 12)
    c = _seed(client, user_ids, "C", 13)
    drain_queue()

    for username, own in (("A", a), ("B", b), ("C", c)):
        receipts = client.get(f"/receipts?user_id={user_ids[username]}").json()
        assert [item["id"] for item in receipts] == [own["receipt_id"]]
        assert receipts[0]["user_id"] == user_ids[username]

        tasks = client.get(f"/tasks?user_id={user_ids[username]}").json()
        assert [item["task_id"] for item in tasks] == [own["task_id"]]

        stats = client.get(f"/stats/monthly?user_id={user_ids[username]}").json()
        assert stats["receipt_count"] == 1


def test_cross_user_access_is_rejected(client, user_ids, drain_queue):
    a = _seed(client, user_ids, "A", 14)
    drain_queue()
    b_id = user_ids["B"]

    assert client.get(f"/tasks/{a['task_id']}?user_id={b_id}").status_code == 404
    assert client.get(f"/receipts/{a['receipt_id']}?user_id={b_id}").status_code == 404
    assert client.get(f"/receipts/{a['receipt_id']}/image?user_id={b_id}").status_code == 404
    assert (
        client.patch(f"/receipts/{a['receipt_id']}?user_id={b_id}", json={"amount": 1}).status_code
        == 404
    )
    assert client.delete(f"/receipts/{a['receipt_id']}?user_id={b_id}").status_code == 404

    # 原用户的数据仍然完好
    assert client.get(f"/receipts/{a['receipt_id']}?user_id={user_ids['A']}").status_code == 200


def test_unknown_user_is_rejected(client):
    assert client.get("/receipts?user_id=999").status_code == 404
    assert client.get("/stats/monthly?user_id=999").status_code == 404
    response = client.post(
        "/tasks?user_id=999",
        files={"file": ("a.png", make_png(15), "image/png")},
    )
    assert response.status_code == 404
    assert "不存在" in response.json()["detail"]
