"""ERPNext / Frappe v16 只读适配器（ErpPort 的一个可替换实现）。

对接路径（Frappe 标准 REST，无需改造 ERP）：
    GET  /api/method/ping
    GET  /api/method/frappe.client.get_count?doctype=X
    GET  /api/resource/{DocType}?fields=[...]&limit_page_length=N
    POST /api/method/login   （仅认证，不写业务数据）

凭据只从环境变量读取，不硬编码：
    ERP_BASE_URL (默认 http://localhost:8080)
    ERP_USER / ERP_PASSWORD (本地演示默认 Administrator / admin)
    ERP_API_KEY / ERP_API_SECRET (可选，优先于账号密码，token 方式)

设计理由：失败要如实、要给原因 —— 非 2xx 一律携带响应体抛出 ErpError，
绝不用"服务暂时不可用"兜底话术掩盖 403 / 422 这类业务结果。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from typing import Any

from .erp_port import ErpPort
from .whitelist import assert_readonly, assert_readonly_request


class ErpError(RuntimeError):
    """携带 HTTP 状态码与响应体的 ERP 错误。"""

    def __init__(self, status: int, url: str, body: str):
        super().__init__(f"ERP {status} @ {url}: {body[:600]}")
        self.status = status
        self.url = url
        self.body = body


class FrappeRestAdapter(ErpPort):
    def __init__(
        self,
        base_url: str | None = None,
        user: str | None = None,
        password: str | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
    ):
        self.base_url = (base_url or os.getenv("ERP_BASE_URL", "http://localhost:8080")).rstrip("/")
        self.user = user or os.getenv("ERP_USER", "Administrator")
        self.password = password or os.getenv("ERP_PASSWORD", "admin")
        self.api_key = api_key or os.getenv("ERP_API_KEY")
        self.api_secret = api_secret or os.getenv("ERP_API_SECRET")
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )
        self._token = f"token {self.api_key}:{self.api_secret}" if (self.api_key and self.api_secret) else None
        if not self._token:
            self._login()

    def _request(self, path: str, method: str = "GET", payload: Any = None) -> dict[str, Any]:
        assert_readonly_request(method, path)
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self._token:
            req.add_header("Authorization", self._token)
        try:
            with self._opener.open(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ErpError(exc.code, url, exc.read().decode("utf-8", "replace")) from exc

    def _login(self) -> None:
        body = self._request(
            "/api/method/login", "POST", {"usr": self.user, "pwd": self.password}
        )
        if body.get("message") != "Logged In":
            raise ErpError(
                200, f"{self.base_url}/api/method/login", json.dumps(body, ensure_ascii=False)
            )

    def ping(self) -> dict[str, Any]:
        return self._request("/api/method/ping")

    def get_count(self, doctype: str) -> int:
        assert_readonly(doctype)
        qs = urllib.parse.urlencode({"doctype": doctype})
        return int(self._request(f"/api/method/frappe.client.get_count?{qs}")["message"])

    def list_doctype(
        self, doctype: str, fields: list[str], limit: int = 20
    ) -> list[dict[str, Any]]:
        assert_readonly(doctype)
        qs = urllib.parse.urlencode({
            "fields": json.dumps(fields),
            "limit_page_length": limit,
        })
        path = f"/api/resource/{urllib.parse.quote(doctype)}?{qs}"
        return self._request(path)["data"]
