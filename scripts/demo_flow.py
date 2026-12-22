"""对运行中的后端做一次端到端演示，可用来录屏/截图（B 的接口联调脚本）。

前置：先把 api 和 worker 跑起来（见 README）。
用法：
    python scripts/demo_flow.py                 # 单用户：上传 → 轮询状态 → 修改 → 统计
    python scripts/demo_flow.py --concurrency   # 三个用户同时上传，检查不串号
"""

from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import requests
from PIL import Image, ImageDraw


def make_receipt_image(label: str) -> bytes:
    """现场画一张"票据"图片，避免把别人的票据照片放进仓库。"""
    image = Image.new("RGB", (520, 720), (252, 250, 245))
    draw = ImageDraw.Draw(image)
    lines = [
        "DEMO RECEIPT",
        label,
        f"No. {time.time_ns()}",  # 每次运行都不同，避免被当成重复票据
        "--------------------------------",
        "Item A              12.00",
        "Item B              30.50",
        "--------------------------------",
        "TOTAL              100.50",
        "2026-11-03  12:30",
    ]
    for index, line in enumerate(lines):
        draw.text((36, 40 + index * 36), line, fill=(30, 30, 30))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def fetch_users(base_url: str) -> dict[str, int]:
    response = requests.get(f"{base_url}/users", timeout=10)
    response.raise_for_status()
    return {item["username"]: item["id"] for item in response.json()}


def submit(base_url: str, user_id: int, label: str) -> dict:
    response = requests.post(
        f"{base_url}/tasks",
        params={"user_id": user_id},
        files={"file": (f"{label}.png", make_receipt_image(label), "image/png")},
        timeout=30,
    )
    if response.status_code != 202:
        raise SystemExit(f"上传失败：{response.status_code} {response.text}")
    return response.json()


def wait_task(base_url: str, task_id: int, user_id: int, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    last_status = None
    while time.time() < deadline:
        response = requests.get(
            f"{base_url}/tasks/{task_id}", params={"user_id": user_id}, timeout=10
        )
        response.raise_for_status()
        task = response.json()
        if task["status"] != last_status:
            print(f"  任务 #{task_id} 状态：{task['status']}"
                  + (f"（{task['error']}）" if task.get("error") else ""))
            last_status = task["status"]
        if task["status"] in {"succeeded", "failed"}:
            return task
        time.sleep(1)
    raise SystemExit(f"任务 #{task_id} 在 {timeout:.0f} 秒内没有结束（请检查 worker 是否在运行）")


def single_user_flow(base_url: str) -> None:
    users = fetch_users(base_url)
    user_id = users["A"]
    print(f"1) 用户 A（user_id={user_id}）上传票据……")
    created = submit(base_url, user_id, "A-single")
    print(f"   202 Accepted：task_id={created['task_id']} receipt_id={created['receipt_id']} "
          f"status={created['status']} duplicate={created['duplicate']}")

    print("2) 轮询任务状态……")
    task = wait_task(base_url, created["task_id"], user_id)
    receipt = task["receipt"]
    print(f"3) 识别结果：商户={receipt['merchant']} 日期={receipt['receipt_date']} "
          f"金额={receipt['amount']} 类别={receipt['category']}")

    print("4) 人工修正为 100.50 / 2026-11-03 / 超市……")
    response = requests.patch(
        f"{base_url}/receipts/{created['receipt_id']}",
        params={"user_id": user_id},
        json={"amount": 100.5, "receipt_date": "2026-11-03", "category": "超市"},
        timeout=10,
    )
    response.raise_for_status()
    fixed = response.json()
    print(f"   修改后：amount={fixed['amount']} date={fixed['receipt_date']} "
          f"category={fixed['category']} edited={fixed['edited']}")

    print("5) 月度统计……")
    stats = requests.get(
        f"{base_url}/stats/monthly", params={"user_id": user_id, "year": 2026}, timeout=10
    ).json()
    print(f"   2026 年合计 {stats['grand_total']} 元，共 {stats['receipt_count']} 张")
    for month in stats["months"]:
        if month["count"]:
            print(f"   {month['month']:>2} 月：{month['total']:>8.2f} 元 / {month['count']} 张")
    for category in stats["categories"]:
        print(f"   类别 {category['category']}：{category['total']:.2f} 元 / {category['count']} 张")


def concurrency_flow(base_url: str) -> None:
    users = fetch_users(base_url)
    print("三用户同时上传票据……")

    def job(username: str, index: int) -> tuple[str, dict]:
        return username, submit(base_url, users[username], f"{username}-{index}")

    with ThreadPoolExecutor(max_workers=9) as pool:
        futures = [
            pool.submit(job, username, index)
            for index in range(3)
            for username in ("A", "B", "C")
        ]
        results = [future.result() for future in futures]

    task_ids = [payload["task_id"] for _, payload in results]
    print(f"   共 {len(task_ids)} 个任务，task_id 去重后 {len(set(task_ids))} 个")
    for username, payload in sorted(results, key=lambda item: item[0]):
        print(f"   用户 {username}: task_id={payload['task_id']} receipt_id={payload['receipt_id']}")

    print("等待全部任务结束……")
    for username, payload in sorted(results, key=lambda item: item[0]):
        task = wait_task(base_url, payload["task_id"], users[username])
        print(f"   用户 {username} 任务 #{task['task_id']} → {task['status']}")

    print("按用户核对账目归属……")
    for username, user_id in users.items():
        receipts = requests.get(f"{base_url}/receipts", params={"user_id": user_id}, timeout=10).json()
        owners = {(item["user_id"], item["id"]) for item in receipts}
        own = {receipt_id for name, payload in results if name == username
               for receipt_id in [payload["receipt_id"]]}
        print(f"   用户 {username}: 账目 {len(receipts)} 条，本次提交 {len(own)} 条，"
              f"全部属于本人={all(uid == user_id for uid, _ in owners)}")
        assert own.issubset({rid for _, rid in owners}), f"用户 {username} 的账目缺失"


def main() -> None:
    parser = argparse.ArgumentParser(description="票据系统端到端演示")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--concurrency", action="store_true", help="三用户并发演示")
    args = parser.parse_args()

    health = requests.get(f"{args.base_url}/health", timeout=10).json()
    print(f"后端状态：{health['status']} 队列 queued={health['queued']} "
          f"running={health['running']} 识别器={health['ocr_backend']}")
    if args.concurrency:
        concurrency_flow(args.base_url)
    else:
        single_user_flow(args.base_url)


if __name__ == "__main__":
    main()
