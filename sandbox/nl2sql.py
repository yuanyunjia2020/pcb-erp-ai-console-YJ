"""NL → SQL 编译器：默认离线规则编译，LLM 可插拔。

设计理由：B+ 品级要的是「可复现、可单测、零外部额度依赖」的问数能力，
因此默认用带槽位的意图模板编译 SQL；LLM 只作为可选 Compiler 实现，
且无论哪个实现，产物都必须过 sql_guard（服务端白名单），越权判定不进提示词。

依据等级：
  E1 直接查数（明细行，可在 ERP 界面逐条回查）
  E2 聚合推断（COUNT/SUM/GROUP BY，结论需口径说明）
  E3 经验规则（归因/降级，需标注未经独立验证）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .schema_registry import terms_index


@dataclass(frozen=True)
class CompiledQuery:
    intent: str
    sql: str
    params: dict[str, object] = field(default_factory=dict)
    evidence_level: str = "E1"
    description: str = ""
    degraded: bool = False
    degraded_reason: str = ""

    @property
    def doctypes(self) -> tuple[str, ...]:
        from .schema_registry import BY_VIEW
        import re
        ts = re.findall(r"\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_]*)", self.sql, re.I)
        return tuple(dict.fromkeys(BY_VIEW[t].doctype for t in ts if t in BY_VIEW))


class Compiler(Protocol):
    def compile(self, question: str, as_of: str) -> CompiledQuery: ...


@dataclass(frozen=True)
class Intent:
    key: str
    patterns: tuple[str, ...]
    sql: str
    evidence: str
    description: str
    doctypes: tuple[str, ...]
    params: tuple[str, ...] = ()


INTENTS: tuple[Intent, ...] = (
    Intent("overdue_orders", ("逾期", "超期", "交期风险", "延期", "delay"),
           "SELECT name, customer, delivery_date, grand_total, status FROM sales_order "
           "WHERE delivery_date < :as_of AND status NOT IN ('Cancelled', 'Completed') "
           "ORDER BY delivery_date LIMIT 50",
           "E1", "逾期未完结订单明细（交期早于基准日且未取消/未完成）", ("Sales Order",), ("as_of",)),
    Intent("overdue_amount", ("逾期金额", "逾期总额", "逾期合计"),
           "SELECT COUNT(name) AS cnt, SUM(grand_total) AS amount FROM sales_order "
           "WHERE delivery_date < :as_of LIMIT 1",
           "E2", "逾期订单数量与金额合计", ("Sales Order",), ("as_of",)),
    Intent("upcoming_delivery", ("待交付", "临近交期", "未来交期", "即将到货"),
           "SELECT name, customer, delivery_date, grand_total FROM sales_order "
           "WHERE delivery_date >= :as_of ORDER BY delivery_date LIMIT 50",
           "E1", "基准日之后的待交付订单", ("Sales Order",), ("as_of",)),
    Intent("customer_revenue", ("客户排行", "销售排行", "客户销售额", "销售额", "营收", "大客户"),
           "SELECT customer, COUNT(name) AS order_cnt, SUM(grand_total) AS revenue "
           "FROM sales_order GROUP BY customer ORDER BY revenue DESC LIMIT 10",
           "E2", "按客户汇总订单数与金额（TOP10）", ("Sales Order",)),
    Intent("top_orders", ("最大订单", "金额最高", "订单排行", "高价值订单"),
           "SELECT name, customer, grand_total, delivery_date FROM sales_order "
           "ORDER BY grand_total DESC LIMIT 5",
           "E1", "金额最高的 5 张订单", ("Sales Order",)),
    Intent("order_total_sum", ("订单总额", "总金额", "订单汇总", "一共多少订单"),
           "SELECT COUNT(name) AS order_cnt, SUM(grand_total) AS total_amount, "
           "AVG(grand_total) AS avg_amount FROM sales_order LIMIT 1",
           "E2", "订单总量、总额与均值", ("Sales Order",)),
    Intent("order_status", ("订单状态", "订单分布", "状态统计"),
           "SELECT status, COUNT(name) AS cnt FROM sales_order GROUP BY status LIMIT 20",
           "E2", "订单状态分布", ("Sales Order",)),
    Intent("customer_orders", ("某客户", "客户的订单", "查客户", "客户订单"),
           "SELECT name, customer, delivery_date, grand_total, status FROM sales_order "
           "WHERE customer LIKE :kw ORDER BY delivery_date LIMIT 50",
           "E1", "按客户名模糊匹配的订单", ("Sales Order",), ("kw",)),
    Intent("customer_list", ("客户清单", "客户列表", "有哪些客户", "客户档案"),
           "SELECT name, customer_name, customer_group, territory FROM customer LIMIT 50",
           "E1", "客户主数据", ("Customer",)),
    Intent("wo_status", ("工单状态统计", "工单状态", "工单分布", "工单统计", "在制品", "WIP"),
           "SELECT status, COUNT(name) AS cnt FROM work_order GROUP BY status "
           "ORDER BY cnt DESC LIMIT 20",
           "E2", "工单状态分布（在制品概览）", ("Work Order",)),
    Intent("wo_inversion", ("倒挂", "交期倒挂", "计划异常", "异常工单", "完工早于开工"),
           "SELECT name, production_item, planned_start_date, expected_delivery_date, status "
           "FROM work_order WHERE expected_delivery_date < planned_start_date "
           "AND expected_delivery_date IS NOT NULL AND planned_start_date IS NOT NULL LIMIT 50",
           "E1", "预计完工早于计划开工的异常工单（交期倒挂）", ("Work Order",)),
    Intent("wo_not_started", ("未开工", "待开工", "未启动工单"),
           "SELECT name, production_item, qty, planned_start_date, status FROM work_order "
           "WHERE status = 'Not Started' LIMIT 50",
           "E1", "尚未开工的工单", ("Work Order",)),
    Intent("wo_by_sales_order", ("工单关联", "工单对应订单", "按订单查工单"),
           "SELECT name, production_item, sales_order, status FROM work_order "
           "WHERE sales_order IS NOT NULL LIMIT 50",
           "E1", "带关联销售订单的工单", ("Work Order",)),
    Intent("quality_reject", ("不良", "报废", "Rejected", "判退", "不合格"),
           "SELECT name, item_code, status, report_date, remarks FROM quality_inspection "
           "WHERE status = 'Rejected' LIMIT 50",
           "E1", "判定为 Rejected 的质检记录（含缺陷代码）", ("Quality Inspection",)),
    Intent("defect_codes", ("缺陷代码", "缺陷分布", "缺陷统计", "开路", "短路", "蚀刻不净"),
           "SELECT remarks, COUNT(name) AS cnt FROM quality_inspection "
           "WHERE remarks IS NOT NULL GROUP BY remarks LIMIT 50",
           "E2", "质检记录的缺陷代码分布", ("Quality Inspection",)),
    Intent("quality_overview", ("良率", "质检概览", "检验统计", "质检状态"),
           "SELECT status, COUNT(name) AS cnt FROM quality_inspection GROUP BY status LIMIT 20",
           "E2", "质检判定分布（良率口径的原始计数）", ("Quality Inspection",)),
    Intent("quality_sample", ("抽样", "抽样数", "检验员"),
           "SELECT name, item_code, sample_size, status FROM quality_inspection "
           "ORDER BY sample_size DESC LIMIT 50",
           "E1", "质检抽样量明细", ("Quality Inspection",)),
    Intent("bom_list", ("BOM", "层叠", "物料清单", "用料结构"),
           "SELECT name, item, quantity, is_active, is_default, with_operations FROM bom LIMIT 50",
           "E1", "BOM 主数据（成品层叠结构）", ("BOM",)),
    Intent("bom_with_ops", ("含工序的BOM", "工艺BOM", "BOM工序"),
           "SELECT name, item, with_operations, quantity FROM bom "
           "WHERE with_operations = 1 LIMIT 50",
           "E1", "带工序的 BOM", ("BOM",)),
    Intent("operation_list", ("工序", "工艺链", "流程", "钻孔", "蚀刻", "阻焊"),
           "SELECT name, description, workstation FROM operation LIMIT 50",
           "E1", "工序主数据（PCB 工艺链）", ("Operation",)),
    Intent("item_list", ("物料", "覆铜板", "板材", "物料主数据", "有哪些料"),
           "SELECT name, item_name, item_group, stock_uom FROM item LIMIT 50",
           "E1", "物料主数据", ("Item",)),
    Intent("price_list", ("价格", "单价", "报价", "成本"),
           "SELECT item_code, price_list_rate, currency FROM item_price "
           "ORDER BY price_list_rate DESC LIMIT 50",
           "E1", "物料价格表", ("Item Price",)),
    Intent("warehouse_list", ("仓库", "仓位", "库位"),
           "SELECT name, warehouse_name, is_group, parent_warehouse FROM warehouse LIMIT 50",
           "E1", "仓库主数据", ("Warehouse",)),
    Intent("stock_entry_list", ("入库", "出库", "过账", "库存单据"),
           "SELECT name, purpose, posting_date, docstatus FROM stock_entry LIMIT 50",
           "E1", "库存过账单据", ("Stock Entry",)),
)

_FALLBACK_COLS = {
    "sales_order": "name, customer, delivery_date, grand_total, status",
    "work_order": "name, production_item, qty, status",
    "quality_inspection": "name, item_code, status, remarks",
    "bom": "name, item, quantity, is_active",
    "item": "name, item_name, item_group",
    "operation": "name, description, workstation",
    "customer": "name, customer_name, customer_group",
    "item_price": "item_code, price_list_rate, currency",
    "warehouse": "name, warehouse_name, is_group",
    "stock_entry": "name, purpose, posting_date",
}


class RuleCompiler:
    """离线规则编译器：关键词打分 → 意图 → 参数化 SQL。"""

    def compile(self, question: str, as_of: str) -> CompiledQuery:
        q = (question or "").strip()
        best: Intent | None = None
        best_score = 0
        for it in INTENTS:
            score = sum(len(p) for p in it.patterns if p in q)
            if score > best_score:
                best, best_score = it, score
        params: dict[str, object] = {}
        if best is not None:
            if "as_of" in best.params:
                params["as_of"] = as_of
            if "kw" in best.params:
                params["kw"] = _extract_keyword(q) or "%"
            return CompiledQuery(
                intent=best.key, sql=best.sql, params=params,
                evidence_level=best.evidence, description=best.description,
            )
        # 降级：按术语索引选一张表，给明细但明确标注降级
        view = _guess_view(q)
        cols = _FALLBACK_COLS.get(view, "name")
        return CompiledQuery(
            intent="fallback",
            sql=f"SELECT {cols} FROM {view} LIMIT 20",
            evidence_level="E3",
            description="未命中预置意图，返回相关表的明细供人工判断",
            degraded=True,
            degraded_reason="未匹配到已验证的问数意图；已降级为相关表明细，结论需人工复核",
        )


def _extract_keyword(q: str) -> str | None:
    """从问句里抽一个中文客户名片段作为 LIKE 槽位（保守：只取连续中文）。"""
    import re
    for m in re.findall(r"[\u4e00-\u9fff]{2,12}", q):
        if m not in ("订单", "客户", "查询", "帮我", "请查", "一下", "所有", "多少", "哪些", "看看"):
            return f"%{m}%"
    return None


def _guess_view(q: str) -> str:
    from .schema_registry import BY_VIEW, TABLES
    scored = [(len(t), s.view) for t, dt in terms_index() if t in q for s in [TABLES[dt]]]
    if scored:
        return max(scored)[1]
    return "sales_order"


# ---- 可插拔 LLM 编译器：产物仍必须过 sql_guard，且不参与权限判定 ----
# 设计理由：LLM 只负责「把自然语言编译成结构化 SQL」，绝不看真实库凭据、
# 绝不判定角色范围。产物先经 validate_structure 自检，再在 QueryEngine.ask
# 里由 validate(sql, role) 做服务端越权判定。任何一步失败都带真实原因降级。
from .sql_guard import SqlGuardError, validate_structure  # noqa: E402
from .schema_registry import BY_VIEW, SQL_KEYWORDS, TABLES  # noqa: E402

_LLM_SYSTEM = """你是 PCB/PCBA 制造业 ERP 的只读 NL2SQL 编译器。
只能使用下列「已注册视图(允许列)」拼装 SQL，禁止访问任何未列出的表或列：
{v_schema}

硬性规则（违反即视为无效）：
1. 只输出单段 SELECT；显式列名，禁止 SELECT *。
2. 禁止子查询、CTE/WITH、UNION/INTERSECT/EXCEPT、SQL 注释、任何写关键字。
3. 禁止表别名（不要写 FROM xxx q）；列前缀也不要带表名，直接写列名。
4. 必须带 LIMIT，且 <= 500。
5. 参数只能用 :as_of（基准日，字符串 YYYY-MM-DD）与 :kw（中文模糊匹配串，形如 %客户%）；
   其它参数一律不许出现。字符串字面量用单引号。
6. 聚合列必须写 AS 别名，别名只能用字母数字下划线。
7. 只输出一个 JSON 对象，不要任何解释文字：
   {{"sql": "...", "evidence_level": "E1|E2", "description": "中文一句话说明口径"}}
   E1=明细行可在 ERP 逐条回查；E2=COUNT/SUM/AVG/GROUP BY 聚合推断。

参考示例（合法形态）：
- 逾期订单：SELECT name, customer, delivery_date, grand_total, status FROM sales_order WHERE delivery_date < :as_of AND status NOT IN ('Cancelled','Completed') ORDER BY delivery_date LIMIT 50
- 工单状态：SELECT status, COUNT(name) AS cnt FROM work_order GROUP BY status ORDER BY cnt DESC LIMIT 20
"""

_ALIAS_REF = __import__("re").compile(
    r"\b(FROM|JOIN)\s+([a-z_][a-z0-9_]*)\s+([a-z_][a-z0-9_]*)\b", __import__("re").I
)


def _schema_prompt() -> str:
    lines = []
    for spec in TABLES.values():
        lines.append(f"  {spec.view}({', '.join(spec.columns)})  # {spec.note}")
    return "\n".join(lines)


def _normalize_sql(sql: str) -> str:
    """削掉 LLM 常犯的自创表别名与表名列前缀，使其落在逐 identifier 白名单内。"""
    import re
    kwset = {k.upper() for k in SQL_KEYWORDS}
    aliases = [
        m.group(3) for m in _ALIAS_REF.finditer(sql)
        if m.group(3).upper() not in kwset and m.group(3) not in BY_VIEW
    ]
    for a in set(aliases):
        sql = re.sub(rf"\b{re.escape(a)}\.", "", sql)
        sql = re.sub(
            rf"(\b(?:FROM|JOIN)\s+[a-z_][a-z0-9_]*)\s+{re.escape(a)}\b",
            r"\1", sql, flags=re.I,
        )
    sql = re.sub(
        r"\b(" + "|".join(BY_VIEW) + r")\.([a-z_][a-z0-9_]*)",
        r"\2", sql, flags=re.I,
    )
    return sql.strip()


class LLMCompiler:
    """LLM 驱动的 NL2SQL 编译器；失败一律带真实原因降级到 RuleCompiler。

    不持有 ERP 凭据、不知道角色、不做越权判定。LLM 产物经
    validate_structure 自检后，仍须由 QueryEngine 经 validate(sql, role) 复核。
    """

    def __init__(self, client=None, fallback: Compiler | None = None,
                 max_tokens: int = 600):
        if client is None:
            from agent.llm_client import LLMClient
            client = LLMClient()
        self.client = client
        self.fallback = fallback or RuleCompiler()
        self.max_tokens = max_tokens
        self.last_status: dict[str, object] = {"ok": False, "reason": "尚未调用"}

    def _degrade(self, question: str, as_of: str, reason: str) -> CompiledQuery:
        from dataclasses import replace
        base = self.fallback.compile(question, as_of)
        extra = f"LLM 编译不可用（{reason}），已降级为离线规则编译器；结果仍可回查。"
        merged = (base.degraded_reason + "；" + extra) if base.degraded_reason else extra
        self.last_status = {"ok": False, "reason": reason, "degraded": True}
        return replace(base, degraded=True, degraded_reason=merged)

    def compile(self, question: str, as_of: str) -> CompiledQuery:
        import json as _json
        import re
        try:
            from agent.llm_client import LLMError
            reply = self.client.chat(
                [
                    {"role": "system", "content": _LLM_SYSTEM.format(
                        v_schema=_schema_prompt())},
                    {"role": "user", "content":
                        f"基准日 {as_of}。请编译这个问题：{question}"},
                ],
                temperature=0.0, max_tokens=self.max_tokens,
                response_format={"type": "json_object"},
            )
            raw = reply.content.strip()
            m = re.search(r"\{.*\}", raw, re.S)
            if not m:
                raise ValueError("LLM 未返回 JSON 对象")
            obj = _json.loads(m.group(0))
            sql = _normalize_sql(str(obj.get("sql", "")))
            # 自检：结构 + 逐 identifier 白名单（不含角色范围）
            sql, _tables, _limit = validate_structure(sql)
            # 参数只放行白名单槽位，防止 LLM 注入任意 :param
            params: dict[str, object] = {}
            if ":as_of" in sql:
                params["as_of"] = as_of
            if ":kw" in sql:
                params["kw"] = _extract_keyword(question) or "%"
            level = str(obj.get("evidence_level", "E2")).upper()
            if level not in ("E1", "E2", "E3"):
                level = "E2"
            desc = str(obj.get("description", ""))[:160] or "LLM 编译的只读查询"
            self.last_status = {
                "ok": True, "model": reply.model,
                "reason": "", "degraded": False,
                "usage": reply.usage,
            }
            return CompiledQuery(
                intent="llm", sql=sql, params=params,
                evidence_level=level, description=desc,
            )
        except Exception as exc:  # LLMError / 解析 / 自检失败，统一带原因降级
            from agent.llm_client import LLMError
            if isinstance(exc, LLMError):
                reason = f"{exc.error_type or exc.code or 'llm_error'}: {exc}"
            elif isinstance(exc, SqlGuardError):
                reason = f"LLM 产物未通过只读守卫自检: {exc}"
            else:
                reason = f"{type(exc).__name__}: {exc}"
            return self._degrade(question, as_of, reason[:300])


# 24 条可回查问答用例（问句 → 期望意图），供 tests/test_sandbox.py 取证
QA_CASES: tuple[tuple[str, str], ...] = (
    ("查一下逾期订单", "overdue_orders"),
    ("哪些订单交期风险最高", "overdue_orders"),
    ("逾期金额合计多少", "overdue_amount"),
    ("列出待交付订单", "upcoming_delivery"),
    ("客户销售额排行", "customer_revenue"),
    ("金额最高的订单是哪几张", "top_orders"),
    ("订单总额和平均金额", "order_total_sum"),
    ("订单状态分布", "order_status"),
    ("客户清单", "customer_list"),
    ("工单状态统计", "wo_status"),
    ("在制品 WIP 概览", "wo_status"),
    ("有哪些交期倒挂的异常工单", "wo_inversion"),
    ("未开工的工单", "wo_not_started"),
    ("工单关联订单情况", "wo_by_sales_order"),
    ("质检不良记录", "quality_reject"),
    ("缺陷代码分布", "defect_codes"),
    ("开路短路缺陷统计", "defect_codes"),
    ("良率概览", "quality_overview"),
    ("质检抽样数", "quality_sample"),
    ("BOM 层叠结构", "bom_list"),
    ("含工序的工艺BOM", "bom_with_ops"),
    ("钻孔蚀刻阻焊工序链", "operation_list"),
    ("覆铜板物料清单", "item_list"),
    ("物料单价报价", "price_list"),
    ("仓库清单", "warehouse_list"),
    ("库存过账单据", "stock_entry_list"),
)
