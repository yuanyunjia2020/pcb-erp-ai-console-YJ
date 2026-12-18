"""M4 编排层验收：路由可单测、越权对照组、trace 可观测、工具边界。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from application.service import build_service  # noqa: E402
from sandbox.sql_guard import SqlGuardError  # noqa: E402


class AgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from erp_ai.erpnext_adapter import FrappeRestAdapter
        cls.s = build_service()
        if not cls.s.replica.exists():
            cls.s.replica.sync(FrappeRestAdapter())

    def test_01_route_rules(self):
        o = self.s.orchestrator
        cases = [
            ("你能做什么", "capabilities", "list_capabilities"),
            ("出一份交期风险报告", "report", "generate_report"),
            ("开路/短路缺陷怎么归因", "attribution", "attribute_defect"),
            ("查一下 PCB 工序链工艺规范", "knowledge", "search_knowledge"),
            ("查一下逾期订单", "ask", "ask_data"),
        ]
        for msg, intent, tool in cases:
            with self.subTest(msg=msg):
                self.assertEqual((intent, tool), o.route(msg)[:2])

    def test_02_chat_ask_with_trace(self):
        r = self.s.orchestrator.chat("查一下逾期订单", "Manager", "req-1")
        self.assertEqual("ask", r.intent)
        self.assertTrue(r.data["sql"].upper().startswith("SELECT"))
        self.assertEqual(2, len(r.trace))
        self.assertEqual("route", r.trace[0]["step"])
        self.assertTrue(r.trace[1]["ok"])
        self.assertIn("elapsed_ms", r.trace[1])

    def test_03_scope_control_group(self):
        # Sales 问工单 → 服务端拒绝并降级；Manager 同问正常（对照组）
        low = self.s.orchestrator.chat("工单状态统计", "Sales")
        self.assertTrue(low.degraded)
        self.assertIn("数据范围", low.message + low.degraded_reason)
        high = self.s.orchestrator.chat("工单状态统计", "Manager")
        self.assertFalse(high.degraded)
        self.assertGreater(high.data["row_count"], 0)

    def test_04_report_and_attribution_via_agent(self):
        r = self.s.orchestrator.chat("出一份异常归因报告", "Manager")
        self.assertEqual("report", r.intent)
        self.assertEqual("anomaly", r.data["kind"])
        self.assertTrue(r.data["sources"])
        a = self.s.orchestrator.chat("孔偏缺陷为什么发生", "Manager")
        self.assertEqual("attribution", a.intent)
        self.assertEqual("E3", a.evidence_level)
        self.assertEqual("钻孔", a.data["attribution"]["process"])

    def test_05_unknown_tool_rejected(self):
        from agent.tools import ToolContext
        r = self.s.registry.call("drop_table", {}, ToolContext(role="Manager"))
        self.assertFalse(r.ok)
        self.assertIn("未知工具", r.error)

    def test_06_guard_error_becomes_degradation_not_crash(self):
        from agent.tools import ToolContext
        r = self.s.registry.call("ask_data", {"question": "工单状态统计"},
                                 ToolContext(role="Sales"))
        self.assertFalse(r.ok)
        self.assertTrue(r.degraded)
        self.assertIn("范围", r.degraded_reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)
