"""草稿 → 人工审批 → 审计日志 → 受控写回的状态机。

设计理由：阶段四的写回一律「生成草稿 → 人工确认 → 审计」，
绝不让 Agent 直接落库。审计是 append-only 的本地文件，可回查每一步。
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from .writable_port import WritableErpPort, WriteBackDisabled

DEFAULT_STORE = os.getenv("ERP_AI_DRAFT_STORE", "./data/drafts.json")
VALID_STATUS = ("pending", "approved", "rejected", "applied")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Draft:
    draft_id: str
    doctype: str
    name: str
    patch: dict[str, Any]
    reason: str
    created_by: str
    created_at: str
    status: str = "pending"
    approved_by: str = ""
    approved_at: str = ""
    applied_at: str = ""
    apply_result: str = ""
    audit: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DraftStore:
    def __init__(self, path: str = DEFAULT_STORE):
        self.path = path
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        if not os.path.exists(path):
            self._save([])

    def _load(self) -> list[dict[str, Any]]:
        with open(self.path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, rows: list[dict[str, Any]]) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)

    @staticmethod
    def _audit(action: str, actor: str, detail: str = "") -> dict[str, Any]:
        return {"at": _now(), "action": action, "actor": actor, "detail": detail}

    def create(self, doctype: str, name: str, patch: dict[str, Any],
               reason: str, actor: str) -> Draft:
        with self._lock:
            rows = self._load()
            did = f"DR-AFT-{len(rows) + 1:04d}"
            d = Draft(did, doctype, name, patch, reason, actor, _now())
            d.audit.append(self._audit("create", actor, f"{doctype}/{name} patch={patch}"))
            rows.append(d.to_dict())
            self._save(rows)
            return d

    def get(self, draft_id: str) -> Draft | None:
        for r in self._load():
            if r["draft_id"] == draft_id:
                return Draft(**r)
        return None

    def list(self) -> list[Draft]:
        return [Draft(**r) for r in self._load()]

    def _update(self, d: Draft) -> None:
        rows = self._load()
        for i, r in enumerate(rows):
            if r["draft_id"] == d.draft_id:
                rows[i] = d.to_dict()
                break
        self._save(rows)

    def approve(self, draft_id: str, actor: str) -> Draft:
        with self._lock:
            d = self.get(draft_id)
            if d is None:
                raise KeyError(f"草稿不存在: {draft_id}")
            if d.status != "pending":
                raise ValueError(f"仅 pending 可审批，当前 {d.status}")
            if actor == d.created_by:
                raise ValueError("审批人不得与创建人相同（职责分离）")
            d.status, d.approved_by, d.approved_at = "approved", actor, _now()
            d.audit.append(self._audit("approve", actor))
            self._update(d)
            return d

    def reject(self, draft_id: str, actor: str, reason: str = "") -> Draft:
        with self._lock:
            d = self.get(draft_id)
            if d is None:
                raise KeyError(f"草稿不存在: {draft_id}")
            if d.status != "pending":
                raise ValueError(f"仅 pending 可驳回，当前 {d.status}")
            d.status = "rejected"
            d.audit.append(self._audit("reject", actor, reason))
            self._update(d)
            return d

    def apply(self, draft_id: str, actor: str, writable: WritableErpPort) -> Draft:
        """仅 approved 且写回开关开启时执行；默认会抛 WriteBackDisabled。"""
        with self._lock:
            d = self.get(draft_id)
            if d is None:
                raise KeyError(f"草稿不存在: {draft_id}")
            if d.status == "applied":
                return d  # 幂等
            if d.status != "approved":
                raise WriteBackDisabled(f"草稿未审批（{d.status}），禁止写回")
            try:
                res = writable.apply_change(d.doctype, d.name, d.patch)
                d.status, d.applied_at = "applied", _now()
                d.apply_result = f"ERP {res.get('status')} OK"
                d.audit.append(self._audit("apply", actor, d.apply_result))
            except (WriteBackDisabled, RuntimeError) as exc:
                # 失败如实记录，不改成 applied
                d.apply_result = f"BLOCKED: {exc}"
                d.audit.append(self._audit("apply_blocked", actor, str(exc)))
                self._update(d)
                raise
            self._update(d)
            return d
