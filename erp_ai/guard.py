"""数据范围守卫：身份与可见范围的判定永远在服务端。

设计理由：SOUL.md 边界 —— 越权判断只写在服务端，绝不写在提示词里。
NL2SQL 沙箱生成查询后，必须经此层过滤 DocType，再做字段级白名单。
"""
from __future__ import annotations

from .whitelist import READABLE_DOCTYPES, ReadOnlyViolation

ROLE_SCOPE: dict[str, frozenset[str]] = {
    "Sales": frozenset({"Customer", "Sales Order", "Item", "Item Price"}),
    "Production": frozenset({
        "Item", "BOM", "Work Order", "Stock Entry", "Warehouse", "Operation",
    }),
    "Quality": frozenset({"Item", "Quality Inspection", "Work Order"}),
    "Manager": frozenset(READABLE_DOCTYPES),
}


def scope_for(role: str) -> frozenset[str]:
    if role not in ROLE_SCOPE:
        raise ReadOnlyViolation(f"未知角色: {role!r}; 允许: {sorted(ROLE_SCOPE)}")
    return ROLE_SCOPE[role]


def can_read(role: str, doctype: str) -> bool:
    return doctype in scope_for(role)


def assert_can_read(role: str, doctype: str) -> None:
    if not can_read(role, doctype):
        raise ReadOnlyViolation(
            f"角色 {role!r} 无权读取 {doctype!r}; 其范围: {sorted(scope_for(role))}"
        )
