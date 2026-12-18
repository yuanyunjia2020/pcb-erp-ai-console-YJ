"""FastAPI 服务：受控端点 + 明确错误语义（401/403/422 都带响应体）。

启动：
  uvicorn application.main:app --host 127.0.0.1 --port 8787
文档：http://127.0.0.1:8787/docs
"""
from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from erp_ai.draft_approval import DraftStore
from erp_ai.writable_port import WriteBackDisabled
from sandbox.sql_guard import SqlGuardError

from .auth import require_role, role_scopes
from .service import Service, build_service

app = FastAPI(
    title="PCB/PCBA ERP AI 中台",
    version="1.0.0",
    description="对接存量 ERPNext 的只读 AI 中台：NL2SQL 沙箱 / 智能报告 / 自研 Agent 编排 / 受控写回",
)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

_svc: Service | None = None


def svc() -> Service:
    global _svc
    if _svc is None:
        _svc = build_service()
    return _svc


@app.exception_handler(SqlGuardError)
async def _guard_exc(request: Request, exc: SqlGuardError):
    # 403 是业务结果，不是故障；带原因流到下游解释
    return JSONResponse(status_code=403, content={"detail": str(exc), "type": "data_scope_denied"})


@app.exception_handler(WriteBackDisabled)
async def _write_exc(request: Request, exc: WriteBackDisabled):
    return JSONResponse(status_code=403, content={"detail": str(exc), "type": "writeback_disabled"})


@app.exception_handler(KeyError)
async def _key_exc(request: Request, exc: KeyError):
    return JSONResponse(status_code=422, content={"detail": str(exc), "type": "invalid_argument"})


@app.exception_handler(ValueError)
async def _val_exc(request: Request, exc: ValueError):
    return JSONResponse(status_code=422, content={"detail": str(exc), "type": "invalid_state"})


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=300)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)


class DraftIn(BaseModel):
    doctype: str = Field(min_length=1)
    name: str = Field(min_length=1)
    patch: dict[str, Any]
    reason: str = ""


class ApproveIn(BaseModel):
    actor: str = "reviewer"
    reason: str = ""


@app.get("/api/health")
def health():
    return svc().health()


@app.get("/api/capabilities")
def capabilities(role: str = Depends(require_role)):
    return svc().capabilities(role)


@app.get("/api/roles")
def roles(role: str = Depends(require_role)):
    return {"current": role, "scopes": role_scopes()}


@app.post("/api/ask")
def ask(body: AskIn, role: str = Depends(require_role)):
    return svc().engine.ask(body.question, role).to_dict()


@app.get("/api/reports")
def report_list(role: str = Depends(require_role)):
    return {"reports": svc().generator.kinds(), "role": role}


@app.get("/api/reports/{kind}")
def report(kind: str, role: str = Depends(require_role)):
    return svc().generator.generate(kind, role).to_dict()


@app.post("/api/agent/chat")
def chat(body: ChatIn, role: str = Depends(require_role)):
    return svc().orchestrator.chat(body.message, role).to_dict()


@app.get("/api/agent/llm/status")
def llm_status(role: str = Depends(require_role)):
    """LLM 接入真实探测：打一次最小请求，返回上游原始错误类型/原因。

    非 2xx 不是故障而是业务结果（欠费 Arrearage / 参数错误等），
    一律带响应体流到下游解释，不用兜底话术吞掉。
    """
    return {"role": role, "config": svc().llm_status(), "probe": svc().llm.probe()}


@app.get("/api/knowledge/search")
def knowledge(q: str, top_k: int = 3, role: str = Depends(require_role)):
    return {"hits": [h.to_dict() for h in svc().retriever.search(q, min(top_k, 10))], "role": role}


@app.get("/api/sync/check")
def sync_check(role: str = Depends(require_role)):
    log = svc().replica.last_sync()
    bad = [r for r in log if not r["consistent"]]
    return {"tables": len(log), "consistent": not bad, "inconsistent": bad,
            "synced_at": svc().replica.synced_at()}


# ---- M8 受控写回：草稿 → 审批 → 审计 ----
@app.get("/api/drafts")
def drafts(role: str = Depends(require_role)):
    return {"drafts": [d.to_dict() for d in svc().drafts.list()],
            "writeback_enabled": svc().writable.allow}


@app.post("/api/drafts", status_code=201)
def create_draft(body: DraftIn, role: str = Depends(require_role)):
    d = svc().drafts.create(body.doctype, body.name, body.patch, body.reason, role)
    return d.to_dict()


@app.post("/api/drafts/{draft_id}/approve")
def approve_draft(draft_id: str, body: ApproveIn, role: str = Depends(require_role)):
    return svc().drafts.approve(draft_id, body.actor).to_dict()


@app.post("/api/drafts/{draft_id}/reject")
def reject_draft(draft_id: str, body: ApproveIn, role: str = Depends(require_role)):
    return svc().drafts.reject(draft_id, body.actor, body.reason).to_dict()


@app.post("/api/drafts/{draft_id}/apply")
def apply_draft(draft_id: str, body: ApproveIn, role: str = Depends(require_role)):
    return svc().drafts.apply(draft_id, body.actor, svc().writable).to_dict()


@app.get("/", include_in_schema=False)
def index():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "frontend", "index.html")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="前端尚未构建")
    return FileResponse(path)
