#!/usr/bin/env python
"""M0 · PCB 数据改造造数脚本（幂等、默认 dry-run、逐条如实报告）。

用法（项目根目录）：
    python scripts/seed_pcb_data.py             # 预演，不写入
    python scripts/seed_pcb_data.py --apply     # 实际写入，可重复执行

边界：这是开发期造数工具，直连 ERP REST 写接口，不经 erp_ai/ 只读适配器。
凭据走环境变量 ERP_BASE_URL / ERP_USER / ERP_PASSWORD（或 ERP_API_KEY / ERP_API_SECRET）。

设计理由：失败要如实、要给原因 —— 每条写入单独捕获 HTTP 状态码与响应体，
末尾汇总 plan/created/skipped/failed，不用"服务不可用"掩盖 403/417/422。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

BASE = os.getenv("ERP_BASE_URL", "http://localhost:8080").rstrip("/")
COMPANY = "源丰电子"
ITEM_GROUP = "Products"
UOM = "Nos"
CURRENCY = "HKD"
CONV = 0.85888
PRICE_LIST = "Standard Selling"
SO_SERIES = "SAL-ORD-.YYYY.-"
WO_SERIES = "MFG-WO-.YYYY.-"
QI_SERIES = "MAT-QA-.YYYY.-"
STE_REF = "MAT-STE-2026-00002"  # 00001 已取消(docstatus=2)，质检不能引用已取消单据
INSPECTOR = "Administrator"

ITEMS = [
    ("CCL-FR4-1.6", "FR-4 覆铜板 1.6mm", "基材：双面板用，1oz 铜厚"),
    ("CCL-FR4-1.0", "FR-4 覆铜板 1.0mm", "基材：多层板芯板"),
    ("CCL-HF-R4350", "高频覆铜板 RO4350", "基材：高频/射频板"),
    ("CU-FOIL-1OZ", "铜箔 1oz", "外层压合用"),
    ("CU-FOIL-05OZ", "铜箔 0.5oz", "HDI 薄铜"),
    ("PP-1080", "半固化片 1080", "薄型层间粘接"),
    ("PP-2116", "半固化片 2116", "常规层间粘接"),
    ("PP-7628", "半固化片 7628", "厚型层间粘接"),
    ("DF-PHOTOFILM", "感光干膜", "图形转移"),
    ("INK-SR-GREEN", "阻焊油墨（绿）", "阻焊层"),
    ("CHEM-PTH", "沉铜药水", "孔金属化"),
    ("DRILL-03", "钻针 0.3mm", "机械钻孔"),
    ("PCB-CORE-4L", "4层内层芯板", "半成品：内层蚀刻后"),
    ("PCB-4L-FR4", "4层 FR-4 印制板", "成品：通信/工控用"),
    ("PCB-6L-HDI", "6层 HDI 板", "成品：盲埋孔，阻抗控制"),
    ("PCB-FPC-2L", "2层 FPC 软板", "成品：柔性板"),
]

CUSTOMERS = ["华芯通信设备", "驰远汽车电子", "智控工业自动化"]

OPERATIONS = [
    "开料", "钻孔", "沉铜板电", "图形转移", "蚀刻", "阻焊",
    "表面处理", "成型", "电测", "FQC", "包装",
]

WAREHOUSES = ["覆铜板仓", "在制品WIP仓", "化学品仓"]

BOMS = [
    ("PCB-4L-FR4", [("CCL-FR4-1.0", 2), ("PP-2116", 2), ("CU-FOIL-1OZ", 2),
                    ("INK-SR-GREEN", 1), ("DRILL-03", 1)]),
    ("PCB-6L-HDI", [("CCL-HF-R4350", 2), ("PP-1080", 2), ("CU-FOIL-05OZ", 2),
                    ("PCB-CORE-4L", 1)]),
    ("PCB-FPC-2L", [("CCL-FR4-1.0", 1), ("DF-PHOTOFILM", 1), ("INK-SR-GREEN", 1)]),
]

SALES_ORDERS = [
    ("华芯通信设备", "2026-09-01", "2026-12-15", "PCB-4L-FR4", 5000, 46.0,
     "4层FR-4板｜板厚1.6mm｜铜厚1oz｜表面处理ENIG｜阻抗控制50Ω±10%"),
    ("驰远汽车电子", "2026-09-20", "2026-12-18", "PCB-6L-HDI", 3000, 128.0,
     "6层HDI板｜盲埋孔｜板厚1.0mm｜铜厚0.5oz｜表面处理ENIG｜差分阻抗90Ω±10%"),
    ("智控工业自动化", "2026-10-08", "2026-12-25", "PCB-4L-FR4", 8000, 44.0,
     "4层FR-4板｜板厚1.6mm｜铜厚1oz｜表面处理HASL｜无阻抗要求"),
    ("华芯通信设备", "2026-11-02", "2027-01-10", "PCB-FPC-2L", 12000, 18.5,
     "2层FPC软板｜板厚0.2mm｜表面处理OSP｜覆盖膜"),
]

WORK_ORDERS = [
    ("PCB-4L-FR4", 5000, "2026-11-20 08:00:00", "2026-11-15", "Not Started"),
    ("PCB-6L-HDI", 3000, "2026-11-28 08:00:00", "2026-11-20", "Not Started"),
    ("PCB-4L-FR4", 8000, "2026-12-08 08:00:00", "2026-12-25", "Not Started"),
    ("PCB-FPC-2L", 12000, "2026-12-15 08:00:00", "2027-01-10", "Not Started"),
    ("PCB-6L-HDI", 2500, "2026-11-10 08:00:00", "2026-11-05", "Cancelled"),
    ("PCB-4L-FR4", 4000, "2026-11-15 08:00:00", "2026-11-12", "Cancelled"),
]

QUALITY = [
    ("PCB-4L-FR4", "2026-12-10", "Rejected", 200,
     "缺陷代码：开路/短路；工序：电测；4M1E：蚀刻线速偏高；措施：调整蚀刻参数并复测"),
    ("PCB-6L-HDI", "2026-12-11", "Rejected", 150,
     "缺陷代码：阻抗超差；工序：图形转移；4M1E：压合PP厚度偏差；措施：核对层叠结构"),
    ("PCB-4L-FR4", "2026-12-12", "Rejected", 200,
     "缺陷代码：孔偏；工序：钻孔；4M1E：钻针磨损；措施：更换DRILL-03并校准"),
    ("PCB-FPC-2L", "2026-12-13", "Accepted", 300,
     "缺陷代码：无；工序：FQC；4M1E：参数正常；措施：放行"),
]


class ApiError(RuntimeError):
    def __init__(self, status: int, url: str, body: str):
        super().__init__(f"ERP {status} @ {url}: {body[:400]}")
        self.status = status
        self.body = body


class Seeder:
    def __init__(self, apply: bool = False):
        self.apply = apply
        self.stats = {"plan": 0, "created": 0, "submitted": 0, "skipped": 0, "failed": 0}
        self.bom_names: dict[str, str] = {}
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )
        self._token = None
        key, secret = os.getenv("ERP_API_KEY"), os.getenv("ERP_API_SECRET")
        if key and secret:
            self._token = f"token {key}:{secret}"
        else:
            self._login()

    def _req(self, path: str, method: str = "GET", payload=None):
        url = f"{BASE}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self._token:
            req.add_header("Authorization", self._token)
        try:
            with self._opener.open(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ApiError(exc.code, url, exc.read().decode("utf-8", "replace")) from exc

    def _login(self):
        body = self._req(
            "/api/method/login", "POST",
            {"usr": os.getenv("ERP_USER", "Administrator"),
             "pwd": os.getenv("ERP_PASSWORD", "admin")},
        )
        if body.get("message") != "Logged In":
            raise ApiError(200, f"{BASE}/api/method/login", json.dumps(body, ensure_ascii=False))

    @staticmethod
    def _q(doctype: str) -> str:
        return urllib.parse.quote(doctype, safe="")

    def find(self, doctype, filters, fields=None):
        qs = urllib.parse.urlencode({
            "filters": json.dumps(filters, ensure_ascii=False),
            "fields": json.dumps(fields or ["name"]),
            "limit_page_length": 100,
        })
        return self._req(f"/api/resource/{self._q(doctype)}?{qs}")["data"]

    def create(self, doctype, payload):
        return self._req(f"/api/resource/{self._q(doctype)}", "POST", payload)["data"]["name"]

    def ensure(self, doctype, label, filters, payload):
        self.stats["plan"] += 1
        found = self.find(doctype, filters)
        if found:
            name = found[0].get("name")
            self.stats["skipped"] += 1
            print(f"[SKIP] {doctype} / {label} -> {name}")
            return name
        if not self.apply:
            print(f"[PLAN] {doctype} / {label}")
            return None
        try:
            name = self.create(doctype, payload)
            self.stats["created"] += 1
            print(f"[OK]   {doctype} / {label} -> {name}")
            return name
        except ApiError as exc:
            self.stats["failed"] += 1
            print(f"[FAIL] {doctype} / {label} -> {exc}")
            return None

    def ensure_remarks(self, name, text):
        """质检缺陷代码写 remarks，而非 description。

        实测坑：Quality Inspection 的 description 会被 item_code 带出的物料描述覆盖；
        remarks 是独立 Text 字段，可稳定回查。
        """
        path = f"/api/resource/{self._q('Quality Inspection')}/{urllib.parse.quote(name, safe='')}"
        doc = self._req(path)["data"]
        if "缺陷代码" in (doc.get("remarks") or ""):
            print(f"[SKIP] Quality Inspection / {name} remarks 已带缺陷代码")
            return
        try:
            self._req(path, "PUT", {"remarks": text})
            print(f"[OK]   Quality Inspection / {name} remarks 已补齐")
        except ApiError as exc:
            self.stats["failed"] += 1
            print(f"[FAIL] 补齐 remarks {name} -> {exc}")

    def ensure_submitted(self, doctype, name):
        """BOM 必须已提交(docstatus=1)才能被 Work Order 引用。

        实测坑：POST /api/resource/BOM 创建的是草稿；ERPNext 报 417
        「BOM...未提交」。提交走 /api/method/frappe.client.submit。
        """
        if not name:
            return None
        doc = self._req(
            f"/api/resource/{self._q(doctype)}/{urllib.parse.quote(name, safe='')}"
        )["data"]
        if doc.get("docstatus") == 1:
            print(f"[SKIP] {doctype} / {name} 已提交")
            return name
        if not self.apply:
            print(f"[PLAN] {doctype} / {name} 待提交")
            return name
        try:
            self._req("/api/method/frappe.client.submit", "POST",
                      {"doc": json.dumps(doc, ensure_ascii=False)})
            self.stats["submitted"] += 1
            print(f"[OK]   {doctype} / {name} 已提交")
            return name
        except ApiError as exc:
            self.stats["failed"] += 1
            print(f"[FAIL] 提交 {doctype} / {name} -> {exc}")
            return None

    def seed(self):
        print(f"模式: {'APPLY（写入）' if self.apply else 'DRY-RUN（不写入）'}  |  目标: {BASE}")

        print("\n--- 主数据：物料 ---")
        for code, name, desc in ITEMS:
            self.ensure("Item", code, [["item_code", "=", code]], {
                "item_code": code, "item_name": name, "description": desc,
                "item_group": ITEM_GROUP, "stock_uom": UOM, "is_stock_item": 1,
            })

        print("\n--- 主数据：客户 ---")
        for c in CUSTOMERS:
            self.ensure("Customer", c, [["customer_name", "=", c]], {
                "customer_name": c, "customer_type": "Company",
            })

        print("\n--- 主数据：PCB 工序链 ---")
        for op in OPERATIONS:
            self.ensure("Operation", op, [["name", "=", op]], {
                "name": op, "description": f"PCB 标准工序：{op}",
            })

        print("\n--- 主数据：仓库 ---")
        for w in WAREHOUSES:
            self.ensure("Warehouse", w, [["warehouse_name", "=", w]], {
                "warehouse_name": w, "company": COMPANY,
            })

        print("\n--- 多层 BOM ---")
        for item, rows in BOMS:
            name = self.ensure("BOM", item, [["item", "=", item]], {
                "company": COMPANY, "item": item, "quantity": 1.0,
                "currency": "CNY", "conversion_rate": 1.0,
                "is_active": 1, "is_default": 1,
                "items": [{"item_code": c, "qty": q, "uom": UOM,
                           "conversion_factor": 1.0, "rate": 0.0} for c, q in rows],
            })
            if name:
                self.ensure_submitted("BOM", name)
                self.bom_names[item] = name

        print("\n--- 销售订单 ---")
        for cust, td, dd, item, qty, rate, desc in SALES_ORDERS:
            self.ensure("Sales Order", f"{cust}/{td}", [
                ["customer", "=", cust], ["transaction_date", "=", td],
            ], {
                "company": COMPANY, "naming_series": SO_SERIES,
                "customer": cust, "order_type": "Sales",
                "transaction_date": td, "delivery_date": dd,
                "currency": CURRENCY, "conversion_rate": CONV,
                "selling_price_list": PRICE_LIST, "price_list_currency": CURRENCY,
                "plc_conversion_rate": CONV, "status": "To Deliver and Bill",
                "items": [{"item_code": item, "qty": qty, "rate": rate, "uom": UOM,
                           "delivery_date": dd, "description": desc}],
            })

        print("\n--- 生产工单 ---")
        for item, qty, psd, edd, status in WORK_ORDERS:
            bom = self.bom_names.get(item)
            if not bom:
                found = self.find("BOM", [["item", "=", item]])
                bom = found[0]["name"] if found else None
            if not bom:
                if not self.apply:
                    self.stats["plan"] += 1
                    print(f"[PLAN] Work Order / {item}/{psd[:10]} (依赖 BOM 待创建)")
                    continue
                self.stats["failed"] += 1
                print(f"[FAIL] Work Order / {item} -> 未找到对应 BOM，跳过该工单")
                continue
            self.ensure("Work Order", f"{item}/{psd[:10]}", [
                ["production_item", "=", item], ["planned_start_date", "=", psd],
            ], {
                "company": COMPANY, "naming_series": WO_SERIES,
                "production_item": item, "bom_no": bom, "qty": qty,
                "planned_start_date": psd, "expected_delivery_date": edd,
                "status": status,
                "wip_warehouse": "在制品WIP仓 - 源", "fg_warehouse": "成品 - 源",
            })

        print("\n--- 质量检验 ---")
        for ic, rd, status, size, desc in QUALITY:
            name = self.ensure("Quality Inspection", f"{ic}/{rd}", [
                ["item_code", "=", ic], ["report_date", "=", rd],
            ], {
                "naming_series": QI_SERIES, "report_date": rd, "status": status,
                "inspection_type": "In Process", "reference_type": "Stock Entry",
                "reference_name": STE_REF, "item_code": ic,
                "sample_size": size, "inspected_by": INSPECTOR,
                "remarks": desc,
            })
            if name and self.apply:
                self.ensure_remarks(name, desc)

        s = self.stats
        print(f"\n汇总: plan={s['plan']}  created={s['created']}  "
              f"submitted={s['submitted']}  skipped={s['skipped']}  failed={s['failed']}")
        if s["failed"]:
            print("提示：失败项已带响应体原因，补齐主数据后可重跑（幂等，只补失败项）。")
        return 0 if s["failed"] == 0 else 1


def main():
    ap = argparse.ArgumentParser(description="PCB 数据改造造数（幂等）")
    ap.add_argument("--apply", action="store_true", help="实际写入；不传则 dry-run")
    args = ap.parse_args()
    return Seeder(apply=args.apply).seed()


if __name__ == "__main__":
    sys.exit(main())
