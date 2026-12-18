#!/usr/bin/env python
"""LLM 接入端到端取证：ERP 数据 → LLM 编译 → 守卫 → 副本 → Agent 叙述。

运行（先加载 .env）：
  set -a; . ./.env; set +a
  python scripts/verify_llm.py

设计理由：每一条都打印可回查的正面证据（真实单据号、行数、SQL、上游错误类型），
欠费/越权等结果如实打印而不吞掉。不依赖中台服务，直接复用 build_service()。
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from application.service import build_service  # noqa: E402
from sandbox.sql_guard import SqlGuardError  # noqa: E402

LINE = "=" * 68


def show(title: str) -> None:
    print("\n" + LINE + "\n" + title + "\n" + LINE)


def main() -> int:
    svc = build_service()

    show("1) ERP 数据连接与副本对账")
    log = svc.replica.last_sync()
    bad = [r for r in log if not r["consistent"]]
    print(f"  副本表数: {len(log)}  行数合计: {sum(r['replica_count'] for r in log)}")
    print(f"  逐表一致: {not bad}  同步于: {svc.replica.synced_at()}")
    print(f"  health: {json.dumps(svc.health(), ensure_ascii=False)[:400]}")

    show("2) LLM 接入配置与真实探测")
    st = svc.llm_status()
    print(f"  {json.dumps(st, ensure_ascii=False)}")
    probe = svc.llm.probe()
    print(f"  probe: reachable={probe['reachable']} http={probe['http_status']} "
          f"type={probe['error_type']} sample={probe.get('sample', '')!r}")
    if not probe["reachable"]:
        print(f"  [如实记录] 上游错误: {probe['error_message'][:300]}")

    show("3) LLM 编译问数（产物仍须过 sql_guard.validate(sql, role)）")
    questions = ["查一下逾期订单", "工单状态统计", "金额最高的5张订单"]
    llm_ok = 0
    for q in questions:
        a = svc.engine.ask(q, "Manager")
        if a.intent == "llm" and not a.degraded:
            llm_ok += 1
        print(f"  Q: {q}")
        print(f"     intent={a.intent} E={a.evidence_level} rows={a.row_count} "
              f"degraded={a.degraded}")
        print(f"     sql: {a.sql[:190]}")
        if a.rows:
            print(f"     正面证据(首行): {json.dumps(a.rows[0], ensure_ascii=False)[:190]}")
        if a.degraded:
            print(f"     降级原因: {a.degraded_reason[:240]}")
    print(f"  LLM 编译成功 {llm_ok}/{len(questions)} 条")

    show("4) Agent 对话（LLM 叙述增强 + trace 可观测）")
    r = svc.orchestrator.chat("查一下逾期订单", "Manager", "verify-llm-1")
    print(f"  intent={r.intent} tool={r.tool} trace={[t['step'] for t in r.trace]}")
    print(f"  message: {r.message[:260]}")
    print(f"  llm: {json.dumps(r.llm, ensure_ascii=False)}")
    print(f"  data.sql: {str(r.data.get('sql'))[:170] if isinstance(r.data, dict) else ''}")

    show("5) 越权对照组（负面结论必须有对照）")
    try:
        svc.engine.ask("工单状态统计", "Sales")
        print("  [FAIL] Sales 竟能查 work_order，越权未被拦截")
        return 1
    except SqlGuardError as exc:
        print(f"  Sales 被服务端拦截: {str(exc)[:190]}")
    mgr = svc.engine.ask("工单状态统计", "Manager")
    print(f"  Manager 同问放行: rows={mgr.row_count}（对照组成立）")

    show("结论")
    ok = (not bad) and llm_ok > 0 and probe["reachable"]
    print(f"  ERP 副本对账一致={not bad}  LLM 可达={probe['reachable']}  "
          f"LLM 编译生效={llm_ok}/{len(questions)}")
    print(f"  编译器={type(svc.engine.compiler).__name__}  "
          f"模型={st['model']}  写回开关={svc.writable.allow}")
    print("  [OK] 全链路取证完成" if ok else "  [FAIL] 存在未达成项，见上方如实记录")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
