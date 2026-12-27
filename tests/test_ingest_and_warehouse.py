"""Unit tests for serial-based ingestion, alias symlinks, .ips import, and component change detection."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sysdiag_lens.config_loader import KnowledgeBase, LocalDeviceRegistry, ProjectPaths
from sysdiag_lens.ingest.importer import ingest_path
from sysdiag_lens.models import AccessoryInfo, AnalysisResult, ComponentInfo, DeviceIdentity, SnapshotMeta
from sysdiag_lens.store.warehouse import AnalyticsWarehouse


class TestIngestAndWarehouse(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        src_root = Path(__file__).resolve().parents[1]
        shutil.copytree(src_root / "config", self.tmp / "config")
        if (self.tmp / "config/devices.local.json").exists():
            (self.tmp / "config/devices.local.json").unlink()
        (self.tmp / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
        self.paths = ProjectPaths(self.tmp)
        self.paths.ensure_dirs()
        self.kb = KnowledgeBase(self.paths)
        self.reg = LocalDeviceRegistry(self.paths)
        self.wh = AnalyticsWarehouse(self.paths.warehouse_db)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ips_ingest_by_serial_and_alias(self) -> None:
        ips_file = self.paths.inbox_dir / "Analytics-2026-12-25-130000.ips.ca.synced"
        ips_file.write_text(
            json.dumps({"bug_type": "193", "os_version": "iPhone OS 27.3 (24C69)", "timestamp": "2026-12-25 13:00:00"})
            + "\n"
            + json.dumps({"message": {"SerialNumber": "TESTSN1234", "deviceModel": "iPhone18,1", "last_value_CycleCount": 120}})
            + "\n",
            encoding="utf-8",
        )
        dev, snap, existed = ingest_path(ips_file, self.paths, self.kb, self.reg, alias="测试主力机", note="单元测试")
        self.assertFalse(existed)
        self.assertEqual(dev.serial, "TESTSN1234")
        self.assertEqual(dev.platform, "iphone")
        self.assertNotIn("\\", snap.raw_path)
        self.assertIn("data/raw/iphone/TESTSN1234/", snap.raw_path)
        index_md = (self.paths.raw_dir / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("`data/raw/iphone/TESTSN1234`", index_md)
        links = list(self.paths.by_name_dir.iterdir())
        self.assertTrue(any("测试主力机" in l.name for l in links))

    def test_by_name_fallback_when_symlink_unprivileged(self) -> None:
        from unittest import mock

        ips_file = self.paths.inbox_dir / "Analytics-2026-12-25-130500.ips.ca.synced"
        ips_file.write_text(
            json.dumps({"bug_type": "193", "os_version": "iPhone OS 27.3 (24C69)", "timestamp": "2026-12-25 13:05:00"})
            + "\n"
            + json.dumps({"message": {"SerialNumber": "TESTSN5678", "deviceModel": "iPhone18,1"}})
            + "\n",
            encoding="utf-8",
        )
        with mock.patch.object(Path, "symlink_to", side_effect=OSError(1314, "Privilege not held")):
            ingest_path(ips_file, self.paths, self.kb, self.reg, alias="无特权测试机")
            entries = list(self.paths.by_name_dir.iterdir())
            self.assertTrue(any("无特权测试机__TESTSN5678" in e.name for e in entries))
            # Renaming must clean up the previous fallback entry and replace it cleanly
            self.reg.set_alias("TESTSN5678", alias="改名后测试机")
            entries_after = [e.name for e in self.paths.by_name_dir.iterdir()]
            self.assertFalse(any("无特权测试机" in name for name in entries_after))
            self.assertTrue(any("改名后测试机__TESTSN5678" in name for name in entries_after))

    def test_component_replacement_detection_and_accessory_update(self) -> None:
        dev = DeviceIdentity(serial="SN_REPLACE_1", platform="iphone", model_id="iPhone18,1", model_name="iPhone 17 Pro", os_version="27.3", build_version="24C69")
        r1 = AnalysisResult(
            generated_at="2026-12-01T10:00:00",
            device=dev,
            snapshot=SnapshotMeta(snapshot_id="2026-12-01_snap", device_serial=dev.serial, platform="iphone", source_type="sysdiagnose_tar", captured_at="2026-12-01T10:00:00"),
            health_score=92,
            components=[ComponentInfo(category="battery_pack", slot="battery_pack", display_label="电池封装模组", raw_serial="F5D_OLD_001", supplier="德赛电池")],
            accessories=[AccessoryInfo(accessory_key="AP_SN_1", category="airpods", name="AirPods Pro 3", model="A3122", serial="AP_SN_1", firmware="9B40", host_serial=dev.serial, last_seen_at="2026-12-01T10:00:00")],
        )
        ch1 = self.wh.save_analysis(r1)
        self.assertEqual(ch1, [])

        r2 = AnalysisResult(
            generated_at="2026-12-25T10:00:00",
            device=dev,
            snapshot=SnapshotMeta(snapshot_id="2026-12-25_snap", device_serial=dev.serial, platform="iphone", source_type="sysdiagnose_tar", captured_at="2026-12-25T10:00:00"),
            health_score=96,
            components=[ComponentInfo(category="battery_pack", slot="battery_pack", display_label="电池封装模组", raw_serial="F8Y_NEW_002", supplier="欣旺达")],
            accessories=[AccessoryInfo(accessory_key="AP_SN_1", category="airpods", name="AirPods Pro 3", model="A3122", serial="AP_SN_1", firmware="9B47", host_serial=dev.serial, last_seen_at="2026-12-25T10:00:00")],
        )
        ch2 = self.wh.save_analysis(r2)
        self.assertEqual(len(ch2), 1)
        self.assertEqual(ch2[0]["old_serial"], "F5D_OLD_001")
        self.assertEqual(ch2[0]["new_serial"], "F8Y_NEW_002")

        accs = self.wh.get_all_accessories(dev.serial)
        self.assertEqual(len(accs), 1)
        self.assertEqual(accs[0]["firmware"], "9B47")

    def test_tar_path_traversal_blocked_and_punctuation_serial_fallback(self) -> None:
        import io
        import tarfile
        from sysdiag_lens.ingest.archive_reader import SnapshotReader
        from sysdiag_lens.ingest.detector import detect_source

        tar_p = self.tmp / "malicious.tar.gz"
        with tarfile.open(tar_p, "w:gz") as tf:
            def add_bytes(name: str, data: bytes) -> None:
                ti = tarfile.TarInfo(name=name)
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))

            add_bytes("sysdiagnose_2026.12.25_12-00-00+0800_iPhone-OS_iPhone_24C69/ioreg/IOService.txt", b'"Serial" = "F5D00000000000TEST"\n')
            add_bytes("../../escaped_top.txt", b"bad")
            add_bytes("ioreg/../../escaped_nested.txt", b"bad")
            add_bytes("ioreg\\..\\..\\escaped_win.txt", b"bad")

        cache_dir = self.tmp / "cache_extract"
        reader = SnapshotReader(tar_p, cache_dir=cache_dir)
        reader.ensure_extracted()
        self.assertTrue((cache_dir / "ioreg/IOService.txt").is_file())
        self.assertFalse((self.tmp / "escaped_top.txt").exists())
        self.assertFalse((self.tmp / "escaped_nested.txt").exists())
        self.assertFalse((self.tmp / "escaped_win.txt").exists())

        # Punctuation-only serial must fall back to UNSERIALIZED_* rather than empty string
        bad_ips = self.tmp / "Analytics-2026-12-25-140000.ips"
        bad_ips.write_text(
            json.dumps({"bug_type": "193", "os_version": "iPhone OS 27.3 (24C69)"}) + "\n"
            + json.dumps({"message": {"SerialNumber": "...", "deviceModel": "iPhone18,1"}}) + "\n",
            encoding="utf-8",
        )
        ident, _, _ = detect_source(bad_ips, self.kb)
        self.assertFalse(ident.serial_known)
        self.assertTrue(ident.serial.startswith("UNSERIALIZED_"))

    def test_cli_alias_lookup_and_graceful_errors(self) -> None:
        from sysdiag_lens.cli import main

        # Put an unsupported file alongside a valid .ips in inbox/
        (self.paths.inbox_dir / "notes.txt").write_text("not a diagnostic archive", encoding="utf-8")
        ips_file = self.paths.inbox_dir / "Analytics-2026-12-25-150000.ips"
        ips_file.write_text(
            json.dumps({"bug_type": "193", "os_version": "iPhone OS 27.3 (24C69)", "timestamp": "2026-12-25 15:00:00"}) + "\n"
            + json.dumps({"message": {"SerialNumber": "TESTSN9999", "deviceModel": "iPhone18,1", "last_value_CycleCount": 0}}) + "\n",
            encoding="utf-8",
        )
        rc_ing = main(["--root", str(self.tmp), "ingest", "--alias", "备用测试机", "--analyze"])
        self.assertEqual(rc_ing, 0)
        # Query trend and device show by remark alias instead of raw serial
        self.assertEqual(main(["--root", str(self.tmp), "trend", "备用测试机"]), 0)
        self.assertEqual(main(["--root", str(self.tmp), "device", "show", "备用测试机"]), 0)
        # Graceful non-zero return code without traceback when comparing missing snapshots
        self.assertEqual(main(["--root", str(self.tmp), "compare", "MISSING_A", "MISSING_B"]), 1)

    def test_cli_corrupted_archive_graceful_error(self) -> None:
        import contextlib
        import io
        from sysdiag_lens.cli import main

        corrupt_tar = self.tmp / "sysdiagnose_2026.12.25_12-00-00+0800_iPhone-OS_iPhone_24C69.tar.gz"
        corrupt_tar.write_bytes(b"\x1f\x8b\x08\x00CORRUPTED_TRUNCATED_GZIP_STREAM")

        err_buf = io.StringIO()
        out_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = main(["--root", str(self.tmp), "ingest", str(corrupt_tar), "--copy", "--analyze"])
        self.assertEqual(rc, 1)
        self.assertIn("压缩包损坏", err_buf.getvalue())
        self.assertNotIn("Traceback", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
