"""服务组装：集中创建所有受控对象，供 main.py 与脚本复用。

设计理由：ERP 凭据只在 FrappeRestAdapter / FrappeWritableAdapter 里出现；
编排层、工具、报告、前端都拿不到凭据（越权边界在服务端）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from agent.llm_client import LLMClient
from agent.orchestrator import Orchestrator
from agent.tools import ToolRegistry
from erp_ai.draft_approval import DraftStore
from erp_ai.writable_port import FrappeWritableAdapter
from knowledge.corpus import build_corpus
from knowledge.ontology import Ontology
from knowledge.retriever import Retriever
from reports.generator import ReportGenerator
from sandbox.nl2sql import INTENTS, LLMCompiler, QA_CASES
from sandbox.query_engine import QueryEngine
from sandbox.replica import Replica


@dataclass
class Service:
    replica: Replica
    engine: QueryEngine
    ontology: Ontology
    corpus: list
    retriever: Retriever
    generator: ReportGenerator
    registry: ToolRegistry
    orchestrator: Orchestrator
    drafts: DraftStore
    writable: FrappeWritableAdapter
    llm: LLMClient

    def llm_status(self) -> dict:
        """LLM 接入状态：配置态 + 编译器态 + 最近一次编译结果，绝不含 API Key。"""
        compiler = self.engine.compiler
        return {
            **self.llm.status(),
            "compiler": type(compiler).__name__,
            "compiler_last": getattr(compiler, "last_status", {}),
            "narrate_enabled": bool(self.llm.enabled),
        }

    def capabilities(self, role: str) -> dict:
        return {
            "role": role,
            "tools": self.registry.names,
            "intents": [i.key for i in INTENTS],
            "qa_cases": len(QA_CASES),
            "reports": self.generator.kinds(),
            "knowledge_docs": len(self.corpus),
            "ontology_edges": self.ontology.size(),
            "replica_tables": len(self.replica.last_sync()),
            "replica_synced_at": self.replica.synced_at(),
            "writeback_enabled": self.writable.allow,
            "llm": self.llm_status(),
        }

    def health(self) -> dict:
        log = self.replica.last_sync() if self.replica.exists() else []
        return {
            "status": "ok" if log else "degraded",
            "replica_exists": self.replica.exists(),
            "replica_tables": len({r["view"] for r in log}),
            "rows_total": sum(r["replica_count"] for r in log),
            "consistent": all(r["consistent"] for r in log) if log else False,
            "synced_at": self.replica.synced_at(),
            "as_of": self.engine.as_of,
            "writeback_enabled": self.writable.allow,
            "degraded_reason": "" if log else "只读副本未同步，请先执行 scripts/sync_replica.py",
            "llm": self.llm_status(),
        }


DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"
)


def build_service(db_path: str | None = None) -> Service:
    rep = Replica(db_path or os.path.join(DATA_DIR, "replica.db"))
    llm = LLMClient()
    # 编译器可插拔：默认离线规则（可复现、可单测）；ERP_AI_LLM_COMPILER=llm 切真实 LLM。
    # 无论哪种，产物都经 sql_guard.validate(sql, role) 做服务端越权判定。
    use_llm = os.getenv("ERP_AI_LLM_COMPILER", "rule").strip().lower() == "llm"
    compiler = LLMCompiler(llm) if use_llm else None
    engine = QueryEngine(rep, compiler=compiler)
    onto = Ontology()
    corpus = build_corpus(rep, onto)
    retriever = Retriever(corpus)
    # 报告固定用离线规则引擎（共享副本）：5 类报告共约 19 次问数，
    # 若走 LLM 会产生 19 次真实调用、口径漂移与时延；报告口径必须稳定可复现。
    # 问数沙箱与 Agent 对话才使用 LLM 编译器。
    generator = ReportGenerator(QueryEngine(rep), retriever, onto)
    registry = ToolRegistry(engine, generator, retriever, onto)
    return Service(
        replica=rep, engine=engine, ontology=onto, corpus=corpus,
        retriever=retriever, generator=generator, registry=registry,
        orchestrator=Orchestrator(registry, llm),
        drafts=DraftStore(os.path.join(DATA_DIR, "drafts.json")),
        writable=FrappeWritableAdapter(),
        llm=llm,
    )
