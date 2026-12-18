"""查询引擎：编排 compile → guard → 副本执行 → 结论/来源/依据等级/降级提示。

设计理由：所有对外问数只走这一个入口，保证「先服务端判范围、再执行」；
每条答案都携带可回查的 SQL 与同步时间，避免"看起来回答了"却无从取证。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from .nl2sql import CompiledQuery, Compiler, RuleCompiler
from .replica import Replica
from .sql_guard import GuardedSQL, validate

EVIDENCE_NOTE = {
    "E1": "直接查数：明细行可在 ERP 界面按单据号逐条回查",
    "E2": "聚合推断：由 COUNT/SUM/AVG 得出，口径以 SQL 为准",
    "E3": "经验规则/降级结果：未经独立验证，需人工复核",
}


@dataclass
class Answer:
    question: str
    intent: str
    description: str
    sql: str
    params: dict[str, object]
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    narrative: str
    evidence_level: str
    evidence_note: str
    sources: list[dict[str, str]] = field(default_factory=list)
    degraded: bool = False
    degraded_reason: str = ""
    role: str = ""
    synced_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question, "intent": self.intent,
            "description": self.description, "sql": self.sql,
            "params": self.params, "columns": self.columns,
            "rows": self.rows, "row_count": self.row_count,
            "narrative": self.narrative, "evidence_level": self.evidence_level,
            "evidence_note": self.evidence_note, "sources": self.sources,
            "degraded": self.degraded, "degraded_reason": self.degraded_reason,
            "role": self.role, "synced_at": self.synced_at,
        }


class QueryEngine:
    def __init__(
        self, replica: Replica, compiler: Compiler | None = None,
        as_of: str | None = None,
    ):
        self.replica = replica
        self.compiler = compiler or RuleCompiler()
        self.as_of = as_of or os.getenv("ERP_AS_OF", "2026-12-18")

    def compile(self, question: str) -> CompiledQuery:
        return self.compiler.compile(question, self.as_of)

    def ask(self, question: str, role: str) -> Answer:
        cq = self.compile(question)
        guarded: GuardedSQL = validate(cq.sql, role)  # 越权在此抛 SqlGuardError
        rows = self.replica.query(guarded.sql, cq.params)
        columns = list(rows[0].keys()) if rows else _columns_of(guarded.sql)
        synced_at = self.replica.synced_at()
        sources = [
            {
                "type": "erp_doctype",
                "ref": f"ERPNext/{dt}",
                "note": f"经 Frappe REST 只读同步，副本视图 {v}",
            }
            for dt, v in zip(guarded.doctypes, guarded.tables)
        ]
        sources.append({
            "type": "sql", "ref": guarded.sql,
            "note": f"只读副本执行；LIMIT {guarded.limit}；同步于 {synced_at}",
        })
        narrative = _narrate(cq, rows, self.as_of)
        return Answer(
            question=question, intent=cq.intent, description=cq.description,
            sql=guarded.sql, params=cq.params, columns=columns, rows=rows,
            row_count=len(rows), narrative=narrative,
            evidence_level=cq.evidence_level,
            evidence_note=EVIDENCE_NOTE[cq.evidence_level],
            sources=sources, degraded=cq.degraded,
            degraded_reason=cq.degraded_reason, role=role, synced_at=synced_at,
        )


def _columns_of(sql: str) -> list[str]:
    import re
    m = re.search(r"SELECT\s+(.*?)\s+FROM\s", sql, re.I | re.S)
    if not m:
        return []
    parts = [p.strip() for p in m.group(1).split(",")]
    out = []
    for p in parts:
        ma = re.search(r"\bAS\s+(\w+)\s*$", p, re.I)
        out.append(ma.group(1) if ma else p.split(".")[-1].strip('"'))
    return out


def _narrate(cq: CompiledQuery, rows: list[dict[str, Any]], as_of: str) -> str:
    n = len(rows)
    if cq.degraded:
        return f"未命中已验证意图，降级返回 {n} 行明细供人工复核：{cq.degraded_reason}"
    if n == 0:
        return f"按「{cq.description}」查询，基准日 {as_of}，未查到符合条件的记录。"
    if cq.evidence_level == "E2" and n == 1 and rows[0]:
        kv = "，".join(f"{k}={_fmt(v)}" for k, v in rows[0].items())
        return f"按「{cq.description}」汇总得：{kv}。"
    head = rows[0]
    keys = [k for k in ("name", "customer", "production_item", "item_code", "status", "grand_total") if k in head]
    sample = "、".join(f"{k}={_fmt(head[k])}" for k in keys[:3])
    return f"按「{cq.description}」查得 {n} 行（基准日 {as_of}）；首行 {sample}。完整明细见 rows，可按单据号回查 ERP。"


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)
