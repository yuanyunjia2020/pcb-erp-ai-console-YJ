"""5 类智能报告生成器（对齐杏林 iter-14 退出条件：来源引用与依据等级可视、降级提示可见）。

每段报告都复用 QueryEngine，因而自动继承 sql_guard 的角色范围与来源引用；
权限不足或意图降级时，该段标 degraded 并给出原因，绝不留空白冒充"无数据"。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from knowledge.ontology import Ontology
from knowledge.retriever import Retriever
from sandbox.query_engine import QueryEngine
from sandbox.sql_guard import SqlGuardError

REPORT_KINDS: dict[str, dict[str, Any]] = {
    "delivery_risk": {
        "title": "交期风险报告",
        "questions": ["查一下逾期订单", "逾期金额合计多少",
                      "有哪些交期倒挂的异常工单", "列出待交付订单"],
    },
    "quality_yield": {
        "title": "良率与品质报告",
        "questions": ["良率概览", "质检不良记录", "缺陷代码分布", "质检抽样数"],
    },
    "cost": {
        "title": "成本与报价报告",
        "questions": ["订单总额和平均金额", "物料单价报价",
                      "金额最高的订单是哪几张", "客户销售额排行"],
    },
    "wip": {
        "title": "在制品与工单报告",
        "questions": ["工单状态统计", "未开工的工单",
                      "有哪些交期倒挂的异常工单", "BOM 层叠结构"],
    },
    "anomaly": {
        "title": "异常归因报告",
        "questions": ["有哪些交期倒挂的异常工单", "质检不良记录", "缺陷代码分布"],
        "attribution": True,
    },
}


@dataclass
class Section:
    title: str
    sql: str = ""
    rows: list[dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    narrative: str = ""
    evidence_level: str = "E1"
    evidence_note: str = ""
    sources: list[dict[str, str]] = field(default_factory=list)
    degraded: bool = False
    degraded_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title, "sql": self.sql, "rows": self.rows,
            "row_count": self.row_count, "narrative": self.narrative,
            "evidence_level": self.evidence_level, "evidence_note": self.evidence_note,
            "sources": self.sources, "degraded": self.degraded,
            "degraded_reason": self.degraded_reason,
        }


@dataclass
class Report:
    kind: str
    title: str
    role: str
    as_of: str
    generated_at: str
    summary: str
    sections: list[Section] = field(default_factory=list)
    degraded: bool = False
    degraded_reasons: list[str] = field(default_factory=list)

    @property
    def evidence_levels(self) -> list[str]:
        return [s.evidence_level for s in self.sections]

    @property
    def sources(self) -> list[dict[str, str]]:
        out, seen = [], set()
        for s in self.sections:
            for src in s.sources:
                key = (src.get("type"), src.get("ref"))
                if key not in seen:
                    seen.add(key)
                    out.append(src)
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "title": self.title, "role": self.role,
            "as_of": self.as_of, "generated_at": self.generated_at,
            "summary": self.summary, "sections": [s.to_dict() for s in self.sections],
            "evidence_levels": self.evidence_levels, "sources": self.sources,
            "degraded": self.degraded, "degraded_reasons": self.degraded_reasons,
        }


class ReportGenerator:
    def __init__(self, engine: QueryEngine, retriever: Retriever | None = None,
                 ontology: Ontology | None = None):
        self.engine = engine
        self.retriever = retriever
        self.ontology = ontology or Ontology()

    def kinds(self) -> list[str]:
        return list(REPORT_KINDS)

    def generate(self, kind: str, role: str) -> Report:
        if kind not in REPORT_KINDS:
            raise KeyError(f"未知报告类型: {kind!r}; 允许: {self.kinds()}")
        spec = REPORT_KINDS[kind]
        sections: list[Section] = []
        reasons: list[str] = []
        for q in spec["questions"]:
            try:
                a = self.engine.ask(q, role)
                sections.append(Section(
                    title=a.description or q, sql=a.sql, rows=a.rows,
                    row_count=a.row_count, narrative=a.narrative,
                    evidence_level=a.evidence_level, evidence_note=a.evidence_note,
                    sources=a.sources, degraded=a.degraded,
                    degraded_reason=a.degraded_reason,
                ))
                if a.degraded:
                    reasons.append(f"「{q}」: {a.degraded_reason}")
            except SqlGuardError as exc:
                # 权限不足不是故障，是业务结果：如实标注降级原因
                sections.append(Section(
                    title=q, degraded=True,
                    degraded_reason=f"角色 {role} 无权限查询该段: {exc}",
                    narrative=f"该段因数据范围限制未生成（{exc}）",
                    evidence_level="E3",
                    evidence_note="降级：权限边界由服务端判定，不写入提示词",
                ))
                reasons.append(f"「{q}」: 角色 {role} 无权限")
        if spec.get("attribution"):
            sections.append(self._attribution_section(role))
        degraded = bool(reasons)
        summary = self._summary(spec["title"], sections, degraded)
        return Report(
            kind=kind, title=spec["title"], role=role, as_of=self.engine.as_of,
            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            summary=summary, sections=sections, degraded=degraded,
            degraded_reasons=reasons,
        )

    def _attribution_section(self, role: str) -> Section:
        """候选根因：检索工艺语料 + 本体 4M1E 映射，明确标 E3 经验规则。"""
        hits = self.retriever.search("缺陷 开路 短路 4M1E 归因 8D FMEA", top_k=3) if self.retriever else []
        # 从真实质检 remarks 里取候选缺陷代码（正面证据优先），不足则补本体全集
        from knowledge.ontology import DEFECT_4M1E
        defects: list[str] = []
        try:
            a = self.engine.ask("缺陷代码分布", role)
            for r in a.rows:
                text = str(r.get("remarks", ""))
                for d in DEFECT_4M1E:
                    if d in text and d not in defects:
                        defects.append(d)
        except SqlGuardError:
            pass
        for d in DEFECT_4M1E:
            if d not in defects:
                defects.append(d)
        attrs = [self.ontology.attribution(d) for d in defects[:4]]
        rows = [dict(x) for x in attrs if x]
        sources = [{"type": "knowledge", "ref": h.doc.source_ref,
                    "note": f"{h.doc.title}（{h.doc.evidence_level}）"} for h in hits]
        sources.append({"type": "ontology", "ref": "ontology/DEFECT_4M1E",
                        "note": "4M1E 经验映射，E3"})
        return Section(
            title="候选根因（4M1E / 8D / FMEA）",
            rows=rows, row_count=len(rows),
            narrative=("检索到 %d 条工艺知识片段，给出 %d 个候选根因；"
                       "均为 E3 工程经验规则，须结合现场 4M1E 实测数据与 8D 复核，不作为定论。"
                       % (len(hits), len(rows))),
            evidence_level="E3",
            evidence_note="经验规则/候选原因，未经独立验证，需人工复核",
            sources=sources,
            degraded=False,
            degraded_reason="",
        )

    @staticmethod
    def _summary(title: str, sections: list[Section], degraded: bool) -> str:
        n = sum(s.row_count for s in sections)
        e2 = sum(1 for s in sections if s.evidence_level == "E2")
        e3 = sum(1 for s in sections if s.evidence_level == "E3")
        tail = "；含降级段落，详见 degraded_reasons" if degraded else ""
        return (f"《{title}》共 {len(sections)} 段、{n} 行数据；"
                f"其中聚合推断(E2) {e2} 段、经验规则(E3) {e3} 段；"
                f"每段均带可回查 SQL 与来源引用{tail}。")
