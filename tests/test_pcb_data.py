"""M0 · PCB 数据改造验收。

刻意保留为**能变红的门槛**：未执行 `seed_pcb_data.py --apply` 前，
这些断言会真实 FAIL 并指出原因，不用 skip 掩盖。

设计原则：正面证据优先（真实型号/工序名/缺陷代码），
跨路径交叉核对（get_count == len(list)），对照组（旧 TWS 样本仍可查）。
"""
from __future__ import annotations

import unittest

from erp_ai.erpnext_adapter import FrappeRestAdapter

PCB_ITEMS = ["PCB-4L-FR4", "PCB-6L-HDI", "PCB-FPC-2L"]
PCB_OPERATIONS = ["开料", "钻孔", "沉铜板电", "图形转移", "蚀刻", "阻焊",
                  "表面处理", "成型", "电测", "FQC", "包装"]
PCB_BOM_ITEMS = ["PCB-4L-FR4", "PCB-6L-HDI", "PCB-FPC-2L"]


class PcbDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.erp = FrappeRestAdapter()

    def test_01_pcb_finished_items_reachable(self):
        """正面取证：真实 PCB 成品型号在 ERP 可回查。"""
        rows = self.erp.list_doctype(
            "Item", ["name", "item_name", "item_group"], limit=200
        )
        by_name = {r["name"]: r for r in rows}
        for code in PCB_ITEMS:
            self.assertIn(code, by_name, f"PCB 物料 {code} 未导入，请先执行 seed_pcb_data.py --apply")
        self.assertIn("4层", by_name["PCB-4L-FR4"]["item_name"])
        self.assertIn("HDI", by_name["PCB-6L-HDI"]["item_name"])

    def test_02_pcb_operation_chain(self):
        ops = [r["name"] for r in self.erp.list_doctype("Operation", ["name"], limit=200)]
        missing = [op for op in PCB_OPERATIONS if op not in ops]
        self.assertEqual(missing, [], f"PCB 工序链缺失: {missing}，请先执行 --apply")
        self.assertGreaterEqual(len([o for o in ops if o in PCB_OPERATIONS]), 10)

    def test_03_bom_stack_cross_check(self):
        """跨路径核对：计数接口 == 列举接口；且三张 PCB 多层 BOM 都在。"""
        count = self.erp.get_count("BOM")
        rows = self.erp.list_doctype("BOM", ["name", "item"], limit=200)
        self.assertEqual(count, len(rows), "BOM 计数接口与列举接口不一致")
        items = {r["item"] for r in rows}
        for item in PCB_BOM_ITEMS:
            self.assertIn(item, items, f"缺少 {item} 的多层 BOM")

    def test_04_work_orders_have_pcb_items(self):
        rows = self.erp.list_doctype(
            "Work Order",
            ["name", "production_item", "status", "qty",
             "planned_start_date", "expected_delivery_date"],
            limit=200,
        )
        pcb = [r for r in rows if r["production_item"] in PCB_ITEMS]
        self.assertGreaterEqual(len(pcb), 6, "PCB 工单未导入，请先执行 --apply")
        inverted = [
            r for r in pcb
            if r.get("expected_delivery_date") and r.get("planned_start_date")
            and r["expected_delivery_date"] < r["planned_start_date"][:10]
        ]
        self.assertGreaterEqual(len(inverted), 1,
                                "缺少交期倒挂异常样本，交期归因无法演示")

    def test_05_quality_has_defect_codes(self):
        rows = self.erp.list_doctype(
            "Quality Inspection", ["name", "item_code", "remarks", "status"], limit=200
        )
        pcb = [r for r in rows if r["item_code"] in PCB_ITEMS]
        self.assertGreaterEqual(len(pcb), 1, "PCB 质检记录未导入，请先执行 --apply")
        self.assertTrue(any("缺陷代码" in (r["remarks"] or "") for r in pcb),
                        "质检 remarks 未带缺陷代码，RAG 归因语料不可用")

    def test_06_sales_order_specs(self):
        rows = self.erp.list_doctype(
            "Sales Order", ["name", "customer"], limit=200
        )
        self.assertGreaterEqual(
            self.erp.get_count("Sales Order"), 10,
            "PCB 销售订单未导入（原有 6 张 + 新增 4 张）",
        )
        self.assertTrue(any("华芯通信设备" in (r["customer"] or "") for r in rows))

    def test_07_control_group_tws_still_visible(self):
        """对照组：旧 TWS 样本仍可查，证明上述断言不是服务挂掉导致的假绿。"""
        rows = self.erp.list_doctype("Item", ["name"], limit=200)
        self.assertIn("FG-TWS-S1", {r["name"] for r in rows})


if __name__ == "__main__":
    unittest.main(verbosity=2)
