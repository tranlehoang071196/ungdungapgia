"""Regression tests for deterministic QĐ 99/2026 adjustment rules and matching policies."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.auto_matcher import AutoPricingMatcher
from core.gemini_client import build_results_from_step1
from core.matching.post_processors import sanitize_step2_adjustments
from data.catalog_repo import CatalogRepository


class AdjustmentRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = CatalogRepository(str(APP_DIR / "data" / "don_gia_2026.json"))

    def _run_step2(self, item: dict) -> list:
        _, results = build_results_from_step1(
            {"hang_muc": [item]}, self.repo, default_he_so_nha=1.15, pricing_mode=2
        )
        sanitize_step2_adjustments(results, self.repo, pricing_mode=2)
        return results

    def test_1_septic_and_water_tank_adjustments(self) -> None:
        # Septic tank < 2m3, táp lô 110, không nắp đậy
        res = self._run_step2({
            "muc": "II", "tt": "1", "ma_qd": "PL3.11.1.1",
            "noi_dung": "Bể phốt xây táp lô 110, không có nắp đậy BT",
            "dvt": "m3", "khoi_luong": 1.5,
        })
        codes = {a.code for a in res[0].block.adjustments}
        self.assertEqual(codes, {"DC3.11.1.1", "DC3.11.1.11", "DC3.11.1.13"})

        # Water tank > 5m3, gạch chỉ 110, không nắp
        res2 = self._run_step2({
            "muc": "II", "tt": "2", "ma_qd": "PL3.12.1.1",
            "noi_dung": "Bể nước nổi thành xây gạch chỉ 110, không nắp",
            "dvt": "m3", "khoi_luong": 6.5,
        })
        codes2 = {a.code for a in res2[0].block.adjustments}
        self.assertEqual(codes2, {"DC3.12.1.2", "DC3.12.1.4", "DC3.12.1.12"})

        # Concrete-ring water tank buried
        res3 = self._run_step2({
            "muc": "II", "tt": "3", "ma_qd": "PL3.12.2",
            "noi_dung": "Bể nước ống bê tông đặt chìm dưới đất, không có nắp đậy BT",
            "dvt": "m3", "khoi_luong": 2.0,
        })
        codes3 = {a.code for a in res3[0].block.adjustments}
        self.assertIn("DC3.12.2.3", codes3)
        self.assertIn("DC3.12.2.4", codes3)

    def test_2_ceiling_and_lambri_adjustments(self) -> None:
        # Trần có giật cấp (không điều chỉnh không khung DC4.4.1) -> DC4.4.2 + "(có khung xương)"
        res = self._run_step2({
            "muc": "II", "tt": "1", "ma_qd": "PL4.4.26",
            "noi_dung": "Trần nhựa Alu, có giật cấp",
            "dvt": "m2", "khoi_luong": 20.0,
        })
        self.assertEqual({a.code for a in res[0].block.adjustments}, {"DC4.4.2"})
        self.assertIn("(có khung xương)", res[0].block.name)

        # Trần đóng trực tiếp không khung xương -> DC4.4.1, KHÔNG ghi "(có khung xương)"
        res_direct = self._run_step2({
            "muc": "II", "tt": "1b", "ma_qd": "PL4.4.12",
            "noi_dung": "Trần nhựa loại thường đóng trực tiếp không khung xương",
            "dvt": "m2", "khoi_luong": 20.0,
        })
        self.assertEqual({a.code for a in res_direct[0].block.adjustments}, {"DC4.4.1"})
        self.assertNotIn("có khung xương", res_direct[0].block.name.lower())

        # Trần thạch cao (đã ghi sẵn 'khung xương bằng thép') -> không lặp '(có khung xương)'
        res_gypsum = self._run_step2({
            "muc": "II", "tt": "1c", "ma_qd": "PL4.4.27",
            "noi_dung": "Trần thạch cao loại thường",
            "dvt": "m2", "khoi_luong": 25.0,
        })
        self.assertNotIn("(có khung xương)", res_gypsum[0].block.name.lower())
        self.assertIn("khung xương", res_gypsum[0].block.name.lower())

        # Sàn gỗ công nghiệp (PL4.4.3..PL4.4.7) -> không phải mục trần nên không ghi '(có khung xương)'
        res_floor = self._run_step2({
            "muc": "II", "tt": "1d", "ma_qd": "PL4.4.3",
            "noi_dung": "Sàn gỗ công nghiệp Thái Lan 8mm",
            "dvt": "m2", "khoi_luong": 30.0,
        })
        self.assertNotIn("có khung xương", res_floor[0].block.name.lower())

        # Trần không giật cấp -> NO DC4.4.2, vẫn có "(có khung xương)"
        res_no = self._run_step2({
            "muc": "II", "tt": "2", "ma_qd": "PL4.4.17",
            "noi_dung": "Trần nhựa Alu, không giật cấp",
            "dvt": "m2", "khoi_luong": 20.0,
        })
        self.assertEqual(res_no[0].block.code, "PL4.4.26")
        self.assertNotIn("DC4.4.2", {a.code for a in res_no[0].block.adjustments})
        self.assertIn("(có khung xương)", res_no[0].block.name)

        # Lambri gỗ không sơn PU (không có DC4.5.1) -> DC4.5.2 + "(có khung xương)"
        res_lam = self._run_step2({
            "muc": "II", "tt": "3", "ma_qd": "PL4.5.9",
            "noi_dung": "Lambri tường gỗ xoan đâu không sơn PU",
            "dvt": "m2", "khoi_luong": 15.0,
        })
        self.assertIn("DC4.5.2", {a.code for a in res_lam[0].block.adjustments})
        self.assertIn("(có khung xương)", res_lam[0].block.name)

        # Ốp tường Alu đóng trực tiếp không khung xương -> DC4.5.1, KHÔNG ghi "(có khung xương)"
        res_lam_direct = self._run_step2({
            "muc": "II", "tt": "4", "ma_qd": "PL4.5.17",
            "noi_dung": "Ốp tường bằng blu nhựa Aluminium phổ thông đóng trực tiếp không khung xương",
            "dvt": "m2", "khoi_luong": 12.0,
        })
        self.assertIn("DC4.5.1", {a.code for a in res_lam_direct[0].block.adjustments})
        self.assertNotIn("có khung xương", res_lam_direct[0].block.name.lower())

        # Giấy dán tường (PL4.5.18) -> không thuộc nhóm khung xương
        res_paper = self._run_step2({
            "muc": "II", "tt": "5", "ma_qd": "PL4.5.18",
            "noi_dung": "Dán tường bằng giấy dán tường các loại",
            "dvt": "m2", "khoi_luong": 18.0,
        })
        self.assertNotIn("có khung xương", res_paper[0].block.name.lower())

    def test_3_gate_pillar_adjustments(self) -> None:
        res = self._run_step2({
            "muc": "II", "tt": "6", "ma_qd": "PL3.4.1",
            "noi_dung": "Cột cổng móng xây đá hộc, thân xây gạch không có lõi BTCT, ốp gạch men, không đắp phào chỉ",
            "dvt": "m3", "khoi_luong": 1.87,
        })
        codes = {a.code for a in res[0].block.adjustments}
        self.assertEqual(codes, {"DC3.4.1.1", "DC3.4.1.8", "DC3.4.1.14"})

    def test_4_gate_leaf_and_fence_adjustments(self) -> None:
        # Cánh cổng thép hộp khoảng hở 15cm (tăng 12cm -> >10 đến 15cm -> DC3.6.2.2 -39%), không sơn
        res_gate = self._run_step2({
            "muc": "II", "tt": "1", "ma_qd": "PL3.6.2.2",
            "noi_dung": "Cánh cổng thép hộp khoảng hở 15cm, không sơn",
            "dvt": "m2", "khoi_luong": 6.0,
        })
        self.assertEqual({a.code for a in res_gate[0].block.adjustments}, {"DC3.6.2.2", "DC3.6.2.6"})

        # Hàng rào xây táp lô 100, trát 1 mặt, sơn 1 mặt
        res_fence = self._run_step2({
            "muc": "II", "tt": "2", "ma_qd": "PL3.9.1.2",
            "noi_dung": "Thân hàng rào xây gạch táp lô 100 trát VXM 1 mặt, sơn 1 mặt",
            "dvt": "m2", "khoi_luong": 14.25,
        })
        codes_f = {a.code for a in res_fence[0].block.adjustments}
        self.assertEqual(codes_f, {"DC3.9.1.12", "DC3.9.1.14", "DC3.9.1.18"})

        # Hàng rào thép gai 3 dây, đan ô >50cm
        res_wire = self._run_step2({
            "muc": "II", "tt": "3", "ma_qd": "PL3.9.14.1",
            "noi_dung": "Hàng rào chăng dây thép gai 3 dây, đan ô 60cm",
            "dvt": "md", "khoi_luong": 20.0,
        })
        self.assertEqual({a.code for a in res_wire[0].block.adjustments}, {"DC3.9.14.2", "DC3.9.14.6"})

    def test_5_trellis_and_concrete_pipe_adjustments(self) -> None:
        res_tr = self._run_step2({
            "muc": "II", "tt": "1", "ma_qd": "PL3.3.1",
            "noi_dung": "Giàn bầu bí bằng tre cao 1,2m",
            "dvt": "m2", "khoi_luong": 10.0,
        })
        self.assertEqual({a.code for a in res_tr[0].block.adjustments}, {"DC3.3.1"})

        res_pipe = self._run_step2({
            "muc": "II", "tt": "2", "ma_qd": "PL3.17.6",
            "noi_dung": "Ống cống bê tông có cốt thép D600",
            "dvt": "md", "khoi_luong": 4.0,
        })
        self.assertEqual({a.code for a in res_pipe[0].block.adjustments}, {"DC3.17.2"})

    def test_6_door_glass_and_balcony_railing_adjustments(self) -> None:
        res_door = self._run_step2({
            "muc": "II", "tt": "1", "ma_qd": "PL4.1.11.2.7",
            "noi_dung": "Cửa đi nhôm hệ sử dụng kính cường lực 8mm",
            "dvt": "m2", "khoi_luong": 4.0,
        })
        self.assertEqual({a.code for a in res_door[0].block.adjustments}, {"DC4.1.11.2.1.2"})

        res_rail = self._run_step2({
            "muc": "II", "tt": "2", "ma_qd": "PL4.3.1",
            "noi_dung": "Lan can hành lang ban công inox",
            "dvt": "md", "khoi_luong": 5.0,
        })
        self.assertEqual({a.code for a in res_rail[0].block.adjustments}, {"PL4.3.13"})

    def test_7_tomb_and_ditch_adjustments(self) -> None:
        res_tomb = self._run_step2({
            "muc": "II", "tt": "1", "ma_qd": "PL5.3.1.1",
            "noi_dung": "Di chuyển mộ vùng đất đồi núi, có xây quách",
            "dvt": "mộ", "khoi_luong": 1.0,
        })
        self.assertEqual({a.code for a in res_tomb[0].block.adjustments}, {"DC5.3.1.1", "DC5.3.1.2"})

        res_ditch = self._run_step2({
            "muc": "II", "tt": "2", "ma_qd": "PL3.10.8",
            "noi_dung": "Mương thoát nước xây gạch 4-6 lỗ 110, không trát, nền láng XM",
            "kich_thuoc": "rộng 0,35m, sâu 0,3m",
            "dvt": "md", "khoi_luong": 5.7,
        })
        got = {a.code: a.price for a in res_ditch[0].block.adjustments}
        self.assertEqual(set(got.keys()), {"DC3.10.2", "DC3.10.3", "DC3.10.6", "DC3.10.4"})
        self.assertEqual(got["DC3.10.4"], -137175)

    def test_8_session_matching_policies(self) -> None:
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.15, pricing_mode=2)
        r1 = matcher.match_item({"ten_tai_san": "Bao che bằng tấm nhựa, khung sắt", "khoi_luong": 10, "dvt": "m2"})
        self.assertEqual(r1.block.code, "PL4.6.7")
        self.assertTrue(r1.block.name.endswith("(Bao che)"))

        r2 = matcher.match_item({"ten_tai_san": "Vách thưng bằng tấm nhựa có khung xương", "khoi_luong": 10, "dvt": "m2"})
        self.assertEqual(r2.block.code, "PL4.6.7")
        self.assertNotIn("(Bao che)", r2.block.name)

        r3 = matcher.match_item({"ten_tai_san": "Ốp tường bằng nhựa", "khoi_luong": 10, "dvt": "m2"})
        self.assertEqual(r3.block.code, "PL4.6.3")
        self.assertTrue(r3.block.name.endswith("(Ốp tường)"))

        r4 = matcher.match_item({"ten_tai_san": "Ốp tường bằng Alu, có khung xương", "khoi_luong": 10, "dvt": "m2"})
        self.assertEqual(r4.block.code, "PL4.5.17")

        r5 = matcher.match_item({"ten_tai_san": "Nền BT gạch vỡ, láng VXM", "khoi_luong": 20, "dvt": "m2"})
        self.assertEqual(r5.block.code, "PL4.11.1")

        r6 = matcher.match_item({"ten_tai_san": "Nền BT gạch vỡ, láng VXM mác 50", "khoi_luong": 20, "dvt": "m2"})
        self.assertEqual(r6.block.code, "PL4.11.2")


if __name__ == "__main__":
    unittest.main()
