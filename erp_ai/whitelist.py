"""只读白名单与写操作拦截：服务端硬约束，绝不写在提示词里。

设计理由：越权判断必须由后端执行。提示词/画布只负责展示，
即便 LLM 生成了写请求，也在这一层被拒绝。
"""
from __future__ import annotations

READABLE_DOCTYPES = frozenset({
    "Item", "Item Price", "Customer", "Sales Order", "BOM", "Work Order",
    "Stock Entry", "Warehouse", "Operation", "Routing", "Quality Inspection",
    "Sales Invoice", "Purchase Order", "Supplier", "Lead",
})

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class ReadOnlyViolation(PermissionError):
    """只读边界被越过时抛出，携带具体原因。"""


def assert_readonly(doctype: str) -> None:
    if doctype not in READABLE_DOCTYPES:
        raise ReadOnlyViolation(
            f"DocType 不在只读白名单内: {doctype!r}; "
            f"允许: {sorted(READABLE_DOCTYPES)}"
        )


def assert_readonly_request(method: str, path: str) -> None:
    """阶段一至三禁止对 /api/resource 的任何写回。

    注意：/api/method/login 与 /api/method/ping 属于认证/探活，不在拦截范围。
    """
    if method.upper() in WRITE_METHODS and path.startswith("/api/resource"):
        raise ReadOnlyViolation(f"阶段一至三禁止写回: {method.upper()} {path}")
