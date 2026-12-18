"""SQL 守卫：在副本执行前的最后一道服务端硬约束。

设计理由：LLM/提示词层永远不可信。表名必须落在「角色范围 ∩ schema 白名单」，
列与标识符必须逐 token 白名单校验，写操作/注释/多语句/系统表一律拒绝，
并强制 LIMIT。任何拒绝都带具体原因，不用兜底话术吞掉。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from erp_ai.guard import scope_for
from erp_ai.whitelist import ReadOnlyViolation

from .schema_registry import ALL_COLUMNS, BY_VIEW, SQL_KEYWORDS, registered_views

MAX_LIMIT = 500
DEFAULT_LIMIT = 200

_WRITE_WORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|"
    r"PRAGMA|VACUUM|REINDEX|BEGIN|COMMIT|ROLLBACK|GRANT|REVOKE)\b", re.I
)
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TABLE_REF = re.compile(r"\b(?:FROM|JOIN)\s+[\"']?([A-Za-z_][A-Za-z0-9_]*)[\"']?", re.I)
_ALIAS = re.compile(r"\bAS\s+([A-Za-z_][A-Za-z0-9_]*)", re.I)
_PARAM = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")
_LIMIT = re.compile(r"\bLIMIT\s+(\d+)", re.I)
_STRING = re.compile(r"'(?:''|[^'])*'")


class SqlGuardError(PermissionError):
    """SQL 未通过守卫，携带具体原因。"""


@dataclass(frozen=True)
class GuardedSQL:
    sql: str
    tables: tuple[str, ...]
    role: str
    limit: int

    @property
    def doctypes(self) -> tuple[str, ...]:
        return tuple(BY_VIEW[t].doctype for t in self.tables)


def _views_for_role(role: str) -> frozenset[str]:
    try:
        scope = scope_for(role)  # 服务端判定，绝不来自提示词
    except ReadOnlyViolation as exc:
        raise SqlGuardError(str(exc)) from exc
    # BY_VIEW 的 key 是视图名（如 sales_order），作用域判定必须用 spec.doctype
    allowed = frozenset(
        view for view, spec in BY_VIEW.items() if spec.doctype in scope
    )
    return allowed & registered_views()


def validate_structure(sql: str) -> tuple[str, tuple[str, ...], int]:
    """只做结构 / 逐 identifier 白名单校验，返回 (规范化SQL, 表, LIMIT)。

    设计理由：LLM 产物需要在进入执行前自检，但**角色范围判定绝不下放到这里**——
    越权仍由 validate() 用服务端 role 执行（SOUL.md 边界）。本函数供
    LLMCompiler 自检使用：自检不过就降级到离线规则编译器，而不是把 403 抛给用户。
    """
    s = sql.strip().rstrip(";")
    if not s:
        raise SqlGuardError("SQL 为空")
    if len(s) > 4000:
        raise SqlGuardError("SQL 过长（>4000 字符）")
    if ";" in s:
        raise SqlGuardError("禁止多语句 / 语句内分号")
    if "--" in s or "/*" in s or "*/" in s:
        raise SqlGuardError("禁止 SQL 注释")
    if _WRITE_WORDS.search(s):
        raise SqlGuardError(
            f"只读沙箱禁止写关键字: {_WRITE_WORDS.search(s).group(0).upper()}"
        )
    if not re.match(r"^\s*SELECT\b", s, re.I):
        raise SqlGuardError("仅允许单段 SELECT 查询（禁止 CTE / WITH）")
    if re.search(r"\b(UNION|INTERSECT|EXCEPT)\b", s, re.I):
        raise SqlGuardError("禁止集合运算 UNION/INTERSECT/EXCEPT")
    if len(re.findall(r"\bSELECT\b", s, re.I)) > 1:
        raise SqlGuardError("禁止子查询 / 多段 SELECT")
    if re.search(r"\bSELECT\s+\*", s, re.I):
        raise SqlGuardError("禁止 SELECT *，必须显式声明列")

    tables = tuple(dict.fromkeys(m.group(1) for m in _TABLE_REF.finditer(s)))
    if not tables:
        raise SqlGuardError("未找到 FROM 表")
    for t in tables:
        if t not in BY_VIEW:
            raise SqlGuardError(f"表未注册: {t!r}; 已注册: {sorted(BY_VIEW)}")

    # 逐 identifier 白名单：允许 全局列 / 视图名 / SQL 关键字 / AS 别名 / :参数名
    params = set(_PARAM.findall(s))
    aliases = set(_ALIAS.findall(s))
    allow = set(ALL_COLUMNS) | set(BY_VIEW) | set(SQL_KEYWORDS) | aliases | params
    bare = _STRING.sub("''", s)  # 去掉字符串字面量，避免误判英文值
    for tok in _IDENT.findall(bare):
        if tok not in allow:
            raise SqlGuardError(
                f"标识符不在白名单: {tok!r}; 仅允许已注册列/表/SQL 关键字/别名/参数"
            )

    m = _LIMIT.search(s)
    if m:
        limit = min(int(m.group(1)), MAX_LIMIT)
        if limit != int(m.group(1)):
            s = _LIMIT.sub(f"LIMIT {limit}", s, count=1)
    else:
        limit = DEFAULT_LIMIT
        s = f"{s} LIMIT {limit}"
    return s, tables, limit


def validate(sql: str, role: str) -> GuardedSQL:
    s, tables, limit = validate_structure(sql)
    allowed_views = _views_for_role(role)  # 服务端判定，绝不来自提示词
    for t in tables:
        if t not in allowed_views:
            raise SqlGuardError(
                f"角色 {role!r} 无权查询表 {t!r}（{BY_VIEW[t].doctype}）; "
                f"其范围: {sorted(allowed_views)}"
            )
    return GuardedSQL(sql=s, tables=tables, role=role, limit=limit)
