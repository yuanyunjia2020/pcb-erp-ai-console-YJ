"""M8 受控写回验收：状态机、职责分离、默认不落 ERP、审计可回查。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from erp_ai.draft_approval import DraftStore  # noqa: E402
from erp_ai.writable_port import FrappeWritableAdapter, WriteBackDisabled  # noqa: E402


class FakeWritable:
    """只记录调用，不接触任何 ERP。"""
    def __init__(self):
        self.calls = []

    def apply_change(self, doctype, name, patch):
        self.calls.append((doctype, name, patch))
        return {"status": 200, "data": {"name": name}}


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = DraftStore(os.path.join(self.tmp.name, "drafts.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_default_writeback_disabled(self):
        w = FrappeWritableAdapter(allow=False)
        self.assertFalse(w.allow)
        with self.assertRaises(WriteBackDisabled):
            w.apply_change("Work Order", "MFG-WO-2026-00009", {"status": "Completed"})

    def test_02_field_whitelist(self):
        w = FrappeWritableAdapter(allow=True, api_key="k", api_secret="s")
        with self.assertRaises(WriteBackDisabled) as ctx:
            w.apply_change("Sales Order", "SAL-ORD-2026-00001", {"grand_total": 1})
        self.assertIn("写回白名单", str(ctx.exception))

    def test_03_state_machine_and_separation_of_duties(self):
        d = self.store.create("Work Order", "MFG-WO-2026-00009",
                              {"status": "Completed"}, "演示用", "Manager")
        self.assertEqual("pending", d.status)
        with self.assertRaises(ValueError):
            self.store.approve(d.draft_id, "Manager")  # 同人审批被拒
        a = self.store.approve(d.draft_id, "reviewer")
        self.assertEqual("approved", a.status)
        self.assertEqual(2, len(a.audit))
        with self.assertRaises(WriteBackDisabled):
            self.store.apply(d.draft_id, "reviewer", FrappeWritableAdapter(allow=False))
        blocked = self.store.get(d.draft_id)
        self.assertEqual("approved", blocked.status, "失败不得标记为 applied")
        self.assertTrue(any(x["action"] == "apply_blocked" for x in blocked.audit))

    def test_04_apply_with_fake_writable_is_idempotent(self):
        d = self.store.create("Work Order", "X", {"remarks": "ok"}, "r", "Manager")
        self.store.approve(d.draft_id, "reviewer")
        w = FakeWritable()
        r = self.store.apply(d.draft_id, "reviewer", w)
        self.assertEqual("applied", r.status)
        self.assertEqual(1, len(w.calls))
        r2 = self.store.apply(d.draft_id, "reviewer", w)
        self.assertEqual("applied", r2.status)
        self.assertEqual(1, len(w.calls), "幂等：不得重复写回")
        acts = [x["action"] for x in r2.audit]
        self.assertIn("create", acts)
        self.assertIn("approve", acts)
        self.assertIn("apply", acts)

    def test_05_reject_path(self):
        d = self.store.create("Item", "X", {"description": "x"}, "r", "Manager")
        r = self.store.reject(d.draft_id, "reviewer", "证据不足")
        self.assertEqual("rejected", r.status)
        self.assertEqual("证据不足", r.audit[-1]["detail"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
