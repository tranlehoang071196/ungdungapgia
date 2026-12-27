"""Unit tests for Batch Scan Queue (core/batch_scan_queue.py + WebViewBridge integration)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
APP_DIR = ROOT_DIR / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.auto_matcher import MatchResult  # noqa: E402
from core.batch_scan_queue import BatchScanQueueManager, deserialize_match_results  # noqa: E402
from core.models import MainItemBlock  # noqa: E402
from web_ui.api import WebViewBridge  # noqa: E402


def _make_sample_result(name: str, code: str = "PL1.2", qty: float = 40.0, price: float = 6_000_000) -> MatchResult:
    blk = MainItemBlock(
        name=name,
        code=code,
        unit="m2",
        qty=qty,
        qty_expr=str(qty),
        price=price,
        base_price=price,
        section="II.a",
        he_so=1.1,
    )
    return MatchResult(
        raw_item={"ten_tai_san": name},
        block=blk,
        confidence=0.95,
        explanation="Khớp chuẩn",
        display_stt="1",
        display_name=name,
        display_unit="m2",
        display_qty=qty,
        display_qty_expr=str(qty),
        display_price=price,
        display_line_amount=blk.direct_amount,
        display_adjustment_amount=0.0,
        source_page=1,
    )


class TestBatchScanQueue(unittest.TestCase):
    def test_sequential_scan_and_checkpoint_recovery(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            f1 = tmp / "ho_nguyen_van_a.pdf"
            f2 = tmp / "ho_tran_thi_b.pdf"
            f1.write_bytes(b"%PDF-1.4 fake1")
            f2.write_bytes(b"%PDF-1.4 fake2")
            proj_file = tmp / "du_an_test.gpmb"
            ckpt_dir = tmp / "checkpoints"

            scanned_order = []

            def fake_scan(fp: Path, on_status, cancel_event):
                scanned_order.append(fp.name)
                on_status(f"Đang đọc {fp.name}")
                owner = "Nguyễn Văn A" if "nguyen" in fp.name else "Trần Thị B"
                return (
                    {"chu_ho": owner, "dia_chi": "Thôn 1, Thạch Lạc"},
                    [_make_sample_result(f"Nhà của {owner}")],
                    150,
                )

            mgr = BatchScanQueueManager(scan_fn=fake_scan, checkpoint_dir=ckpt_dir)
            mgr.set_project(proj_file)
            snap = mgr.add_files([str(f1), str(f2), str(f1)])  # duplicate ignored
            self.assertEqual(snap["added"], 2)
            self.assertEqual(snap["total"], 2)

            mgr.start()
            self.assertTrue(mgr.wait_until_idle(timeout=5.0))
            self.assertEqual(scanned_order, ["ho_nguyen_van_a.pdf", "ho_tran_thi_b.pdf"])

            done_snap = mgr.get_snapshot()
            self.assertEqual(done_snap["counts"]["ready"], 2)
            self.assertEqual(done_snap["total_usage_vnd"], 300)

            # Simulate interrupted scan on checkpoint reload
            ckpt_path = ckpt_dir / f"{mgr.compute_project_key(proj_file)}.json"
            self.assertTrue(ckpt_path.exists())
            raw = json.loads(ckpt_path.read_text(encoding="utf-8"))
            raw["items"][1]["status"] = "scanning"
            ckpt_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

            mgr2 = BatchScanQueueManager(scan_fn=fake_scan, checkpoint_dir=ckpt_dir)
            reloaded = mgr2.set_project(proj_file)
            self.assertEqual(reloaded["counts"]["ready"], 1)
            self.assertEqual(reloaded["counts"]["pending"], 1)

            # Verify MatchResult deserialization roundtrip
            first_item = mgr2.get_item(reloaded["items"][0]["item_id"])
            self.assertIsNotNone(first_item)
            restored = deserialize_match_results(first_item.results_data, 1.1)
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0].block.code, "PL1.2")

    def test_retry_failed_items(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            f1 = tmp / "ho_loi.pdf"
            f1.write_bytes(b"%PDF-1.4 fake")
            attempts = {"n": 0}

            def flaky_scan(fp: Path, on_status, cancel_event):
                attempts["n"] += 1
                if attempts["n"] == 1:
                    raise RuntimeError("429 Quota exceeded")
                return ({"chu_ho": "Lê Văn C"}, [_make_sample_result("Nhà cấp 4")], 100)

            mgr = BatchScanQueueManager(scan_fn=flaky_scan, checkpoint_dir=tmp / "ckpt")
            mgr.add_files([str(f1)])
            mgr.start()
            self.assertTrue(mgr.wait_until_idle(timeout=5.0))
            self.assertEqual(mgr.get_snapshot()["counts"]["error"], 1)

            mgr.retry_failed()
            self.assertTrue(mgr.wait_until_idle(timeout=5.0))
            self.assertEqual(mgr.get_snapshot()["counts"]["ready"], 1)
            self.assertEqual(attempts["n"], 2)

    def test_bridge_review_conflict_and_apply_strategies(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            f1 = tmp / "ho_trung.pdf"
            f1.write_bytes(b"%PDF-1.4 fake")

            bridge = WebViewBridge()
            bridge.new_project({"ten_du_an": "Dự án Test Batch", "he_so_nha_mac_dinh": 1.1})
            bridge.update_household_meta({"owner_name": "Nguyễn Văn A", "owner_address": "Thôn 1"})
            bridge.add_blank_row("II.a")
            existing_hh_id = bridge.active_hh.id

            # Inject deterministic batch queue manager using tmp checkpoint dir
            def fake_scan(fp: Path, on_status, cancel_event):
                return (
                    {"chu_ho": "Nguyễn Văn A", "dia_chi": "Thôn 1, Thạch Lạc"},
                    [_make_sample_result("Nhà 1 tầng mới quét", qty=60.0)],
                    120,
                )

            bridge._batch_queue = BatchScanQueueManager(scan_fn=fake_scan, checkpoint_dir=tmp / "ckpt")
            bridge.add_batch_scan_files([str(f1)])
            bridge._batch_queue.start()
            self.assertTrue(bridge._batch_queue.wait_until_idle(timeout=5.0))

            snap = bridge.get_batch_queue_state()
            item_id = snap["items"][0]["item_id"]

            # Open for review
            rev = bridge.open_batch_item_for_review(item_id)
            self.assertEqual(rev["batch_item_id"], item_id)
            self.assertEqual(len(rev["rows"]), 1)

            # Conflict detection should find existing "Nguyễn Văn A"
            chk = bridge.check_scan_owner_conflict()
            self.assertTrue(chk["conflict"])
            self.assertEqual(chk["existing_household"]["id"], existing_hh_id)

            # Test append strategy
            bridge.import_scan_results([0], target_mode="append", target_household_id=existing_hh_id, batch_item_id=item_id)
            self.assertEqual(len(bridge.project.households), 1)
            self.assertEqual(len(bridge.active_hh.blocks), 2)
            self.assertEqual(bridge.active_hh.source_pdf_path, str(f1))
            self.assertEqual(bridge.get_batch_queue_state()["counts"]["applied"], 1)

            # Re-open and test overwrite strategy
            bridge.open_batch_item_for_review(item_id)
            bridge.import_scan_results([0], target_mode="overwrite", target_household_id=existing_hh_id, batch_item_id=item_id)
            self.assertEqual(len(bridge.project.households), 1)
            self.assertEqual(len(bridge.active_hh.blocks), 1)
            self.assertEqual(bridge.active_hh.blocks[0].name, "Nhà 1 tầng mới quét")


if __name__ == "__main__":
    unittest.main()
