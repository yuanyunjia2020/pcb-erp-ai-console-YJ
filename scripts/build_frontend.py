"""从中台 API 抓取真实数据快照，注入 template.html 生成自包含的 frontend/index.html。

用法（先起服务）：python scripts/build_frontend.py
生成的 index.html 可离线打开：LIVE 时实时调 API，DEMO 时用内嵌真实快照渲染。
"""
from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "http://127.0.0.1:8787"
TOKEN = "demo-manager"
SALES = "demo-sales"

ASK_QUESTIONS = [
    "查一下逾期订单", "客户销售额排行", "工单状态统计",
    "有哪些交期倒挂的异常工单", "质检不良记录", "缺陷代码分布",
    "BOM 层叠结构", "钻孔蚀刻阻焊工序链", "物料单价报价", "良率概览",
]
REPORT_KINDS = ["delivery_risk", "quality_yield", "cost", "wip", "anomaly"]
KN_QUERIES = ["开路短路缺陷 4M1E 归因", "PCB 工序链", "层叠结构", "8D FMEA 方法论"]
CHAT_MSGS = ["出一份异常归因报告", "查一下逾期订单", "孔偏缺陷为什么发生", "你能做什么"]


def get(path: str, token: str = TOKEN) -> dict:
    req = urllib.request.Request(BASE + urllib.parse.quote(path, safe="/?&=%:,&"),
                                 headers={"X-App-Token": token})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


def post(path: str, body: dict, token: str = TOKEN) -> dict:
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST", headers={"Content-Type": "application/json", "X-App-Token": token})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


def denied_sample() -> dict:
    req = urllib.request.Request(
        BASE + "/api/ask", data=json.dumps({"question": "工单状态统计"}).encode(),
        method="POST", headers={"Content-Type": "application/json", "X-App-Token": SALES})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode())


def main() -> int:
    snap: dict = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    snap["health"] = get("/api/health", "")
    snap["capabilities"] = get("/api/capabilities")
    snap["sync"] = get("/api/sync/check")
    snap["sync"]["log"] = [
        {"doctype": r[0], "view": r[1], "erp_count": r[2],
         "replica_count": r[3], "consistent": bool(r[4])}
        for r in sqlite3.connect(os.path.join(ROOT, "data", "replica.db")).execute(
            "SELECT doctype,view,erp_count,replica_count,consistent "
            "FROM _sync_log ORDER BY rowid DESC LIMIT 10"
        ).fetchall()
    ]
    snap["ask"] = {q: post("/api/ask", {"question": q}) for q in ASK_QUESTIONS}
    snap["ask_denied"] = denied_sample()
    snap["reports"] = {k: get("/api/reports/" + k) for k in REPORT_KINDS}
    snap["knowledge"] = {
        q: get("/api/knowledge/search?q=" + urllib.parse.quote(q, safe=""))["hits"]
        for q in KN_QUERIES
    }
    snap["chat"] = {m: post("/api/agent/chat", {"message": m}) for m in CHAT_MSGS}
    snap["drafts"] = get("/api/drafts")["drafts"]

    tpl = os.path.join(ROOT, "frontend", "template.html")
    with open(tpl, "r", encoding="utf-8") as f:
        html = f.read()
    out = html.replace("__SNAPSHOT_JSON__", json.dumps(snap, ensure_ascii=False))
    dst = os.path.join(ROOT, "frontend", "index.html")
    with open(dst, "w", encoding="utf-8") as f:
        f.write(out)
    size = os.path.getsize(dst)
    print(f"[OK] 生成 {dst} ({size:,} 字节)")
    print(f"  快照: {len(snap['ask'])} 问数 / {len(snap['reports'])} 报告 / "
          f"{len(snap['knowledge'])} 知识 / {len(snap['chat'])} 对话 / "
          f"{len(snap['drafts'])} 草稿 / {len(snap['sync']['log'])} 对账行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
