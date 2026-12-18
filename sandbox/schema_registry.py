"""Schema 注册中心：中文业务术语 → DocType / 视图 / 白名单列。

设计理由：NL2SQL 不能让 LLM 直接看到真实库结构后自由生成 —— 表与列都在
服务端注册成白名单，sql_guard 逐 token 校验。视图名与 DocType 分离，
使副本 schema 与 ERP 内部实现解耦（防腐层）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from erp_ai.whitelist import READABLE_DOCTYPES


@dataclass(frozen=True)
class TableSpec:
    doctype: str
    view: str
    # 列名 -> (中文别名, SQLite 类型)
    fields: dict[str, tuple[str, str]]
    # 触发该表的中文关键词（意图路由用）
    terms: tuple[str, ...] = ()
    # 归属角色提示（真正判定仍由 guard.scope_for 在服务端执行）
    note: str = ""

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(self.fields)

    @property
    def aliases(self) -> dict[str, str]:
        return {cn: col for col, (cn, _) in self.fields.items()}


TABLES: dict[str, TableSpec] = {
    "Sales Order": TableSpec(
        "Sales Order", "sales_order",
        {
            "name": ("订单号", "TEXT"), "customer": ("客户", "TEXT"),
            "transaction_date": ("下单日期", "TEXT"), "delivery_date": ("交期", "TEXT"),
            "status": ("状态", "TEXT"), "grand_total": ("金额", "REAL"),
            "total_qty": ("数量", "REAL"), "currency": ("币种", "TEXT"),
            "order_type": ("订单类型", "TEXT"),
        },
        ("订单", "销售", "交期", "逾期", "客户", "金额", "销售额"),
        "Sales / Manager",
    ),
    "Work Order": TableSpec(
        "Work Order", "work_order",
        {
            "name": ("工单号", "TEXT"), "production_item": ("成品", "TEXT"),
            "qty": ("数量", "REAL"), "status": ("状态", "TEXT"),
            "planned_start_date": ("计划开工", "TEXT"),
            "expected_delivery_date": ("预计完工", "TEXT"),
            "sales_order": ("关联订单", "TEXT"), "bom_no": ("BOM", "TEXT"),
            "docstatus": ("单据状态", "INTEGER"),
        },
        ("工单", "在制品", "WIP", "排产", "开工", "完工", "倒挂"),
        "Production / Manager",
    ),
    "Quality Inspection": TableSpec(
        "Quality Inspection", "quality_inspection",
        {
            "name": ("质检单号", "TEXT"), "item_code": ("物料", "TEXT"),
            "status": ("判定", "TEXT"), "report_date": ("检验日期", "TEXT"),
            "inspection_type": ("检验类型", "TEXT"),
            "reference_type": ("来源类型", "TEXT"),
            "reference_name": ("来源单据", "TEXT"),
            "sample_size": ("抽样数", "REAL"), "inspected_by": ("检验员", "TEXT"),
            "remarks": ("缺陷代码", "TEXT"), "docstatus": ("单据状态", "INTEGER"),
        },
        ("质检", "缺陷", "不良", "良率", "报废", "开路", "短路", "8D", "FMEA"),
        "Quality / Manager",
    ),
    "BOM": TableSpec(
        "BOM", "bom",
        {
            "name": ("BOM号", "TEXT"), "item": ("成品", "TEXT"),
            "quantity": ("数量", "REAL"), "is_active": ("启用", "INTEGER"),
            "is_default": ("默认", "INTEGER"), "with_operations": ("含工序", "INTEGER"),
            "project": ("项目", "TEXT"),
        },
        ("BOM", "层叠", "用料", "物料清单", "结构"),
        "Production / Manager",
    ),
    "Item": TableSpec(
        "Item", "item",
        {
            "name": ("物料编码", "TEXT"), "item_name": ("物料名称", "TEXT"),
            "item_group": ("物料组", "TEXT"), "stock_uom": ("单位", "TEXT"),
            "description": ("描述", "TEXT"),
        },
        ("物料", "覆铜板", "板材", "库存", "编码"),
        "Sales / Production / Quality / Manager",
    ),
    "Item Price": TableSpec(
        "Item Price", "item_price",
        {
            "name": ("价格编号", "TEXT"), "item_code": ("物料", "TEXT"),
            "price_list": ("价格表", "TEXT"), "price_list_rate": ("单价", "REAL"),
            "currency": ("币种", "TEXT"),
        },
        ("价格", "单价", "成本", "报价"),
        "Sales / Manager",
    ),
    "Customer": TableSpec(
        "Customer", "customer",
        {
            "name": ("客户编码", "TEXT"), "customer_name": ("客户名称", "TEXT"),
            "customer_group": ("客户组", "TEXT"), "territory": ("区域", "TEXT"),
        },
        ("客户", "客群", "区域"),
        "Sales / Manager",
    ),
    "Operation": TableSpec(
        "Operation", "operation",
        {
            "name": ("工序", "TEXT"), "description": ("说明", "TEXT"),
            "workstation": ("工作中心", "TEXT"),
        },
        ("工序", "工艺", "流程", "钻孔", "蚀刻", "阻焊"),
        "Production / Manager",
    ),
    "Warehouse": TableSpec(
        "Warehouse", "warehouse",
        {
            "name": ("仓库", "TEXT"), "warehouse_name": ("仓库名称", "TEXT"),
            "is_group": ("是否组", "INTEGER"), "parent_warehouse": ("上级仓", "TEXT"),
        },
        ("仓库", "仓位", "库存"),
        "Production / Manager",
    ),
    "Stock Entry": TableSpec(
        "Stock Entry", "stock_entry",
        {
            "name": ("单据号", "TEXT"), "purpose": ("用途", "TEXT"),
            "posting_date": ("过账日期", "TEXT"), "docstatus": ("单据状态", "INTEGER"),
        },
        ("入库", "出库", "过账", "库存单据"),
        "Production / Manager",
    ),
}

# 视图名 → TableSpec
BY_VIEW: dict[str, TableSpec] = {s.view: s for s in TABLES.values()}

# 全局允许列（跨表同名列的并集），sql_guard 用它做 token 白名单
ALL_COLUMNS: frozenset[str] = frozenset(
    c for s in TABLES.values() for c in s.columns
)

# 允许出现在 SQL 里的关键字与函数（其余 identifier 一律拒绝）
SQL_KEYWORDS: frozenset[str] = frozenset("""
SELECT FROM WHERE GROUP BY ORDER HAVING LIMIT OFFSET AS AND OR NOT IN IS NULL
LIKE BETWEEN DISTINCT COUNT SUM AVG MIN MAX ROUND COALESCE CAST CASE WHEN THEN
ELSE END ASC DESC JOIN LEFT RIGHT INNER OUTER ON UNION ALL WITH RECURSIVE
CURRENT_DATE DATE DATETIME STRFTIME SUBSTR LOWER UPPER ABS IFNULL NULLIF
TEXT INTEGER REAL NUMERIC COLLATE NOCASE GLOB VALUES EXPLAIN
""".split())


def registered_views() -> frozenset[str]:
    return frozenset(BY_VIEW)


def spec_for_doctype(doctype: str) -> TableSpec | None:
    return TABLES.get(doctype)


def terms_index() -> list[tuple[str, str]]:
    """(关键词, DocType) 列表，长词优先，供意图路由使用。"""
    pairs = [(t, s.doctype) for s in TABLES.values() for t in s.terms]
    return sorted(pairs, key=lambda p: -len(p[0]))


def assert_registered(doctype: str) -> None:
    if doctype not in TABLES:
        raise KeyError(f"DocType 未在 schema_registry 注册: {doctype!r}")
    if doctype not in READABLE_DOCTYPES:
        raise KeyError(f"DocType 不在只读白名单: {doctype!r}")
