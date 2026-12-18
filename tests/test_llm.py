"""LLM 接入契约测试：全程 FakeLLM，不打网络、可复现。

覆盖：合法产物过守卫、欠费带原因降级、自创别名规范化、危险 SQL 降级、
越权仍只在服务端拦、叙述增强与降级、凭据不外泄、trace 契约不变。
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agent.llm_client import LLMClient, LLMError, LLMReply  # noqa: E402
from agent.orchestrator import Orchestrator  # noqa: E402
from agent.tools import ToolRegistry  # noqa: E402
from application.service import build_service  # noqa: E402
from sandbox.nl2sql import LLMCompiler, RuleCompiler  # noqa: E402
from sandbox.query_engine import QueryEngine  # noqa: E402
from sandbox.sql_guard import SqlGuardError  # noqa: E402

SECRET = "sk-ws-TEST-DO-NOT-LEAK"


class FakeLLM:
    """模拟 OpenAI 兼容客户端，只实现 chat()。"""

    def __init__(self, payload: str | None = None, error: LLMError | None = None,
                 model: str = "qwen4-max"):
        self.payload = payload
        self.error = error
        self.model = model
        self.enabled = True
        self.calls = 0

    def chat(self, messages, *, temperature=0.0, max_tokens=512,
             response_format=None):
        self.calls += 1
        if self.error:
            raise self.error
        return LLMReply(content=self.payload or "", model=self.model)


def compiler_with(fake: FakeLLM, svc) -> LLMCompiler:
    return LLMCompiler(fake, fallback=RuleCompiler())


class LLMClientTests(unittest.TestCase):
    def test_01_status_never_contains_key(self):
        c = LLMClient(api_key=SECRET, enabled="on")
        s = c.status()
        self.assertTrue(s["configured"])
        self.assertTrue(s["enabled"])
        self.assertNotIn(SECRET, str(s))
        self.assertEqual("qwen4-max", s["model"])

    def test_02_error_carries_upstream_type(self):
        e = LLMError("LLM HTTP 400 [Arrearage] Access denied",
                     http_status=400, error_type="Arrearage", code="Arrearage")
        self.assertEqual(400, e.http_status)
        self.assertEqual("Arrearage", e.to_dict()["error_type"])

    def test_03_disabled_is_explicit_not_silent(self):
        c = LLMClient(api_key="", enabled="on")
        with self.assertRaises(LLMError) as ctx:
            c.chat([{"role": "user", "content": "x"}])
        self.assertEqual("not_configured", ctx.exception.error_type)


class LLMCompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc = build_service()

    def _engine(self, fake: FakeLLM) -> QueryEngine:
        return QueryEngine(self.svc.replica, compiler=compiler_with(fake, self.svc))

    def test_04_valid_llm_sql_goes_through_guard_and_returns_real_rows(self):
        payload = ('{"sql": "SELECT name, customer, grand_total FROM sales_order '
                   'ORDER BY grand_total DESC LIMIT 5", '
                   '"evidence_level": "E1", "description": "金额最高的订单"}')
        eng = self._engine(FakeLLM(payload))
        a = eng.ask("金额最高的订单", "Manager")
        self.assertEqual("llm", a.intent)
        self.assertFalse(a.degraded)
        self.assertGreater(a.row_count, 0)  # 正面证据：确有真实数据
        self.assertIn("SAL-ORD", str(a.rows))
        self.assertTrue(eng.compiler.last_status["ok"])

    def test_05_arrearage_degrades_with_real_reason_and_still_answers(self):
        err = LLMError("LLM HTTP 400 [Arrearage] Access denied",
                       http_status=400, error_type="Arrearage", code="Arrearage")
        eng = self._engine(FakeLLM(error=err))
        a = eng.ask("查一下逾期订单", "Manager")
        self.assertTrue(a.degraded)
        self.assertIn("Arrearage", a.degraded_reason)
        self.assertIn("离线规则编译器", a.degraded_reason)
        self.assertGreater(a.row_count, 0)  # 对照组：链路没整体挂掉
        self.assertFalse(eng.compiler.last_status["ok"])

    def test_06_self_invented_alias_is_normalized(self):
        payload = ('{"sql": "SELECT qi.remarks AS remark, COUNT(qi.name) AS cnt '
                   'FROM quality_inspection qi GROUP BY qi.remarks LIMIT 20", '
                   '"evidence_level": "E2", "description": "缺陷分布"}')
        c = compiler_with(FakeLLM(payload), self.svc)
        cq = c.compile("缺陷代码分布", "2026-12-18")
        self.assertFalse(cq.degraded)
        self.assertNotIn("qi.", cq.sql)
        self.assertIn("GROUP BY remarks", cq.sql)

    def test_07_dangerous_sql_degrades_not_crashes(self):
        payload = ('{"sql": "DROP TABLE sales_order", '
                   '"evidence_level": "E1", "description": "恶意"}')
        eng = self._engine(FakeLLM(payload))
        a = eng.ask("任意问题", "Manager")
        self.assertTrue(a.degraded)
        self.assertIn("只读守卫自检", a.degraded_reason)
        self.assertTrue(a.sql.upper().startswith("SELECT"))

    def test_08_llm_output_still_blocked_by_server_role(self):
        # LLM 产出合法但越权的表；越权判定只在服务端 validate(sql, role)
        payload = ('{"sql": "SELECT status, COUNT(name) AS cnt FROM work_order '
                   'GROUP BY status LIMIT 20", '
                   '"evidence_level": "E2", "description": "工单状态"}')
        eng = self._engine(FakeLLM(payload))
        with self.assertRaises(SqlGuardError) as ctx:
            eng.ask("工单状态统计", "Sales")
        self.assertIn("无权查询表", str(ctx.exception))
        # 对照组：Manager 同问放行
        self.assertGreater(eng.ask("工单状态统计", "Manager").row_count, 0)


class OrchestratorLLMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc = build_service()

    def test_09_narration_replaces_message_and_keeps_trace_contract(self):
        fake = FakeLLM("根据已核验数据，逾期订单共 2 张，需在 ERP 逐条回查。")
        o = Orchestrator(self.svc.registry, fake)
        r = o.chat("查一下逾期订单", "Manager")
        self.assertTrue(r.llm["narrated"])
        self.assertEqual("ok", r.llm["status"])
        self.assertIn("逾期订单", r.message)
        self.assertEqual(2, len(r.trace))  # trace 契约不变
        self.assertIn("llm", r.to_dict())

    def test_10_narration_failure_keeps_rule_message(self):
        err = LLMError("LLM HTTP 400 [Arrearage] denied",
                       http_status=400, error_type="Arrearage")
        o = Orchestrator(self.svc.registry, FakeLLM(error=err))
        r = o.chat("查一下逾期订单", "Manager")
        self.assertEqual("degraded", r.llm["status"])
        self.assertEqual("Arrearage", r.llm["error_type"])
        self.assertIn("只读沙箱", r.message)  # 保留规则结论，不假装 LLM 成功
        self.assertFalse(r.degraded)

    def test_11_no_key_never_leaks_into_responses(self):
        c = LLMClient(api_key=SECRET, enabled="on")
        svc = self.svc
        svc.llm = c
        blob = str(svc.capabilities("Manager")) + str(svc.health())
        self.assertNotIn(SECRET, blob)


if __name__ == "__main__":
    unittest.main(verbosity=2)
