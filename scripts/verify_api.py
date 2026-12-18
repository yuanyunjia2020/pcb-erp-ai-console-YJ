"""HTTP 端到端验收：401/403/422/200 全覆盖 + 正面证据 + 越权对照组。

用法（先起服务）：
  uvicorn application.main:app --host 127.0.0.1 --port 8787
  python scripts/verify_api.py
退出码 0 表示全部通过；非 0 打印逐条失败原因。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8787"
MGR, SALES, BAD = "demo-manager", "demo-sales", "invalid-token"


def call(method: str, path: str, token: str | None = None,
         body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    url = BASE + urllib.parse.quote(path, safe="/?&=%:,&")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-App-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw.strip().startswith(("{", "[")) else {"raw": raw[:200]})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:200]}


# (名称, method, path, token, body, 期望状态, 附加校验函数)
CASES: list[tuple] = [
    ("健康检查无需认证", "GET", "/api/health", None, None, 200,
     lambda r: r.get("status") == "ok"),
    ("无 token 应 401", "GET", "/api/capabilities", None, None, 401, None),
    ("无效 token 应 403", "GET", "/api/capabilities", BAD, None, 403, None),
    ("能力清单", "GET", "/api/capabilities", MGR, None, 200,
     lambda r: r.get("qa_cases", 0) >= 20 and r.get("reports")),
    ("缺少必填字段应 422", "POST", "/api/ask", MGR, {}, 422, None),
    ("空问题应 422", "POST", "/api/ask", MGR, {"question": ""}, 422, None),
    ("问数·正面证据", "POST", "/api/ask", MGR, {"question": "查一下逾期订单"}, 200,
     lambda r: r.get("row_count", 0) > 0 and r.get("sources") and r.get("sql", "").upper().startswith("SELECT")),
    ("越权应 403 且带原因", "POST", "/api/ask", SALES, {"question": "工单状态统计"}, 403,
     lambda r: "detail" in r and r.get("type") == "data_scope_denied"),
    ("对照组·销售可读订单", "POST", "/api/ask", SALES, {"question": "订单状态分布"}, 200,
     lambda r: r.get("row_count", 0) >= 1),
    ("报告·来源与等级可视", "GET", "/api/reports/delivery_risk", MGR, None, 200,
     lambda r: len(r.get("sections", [])) >= 3 and r.get("sources")),
    ("未知报告类型应 422", "GET", "/api/reports/not_exist", MGR, None, 422, None),
    ("Agent·报告路由", "POST", "/api/agent/chat", MGR,
     {"message": "出一份异常归因报告"}, 200,
     lambda r: r.get("intent") == "report" and len(r.get("trace", [])) == 2),
    ("Agent·空消息应 422", "POST", "/api/agent/chat", MGR, {"message": ""}, 422, None),
    ("知识检索", "GET", "/api/knowledge/search?q=开路短路缺陷", MGR, None, 200,
     lambda r: len(r.get("hits", [])) > 0),
    ("对账一致", "GET", "/api/sync/check", MGR, None, 200,
     lambda r: r.get("consistent") is True and r.get("tables", 0) >= 10),
    ("草稿创建", "POST", "/api/drafts", MGR,
     {"doctype": "Work Order", "name": "MFG-WO-2026-00009",
      "patch": {"status": "Completed"}, "reason": "端到端演示"}, 201,
     lambda r: r.get("status") == "pending"),
    ("草稿·职责分离应 422", "POST", "/api/drafts/{DRAFT_ID}/approve", MGR,
     {"actor": "Manager"}, 422, None),
    ("草稿·审批通过", "POST", "/api/drafts/{DRAFT_ID}/approve", MGR,
     {"actor": "reviewer"}, 200, lambda r: r.get("status") == "approved"),
    ("写回默认被拒 403", "POST", "/api/drafts/{DRAFT_ID}/apply", MGR,
     {"actor": "reviewer"}, 403, lambda r: "detail" in r),
    ("草稿审计可回查", "GET", "/api/drafts", MGR, None, 200,
     lambda r: r.get("drafts") and r["drafts"][0]["audit"]),
    ("前端页面可达", "GET", "/", None, None, 200, None),
]


def main() -> int:
    print(f"目标: {BASE}\n" + "=" * 78)
    failed = []
    draft_id = "DR-AFT-0001"
    for name, method, path, token, body, expected, check in CASES:
        path = path.replace("{DRAFT_ID}", draft_id)
        try:
            status, resp = call(method, path, token, body)
        except Exception as exc:
            status, resp = -1, {"error": f"{type(exc).__name__}: {exc}"}
        if name == "草稿创建" and isinstance(resp, dict) and resp.get("draft_id"):
            draft_id = resp["draft_id"]  # 幂等：后续用例跟随本轮实际草稿
        ok = status == expected and (check is None or check(resp))
        detail = ""
        if not ok:
            detail = f"  got={status} body={json.dumps(resp, ensure_ascii=False)[:220]}"
            failed.append((name, expected, status, resp))
        print(f"  [{'OK' if ok else 'FAIL'}] {name:<28} expect={expected}{detail}")
    print("=" * 78)
    print(f"合计 {len(CASES)} 条，通过 {len(CASES)-len(failed)}，失败 {len(failed)}")
    if failed:
        return 1
    print("[OK] HTTP 端到端验收全部通过（401/403/422/200 覆盖 + 越权对照组 + 正面证据）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
