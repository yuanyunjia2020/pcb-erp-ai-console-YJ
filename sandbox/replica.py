"""本地 SQLite 只读副本：ErpPort（Frappe REST）→ 派生的只读查询库。

设计理由（B+ 关键取舍）：
1. 不改动 ERP 容器、不直连 MariaDB 生产库 —— 数据经标准 REST 只读拉取；
2. 让「接口计数 == 查询引擎计数」成为可真实变红的交叉核对，而不是口号；
3. 真 SQL 可单测、可审计、离线可复现；LLM/前端只碰副本，不碰 ERP 凭据。

副本是派生物，可随时由 sync() 全量重建；删除副本不影响 ERP 任何数据。
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from erp_ai.erp_port import ErpPort

from .schema_registry import TABLES, TableSpec

DEFAULT_DB = os.getenv("ERP_AI_DB", "./data/replica.db")


@dataclass(frozen=True)
class SyncRecord:
    doctype: str
    view: str
    erp_count: int
    replica_count: int
    consistent: bool
    synced_at: str


class Replica:
    """同步（写侧，仅内部使用）与只读查询（对外）。"""

    def __init__(self, db_path: str = DEFAULT_DB):
        self.db_path = db_path

    # ---------- 写侧：仅 sync() 使用 ----------
    def sync(self, erp: ErpPort, limit: int = 500) -> list[SyncRecord]:
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        con = sqlite3.connect(self.db_path)
        try:
            con.execute("""CREATE TABLE IF NOT EXISTS _sync_log (
                doctype TEXT, view TEXT, erp_count INTEGER, replica_count INTEGER,
                consistent INTEGER, synced_at TEXT)""")
            records: list[SyncRecord] = []
            for spec in TABLES.values():
                cols = list(spec.columns)
                coldef = ", ".join(f'"{c}" {spec.fields[c][1]}' for c in cols)
                con.execute(f'CREATE TABLE IF NOT EXISTS "{spec.view}" ({coldef})')
                con.execute(f'DELETE FROM "{spec.view}"')
                rows = erp.list_doctype(spec.doctype, cols, limit=limit)
                placeholders = ",".join("?" for _ in cols)
                con.executemany(
                    f'INSERT INTO "{spec.view}" ({",".join(chr(34)+c+chr(34) for c in cols)}) '
                    f"VALUES ({placeholders})",
                    [tuple(_norm(r.get(c)) for c in cols) for r in rows],
                )
                erp_count = erp.get_count(spec.doctype)
                replica_count = con.execute(
                    f'SELECT COUNT(*) FROM "{spec.view}"'
                ).fetchone()[0]
                rec = SyncRecord(
                    spec.doctype, spec.view, erp_count, replica_count,
                    erp_count == replica_count,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
                con.execute(
                    "INSERT INTO _sync_log VALUES (?,?,?,?,?,?)",
                    (rec.doctype, rec.view, rec.erp_count, rec.replica_count,
                     int(rec.consistent), rec.synced_at),
                )
                records.append(rec)
            con.commit()
            return records
        finally:
            con.close()

    # ---------- 读侧：只读连接 ----------
    def _readonly_conn(self) -> sqlite3.Connection:
        # mode=ro 保证即便 SQL 被绕过也写不进磁盘
        con = sqlite3.connect(f"file:{os.path.abspath(self.db_path)}?mode=ro", uri=True)
        con.execute("PRAGMA query_only = ON")
        con.row_factory = sqlite3.Row
        return con

    def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        con = self._readonly_conn()
        try:
            cur = con.execute(sql, params or {})
            return [dict(r) for r in cur.fetchall()]
        finally:
            con.close()

    def count(self, view: str) -> int:
        return self.query(f'SELECT COUNT(*) AS n FROM "{view}"')[0]["n"]

    def last_sync(self) -> list[dict[str, Any]]:
        return self.query(
            "SELECT doctype, view, erp_count, replica_count, consistent, synced_at "
            "FROM _sync_log ORDER BY rowid DESC LIMIT (SELECT COUNT(*) FROM _sync_log)"
        )

    def synced_at(self) -> str | None:
        rows = self.query("SELECT synced_at FROM _sync_log ORDER BY rowid DESC LIMIT 1")
        return rows[0]["synced_at"] if rows else None

    def exists(self) -> bool:
        return os.path.exists(self.db_path)


def _norm(v: Any) -> Any:
    """Frappe 返回的 dict/list/中文/None 统一压成 SQLite 标量。"""
    if v is None or isinstance(v, (str, int, float)):
        return v
    return str(v)


def table_columns(spec: TableSpec) -> list[str]:
    return list(spec.columns)
