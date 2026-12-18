"""App Token → 角色解析：身份与数据范围判定只在服务端。

设计理由（SOUL.md 边界）：客户端只能提供 token，不能自报 role；
role 由本模块解析后传给 sql_guard / 编排层，绝不写进提示词或画布。
"""
from __future__ import annotations

import os
from fastapi import Header, HTTPException

from erp_ai.guard import ROLE_SCOPE

DEFAULT_TOKENS = "demo-manager:Manager,demo-sales:Sales,demo-quality:Quality,demo-prod:Production"


def token_map() -> dict[str, str]:
    raw = os.getenv("APP_TOKENS", DEFAULT_TOKENS)
    out: dict[str, str] = {}
    for item in raw.split(","):
        item = item.strip()
        if not item or ":" not in item:
            continue
        tok, role = item.split(":", 1)
        if role in ROLE_SCOPE:
            out[tok.strip()] = role.strip()
    return out


def resolve_role(token: str | None) -> str | None:
    if not token:
        return None
    return token_map().get(token)


def require_role(x_app_token: str | None = Header(default=None, alias="X-App-Token")) -> str:
    if not x_app_token:
        raise HTTPException(status_code=401, detail="缺少 X-App-Token（服务端鉴权）")
    role = resolve_role(x_app_token)
    if role is None:
        raise HTTPException(status_code=403, detail="无效的 X-App-Token")
    return role


def role_scopes() -> dict[str, list[str]]:
    return {r: sorted(s) for r, s in ROLE_SCOPE.items()}
