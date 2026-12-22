"""AI 智能票据识别与记账系统 · Streamlit 界面（负责人：C）。

运行：
    streamlit run ui.py

前置（两个终端，同一目录同一环境）：
    uvicorn api:app --port 8000     后端
    python worker.py                Worker（真正跑 OCR 的进程）

约定：界面只通过 ui_api.ReceiptApi 走 HTTP，不导入 backend、不直接读写数据库。

页面结构（C 接手时按这个顺序改即可）：
    侧边栏      render_sidebar()     后端地址、连接状态、测试用户切换
    TAB ①      render_upload_tab()   上传 → 提交 → 刷新状态 → 结果展示 / 人工修改
    TAB ②      render_history_tab()  日期与类别筛选、列表、原图预览、修改、删除
    TAB ③      render_stats_tab()    月度柱状图与类别汇总
    公共组件    render_task_status() / render_receipt_card() / render_edit_form()
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import streamlit as st

import ui_api
from ui_api import ApiError, ReceiptApi

STATUS_LABELS = {
    "queued": "排队中",
    "running": "处理中",
    "succeeded": "识别完成",
    "failed": "识别失败",
}
STATUS_HINTS = {
    "queued": "任务已入队，等待 Worker 领取。请确认 worker.py 正在运行。",
    "running": "Worker 正在执行 OCR，通常 3–5 秒；点“刷新状态”查看结果。",
    "succeeded": "识别结果已写入数据库，可直接人工修正。",
    "failed": "识别失败，页面下方有具体原因，可另存为新文件后重新提交。",
}


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def init_state() -> None:
    st.session_state.setdefault("base_url", ui_api.DEFAULT_BASE_URL)
    st.session_state.setdefault("user_id", None)
    st.session_state.setdefault("task_id", None)
    st.session_state.setdefault("receipt_id", None)


def get_api() -> ReceiptApi:
    return ReceiptApi(st.session_state.get("base_url") or ui_api.DEFAULT_BASE_URL)


def parse_date(value: object, fallback: date | None = None) -> date:
    """把后端的 YYYY-MM-DD 转成 date 控件要的值。"""
    text = str(value or "")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return fallback or date.today()


def switch_user(user_id: int) -> None:
    """切换用户时清掉上一位用户的任务，避免看到别人的 task_id。"""
    if st.session_state.get("user_id") != user_id:
        st.session_state["task_id"] = None
        st.session_state["receipt_id"] = None
    st.session_state["user_id"] = user_id


# --------------------------------------------------------------------------- #
# 侧边栏：连接状态 + 测试用户
# --------------------------------------------------------------------------- #
def render_sidebar(api: ReceiptApi) -> tuple[list[dict], int]:
    with st.sidebar:
        st.subheader("连接与测试用户")

        base_url = st.text_input(
            "后端地址",
            value=st.session_state["base_url"],
            help="默认 http://127.0.0.1:8000，与 uvicorn 启动时的端口一致",
        ).strip()
        if base_url and base_url.rstrip("/") != st.session_state["base_url"]:
            st.session_state["base_url"] = base_url.rstrip("/")
            st.rerun()

        try:
            health = api.health()
        except ApiError as exc:
            st.error(str(exc))
            st.stop()

        st.caption(
            f"识别器：{health['ocr_backend']}｜排队 {health['queued']}｜处理中 {health['running']}"
        )
        if health.get("ocr_backend") == "placeholder":
            st.warning("当前是占位识别器：未加载 A 的 OCR 模块，结果仅用于演示链路。")

        try:
            users = api.list_users()
        except ApiError as exc:
            st.error(str(exc))
            st.stop()
        if not users:
            st.error("后端还没有测试用户，请先运行 python scripts/init_db.py")
            st.stop()

        labels = [f"{user['display_name']}（{user['username']}）" for user in users]
        ids = [int(user["id"]) for user in users]
        current = st.session_state.get("user_id")
        index = ids.index(current) if current in ids else 0
        choice = st.selectbox("切换测试用户", labels, index=index, help="每个用户只能看到自己的账目")
        switch_user(ids[labels.index(choice)])

        if st.button("刷新数据", width="stretch"):
            st.rerun()
        st.caption("测试用户选择器只用于演示数据隔离，不等于真实登录。")
    return users, st.session_state["user_id"]


# --------------------------------------------------------------------------- #
# 公共组件
# --------------------------------------------------------------------------- #
def render_task_status(task: dict, api: ReceiptApi, user_id: int) -> None:
    status = task["status"]
    st.markdown(f"**任务 #{task['task_id']} 状态：{STATUS_LABELS.get(status, status)}**")
    hint = STATUS_HINTS.get(status)
    if hint:
        st.caption(hint)

    if status == "failed":
        st.error(f"识别失败：{task.get('error') or '未知原因'}")
        return
    if status != "succeeded":
        st.progress(0.35 if status == "queued" else 0.7)
        st.caption("识别在后台 Worker 里执行，页面不会卡住；点“刷新状态”查看最新结果。")
        return

    receipt = task["receipt"]
    left, right = st.columns([3, 2])
    with left:
        st.dataframe(
            pd.DataFrame(
                [
                    {"字段": "商户", "值": receipt.get("merchant") or "（未识别）"},
                    {"字段": "交易日期", "值": receipt.get("receipt_date") or "（未识别）"},
                    {
                        "字段": "金额",
                        "值": f"{receipt['amount']:.2f} {receipt.get('currency') or ''}".strip()
                        if receipt.get("amount") is not None
                        else "（未识别）",
                    },
                    {"字段": "类别", "值": receipt.get("category") or "未分类"},
                    {
                        "字段": "识别置信度",
                        "值": f"{receipt['ocr_confidence']:.2f}"
                        if receipt.get("ocr_confidence") is not None
                        else "占位识别器无置信度",
                    },
                    {"字段": "识别器", "值": task.get("ocr_backend") or "-"},
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        st.caption("置信度只是“是否建议人工核对”的提示，不是准确率。")
    with right:
        st.image(api.image_url(receipt), caption=f"票据原图（#{receipt['id']}）", width="stretch")

    with st.expander("查看 OCR 全文"):
        detail = api.get_receipt(receipt["id"], user_id)
        st.text(detail.get("ocr_text") or "（没有保存 OCR 文本）")

    render_edit_form(api, receipt, user_id, prefix="upload")


def render_edit_form(api: ReceiptApi, receipt: dict, user_id: int, prefix: str) -> None:
    """人工修正表单。上传页和历史页共用，靠 prefix 区分控件 key。"""
    with st.expander("人工修正识别结果", expanded=False):
        st.caption("识别难免出错（尤其小字、装饰字体），这里改完会立即影响筛选和统计。")
        col1, col2 = st.columns(2)
        with col1:
            merchant = st.text_input("商户", value=receipt.get("merchant") or "", key=f"{prefix}_merchant")
            receipt_date = st.date_input(
                "交易日期", value=parse_date(receipt.get("receipt_date")), key=f"{prefix}_date"
            )
        with col2:
            amount = st.number_input(
                "金额",
                min_value=0.0,
                value=float(receipt.get("amount") or 0.0),
                step=0.01,
                format="%.2f",
                key=f"{prefix}_amount",
            )
            category = st.text_input("类别", value=receipt.get("category") or "", key=f"{prefix}_category")
        currency = st.text_input(
            "币种（CNY / USD / HKD…）", value=receipt.get("currency") or "", key=f"{prefix}_currency"
        )

        if st.button("保存修改", type="primary", key=f"{prefix}_save"):
            changes = {
                "merchant": merchant,
                "receipt_date": receipt_date.isoformat(),
                "amount": float(amount),
                "currency": currency,
                "category": category,
            }
            try:
                updated = api.update_receipt(receipt["id"], user_id, changes)
            except ApiError as exc:
                st.error(f"保存失败：{exc}")
                return
            st.success(f"已保存账目 #{updated['id']}，统计与筛选已同步更新。")
            st.session_state["receipt_id"] = updated["id"]
            st.rerun()


# --------------------------------------------------------------------------- #
# TAB ① 上传识别
# --------------------------------------------------------------------------- #
def render_upload_tab(api: ReceiptApi, user_id: int) -> None:
    st.subheader("上传票据")
    st.caption("支持 JPG / PNG，单张不超过 8 MB。提交后接口立即返回任务编号，识别在后台进行。")

    uploaded = st.file_uploader("选择票据图片", type=["jpg", "jpeg", "png"])
    if st.button("提交识别", type="primary", disabled=uploaded is None):
        with st.spinner("正在上传并创建任务……"):
            try:
                created = api.create_task(
                    user_id,
                    uploaded.name,
                    uploaded.getvalue(),
                    uploaded.type or "image/png",
                )
            except ApiError as exc:
                st.error(f"上传失败：{exc}")
                return
        st.session_state["task_id"] = created["task_id"]
        st.session_state["receipt_id"] = created["receipt_id"]
        if created.get("duplicate"):
            st.info(created.get("message") or "这张票据此前已上传，返回已有任务，不重复记账。")

    task_id = st.session_state.get("task_id")
    if not task_id:
        st.info("还没有任务。选择一张票据图片后点“提交识别”。")
        return

    st.divider()
    if st.button("刷新状态"):
        st.rerun()

    try:
        task = api.get_task(task_id, user_id)
    except ApiError as exc:
        st.warning(f"读取任务失败：{exc}")
        st.session_state["task_id"] = None
        return
    render_task_status(task, api, user_id)


# --------------------------------------------------------------------------- #
# TAB ② 账目历史
# --------------------------------------------------------------------------- #
def render_history_tab(api: ReceiptApi, user_id: int) -> None:
    st.subheader("账目历史")
    st.caption("所有查询都带 user_id，只能看到当前测试用户自己的账目。")

    try:
        all_receipts = api.list_receipts(user_id)
    except ApiError as exc:
        st.error(f"读取账目失败：{exc}")
        return

    categories = sorted({item.get("category") or "未分类" for item in all_receipts})
    col1, col2, col3 = st.columns(3)
    with col1:
        date_from = st.date_input("开始日期（可留空）", value=None, key="filter_from")
    with col2:
        date_to = st.date_input("结束日期（可留空）", value=None, key="filter_to")
    with col3:
        category = st.selectbox("类别", ["全部"] + categories, key="filter_category")

    try:
        receipts = api.list_receipts(
            user_id,
            date_from.date().isoformat() if date_from else None,
            date_to.date().isoformat() if date_to else None,
            None if category == "全部" else category,
        )
    except ApiError as exc:
        st.error(f"筛选失败：{exc}")
        return

    if not receipts:
        st.info("当前筛选条件下没有账目。")
        return

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "编号": item["id"],
                    "日期": item.get("receipt_date") or "",
                    "商户": item.get("merchant") or "",
                    "金额": item.get("amount") if item.get("amount") is not None else "",
                    "币种": item.get("currency") or "",
                    "类别": item.get("category") or "",
                    "已人工修改": "是" if item.get("edited") else "否",
                }
                for item in receipts
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    st.caption(f"共 {len(receipts)} 条（最多显示 200 条）。")

    options = {f"#{item['id']} {item.get('receipt_date') or ''} {item.get('merchant') or ''}": item for item in receipts}
    picked = st.selectbox("选择一条账目查看 / 修改", list(options))
    selected = options[picked]

    left, right = st.columns([2, 3])
    with left:
        st.image(api.image_url(selected), caption=f"票据原图（#{selected['id']}）", width="stretch")
    with right:
        detail = api.get_receipt(selected["id"], user_id)
        with st.expander("OCR 全文", expanded=False):
            st.text(detail.get("ocr_text") or "（没有保存 OCR 文本）")
        render_edit_form(api, selected, user_id, prefix="history")

        confirm = st.checkbox("确认删除这张票据及其图片", key="confirm_delete")
        if st.button("删除账目", disabled=not confirm, key="delete_receipt"):
            try:
                api.delete_receipt(selected["id"], user_id)
            except ApiError as exc:
                st.error(f"删除失败：{exc}")
                return
            st.success(f"已删除账目 #{selected['id']} 及其图片。")
            st.rerun()


# --------------------------------------------------------------------------- #
# TAB ③ 月度统计
# --------------------------------------------------------------------------- #
def render_stats_tab(api: ReceiptApi, user_id: int) -> None:
    st.subheader("月度消费统计")
    current_year = datetime.now().year
    year = st.selectbox("年份", list(range(current_year, current_year - 5, -1)), index=0)

    try:
        stats = api.monthly_stats(user_id, year)
    except ApiError as exc:
        st.error(f"读取统计失败：{exc}")
        return

    col1, col2 = st.columns(2)
    col1.metric(f"{year} 年合计", f"{stats['grand_total']:.2f}")
    col2.metric("票据张数", stats["receipt_count"])
    st.caption("统计只汇总已识别出金额和日期的账目；不同币种不做汇率换算。")

    month_frame = pd.DataFrame(
        {
            "月份": [f"{item['month']}月" for item in stats["months"]],
            "金额": [item["total"] for item in stats["months"]],
            "张数": [item["count"] for item in stats["months"]],
        }
    ).set_index("月份")
    st.bar_chart(month_frame["金额"], height=320)

    if stats["categories"]:
        st.markdown("**按类别汇总**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"类别": item["category"], "金额": item["total"], "张数": item["count"]}
                    for item in stats["categories"]
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    else:
        st.info(f"{year} 年还没有可统计的账目。")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main() -> None:
    st.set_page_config(page_title="AI 智能票据识别与记账系统", page_icon="🧾", layout="wide")
    init_state()
    st.title("AI 智能票据识别与记账系统")
    st.caption("题目 D · OCR / 多模态 · 上传 → 后台识别 → 账目与统计（测试用户隔离演示）")

    api = get_api()
    _users, user_id = render_sidebar(api)

    tab_upload, tab_history, tab_stats = st.tabs(["① 上传识别", "② 账目历史", "③ 月度统计"])
    with tab_upload:
        render_upload_tab(api, user_id)
    with tab_history:
        render_history_tab(api, user_id)
    with tab_stats:
        render_stats_tab(api, user_id)


main()
