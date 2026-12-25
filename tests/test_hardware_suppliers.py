"""Unit tests for hardware supplier decoding, BOM parsing, and rating."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sysdiag_lens.config_loader import KnowledgeBase, ProjectPaths
from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.models import DeviceIdentity
from sysdiag_lens.parsers.hardware import parse_hardware


class TestHardwareSuppliers(unittest.TestCase):
    def setUp(self) -> None:
        self.paths = ProjectPaths(Path(__file__).resolve().parents[1])
        self.kb = KnowledgeBase(self.paths)

    def test_supplier_lookup_known_and_unknown(self) -> None:
        g9n = self.kb.lookup_supplier("display_panel", "G9N")
        self.assertEqual(g9n["tier"], "S")
        self.assertIn("Samsung", g9n["supplier"])

        f5d = self.kb.lookup_supplier("battery_pack", "F5D")
        self.assertEqual(f5d["tier"], "A")
        self.assertIn("德赛", f5d["supplier"])

        unk = self.kb.lookup_supplier("display_panel", "ZZZ")
        self.assertEqual(unk["tier"], "Unknown")
        self.assertIn("ZZZ", unk["supplier"])

    def test_parse_hardware_from_mock_ioreg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ioreg").mkdir()
            (root / "ASPSnapshots").mkdir()
            (root / "ioreg/IODeviceTree.txt").write_text(
                '"dram-type" = <"LPDDR5">\n'
                '"dram-vendor-id" = <01000000>\n'
                '"dram-vendor" = <53616d73756e67000000000000000000>\n'
                '"dram-size" = <0000000003000000>\n',
                encoding="utf-8",
            )
            (root / "ioreg/IOService.txt").write_text(
                '"raw-panel-serial-number" = <"G9N00000000000TEST+A">\n'
                '"coverglass-serial-number" = <"FXR00000000000TEST+9">\n'
                '+-o AppleSmartBattery  <class AppleSmartBattery, id 0x1>\n'
                '  "Serial" = "F5D00000000000TEST"\n'
                '  "ManufacturerData" = <47574c303030>\n'
                '"Model Number" = "APPLE SSD AP0256Z"\n'
                '"Serial Number" = "0000000000000001"\n'
                '"Controller Characteristics" = {"default-bits-per-cell"=3,"nand-marketing-name"="tlc_3d_g5_2p_512","vendor-name"="Toshiba","manufacturer-id"=<983e980376e40000>,"num-bus"=2,"dies-per-bus"=(2,2)}\n'
                '"BackCameraModuleSerialNumString" = "DNM00000000000TEST"\n'
                '"BackSuperWideCameraModuleSerialNumString" = "GCF00000000000TEST"\n'
                '"Vendor" = "Centauri"\n'
                '"manufacturer" = "Bosch"\n',
                encoding="utf-8",
            )
            (root / "ASPSnapshots/asptool_snapshot.log").write_text(
                "Grown Bad Blocks Count: 0\nFactory Bad Blocks Count: 12\nBand:1 Cycles: 500 EOL%: 2\n",
                encoding="utf-8",
            )
            reader = SnapshotReader(root)
            dev = DeviceIdentity(serial="TESTSERIAL1", platform="iphone", model_id="iPhone18,1")
            comps, summary = parse_hardware(reader, dev, self.kb)
            by_slot = {c.slot: c for c in comps}
            self.assertIn("display_panel", by_slot)
            self.assertIn("dram_memory", by_slot)
            self.assertEqual(by_slot["dram_memory"].tier, "S")
            self.assertIn("Samsung", by_slot["dram_memory"].supplier)
            self.assertEqual(dev.memory_gb, 12.0)
            self.assertIn("Kioxia", by_slot["storage_ssd"].supplier)
            self.assertEqual(by_slot["display_panel"].tier, "S")
            self.assertEqual(by_slot["battery_pack"].prefix, "F5D")
            self.assertEqual(by_slot["camera_rear_ultrawide"].tier, "S")
            self.assertEqual(by_slot["wireless_chip"].tier, "S")
            self.assertEqual(summary["nand_asp_health"]["grown_bad_blocks"], 0)
            self.assertEqual(summary["nand_asp_health"]["max_eol_percent"], 2)
            # Verify model BOM matching
            mbom = summary["model_bom"]
            self.assertEqual(mbom["family"], "iPhone 17 Pro")
            subs_by_key = {s["key"]: s for s in mbom["subsystems"]}
            self.assertIn("display", subs_by_key)
            self.assertIn("ram", subs_by_key)
            self.assertTrue(any(s["matched"] and s["id"] == "samsung_g9n" for s in subs_by_key["display"]["suppliers"]))
            self.assertTrue(any(s["matched"] and s["id"] == "batt_desay" for s in subs_by_key["battery"]["suppliers"]))
            self.assertTrue(any(s["matched"] and s["id"] == "ram_samsung" for s in subs_by_key["ram"]["suppliers"]))
            self.assertTrue(any(s["matched"] and s["id"] == "nand_kioxia" for s in subs_by_key["nand"]["suppliers"]))
            self.assertFalse(any(s["matched"] and s["id"] == "bb_apple_c1" for s in subs_by_key["connectivity"]["suppliers"]))
            self.assertTrue(subs_by_key["ram"]["detectable"])

    def test_bom_alias_resolution_2026_models_and_years(self) -> None:
        # iPhone17,2 (16 Pro Max) resolves to iPhone17,1 family entry
        res = self.kb.resolve_model_bom("iPhone17,2", [])
        self.assertEqual(res["matched_model_id"], "iPhone17,1")
        self.assertIn("16 Pro", res["family"])

        # Fix check: iPhone15,4 (iPhone 15) is 2023, while iPhone15,2 (iPhone 14 Pro) is 2022
        ip15 = self.kb.resolve_model_bom("iPhone15,4", [])
        self.assertEqual(ip15["release_year"], 2023)
        ip14p = self.kb.resolve_model_bom("iPhone15,2", [])
        self.assertEqual(ip14p["release_year"], 2022)

        # 2026 models check in models.json & bom_catalog.json
        self.assertEqual(self.kb.lookup_device_model("iPhone19,2")["name"], "iPhone 18 Pro")
        self.assertEqual(self.kb.lookup_device_model("iPhone18,5")["name"], "iPhone 17e")
        self.assertEqual(self.kb.lookup_device_model("iPad16,8")["name"], "iPad Air 11-inch (M4)")
        self.assertEqual(self.kb.lookup_device_model("Mac17,3")["name"], "MacBook Air 13-inch (M5)")
        self.assertEqual(self.kb.lookup_device_model("Watch8,2")["name"], "Apple Watch Series 12 (42mm GPS)")
        self.assertEqual(self.kb.lookup_soc("t8160"), "Apple A20 Pro")

        ip18p = self.kb.resolve_model_bom("iPhone19,7", [])
        self.assertEqual(ip18p["matched_model_id"], "iPhone19,2")
        self.assertEqual(ip18p["release_year"], 2026)
        ip17e = self.kb.resolve_model_bom("iPhone18,5", [])
        self.assertEqual(ip17e["release_year"], 2026)

        # Compliance metadata check
        self.assertIn("source_note", self.kb.suppliers.get("_meta", {}))
        self.assertIn("rights_notice", self.kb.suppliers.get("_meta", {}))
        self.assertIn("source_note", self.kb.bom_catalog.get("_meta", {}))
        self.assertIn("rights_notice", self.kb.bom_catalog.get("_meta", {}))

    def test_builtin_config_fallback_without_config_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            isolated_paths = ProjectPaths(Path(tmp))
            self.assertEqual(isolated_paths.root, Path(tmp).resolve())
            self.assertFalse(isolated_paths.models_file.exists())
            isolated_kb = KnowledgeBase(isolated_paths)
            self.assertEqual(isolated_kb.lookup_supplier("display_panel", "G9N")["tier"], "S")
            self.assertEqual(isolated_kb.lookup_device_model("iPhone18,1")["name"], "iPhone 17 Pro")
            self.assertEqual(isolated_kb.lookup_device_model("iPhone19,2")["name"], "iPhone 18 Pro")
            self.assertIn("iPhone18,1", isolated_kb.get_bom_catalog_for_ui().get("models", {}))


if __name__ == "__main__":
    unittest.main()
