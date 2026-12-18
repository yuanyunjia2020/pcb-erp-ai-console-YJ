"""意图路由 + 工具选择 + 降级 + 可观测 trace（自研轻量编排层）。

设计理由：可单测是硬要求 —— 路由规则、工具选择、越权降级路径全部是
纯 Python 逻辑，能进 unittest，不需要画布黑盒（见 docs/00 技术选型决策）。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from .tools import ToolContext, ToolRegistry

REPORT_HINTS = {
    "delivery_risk": ("交期风险", "交期报告", "逾期报告", "交付风险"),
    "quality_yield": ("良率报告", "品质报告", "质量报告"),
    "cost": ("成本报告", "报价报告", "费用报告"),
    "wip": ("在制品报告", "工单报告", "WIP报告"),
    "anomaly": ("异常报告", "归因报告", "根因报告"),
}


@dataclass
class AgentReply:
    message: str
    intent: str
    tool: str
    role: str
    data: Any = None
    sources: list[dict[str, str]] = field(default_factory=list)
    evidence_level: str = "E1"
    degraded: bool = False
    degraded_reason: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)
    # LLM 叙述增强的可观测信息；不进 trace 以保住既有 2 步 trace 契约
    llm: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "message": self.message, "intent": self.intent, "tool": self.tool,
            "role": self.role, "data": self.data, "sources": self.sources,
            "evidence_level": self.evidence_level, "degraded": self.degraded,
            "degraded_reason": self.degraded_reason, "trace": self.trace,
            "llm": self.llm,
        }


_LLM_NARRATE_SYSTEM = """你是 PCB 工厂 ERP 只读助手的「结论复述」模块。
只根据下面给出的【已核验数据】用中文写 2~3 句结论，严格遵守：
1. 不得编造任何数字、单据号、客户名；只复述已给出的事实。
2. 不得推断权限范围外的内容，不得输出 SQL、不得给出操作建议或承诺写回。
3. 若数据为空或不足以成句，只回复「按当前数据范围未查到可复述的结论」。
语气平实、像工程师汇报，不要客套话、不要 Markdown 标题。"""


def _summarize_result(intent: str, result: Any) -> str:
    """把工具结果压成短文本喂给 LLM；凭据与 role 绝不进入提示词。"""
    import json
    d = result.data
    try:
        if intent == "ask" and isinstance(d, dict):
            return json.dumps({
                "描述": d.get("description"), "结论": d.get("narrative"),
                "行数": d.get("row_count"), "前3行": d.get("rows", [])[:3],
                "依据等级": d.get("evidence_level"),
            }, ensure_ascii=False)[:1400]
        if intent == "report" and isinstance(d, dict):
            return json.dumps({
                "报告": d.get("kind"), "摘要": d.get("summary"),
                "段落": [s.get("title") for s in d.get("sections", [])][:8],
            }, ensure_ascii=False)[:1400]
        return json.dumps(d, ensure_ascii=False)[:1400]
    except (TypeError, ValueError):
        return str(d)[:1400]


class Orchestrator:
    def __init__(self, registry: ToolRegistry, llm=None):
        self.registry = registry
        self.llm = llm  # agent.llm_client.LLMClient | None；None 时纯规则编排

    def route(self, message: str) -> tuple[str, str, dict[str, Any]]:
        """返回 (intent, tool, args)。规则透明、可单测。"""
        m = message.strip()
        if any(k in m for k in ("能做什么", "能力", "有哪些工具", "帮助", "怎么用")):
            return "capabilities", "list_capabilities", {}
        for kind, hints in REPORT_HINTS.items():
            if ("报告" in m or "出一份" in m) and any(h in m for h in hints):
                return "report", "generate_report", {"kind": kind}
        if any(k in m for k in ("归因", "根因", "4M1E", "8D", "FMEA", "为什么", "原因分析")):
            from knowledge.ontology import DEFECT_4M1E
            defect = next((d for d in DEFECT_4M1E if d in m), "")
            if defect:
                return "attribution", "attribute_defect", {"defect": defect}
            return "knowledge", "search_knowledge", {"query": m}
        if any(k in m for k in ("知识", "工艺规范", "查资料", "检索", "方法论", "工序链")):
            return "knowledge", "search_knowledge", {"query": m}
        # 兜底：问数
        return "ask", "ask_data", {"question": m}

    def chat(self, message: str, role: str, request_id: str = "") -> AgentReply:
        t0 = time.time()
        intent, tool, args = self.route(message)
        trace: list[dict[str, Any]] = [{
            "step": "route", "intent": intent, "tool": tool,
            "matched": re.sub(r"\s+", " ", message)[:80],
        }]
        result = self.registry.call(tool, args, ToolContext(role=role, request_id=request_id))
        trace.append({
            "step": "tool", "tool": tool, "ok": result.ok,
            "elapsed_ms": round((time.time() - t0) * 1000, 2),
            **({"error": result.error} if result.error else {}),
        })
        if not result.ok and result.degraded:
            msg = f"已按数据范围拒绝该请求：{result.degraded_reason}"
        elif not result.ok:
            msg = f"工具 {tool} 执行失败：{result.error}"
        elif result.degraded:
            msg = f"（降级提示）{result.degraded_reason}；已返回可用结果供复核。"
        else:
            msg = {
                "ask": "已按只读沙箱查询，结论与可回查 SQL 见 data。",
                "report": "报告已生成，每段带来源引用与依据等级。",
                "knowledge": "已检索工艺知识，命中片段带来源与依据等级。",
                "attribution": "已给出 4M1E 候选根因（E3 经验规则，须现场复核）。",
                "capabilities": "已列出当前可用工具、意图与报告类型。",
            }.get(intent, "已完成。")

        # LLM 叙述增强：仅当工具成功且未降级时，用已核验数据复述结论。
        # 失败只记在 llm 字段，不把整条回复伪装成降级、也不改写规则结论。
        llm_info: dict[str, Any] = {"enabled": False, "narrated": False, "status": "off"}
        if self.llm is not None:
            enabled = bool(getattr(self.llm, "enabled", False))
            llm_info = {"enabled": enabled, "narrated": False,
                        "model": getattr(self.llm, "model", ""),
                        "status": "idle" if enabled else "off"}
            if enabled and result.ok and not result.degraded:
                t_llm = time.time()
                try:
                    reply = self.llm.chat(
                        [
                            {"role": "system", "content": _LLM_NARRATE_SYSTEM},
                            {"role": "user", "content":
                                "【已核验数据】\n" + _summarize_result(intent, result)},
                        ],
                        temperature=0.2, max_tokens=220,
                    )
                    text = reply.content.strip()
                    if text:
                        msg = text
                        llm_info.update({
                            "status": "ok", "narrated": True,
                            "model": reply.model,
                            "elapsed_ms": round((time.time() - t_llm) * 1000, 2),
                        })
                except Exception as exc:  # LLMError / 网络异常：如实记录并保留规则结论
                    llm_info.update({
                        "status": "degraded",
                        "error_type": getattr(exc, "error_type", type(exc).__name__),
                        "error": str(exc)[:300],
                        "elapsed_ms": round((time.time() - t_llm) * 1000, 2),
                    })
        return AgentReply(
            message=msg, intent=intent, tool=tool, role=role, data=result.data,
            sources=result.sources, evidence_level=result.evidence_level,
            degraded=result.degraded or (not result.ok and result.degraded),
            degraded_reason=result.degraded_reason or (result.error if not result.ok else ""),
            trace=trace, llm=llm_info,
        )
