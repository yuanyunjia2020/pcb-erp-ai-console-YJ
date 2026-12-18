"""M2 沙箱验收：意图命中、正面证据、跨路径对账、越权对照组、降级可见。

规矩（SOUL.md / IDENTITY.md）：
- 断言必须有可能变红；
- 否定式断言需正面证据兜底（越权被拒 + 越权组内可读表能读到，形成对照组）；
- 跨层用行为验证（接口计数 == 查询引擎计数）；
- 失败要如实给原因。
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from erp_ai.erpnext_adapter import FrappeRestAdapter  # noqa: E402
from sandbox.nl2sql import QA_CASES, RuleCompiler  # noqa: E402
from sandbox.query_engine import QueryEngine  # noqa: E402
from sandbox.replica import Replica  # noqa: E402
from sandbox.sql_guard import SqlGuardError, validate  # noqa: E402

DB = os.path.join(ROOT, "data", "replica.db")


class SandboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rep = Replica(DB)
        if not cls.rep.exists():
            cls.rep.sync(FrappeRestAdapter())
        cls.engine = QueryEngine(cls.rep)
        cls.erp = FrappeRestAdapter()

    # 1. 对账：ERP 接口计数 == 副本行数（能变红）
    def test_01_sync_consistency(self):
        log = self.rep.last_sync()
        self.assertTrue(log, "无同步记录")
        bad = [r for r in log if not r["consistent"]]
        self.assertEqual([], bad, f"对账不一致: {bad}")

    # 2. 26 条问答用例意图命中
    def test_02_qa_intents(self):
        c = RuleCompiler()
        wrong = []
        for q, expected in QA_CASES:
            got = c.compile(q, "2026-12-18").intent
            if got != expected:
                wrong.append((q, expected, got))
        self.assertEqual([], wrong, f"意图路由偏差: {wrong}")
        self.assertGreaterEqual(len(QA_CASES), 20, "可回查问答用例不足 20 条")

    # 3. 正面证据：逾期订单的单据号在 ERP 真实存在
    def test_03_overdue_positive_evidence(self):
        a = self.engine.ask("查一下逾期订单", "Manager")
        self.assertGreater(a.row_count, 0, "未查到逾期订单，无法做正面取证")
        real = {r["name"] for r in self.erp.list_doctype("Sales Order", ["name"], 500)}
        for row in a.rows:
            self.assertIn(row["name"], real, f"单据号在 ERP 中不存在: {row['name']}")
        self.assertEqual("E1", a.evidence_level)

    # 4. 跨路径交叉核对：聚合口径的订单数 == ERP 接口计数
    def test_04_interface_count_equals_engine_count(self):
        a = self.engine.ask("客户销售额排行", "Manager")
        s = sum(r["order_cnt"] for r in a.rows)
        n = self.erp.get_count("Sales Order")
        self.assertEqual(n, s, f"接口计数 {n} != 查询引擎计数 {s}")
        self.assertEqual("E2", a.evidence_level)

    # 5. sql_guard 危险 SQL 逐条被拒
    def test_05_sql_guard_blocks_unsafe(self):
        cases = [
            "UPDATE sales_order SET status = 'Cancelled'",
            "SELECT name FROM sales_order; DROP TABLE sales_order",
            "SELECT name FROM sqlite_master",
            "SELECT * FROM sales_order",
            "SELECT name FROM sales_order -- comment",
            "SELECT secret_col FROM sales_order",
            "SELECT name FROM quality_inspection UNION SELECT name FROM sales_order",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                with self.assertRaises(SqlGuardError):
                    validate(sql, "Manager")

    # 6. 越权对照组：Sales 查不到工单，但查得到自己的订单
    def test_06_role_scope_control_group(self):
        with self.assertRaises(SqlGuardError):
            validate("SELECT name, status FROM work_order LIMIT 5", "Sales")
        ok = validate("SELECT name, customer FROM sales_order LIMIT 5", "Sales")
        self.assertIn("sales_order", ok.tables)
        with self.assertRaises(SqlGuardError):
            self.engine.ask("工单状态统计", "Sales")
        a = self.engine.ask("订单状态分布", "Sales")
        self.assertGreaterEqual(a.row_count, 1, "对照组：Sales 应能读到自己的订单")

    # 7. 每条答案都带依据等级、来源引用与可回查 SQL
    def test_07_evidence_and_sources(self):
        a = self.engine.ask("BOM 层叠结构", "Manager")
        self.assertIn(a.evidence_level, ("E1", "E2", "E3"))
        self.assertTrue(a.evidence_note)
        self.assertTrue(any(s["type"] == "sql" for s in a.sources))
        self.assertTrue(any(s["type"] == "erp_doctype" for s in a.sources))
        self.assertIn("SELECT", a.sql.upper())
        self.assertTrue(a.synced_at)

    # 8. 降级提示可见
    def test_08_degraded_visible(self):
        a = self.engine.ask("今天食堂吃什么", "Manager")
        self.assertTrue(a.degraded)
        self.assertTrue(a.degraded_reason)
        self.assertEqual("E3", a.evidence_level)
        self.assertIn("降级", a.narrative)

    # 9. 缺陷代码正面取证：真实 remarks 内容出现在结果里
    def test_09_defect_positive_evidence(self):
        a = self.engine.ask("缺陷代码分布", "Manager")
        self.assertGreater(a.row_count, 0, "无缺陷代码数据，M0 造数未生效")
        self.assertTrue(
            any("缺陷代码" in str(r.get("remarks", "")) for r in a.rows),
            "缺陷代码未在真实质检 remarks 中出现",
        )

    # 10. 强制 LIMIT
    def test_10_limit_enforced(self):
        g = validate("SELECT name FROM item", "Manager")
        self.assertIn("LIMIT", g.sql.upper())
        self.assertLessEqual(g.limit, 500)
        g2 = validate("SELECT name FROM item LIMIT 9999", "Manager")
        self.assertEqual(500, g2.limit)

    # 11. 交期倒挂异常样本可回查（M0 保留的真实异常）
    def test_11_inversion_positive_evidence(self):
        a = self.engine.ask("有哪些交期倒挂的异常工单", "Manager")
        self.assertGreater(a.row_count, 0, "未查到交期倒挂工单，异常归因无样本")
        for r in a.rows:
            self.assertLess(r["expected_delivery_date"], r["planned_start_date"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
