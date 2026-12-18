"""M3/M7 验收：知识可检索、来源与等级可视、5 类报告、降级提示带对照组。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from knowledge.corpus import build_corpus  # noqa: E402
from knowledge.ontology import DEFECT_4M1E, Ontology  # noqa: E402
from knowledge.retriever import Retriever  # noqa: E402
from reports.generator import REPORT_KINDS, ReportGenerator  # noqa: E402
from sandbox.query_engine import QueryEngine  # noqa: E402
from sandbox.replica import Replica  # noqa: E402

DB = os.path.join(ROOT, "data", "replica.db")


class KnowledgeReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from erp_ai.erpnext_adapter import FrappeRestAdapter
        cls.rep = Replica(DB)
        if not cls.rep.exists():
            cls.rep.sync(FrappeRestAdapter())
        cls.onto = Ontology()
        cls.docs = build_corpus(cls.rep, cls.onto)
        cls.retriever = Retriever(cls.docs)
        cls.gen = ReportGenerator(QueryEngine(cls.rep), cls.retriever, cls.onto)

    def test_01_corpus_has_both_evidence_levels(self):
        self.assertGreaterEqual(len(self.docs), 15)
        levels = {d.evidence_level for d in self.docs}
        self.assertEqual({"E1", "E3"}, levels, "语料必须区分实测数据与经验规则")
        self.assertTrue(all(d.source_ref for d in self.docs), "每条语料都要有来源")

    def test_02_retrieval_positive_evidence(self):
        hits = self.retriever.search("开路短路缺陷 4M1E 归因", top_k=3)
        self.assertGreater(len(hits), 0, "检索无命中，知识层不可用")
        self.assertTrue(any("开路" in h.doc.title or "4M1E" in h.doc.content for h in hits))
        self.assertTrue(all(h.score > 0 for h in hits))

    def test_03_ontology_attribution_is_E3(self):
        self.assertGreater(self.onto.size(), 20)
        a = self.onto.attribution("开路/短路")
        self.assertIsNotNone(a)
        self.assertEqual("E3", a["evidence_level"])
        self.assertEqual("电测", a["process"])
        self.assertIn("复核", a["note"])
        self.assertIsNone(self.onto.attribution("不存在的缺陷"))

    def test_04_five_reports_all_generate(self):
        self.assertEqual(5, len(REPORT_KINDS))
        for kind in REPORT_KINDS:
            with self.subTest(kind=kind):
                r = self.gen.generate(kind, "Manager")
                self.assertGreaterEqual(len(r.sections), 3)
                self.assertTrue(r.summary)
                self.assertTrue(r.sources, "报告缺少来源引用")
                for s in r.sections:
                    self.assertIn(s.evidence_level, ("E1", "E2", "E3"))
                    self.assertTrue(s.evidence_note)

    def test_05_attribution_report_has_candidates(self):
        r = self.gen.generate("anomaly", "Manager")
        sec = [s for s in r.sections if "候选根因" in s.title]
        self.assertEqual(1, len(sec))
        self.assertGreater(sec[0].row_count, 0)
        self.assertEqual("E3", sec[0].evidence_level)
        self.assertTrue(any(src["type"] in ("knowledge", "ontology") for src in sec[0].sources))
        self.assertTrue(all("复核" in str(x.get("note", "")) or x["evidence_level"] == "E3"
                            for x in sec[0].rows))

    def test_06_degradation_with_control_group(self):
        # Sales 无工单权限 → wip 报告必须降级且原因可见
        low = self.gen.generate("wip", "Sales")
        self.assertTrue(low.degraded)
        self.assertTrue(low.degraded_reasons)
        self.assertTrue(any(s.degraded and s.degraded_reason for s in low.sections))
        # 对照组：Manager 同报告不降级，证明不是生成器整体挂掉
        high = self.gen.generate("wip", "Manager")
        self.assertFalse(high.degraded)
        self.assertGreater(sum(s.row_count for s in high.sections), 0)

    def test_07_report_sql_is_recheckable(self):
        r = self.gen.generate("delivery_risk", "Manager")
        sqls = [s.sql for s in r.sections if s.sql]
        self.assertGreaterEqual(len(sqls), 3)
        for sql in sqls:
            self.assertTrue(sql.upper().startswith("SELECT"))
            # 报告里的 SQL 应能在副本上真实执行
            rows = self.rep.query(sql, {"as_of": "2026-12-18"} if ":as_of" in sql else {})
            self.assertIsInstance(rows, list)


if __name__ == "__main__":
    unittest.main(verbosity=2)
