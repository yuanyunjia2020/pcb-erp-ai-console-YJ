"""受控工具集：Agent 唯一可调用的能力出口。

设计理由（SOUL.md 边界）：工具内部才走 guard → sql_guard → 副本；
工具不接收客户端自报的 role，role 由服务端从 App Token 解析后注入 ctx。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from knowledge.ontology import DEFECT_4M1E, Ontology
from knowledge.retriever import Retriever
from reports.generator import ReportGenerator
from sandbox.query_engine import QueryEngine
from sandbox.sql_guard import SqlGuardError


@dataclass
class ToolContext:
    """服务端注入的调用上下文；不含任何 ERP 凭据。"""
    role: str
    request_id: str = ""


@dataclass
class ToolResult:
    tool: str
    ok: bool
    data: Any = None
    error: str = ""
    sources: list[dict[str, str]] = field(default_factory=list)
    evidence_level: str = "E1"
    degraded: bool = False
    degraded_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool, "ok": self.ok, "data": self.data,
            "error": self.error, "sources": self.sources,
            "evidence_level": self.evidence_level,
            "degraded": self.degraded, "degraded_reason": self.degraded_reason,
        }


class ToolRegistry:
    def __init__(self, engine: QueryEngine, generator: ReportGenerator,
                 retriever: Retriever, ontology: Ontology):
        self.engine = engine
        self.generator = generator
        self.retriever = retriever
        self.ontology = ontology
        self._tools: dict[str, Callable[[dict[str, Any], ToolContext], ToolResult]] = {
            "ask_data": self._ask_data,
            "generate_report": self._report,
            "search_knowledge": self._knowledge,
            "attribute_defect": self._attribute,
            "list_capabilities": self._capabilities,
        }

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def call(self, name: str, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        fn = self._tools.get(name)
        if fn is None:
            return ToolResult(name, False, error=f"未知工具: {name}; 允许: {self.names}")
        try:
            return fn(args, ctx)
        except SqlGuardError as exc:
            # 越权是业务结果，不是故障：带原因返回 403 语义
            return ToolResult(name, False, error=f"数据范围拒绝: {exc}",
                              degraded=True, degraded_reason=str(exc),
                              evidence_level="E3")
        except Exception as exc:  # 失败如实给原因
            return ToolResult(name, False, error=f"{type(exc).__name__}: {exc}")

    def _ask_data(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        q = str(args.get("question", "")).strip()
        if not q:
            return ToolResult("ask_data", False, error="question 不能为空")
        a = self.engine.ask(q, ctx.role)
        return ToolResult("ask_data", True, data=a.to_dict(), sources=a.sources,
                          evidence_level=a.evidence_level, degraded=a.degraded,
                          degraded_reason=a.degraded_reason)

    def _report(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        kind = str(args.get("kind", "")).strip()
        r = self.generator.generate(kind, ctx.role)
        return ToolResult("generate_report", True, data=r.to_dict(), sources=r.sources,
                          evidence_level="E2" if not r.degraded else "E3",
                          degraded=r.degraded,
                          degraded_reason="; ".join(r.degraded_reasons))

    def _knowledge(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        q = str(args.get("query", "")).strip()
        if not q:
            return ToolResult("search_knowledge", False, error="query 不能为空")
        hits = self.retriever.search(q, top_k=int(args.get("top_k", 3)))
        return ToolResult("search_knowledge", True,
                          data=[h.to_dict() for h in hits],
                          sources=[{"type": "knowledge", "ref": h.doc.source_ref,
                                    "note": f"{h.doc.title} ({h.doc.evidence_level})"}
                                   for h in hits],
                          evidence_level=hits[0].doc.evidence_level if hits else "E3",
                          degraded=not hits,
                          degraded_reason="" if hits else "知识库无相关片段，已返回空结果")

    def _attribute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        defect = str(args.get("defect", "")).strip()
        a = self.ontology.attribution(defect)
        if a is None:
            return ToolResult("attribute_defect", False,
                              error=f"本体中无缺陷 '{defect}'; 已知: {list(DEFECT_4M1E)}")
        hits = self.retriever.search(f"{defect} 4M1E 归因 8D FMEA", top_k=2)
        return ToolResult(
            "attribute_defect", True, data={"attribution": a, "evidence": [h.to_dict() for h in hits]},
            sources=[{"type": "ontology", "ref": "ontology/DEFECT_4M1E", "note": "E3 经验规则"}]
                    + [{"type": "knowledge", "ref": h.doc.source_ref, "note": h.doc.title} for h in hits],
            evidence_level="E3",
        )

    def _capabilities(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        from sandbox.nl2sql import INTENTS, QA_CASES
        return ToolResult(
            "list_capabilities", True,
            data={
                "tools": self.names, "intents": [i.key for i in INTENTS],
                "qa_cases": len(QA_CASES), "reports": self.generator.kinds(),
                "role": ctx.role,
            },
            evidence_level="E1",
        )
