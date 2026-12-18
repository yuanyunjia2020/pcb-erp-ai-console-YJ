"""把 ERPNext 只读数据同步成本地 SQLite 副本，并打印逐表对账结果。

用法：
  python scripts/sync_replica.py                # 同步到 data/replica.db
  python scripts/sync_replica.py --check        # 只检查已有副本的一致性，不重新同步
退出码：0 全部一致；2 存在不一致；1 连接/同步异常。
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from erp_ai.erpnext_adapter import FrappeRestAdapter  # noqa: E402
from sandbox.replica import Replica  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="仅检查已有副本")
    ap.add_argument("--db", default=None)
    args = ap.parse_args()
    db = args.db or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "replica.db"
    )
    rep = Replica(db)
    if args.check:
        if not rep.exists():
            print("[FAIL] 副本不存在，请先执行同步")
            return 2
        log = rep.last_sync()
    else:
        erp = FrappeRestAdapter()
        print(f"ERP: {erp.base_url}  |  凭据: {'token' if erp._token else 'session'}")
        records = rep.sync(erp)
        log = [{
            "doctype": r.doctype, "view": r.view, "erp_count": r.erp_count,
            "replica_count": r.replica_count, "consistent": int(r.consistent),
            "synced_at": r.synced_at,
        } for r in records]
    print(f"\n{'DocType':<22}{'视图':<22}{'ERP':>6}{'副本':>7}  一致")
    print("-" * 66)
    bad = [r for r in log if not r["consistent"]]
    for r in log:
        print(f"{r['doctype']:<22}{r['view']:<22}{r['erp_count']:>6}"
              f"{r['replica_count']:>7}  {'OK' if r['consistent'] else 'FAIL'}")
    print("-" * 66)
    print(f"合计 {len(log)} 张表，一致 {len(log)-len(bad)}，不一致 {len(bad)}")
    if bad:
        for r in bad:
            print(f"  [FAIL] {r['doctype']}: ERP={r['erp_count']} 副本={r['replica_count']}")
        return 2
    print("[OK] 接口计数 == 查询引擎计数")
    return 0


if __name__ == "__main__":
    sys.exit(main())
