"""P0 只读地基契约测试。

设计原则（逐条对应工程现场踩过的坑）：
1. 断言必须有可能变红 —— 用系统里真实存在的订单号与金额取证，
   而不是"SQL 里不含某列"这类恒真装饰。
2. 否定式断言需要正面证据兜底 —— test_ping / test_known_order 先证明链路活着。
3. 负面结论必须有对照组 —— test_guest_cannot_read 与
   test_authenticated_can_read 成对出现，避免服务整体挂掉时假绿。
4. 越权判断在服务端 —— 写拦截与角色范围都测后端守卫，不测提示词。
5. 失败要如实、要给原因 —— 403 必须抛 ErpError 且带响应体，不被兜底话术吞掉。
"""
from __future__ import annotations

import json
import os
import unittest
import urllib.error
import urllib.request

from erp_ai.erpnext_adapter import ErpError, FrappeRestAdapter
from erp_ai.guard import assert_can_read, can_read, scope_for
from erp_ai.whitelist import ReadOnlyViolation, assert_readonly, assert_readonly_request

BASE = os.getenv("ERP_BASE_URL", "http://localhost:8080").rstrip("/")
KNOWN_ORDER = "SAL-ORD-2026-00006"  # 真实存在，金额 276000.0


class ContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.erp = FrappeRestAdapter()

    # ---- 正面证据：先证明链路真的活着 ----
    def test_01_ping_returns_pong(self):
        self.assertEqual(self.erp.ping(), {"message": "pong"})

    def test_02_known_order_is_reachable_with_real_amount(self):
        """正面取证：只在真实 ERP 数据里存在的订单号 + 金额。"""
        rows = self.erp.list_doctype(
            "Sales Order",
            ["name", "customer", "grand_total", "delivery_date", "status"],
            limit=100,
        )
        hit = [r for r in rows if r["name"] == KNOWN_ORDER]
        self.assertEqual(len(hit), 1, f"未在 ERP 中找到真实订单 {KNOWN_ORDER}")
        self.assertEqual(float(hit[0]["grand_total"]), 276000.0)
        self.assertEqual(hit[0]["customer"], "义乌明辉贸易")

    def test_03_count_matches_list_length(self):
        """跨路径交叉核对：get_count 与 resource 列举必须一致。"""
        count = self.erp.get_count("Work Order")
        rows = self.erp.list_doctype("Work Order", ["name"], limit=200)
        self.assertEqual(count, len(rows), "计数接口与列举接口不一致")

    # ---- 负面结论 + 对照组 ----
    def test_04_guest_cannot_read(self):
        """不带凭据访问资源接口应被 403 拒绝，且错误要带响应体。"""
        req = urllib.request.Request(f"{BASE}/api/resource/Item?limit_page_length=1")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=15)
        self.assertEqual(ctx.exception.code, 403)
        body = ctx.exception.read().decode("utf-8", "replace")
        self.assertIn("PermissionError", body, "403 响应体未带出真实业务原因")

    def test_05_authenticated_can_read(self):
        """对照组：认证后确实读得到 Item，证明 test_04 不是服务挂掉导致的假绿。"""
        rows = self.erp.list_doctype("Item", ["name"], limit=5)
        self.assertGreater(len(rows), 0)
        self.assertTrue(all("name" in r for r in rows))

    def test_06_erp_error_carries_response_body(self):
        """非 2xx 必须流到下游解释，不被兜底话术吞掉。"""
        with self.assertRaises(ErpError) as ctx:
            self.erp._request("/api/resource/Nonexistent?limit_page_length=1")
        self.assertIn(ctx.exception.status, (403, 404, 417))
        self.assertTrue(ctx.exception.body)

    # ---- 服务端越权守卫 ----
    def test_07_write_is_blocked_server_side(self):
        with self.assertRaises(ReadOnlyViolation) as ctx:
            assert_readonly_request("POST", "/api/resource/Sales%20Order")
        self.assertIn("禁止写回", str(ctx.exception))

    def test_08_unlisted_doctype_blocked(self):
        with self.assertRaises(ReadOnlyViolation):
            assert_readonly("User")

    def test_09_role_scope_has_control_group(self):
        """销售看不到 BOM/工单，但看得到自己的销售订单（对照组）。"""
        self.assertFalse(can_read("Sales", "Work Order"))
        self.assertFalse(can_read("Sales", "BOM"))
        self.assertTrue(can_read("Sales", "Sales Order"))
        with self.assertRaises(ReadOnlyViolation):
            assert_can_read("Sales", "Work Order")
        self.assertIn("BOM", scope_for("Production"))

    def test_10_unknown_role_rejected(self):
        with self.assertRaises(ReadOnlyViolation):
            scope_for("Intern")


if __name__ == "__main__":
    unittest.main(verbosity=2)
