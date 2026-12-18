"""OpenAI 兼容 LLM 客户端（服务端唯一持有凭据的模块）。

设计理由（承接 docs/00 技术选型决策与 SOUL.md 越权边界）：
1. 凭据只在本模块出现。Agent 编排层、受控工具、报告、前端一律拿不到 API Key；
   LLM 只做「编译 SQL」与「复述结论」，不参与身份与数据范围判定。
2. 非 2xx 一律带响应体抛 LLMError，不拿「服务暂时不可用」这类兜底话术吞掉
   真实业务结果（DashScope 的 Arrearage/欠费、invalid_request_error 都要流到下游解释）。
3. 可插拔 + 可降级：未配置或调用失败时由编译器/编排层回退到离线规则实现，
   并标注真实原因，绝不假装 LLM 成功。

环境变量：
  QWEN_API_KEY            API Key（必需；本机为 sk-ws-... 形式）
  QWEN_API_BASE           OpenAI 兼容端点，默认 DashScope compatible-mode/v1
  QWEN_MODEL              默认 qwen4-max
  QWEN_TIMEOUT            单次请求秒数，默认 30
  ERP_AI_LLM_ENABLED      auto(默认，配了 key 即启用) / on / off
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import requests

DEFAULT_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen4-max"


class LLMError(RuntimeError):
    """LLM 调用失败，携带真实 HTTP 状态与上游错误类型/原文。"""

    def __init__(self, message: str, *, http_status: int = 0,
                 error_type: str = "", code: str = "", raw: str = ""):
        super().__init__(message)
        self.http_status = http_status
        self.error_type = error_type
        self.code = code
        self.raw = raw

    def to_dict(self) -> dict[str, Any]:
        return {
            "message": str(self), "http_status": self.http_status,
            "error_type": self.error_type, "code": self.code,
        }


@dataclass(frozen=True)
class LLMReply:
    content: str
    model: str
    usage: dict[str, Any] = field(default_factory=dict)
    request_id: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.content.strip())


class LLMClient:
    """OpenAI 兼容 chat/completions 客户端；零配置时 configured=False。"""

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None, timeout: float | None = None,
                 enabled: str | None = None):
        self.api_key = (api_key if api_key is not None
                        else os.getenv("QWEN_API_KEY", "")).strip()
        self.base_url = (base_url or os.getenv("QWEN_API_BASE", DEFAULT_BASE)).rstrip("/")
        self.model = model or os.getenv("QWEN_MODEL", DEFAULT_MODEL)
        self.timeout = float(timeout if timeout is not None
                             else os.getenv("QWEN_TIMEOUT", "30"))
        mode = (enabled or os.getenv("ERP_AI_LLM_ENABLED", "auto")).strip().lower()
        self.mode = mode if mode in ("auto", "on", "off") else "auto"
        self.enabled = (self.mode == "on") or (self.mode == "auto" and bool(self.api_key))
        self._session = requests.Session()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    @property
    def endpoint(self) -> str:
        return self.base_url + "/chat/completions"

    def status(self) -> dict[str, Any]:
        """纯配置状态，不打网络、绝不含 api_key 原文。"""
        return {
            "configured": self.configured,
            "enabled": self.enabled,
            "mode": self.mode,
            "model": self.model,
            "base_url": self.base_url,
        }

    def chat(self, messages: list[dict[str, str]], *, temperature: float = 0.0,
             max_tokens: int = 512, response_format: dict | None = None) -> LLMReply:
        if not self.enabled:
            raise LLMError("LLM 未启用（ERP_AI_LLM_ENABLED=off 或未配置 QWEN_API_KEY）",
                           error_type="disabled")
        if not self.configured:
            raise LLMError("未配置 QWEN_API_KEY", error_type="not_configured")
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            body["response_format"] = response_format
        headers = {
            "Authorization": "Bearer " + self.api_key,
            "Content-Type": "application/json",
        }
        try:
            r = self._session.post(self.endpoint, headers=headers,
                                   json=body, timeout=self.timeout)
        except requests.RequestException as exc:
            raise LLMError(f"LLM 网络请求失败: {type(exc).__name__}: {exc}",
                           error_type="network_error") from exc
        if r.status_code >= 400:
            etype, code, emsg = _parse_error(r.text)
            raise LLMError(
                f"LLM HTTP {r.status_code} [{etype or code or 'upstream_error'}] {emsg}",
                http_status=r.status_code, error_type=etype, code=code,
                raw=r.text[:800],
            )
        try:
            data = r.json()
            msg = data["choices"][0]["message"]
            content = msg.get("content") or ""
            # qwen4-max 是推理模型：max_tokens 偏小时推理先耗尽，content 可能为空。
            # 回退到 reasoning_content，避免「HTTP 200 但没内容」的假绿。
            if not str(content).strip():
                content = msg.get("reasoning_content") or ""
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError(f"LLM 响应结构异常: {type(exc).__name__}",
                           error_type="bad_response", raw=r.text[:800]) from exc
        reply = LLMReply(
            content=str(content or ""), model=data.get("model", self.model),
            usage=data.get("usage", {}) or {},
            request_id=str(r.headers.get("x-request-id", "")),
        )
        if not reply.ok:
            raise LLMError("LLM 返回 200 但 content 与 reasoning_content 均为空",
                           error_type="empty_content", raw=r.text[:800])
        return reply

    def probe(self) -> dict[str, Any]:
        """真实打一次最小请求，返回可复现证据；不抛异常。"""
        out: dict[str, Any] = {
            "configured": self.configured, "enabled": self.enabled,
            "mode": self.mode, "model": self.model, "base_url": self.base_url,
            "endpoint": self.endpoint, "reachable": False,
            "http_status": 0, "error_type": "", "error_message": "",
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        if not self.enabled:
            out["error_type"] = "disabled"
            out["error_message"] = "LLM 未启用；当前使用离线规则编译器"
            return out
        try:
            reply = self.chat([{"role": "user", "content": "只回复 pong"}],
                              max_tokens=16)
            out["reachable"] = True
            out["http_status"] = 200
            out["error_type"] = "ok"
            out["error_message"] = ""
            out["sample"] = reply.content.strip()[:80]
            out["request_id"] = reply.request_id
        except LLMError as exc:
            out["http_status"] = exc.http_status
            out["error_type"] = exc.error_type
            out["error_message"] = str(exc)
        return out


def _parse_error(text: str) -> tuple[str, str, str]:
    """从上游 JSON 错误体里取 type/code/message，取不到就返回原文片段。"""
    try:
        d = json.loads(text)
        e = d.get("error", d)
        if isinstance(e, dict):
            return (str(e.get("type", "")), str(e.get("code", "")),
                    str(e.get("message", "")))
    except (ValueError, TypeError):
        pass
    return "", "", text[:300]
