"""M8 受控写端口：与只读 ErpPort 完全隔离，不污染阶段一至三的只读路径。

设计理由：只读优先是接口层硬约束，写能力必须单独定义、单独开关、
字段白名单、且强制走「草稿 → 人工审批 → 审计日志」。
默认 ERP_AI_ALLOW_WRITEBACK=false，任何写回都不落到 ERP。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from typing import Any

from .whitelist import READABLE_DOCTYPES

# 允许被写回的字段（最小权限；禁止金额、客户、单据号等主数据）
WRITABLE_FIELDS = frozenset({"status", "remarks", "description"})


class WriteBackDisabled(PermissionError):
    """写回总开关关闭或草稿未审批。"""


class WritableErpPort(ABC):
    @abstractmethod
    def apply_change(self, doctype: str, name: str, patch: dict[str, Any]) -> dict[str, Any]:
        """把已审批的变更写回 ERP，返回 ERP 响应。"""


class FrappeWritableAdapter(WritableErpPort):
    def __init__(self, allow: bool | None = None, base_url: str | None = None,
                 api_key: str | None = None, api_secret: str | None = None):
        self.allow = allow if allow is not None else (
            os.getenv("ERP_AI_ALLOW_WRITEBACK", "false").lower() in ("1", "true", "yes")
        )
        self.base_url = (base_url or os.getenv("ERP_BASE_URL", "http://localhost:8080")).rstrip("/")
        self.api_key = api_key or os.getenv("ERP_API_KEY")
        self.api_secret = api_secret or os.getenv("ERP_API_SECRET")

    def apply_change(self, doctype: str, name: str, patch: dict[str, Any]) -> dict[str, Any]:
        if not self.allow:
            raise WriteBackDisabled(
                "写回总开关 ERP_AI_ALLOW_WRITEBACK=false；草稿仅生成与审批，不落到 ERP"
            )
        if doctype not in READABLE_DOCTYPES:
            raise WriteBackDisabled(f"DocType 不在只读白名单，禁止写回: {doctype}")
        bad = set(patch) - WRITABLE_FIELDS
        if bad:
            raise WriteBackDisabled(f"字段不在写回白名单: {sorted(bad)}; 允许: {sorted(WRITABLE_FIELDS)}")
        if not (self.api_key and self.api_secret):
            raise WriteBackDisabled("写回要求 API Key 凭据，未配置")
        path = f"/api/resource/{urllib.parse.quote(doctype)}/{urllib.parse.quote(name)}"
        req = urllib.request.Request(
            f"{self.base_url}{path}", data=json.dumps(patch).encode("utf-8"), method="PUT",
            headers={"Content-Type": "application/json", "Accept": "application/json",
                     "Authorization": f"token {self.api_key}:{self.api_secret}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return {"status": resp.status, "data": json.loads(resp.read().decode())}
        except urllib.error.HTTPError as exc:
            # 非 2xx 带响应体抛错，不用兜底话术
            raise RuntimeError(f"ERP {exc.code} @ {path}: {exc.read().decode('utf-8', 'replace')[:400]}")
