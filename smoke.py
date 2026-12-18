"""P0 冒烟：从真实 ERP 取数，产出一条可核对的业务结论。

用法（项目根目录下）：
    python smoke.py
    ERP_AS_OF=2026-12-18 python smoke.py   # 固定基准日，输出可复现

设计理由：验收要看正面证据 —— 真实订单号、真实金额、真实交期，
而不是"回复里不含某词"这类恒真断言。
"""
from __future__ import annotations

import datetime as dt
import os

from erp_ai.erpnext_adapter import FrappeRestAdapter
from erp_ai.whitelist import assert_readonly_request

AS_OF = dt.date.fromisoformat(os.getenv("ERP_AS_OF", dt.date.today().isoformat()))
CORE = ["Item", "Customer", "Sales Order", "BOM", "Work Order", "Stock Entry", "Item Price"]


def main() -> None:
    erp = FrappeRestAdapter()
    print(f"[探活] {erp.ping()}")
    print(f"[基准日] {AS_OF}")

    print("\n[核心表记录数]")
    for doctype in CORE:
        print(f"  {doctype:<18} {erp.get_count(doctype)}")

    orders = erp.list_doctype(
        "Sales Order",
        ["name", "customer", "grand_total", "delivery_date", "status"],
        limit=200,
    )
    print(f"\n[销售订单] 共 {len(orders)} 张")
    overdue, due_today = [], []
    for o in orders:
        d = dt.date.fromisoformat(o["delivery_date"])
        tag = ""
        if d < AS_OF and "To Deliver" in (o["status"] or ""):
            overdue.append((o, (AS_OF - d).days))
            tag = f"  <== 逾期 {(AS_OF - d).days} 天"
        elif d == AS_OF:
            due_today.append(o)
            tag = "  <== 今日到期"
        if tag:
            print(f"  {o['name']} | {o['customer']} | ¥{float(o['grand_total']):,.0f} | 交期 {d}{tag}")

    wos = erp.list_doctype("Work Order", ["name", "status", "qty"], limit=200)
    dist: dict[str, int] = {}
    for w in wos:
        dist[w["status"]] = dist.get(w["status"], 0) + 1
    print(f"\n[工单状态分布] {dist}")

    print("\n[服务端守卫自检]")
    try:
        assert_readonly_request("POST", "/api/resource/Sales%20Order")
        print("  写回拦截: 未触发 (异常！)")
    except PermissionError as exc:
        print(f"  写回拦截: OK -> {exc}")

    print("\n[结论] 已从真实 ERP 取数，数据链路可用；上述订单号/金额/交期均可在 ERP 界面回查。")


if __name__ == "__main__":
    main()
