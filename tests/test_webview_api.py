"""End-to-end tests for the pywebview Fluent UI bridge (`app/web_ui/api.py`) and offline assets."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from web_ui.api import WebViewBridge


class WebViewBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.bridge = WebViewBridge(str(APP_DIR / "data" / "don_gia_2026.json"))

    def test_offline_static_assets_have_zero_cdn_dependencies(self) -> None:
        static_dir = APP_DIR / "web_ui" / "static"
        checked = [static_dir / "index.html", static_dir / "styles.css", static_dir / "app.js"]
        js_dir = static_dir / "js"
        self.assertTrue(js_dir.exists(), "Missing static/js directory")
        checked.extend(sorted(js_dir.glob("*.js")))
        for p in checked:
            self.assertTrue(p.exists(), f"Missing static asset: {p}")
            content = p.read_text(encoding="utf-8")
            self.assertNotIn("https://", content, f"{p.name} must not depend on external HTTPS CDN")
            self.assertNotIn("http://", content, f"{p.name} must not depend on external HTTP CDN")

    def test_project_household_crud_catalog_inspector_modes_and_undo(self) -> None:
        st = self.bridge.new_project({"ten_du_an": "Dự án Test WebView", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 1})
        self.assertEqual(st["view"], "workspace")
        self.assertEqual(st["project"]["pricing_mode"], 1)

        # Catalog search & add PL2.3.1
        found = self.bridge.search_catalog("PL2.3.1", "pl2")
        self.assertTrue(any(it["code"] == "PL2.3.1" for it in found))

        added = self.bridge.add_catalog_item("PL2.3.1", "20")
        blk_id = added["block_id"]
        self.assertEqual(added["state"]["active_household"]["main_count"], 1)

        # Toggle in-scope adjustment DC2.3.1.1 (-45,000) in Mode 1 -> merged into main item
        insp = self.bridge.get_block_inspector(blk_id)
        self.assertTrue(any(a["code"] == "DC2.3.1.1" for a in insp["adjustments"]))
        toggled = self.bridge.toggle_block_adjustment(blk_id, "DC2.3.1.1", True, 1.0)
        main_row = next(r for r in toggled["state"]["rows"] if r["row_type"] == "MAIN" and r["block_id"] == blk_id)
        adj_row = next(r for r in toggled["state"]["rows"] if r["row_type"] == "ADJ" and r["block_id"] == blk_id)
        self.assertTrue(adj_row["is_merged"])
        self.assertEqual(adj_row["amount_display"], "(đã gộp)")
        self.assertEqual(main_row["price"], main_row["base_price"] + adj_row["price"])

        # Change adjustment qty to 5 (different from main qty 20) -> no longer merged even in Mode 1
        st_diff = self.bridge.update_cell("ADJ", blk_id, adj_row["adj_id"], "qty", "5")
        adj_row2 = next(r for r in st_diff["rows"] if r["row_type"] == "ADJ" and r["block_id"] == blk_id)
        self.assertFalse(adj_row2["is_merged"])
        self.assertNotEqual(adj_row2["amount_display"], "(đã gộp)")

        # Undo restores merged state
        st_undo = self.bridge.undo()
        adj_row3 = next(r for r in st_undo["rows"] if r["row_type"] == "ADJ" and r["block_id"] == blk_id)
        self.assertTrue(adj_row3["is_merged"])

        # Switch to Mode 2 -> restores base catalog name & splits adjustment amount
        st_m2 = self.bridge.set_pricing_mode(2)
        self.assertEqual(st_m2["project"]["pricing_mode"], 2)
        adj_m2 = next(r for r in st_m2["rows"] if r["row_type"] == "ADJ" and r["block_id"] == blk_id)
        self.assertFalse(adj_m2["is_merged"])

    def test_web_paste_scan_import_and_exports(self) -> None:
        self.bridge.new_project({"ten_du_an": "Dự án Xuất File", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 1})
        paste_json = """
        {
          "thong_tin_chung": {"chu_ho": "Nguyễn Văn Test", "dia_chi": "Thành Sen, Hà Tĩnh"},
          "danh_sach_hang_muc": [
            {"ten_tai_san": "Ốp gạch ceramic tiết diện 0,3 x 0,6", "dvt": "m2", "khoi_luong": "10"}
          ]
        }
        """
        scan_res = self.bridge.parse_web_paste(paste_json)
        self.assertEqual(len(scan_res["rows"]), 1)
        self.assertEqual(scan_res["rows"][0]["code"], "PL4.11.15")
        self.assertIn("(0,3x0,6)", scan_res["rows"][0]["name"])

        st = self.bridge.import_scan_results([0], target_mode="current")
        self.assertEqual(st["active_household"]["owner_name"], "Nguyễn Văn Test")
        self.assertGreater(st["active_household"]["total_amount"], 0)

        with tempfile.TemporaryDirectory() as tmp, patch("web_ui.api.add_recent_file"):
            tmp_dir = Path(tmp)
            save_res = self.bridge.save_project(file_path=str(tmp_dir / "test.apgia"))
            self.assertFalse(save_res["cancelled"])
            self.assertTrue((tmp_dir / "test.apgia").exists())

            xlsx_single = self.bridge.export_excel_single(str(tmp_dir / "single.xlsx"))
            self.assertTrue(Path(xlsx_single["path"]).exists())
            self.assertGreater(Path(xlsx_single["path"]).stat().st_size, 1000)

            xlsx_all = self.bridge.export_excel_project(str(tmp_dir / "all.xlsx"))
            self.assertTrue(Path(xlsx_all["path"]).exists())
            self.assertGreater(Path(xlsx_all["path"]).stat().st_size, 1000)

    def test_row_context_actions_ngoai_moc_edit_and_scan_row_code_override(self) -> None:
        self.bridge.new_project({"ten_du_an": "Parity Test", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 1})
        added = self.bridge.add_catalog_item("PL2.3.1", "10")
        b1 = added["block_id"]
        self.bridge.toggle_block_adjustment(b1, "DC2.3.1.1", True, 1.0)

        # Duplicate, copy & paste row, paste adjustments
        st_dup = self.bridge.duplicate_row(b1)
        self.assertEqual(st_dup["active_household"]["main_count"], 2)

        cp = self.bridge.copy_row(b1)
        self.assertTrue(cp["ok"])
        self.assertEqual(cp["adj_count"], 1)
        st_paste = self.bridge.paste_row(b1)
        self.assertEqual(st_paste["active_household"]["main_count"], 3)

        # Add & edit Ngoài mốc, then switch block into it
        st_nm = self.bridge.add_ngoai_moc_section("II", 70.0, "Ngoài mốc 70%")
        nm_code = st_nm["active_household"]["ngoai_moc_sections"][0]
        self.bridge.edit_ngoai_moc_section(nm_code, 50.0, "Ngoài mốc 50%")
        st_sw = self.bridge.switch_block_section(b1, nm_code)
        sw_row = next(r for r in st_sw["rows"] if r["row_type"] == "MAIN" and r["block_id"] == b1)
        self.assertEqual(sw_row["sec_code"], nm_code)
        self.assertAlmostEqual(sw_row["he_so"], 0.5)

        # Re-assign catalog code to existing block while keeping qty=10
        st_re = self.bridge.apply_catalog_to_block(b1, "PL1.4.1")
        re_row = next(r for r in st_re["rows"] if r["row_type"] == "MAIN" and r["block_id"] == b1)
        self.assertEqual(re_row["code"], "PL1.4.1")
        self.assertEqual(re_row["qty"], 10.0)

        # Inline scan row code override & cancel signal
        self.bridge.parse_web_paste('{"danh_sach_hang_muc": [{"ten_tai_san": "Thép hộp vuông 4x8", "dvt": "m", "khoi_luong": "5"}]}')
        upd = self.bridge.update_scan_row_code(0, "PL4.9.7")
        self.assertEqual(upd["rows"][0]["code"], "PL4.9.7")
        self.assertTrue(self.bridge.cancel_api_scan()["ok"])

        # Clear all rows
        st_clr = self.bridge.clear_all_rows()
        self.assertEqual(st_clr["active_household"]["main_count"], 0)

    def test_multi_api_keys_rotation_order_and_legacy_isolation(self) -> None:
        import json
        from persistence import config_manager

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_file = tmp_dir / "appdata" / "user_config.json"
            legacy_file = tmp_dir / "app" / "user_config.json"
            legacy_file.parent.mkdir(parents=True, exist_ok=True)
            legacy_file.write_text(
                json.dumps({"gemini_api_key": "LEAKED_KEY", "pdf_render_dpi": 180}),
                encoding="utf-8",
            )
            with patch.object(config_manager, "CONFIG_FILE", cfg_file), patch.object(
                config_manager, "LEGACY_CONFIG_FILE", legacy_file
            ):
                # Legacy file next to app must NEVER leak API keys to another PC
                loaded = config_manager.load_user_config()
                self.assertEqual(loaded["pdf_render_dpi"], 180)
                self.assertEqual(loaded["gemini_api_key"], "")
                self.assertEqual(loaded["gemini_api_keys"], [])

                # Add 2 keys in per-machine AppData & verify active key rotation order
                self.bridge.add_gemini_api_key("Key A", "AIzaKeyAAAAAAA1111")
                self.bridge.add_gemini_api_key("Key B", "AIzaKeyBBBBBBB2222")
                self.bridge.set_active_gemini_api_key(0)
                ordered = config_manager.get_ordered_gemini_api_keys(config_manager.load_user_config())
                self.assertEqual(ordered, ["AIzaKeyAAAAAAA1111", "AIzaKeyBBBBBBB2222"])
                self.bridge.set_active_gemini_api_key(1)
                ordered2 = config_manager.get_ordered_gemini_api_keys(config_manager.load_user_config())
                self.assertEqual(ordered2, ["AIzaKeyBBBBBBB2222", "AIzaKeyAAAAAAA1111"])
                self.bridge.delete_gemini_api_key(0)
                ordered3 = config_manager.get_ordered_gemini_api_keys(config_manager.load_user_config())
                self.assertEqual(ordered3, ["AIzaKeyBBBBBBB2222"])

    def test_gpmb_gzip_compression_and_legacy_apgia_backward_compatibility(self) -> None:
        from core.serializers import load_project_from_file, save_project_to_file

        self.bridge.new_project({"ten_du_an": "Dự án Nén GPMB", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 1})
        for _ in range(15):
            self.bridge.add_catalog_item("PL1.4.1", "85")
            self.bridge.add_catalog_item("PL2.3.1", "30")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            gpmb_path = tmp_dir / "du_an.gpmb"
            plain_apgia = tmp_dir / "legacy.apgia"

            save_project_to_file(self.bridge.project, gpmb_path, atomic=True, compress=True)
            save_project_to_file(self.bridge.project, plain_apgia, atomic=True, compress=False)

            self.assertEqual(gpmb_path.read_bytes()[:2], b"\x1f\x8b")
            # Gzip .gpmb should be drastically smaller (< 25% of uncompressed JSON)
            self.assertLess(gpmb_path.stat().st_size, plain_apgia.stat().st_size * 0.25)

            # Both compressed .gpmb and legacy plain .apgia must load identically
            p_new = load_project_from_file(gpmb_path)
            p_old = load_project_from_file(plain_apgia)
            self.assertEqual(p_new.ten_du_an, "Dự án Nén GPMB")
            self.assertEqual(p_new.grand_total, p_old.grand_total)
            self.assertEqual(len(p_new.households[0].blocks), 30)

    def test_section_i_never_matches_cua_cuon_highlight_bounds_and_scan_direct_pricing(self) -> None:
        from core.gemini_client import build_results_from_step1

        self.bridge.new_project({"ten_du_an": "Test Direct Pricing", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 1})
        step1_data = {
            "ho_ten": "Nguyễn Văn A",
            "hang_muc": [
                {
                    "muc": "I",
                    "tt": "1",
                    "noi_dung": "Thửa 62, tờ BĐ 2 (chưa ghi diện tích)",
                    "dvt": "m2",
                    "khoi_luong": 0,
                    "trang": 2,
                    "vi_tri_y_dau": 380,
                    "vi_tri_y_cuoi": 415,
                    "vi_tri_y": 398,
                    "ma_qd": "",
                },
                {
                    "muc": "II",
                    "tt": "66",
                    "noi_dung": "Hàng rào xây gạch táp lô 100, không trát 2 mặt VXM",
                    "dvt": "m2",
                    "cong_thuc": "0.7*2.3",
                    "khoi_luong": 1.61,
                    "trang": 10,
                    "vi_tri_y_dau": 270,
                    "vi_tri_y_cuoi": 304,
                    "vi_tri_y": 287,
                    "ma_qd": "PL3.9.1.2",
                },
            ],
        }
        general_info, results = build_results_from_step1(step1_data, self.bridge.repo, default_he_so_nha=1.0, pricing_mode=1)
        self.assertEqual(len(results), 2)

        # 1. Section I row must NEVER false-match "Cửa cuốn" (PL4.1.4)
        r0 = results[0]
        self.assertEqual(r0.block.section, "I")
        self.assertEqual(r0.block.code, "")
        self.assertNotIn("Cửa cuốn", r0.display_name)
        self.assertIn("Thửa 62", r0.display_name)
        self.assertNotIn("PL4.1.4", r0.explanation)

        # 2. Highlight top/bottom bounds for main item + ĐVT first row are preserved
        r1 = results[1]
        self.assertEqual(r1.source_y_top, 270)
        self.assertEqual(r1.source_y_bottom, 304)
        self.assertEqual(r1.source_y, 287)

        # 3. Direct pricing in Scan modal (fields edit, adjustments, add & delete row)
        serialized = self.bridge._serialize_scan_results(general_info, results)
        self.assertEqual(serialized["rows"][0]["stt"], "1")
        self.assertEqual(serialized["rows"][1]["stt"], "66")
        self.assertEqual(serialized["rows"][1]["source_y_top"], 270)
        self.assertEqual(serialized["rows"][1]["source_y_bottom"], 304)

        # 4. Step adjustment name formatting must not have IEEE-754 float noise (3 * 0.1 -> 0,3m)
        from data.catalog_repo import format_step_adj_name
        formatted_step = format_step_adj_name(
            "Khi chiều cao nhà khác với mức quy định, nếu tăng hoặc giảm 0,1m thì điều chỉnh tăng hoặc giảm 25.000 đồng",
            "giảm",
            0.1,
            "m",
            3,
            -75000.0,
        )
        self.assertIn("giảm 0,3m (3 lần x 0,1m)", formatted_step)
        self.assertNotIn("0000000000", formatted_step)

        # Edit fields directly on row 1 (which has auto-matched -90k táp lô 110 & -120k không trát 2 mặt merged in Mode 1)
        upd = self.bridge.update_scan_row_fields(1, {
            "name": "Hàng rào táp lô không trát (đã chỉnh tay)",
            "unit": "m2",
            "qty_expr": "2*3",
            "price_expr": "350000",
            "he_so_expr": "1.1",
        })
        self.assertEqual(upd["rows"][1]["name"], "Hàng rào táp lô không trát (đã chỉnh tay)")
        self.assertAlmostEqual(upd["rows"][1]["qty"], 6.0)
        self.assertAlmostEqual(upd["rows"][1]["base_price"], 350000.0)
        self.assertAlmostEqual(upd["rows"][1]["price"], 140000.0)
        self.assertEqual(upd["rows"][1]["amount"], 924000)

        # Apply catalog code & toggle adjustment directly in Scan modal
        self.bridge.update_scan_row_code(1, "PL2.3.1")
        insp = self.bridge.get_scan_row_inspector(1)
        self.assertTrue(any(a["code"] == "DC2.3.1.1" for a in insp["adjustments"]))
        toggled = self.bridge.toggle_scan_row_adjustment(1, "DC2.3.1.1", True, 1.0)
        self.assertEqual(toggled["rows"][1]["adj_count"], 1)
        self.assertTrue(any(a["code"] == "DC2.3.1.1" and a["is_checked"] for a in toggled["inspector"]["adjustments"]))

        # Add manual row & delete row
        added = self.bridge.add_scan_row(page_num=10)
        self.assertEqual(len(added["rows"]), 3)
        self.assertEqual(added["rows"][2]["source_page"], 10)
        deleted = self.bridge.delete_scan_row(2)
        self.assertEqual(len(deleted["rows"]), 2)

        # Import carries source_y_top/source_y_bottom to MainItemBlock
        st = self.bridge.import_scan_results([1], target_mode="current")
        main_row = next(r for r in st["rows"] if r["row_type"] == "MAIN")
        self.assertEqual(main_row["source_y_top"], 270)
        self.assertEqual(main_row["source_y_bottom"], 304)

    def test_composite_tree_multi_size_shows_theo_quy_cach_instead_of_chua_ap_gia(self) -> None:
        from core.auto_matcher import AutoPricingMatcher
        from core.matching.post_processors import merge_same_stt_pl02_results

        matcher = AutoPricingMatcher(self.bridge.repo)
        r1 = matcher.match_item({
            "muc": "III",
            "stt": "1",
            "ten_tai_san": "Cây Ổi: Loại mới trồng",
            "dvt": "cây",
            "khoi_luong": 2,
            "ma_muc_chinh": "PL02.I.7",
        })
        r2 = matcher.match_item({
            "muc": "III",
            "stt": "1",
            "ten_tai_san": "Cây Ổi: Loại có quả đường kính gốc > 10cm",
            "dvt": "cây",
            "khoi_luong": 1,
            "ma_muc_chinh": "PL02.I.7",
        })
        merged = merge_same_stt_pl02_results([r1, r2])
        self.assertEqual(len(merged), 1)
        data = self.bridge._serialize_scan_results({}, merged)
        row = data["rows"][0]
        self.assertEqual(row["adj_count"], 2)
        self.assertEqual(row["qty_display"], "")
        self.assertEqual(len(row["adjustments"]), 2)
        self.assertTrue(all(a["name"] and a["qty_display"] for a in row["adjustments"]))
        self.assertEqual(row["price_display"], "Theo quy cách")
        self.assertTrue(row["is_composite_priced"])
        self.assertGreater(row["amount"], 0)

        upd = self.bridge.update_scan_row_adj_qty(0, 1, "5")
        upd_row = upd["rows"][0]
        self.assertEqual(upd_row["adjustments"][1]["qty"], 5.0)
        self.assertEqual(upd_row["adjustments"][1]["qty_display"], "5")
        self.assertGreater(upd_row["amount"], row["amount"])

    def test_article1_qd99_tum_nha_go_quick_factors_and_catalog_items(self) -> None:
        from core.auto_matcher import AutoPricingMatcher

        # Mục 4: PL3.1.6 & PL3.3.9 exist in catalog
        wc_item = self.bridge.repo.get_item_by_code("PL3.1.6")
        gian_item = self.bridge.repo.get_item_by_code("PL3.3.9")
        self.assertIsNotNone(wc_item)
        self.assertEqual(wc_item["price"], 15430000.0)
        self.assertIsNotNone(gian_item)
        self.assertEqual(gian_item["price"], 1500.0)

        matcher = AutoPricingMatcher(self.bridge.repo, default_he_so_nha=1.1, pricing_mode=2)

        # Mục 1: Tum chờ cầu thang -> 70% + name starts with "Tum chờ cầu thang:"
        r_tum = matcher.match_item({
            "stt": "1",
            "ten_tai_san": "Tum chờ cầu thang xây gạch khung chịu lực",
            "dvt": "m2",
            "khoi_luong": 12,
        })
        self.assertIsNotNone(r_tum.block)
        self.assertTrue(r_tum.block.name.startswith("Tum chờ cầu thang:"))
        self.assertEqual(r_tum.block.price_expr, "6675000*0.7")
        self.assertEqual(r_tum.block.price, round(6675000 * 0.7))
        self.assertEqual(r_tum.block.he_so, 1.1)

        # Mục 2: Nhà gỗ xây bao không hoàn chỉnh (2 tường thu hồi) -> 65%
        r_go = matcher.match_item({
            "stt": "2",
            "ten_tai_san": "Nhà khung gỗ nhóm 2 xây bao 2 tường thu hồi không có vì gỗ",
            "dvt": "m2",
            "khoi_luong": 40,
        })
        self.assertIsNotNone(r_go.block)
        self.assertEqual(r_go.block.code, "PL1.4.4.1")
        self.assertEqual(r_go.block.price_expr, "2180000*0.65")
        self.assertEqual(r_go.block.price, round(2180000 * 0.65))

        # Mục 3: Quick factor on scan row & reset to 100% without compounding
        self.bridge._serialize_scan_results({}, [r_tum, r_go])
        res_87 = self.bridge.apply_scan_row_article1_factor(0, 0.87)
        self.assertEqual(res_87["rows"][0]["price_expr"], "6675000*0.87")
        self.assertEqual(res_87["rows"][0]["price"], round(6675000 * 0.87))
        res_100 = self.bridge.apply_scan_row_article1_factor(0, 1.0)
        self.assertEqual(res_100["rows"][0]["price_expr"], "")
        self.assertEqual(res_100["rows"][0]["price"], 6675000.0)

    def test_frame_closest_section_and_pl143_house_guard(self) -> None:
        from core.auto_matcher import AutoPricingMatcher
        from core.matching.post_processors import sanitize_ai_code

        matcher = AutoPricingMatcher(self.bridge.repo, default_he_so_nha=1.1, pricing_mode=2)

        # Ảnh 1: Khung ngoại gỗ dổi tiết diện 4x8cm -> closest is PL4.1.1.1.8 (6x8cm = 440.000), NOT PL4.1.1.1.1 (6x25cm = 1.145.000)
        r_frame = matcher.match_item({
            "stt": "14",
            "ten_tai_san": "Khung ngoại bằng gỗ dổi tiết diện khung 4x8cm",
            "dvt": "md",
            "phep_tinh": "0.9*2+1.1*2",
        })
        self.assertIsNotNone(r_frame.block)
        self.assertEqual(r_frame.block.code, "PL4.1.1.1.8")
        self.assertEqual(r_frame.block.price, 440000.0)

        # Ảnh 2: Nhà 1 tầng móng đá hộc kết hợp giằng móng BTCT; tường chịu lực -> guard fixes AI PL1.4.3 -> PL1.4.2
        fixed_code = sanitize_ai_code(
            "PL1.4.3",
            "Nhà 1 tầng: Móng đá hộc kết hợp giằng móng BTCT; tường chịu lực; tường xây gạch táp lô 150, nền láng xi măng, mái lợp tôn xốp chống nóng",
        )
        self.assertEqual(fixed_code, "PL1.4.2")
        # Real Nhà xây bao keeps PL1.4.3
        self.assertEqual(sanitize_ai_code("PL1.4.3", "Nhà xây bao 1 tầng móng đá hộc tường 220"), "PL1.4.3")

        # Additional sibling-code guardrails from full audit
        self.assertEqual(sanitize_ai_code("PL1.4.1", "Nhà 1 tầng tường chịu lực xây gạch 220"), "PL1.4.2")
        self.assertEqual(sanitize_ai_code("PL1.4.2", "Nhà 1 tầng khung chịu lực BTCT"), "PL1.4.1")
        self.assertEqual(sanitize_ai_code("PL1.3.1", "Nhà 2 tầng tường chịu lực xây gạch"), "PL1.3.2")
        self.assertEqual(sanitize_ai_code("PL1.4.2", "Công trình liền kề móng đá hộc"), "PL1.4.5")
        self.assertEqual(sanitize_ai_code("PL1.4.4.1", "Nhà khung gỗ nhóm III-IV"), "PL1.4.4.2")
        self.assertEqual(sanitize_ai_code("PL4.11.15", "Ốp gạch ceramic 40x40cm"), "PL4.11.14")
        self.assertEqual(sanitize_ai_code("PL4.11.11", "Ốp tường gạch ceramic 30x60cm"), "PL4.11.15")
        self.assertEqual(sanitize_ai_code("PL3.13.2.1", "Giếng khoan đất cấp 3 sâu 20m"), "PL3.13.2.3")
        self.assertEqual(sanitize_ai_code("DC3.1.1.38", "Điều hòa 12000 BTU"), "DC3.1.1.39")
        self.assertEqual(sanitize_ai_code("DC3.1.1.35", "Bồn chứa nước inox 2000 lít"), "DC3.1.1.36")
        self.assertEqual(sanitize_ai_code("PL4.4.27", "Trần thạch cao chống ẩm"), "PL4.4.28")

    def test_recent_files_refreshes_live_disk_mtime_and_size(self) -> None:
        import datetime
        import os
        from persistence import config_manager

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_file = tmp_dir / "user_config.json"
            gpmb = tmp_dir / "du_an.gpmb"
            gpmb.write_bytes(b"a" * 1024)

            old_cfg = config_manager.CONFIG_FILE
            old_legacy = config_manager.LEGACY_CONFIG_FILE
            try:
                config_manager.CONFIG_FILE = cfg_file
                config_manager.LEGACY_CONFIG_FILE = tmp_dir / "legacy.json"

                config_manager.add_recent_file(gpmb, "Dự án test")
                before = config_manager.get_recent_files()
                self.assertEqual(len(before), 1)
                self.assertEqual(before[0]["size"], "1.0 KB")

                # Simulate external modification of the .gpmb file
                gpmb.write_bytes(b"b" * 3072)
                future_dt = datetime.datetime(2026, 12, 16, 6, 34, 0)
                ts = future_dt.timestamp()
                os.utime(gpmb, (ts, ts))

                after = config_manager.get_recent_files()
                self.assertEqual(len(after), 1)
                self.assertEqual(after[0]["size"], "3.0 KB")
                self.assertEqual(after[0]["mtime"], "16/12/2026 06:34")
            finally:
                config_manager.CONFIG_FILE = old_cfg
                config_manager.LEGACY_CONFIG_FILE = old_legacy

    def test_file_association_command_includes_script_and_arg_placeholder(self) -> None:
        from persistence.file_association import build_open_command_and_icon

        cmd, icon = build_open_command_and_icon()
        self.assertIn('"%1"', cmd)
        self.assertIn("main_webview.py", cmd)
        self.assertTrue(icon.endswith("app_icon.ico") or icon.endswith(",0"))

    def test_ceiling_has_frame_suffix_toggles_with_dc441(self) -> None:
        self.bridge.new_project({"ten_du_an": "Test Trần", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 2})
        added = self.bridge.add_catalog_item("PL4.4.12", "20")
        bid = added["block_id"]
        blk = self.bridge._find_block(bid)
        self.assertIsNotNone(blk)
        self.assertEqual(blk.name, "Trần nhựa loại thường (có khung xương)")

        # Checking DC4.4.1 (không có khung xương) removes '(có khung xương)'
        self.bridge.toggle_block_adjustment(bid, "DC4.4.1", True)
        self.assertEqual(blk.name, "Trần nhựa loại thường")

        # Unchecking DC4.4.1 restores '(có khung xương)'
        self.bridge.toggle_block_adjustment(bid, "DC4.4.1", False)
        self.assertEqual(blk.name, "Trần nhựa loại thường (có khung xương)")

        # Switching pricing mode with DC4.4.2 (giật cấp) keeps '(có khung xương)'
        self.bridge.toggle_block_adjustment(bid, "DC4.4.2", True)
        self.bridge.project.pricing_mode = 1
        self.bridge.project.sync_pricing_mode(refresh_names=True)
        self.assertIn("(có khung xương)", blk.name)
        self.bridge.project.pricing_mode = 2
        self.bridge.project.sync_pricing_mode(refresh_names=True)
        self.assertEqual(blk.name, "Trần nhựa loại thường (có khung xương)")

        # Adding PL4.4.3 (Sàn gỗ) does NOT get '(có khung xương)'
        added_floor = self.bridge.add_catalog_item("PL4.4.3", "15")
        floor_blk = self.bridge._find_block(added_floor["block_id"])
        self.assertNotIn("có khung xương", floor_blk.name.lower())

        # PL4.5.17 (Ốp tường Alu) gets '(có khung xương)' and toggles with DC4.5.1
        added_wall = self.bridge.add_catalog_item("PL4.5.17", "10")
        wbid = added_wall["block_id"]
        wall_blk = self.bridge._find_block(wbid)
        self.assertEqual(wall_blk.name, "Ốp tường bằng blu, nhựa Aluminium phổ thông (có khung xương)")
        self.bridge.toggle_block_adjustment(wbid, "DC4.5.1", True)
        self.assertEqual(wall_blk.name, "Ốp tường bằng blu, nhựa Aluminium phổ thông")
        self.bridge.toggle_block_adjustment(wbid, "DC4.5.1", False)
        self.assertEqual(wall_blk.name, "Ốp tường bằng blu, nhựa Aluminium phổ thông (có khung xương)")

        # PL4.5.18 (Giấy dán tường) does NOT get '(có khung xương)'
        added_paper = self.bridge.add_catalog_item("PL4.5.18", "10")
        paper_blk = self.bridge._find_block(added_paper["block_id"])
        self.assertNotIn("có khung xương", paper_blk.name.lower())


if __name__ == "__main__":
    unittest.main()
