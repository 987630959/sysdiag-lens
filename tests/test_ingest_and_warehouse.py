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

    def test_mac_tar_xz_appledouble_filtering_and_force_reingest(self) -> None:
        import contextlib
        import io
        import plistlib
        import sqlite3
        import tarfile
        from sysdiag_lens.analyzers.engine import analyze_snapshot
        from sysdiag_lens.reporting.html_dashboard import render_snapshot_html
        from sysdiag_lens.reporting.markdown import render_snapshot_markdown

        # Build two SQLite PLSQL blobs: a tiny empty archived DB and a larger primary CurrentPowerlog.PLSQL
        arch_db_p = self.tmp / "archived_old.PLSQL"
        with contextlib.closing(sqlite3.connect(arch_db_p)) as con, con:
            con.execute("CREATE TABLE dummy (x INTEGER)")
        cur_db_p = self.tmp / "CurrentPowerlog.PLSQL"
        with contextlib.closing(sqlite3.connect(cur_db_p)) as con, con:
            con.execute("CREATE TABLE PLBatteryAgent_EventInterval_Charging (id INTEGER)")
            con.executemany("INSERT INTO PLBatteryAgent_EventInterval_Charging VALUES (?)", [(i,) for i in range(12)])

        mac_tar = self.tmp / "sysdiagnose_2026.12.25_14-30-00+0800_macOS_Work_MacBook_Pro_24C101_0000.tar.xz"
        prefix = "sysdiagnose_2026.12.25_14-30-00+0800_macOS_Work_MacBook_Pro_24C101_0000"
        with tarfile.open(mac_tar, "w:xz") as tf:
            def add_bytes(rel: str, data: bytes) -> None:
                ti = tarfile.TarInfo(name=f"{prefix}/{rel}")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))

            sv_bytes = plistlib.dumps({"ProductName": "macOS", "ProductVersion": "15.2", "ProductBuildVersion": "24C101"})
            add_bytes("SystemVersion.plist", sv_bytes)
            add_bytes(".DS_Store", b"\x00\x00\x00\x01Bud1")
            add_bytes(
                "system_profiler/SPHardwareDataType.txt",
                (
                    "Hardware Overview:\n"
                    "  Model Name: MacBook Pro\n"
                    "  Model Identifier: Mac16,7\n"
                    "  Model Number: MX2H3CH/A\n"
                    "  Chip: Apple M4 Pro\n"
                    "  Memory: 24 GB\n"
                    "  Serial Number (system): TESTMAC0001\n"
                ).encode("utf-8"),
            )
            add_bytes(
                "system_profiler/SPPowerDataType.txt",
                "Health Information:\n  Cycle Count: 42\n  Condition: Normal\n  Maximum Capacity: 97%\n".encode("utf-8"),
            )
            add_bytes(
                "ioreg.txt",
                (
                    '+-o AppleSmartBattery  <class AppleSmartBattery, id 0x100>\n'
                    '  "BatteryInvalidWakeSeconds" = 30\n'
                    '  "Temperature" = 3031\n'
                    '  "DesignCapacity" = 6249\n'
                    '  "NominalChargeCapacity" = 6080\n'
                ).encode("utf-8"),
            )
            add_bytes(
                "disks.txt",
                (
                    "*** diskutil list ***\n"
                    "/dev/disk0 (internal, physical):\n"
                    "   1: APFS Container Scheme - 1.0 TB disk3\n\n"
                    "Filesystem     Size   Used  Avail Capacity iused      ifree %iused  Mounted on\n"
                    "/dev/disk3s1s1 926G    11G    14G    44%  420000 140000000    0%   /\n"
                    "/dev/disk3s5   926G   900G    14G    99% 2840000 140000000    2%   /System/Volumes/Data\n"
                    "/dev/disk3s4   926G   2.0G    14G    13%      10 140000000    0%   /System/Volumes/VM\n"
                ).encode("utf-8"),
            )
            # Poison AppleDouble file that sorts before CurrentPowerlog.PLSQL
            add_bytes("logs/powerlogs/._CurrentPowerlog.PLSQL", b"\x00\x05\x16\x07APPLEDOUBLE_GARBAGE")
            add_bytes("logs/powerlogs/archived_old.PLSQL", arch_db_p.read_bytes())
            add_bytes("logs/powerlogs/CurrentPowerlog.PLSQL", cur_db_p.read_bytes())

        dev, snap, existed = ingest_path(mac_tar, self.paths, self.kb, self.reg, move=False)
        self.assertFalse(existed)
        self.assertEqual(dev.platform, "mac")
        self.assertEqual(dev.serial, "TESTMAC0001")
        self.assertEqual(dev.model_id, "Mac16,7")
        self.assertEqual(dev.region_code, "CH/A")
        self.assertEqual(snap.build_version, "24C101")

        archived_tar = self.paths.root / snap.raw_path / snap.archive_filename
        res = analyze_snapshot(dev, snap, archived_tar, self.paths, self.kb, self.wh, self.reg, keep_extracted=False)
        self.assertEqual(res.device.memory_gb, 24.0)
        # 3031 * 0.1 K - 273.15 = 29.95 C (must not be treated as 30.31 C)
        self.assertEqual(res.sections["battery"]["current"]["current_temp_c"], 29.95)
        self.assertEqual(res.sections["battery"]["current"]["ios_reported_health_pct"], 97)
        self.assertEqual(res.sections["battery"]["current"]["cycle_count"], 42)
        # Primary CurrentPowerlog.PLSQL must be read despite ._CurrentPowerlog.PLSQL and archived_old.PLSQL
        self.assertEqual(res.sections["battery"]["recent_telemetry"]["charging_sessions_count"], 12)
        # Multi-section Mac disks.txt and low-space warning must reference /System/Volumes/Data without 'None GB'
        self.assertEqual(res.sections["storage"]["summary"]["mac_data_gb"], 900.0)
        storage_findings = [f for f in res.findings if f.category == "storage"]
        self.assertTrue(any("/System/Volumes/Data" in f.detail and "None" not in f.detail for f in storage_findings))
        md_out = render_snapshot_markdown(res)
        html_out = render_snapshot_html(res)
        self.assertIn("/System/Volumes/Data", md_out)
        self.assertIn("/System/Volumes/Data", html_out)

        # Verify directory ingest --force twice never nests directories or raises shutil.Error
        for attempt in range(2):
            src_dir = self.tmp / f"work_stage_{attempt}" / "sysdiagnose_2026.12.25_15-00-00+0800_macOS_Mac16,7_24C101"
            src_dir.mkdir(parents=True)
            (src_dir / "SystemVersion.plist").write_bytes(sv_bytes)
            (src_dir / ".DS_Store").write_bytes(b"ignore")
            (src_dir / "SPHardwareDataType.txt").write_text(
                "Model Identifier: Mac16,7\nSerial Number (system): TESTMACFORCE1\n",
                encoding="utf-8",
            )
            d_f, s_f, _ = ingest_path(src_dir, self.paths, self.kb, self.reg, move=True, force=True)
            archived_dir = self.paths.root / s_f.raw_path / s_f.archive_filename
            self.assertTrue(archived_dir.is_dir())
            self.assertFalse((archived_dir / src_dir.name).exists())
            self.assertEqual(d_f.serial, "TESTMACFORCE1")

    def test_out_of_order_historical_snapshot_preserves_latest_state(self) -> None:
        dev_new = DeviceIdentity(
            serial="TESTOOO0001",
            platform="iphone",
            model_id="iPhone18,1",
            model_name="iPhone 17 Pro",
            os_version="27.3",
            build_version="24C69",
        )
        r_new = AnalysisResult(
            generated_at="2026-12-25T12:00:00",
            device=dev_new,
            snapshot=SnapshotMeta(
                snapshot_id="2026-12-25_new",
                device_serial=dev_new.serial,
                platform="iphone",
                source_type="sysdiagnose_tar",
                captured_at="2026-12-25T12:00:00",
                os_version="27.3",
                build_version="24C69",
            ),
            health_score=88,
            components=[ComponentInfo(category="battery_pack", slot="battery_pack", display_label="电池封装模组", raw_serial="F8Y_NEW_002", supplier="欣旺达")],
            accessories=[AccessoryInfo(accessory_key="AP_OOO_1", category="airpods", name="AirPods Pro 3", model="A3122", serial="AP_OOO_1", firmware="9B47", host_serial=dev_new.serial, last_seen_at="2026-12-25T12:00:00")],
        )
        self.assertEqual(self.wh.save_analysis(r_new), [])

        # Backfill an older snapshot from 6 months earlier with older OS, higher score, and pre-repair battery
        dev_old = DeviceIdentity(
            serial="TESTOOO0001",
            platform="iphone",
            model_id="iPhone18,1",
            model_name="iPhone 17 Pro",
            os_version="26.5",
            build_version="23F70",
        )
        r_old = AnalysisResult(
            generated_at="2026-12-26T10:00:00",
            device=dev_old,
            snapshot=SnapshotMeta(
                snapshot_id="2026-06-01_old",
                device_serial=dev_old.serial,
                platform="iphone",
                source_type="sysdiagnose_tar",
                captured_at="2026-06-01T09:00:00",
                os_version="26.5",
                build_version="23F70",
            ),
            health_score=99,
            components=[ComponentInfo(category="battery_pack", slot="battery_pack", display_label="电池封装模组", raw_serial="F5D_OLD_001", supplier="德赛电池")],
            accessories=[AccessoryInfo(accessory_key="AP_OOO_1", category="airpods", name="AirPods Pro 3", model="A3122", serial="AP_OOO_1", firmware="9B40", host_serial=dev_old.serial, last_seen_at="2026-06-01T09:00:00")],
        )
        changes_backfill = self.wh.save_analysis(r_old)
        self.assertEqual(changes_backfill, [])

        trend = self.wh.get_device_trend("TESTOOO0001")
        self.assertEqual(trend["device"]["first_seen_at"], "2026-06-01T09:00:00")
        self.assertEqual(trend["device"]["last_seen_at"], "2026-12-25T12:00:00")
        self.assertEqual(trend["device"]["latest_os_version"], "27.3")
        self.assertEqual(trend["device"]["latest_build_version"], "24C69")
        self.assertEqual(trend["device"]["latest_health_score"], 88)
        self.assertEqual(trend["components"][0]["raw_serial"], "F8Y_NEW_002")
        self.assertEqual(trend["accessories"][0]["firmware"], "9B47")

    def test_windows_colons_truncated_gz_cli_oserror_and_junction_cleanup(self) -> None:
        import contextlib
        import io
        import plistlib
        import tarfile
        import types
        from unittest import mock
        from sysdiag_lens.analyzers.engine import analyze_snapshot
        from sysdiag_lens.cli import main
        from sysdiag_lens.ingest.archive_reader import sanitize_rel_path_for_fs

        # 1. Verify Windows path sanitizer handles colons, wildcards, trailing dots/spaces, and reserved names
        self.assertEqual(
            sanitize_rel_path_for_fs("WiFi/Entity_2026-12-25_13:19:47.595_Recovery.csv.tgz", force_windows=True),
            "WiFi/Entity_2026-12-25_13_19_47.595_Recovery.csv.tgz",
        )
        self.assertEqual(
            sanitize_rel_path_for_fs('errors/NUL.txt', force_windows=True),
            "errors/_NUL.txt",
        )
        self.assertEqual(
            sanitize_rel_path_for_fs('crashes_and_spins/bad<>:"|?*name. . ', force_windows=True),
            "crashes_and_spins/bad_______name",
        )

        # 2. Build a nested WiFi Recovery.csv.tgz containing an AppleDouble ._Recovery.csv and real Recovery.csv
        nested_buf = io.BytesIO()
        with tarfile.open(fileobj=nested_buf, mode="w:gz") as ntf:
            def add_nested(name: str, data: bytes) -> None:
                ti = tarfile.TarInfo(name=name)
                ti.size = len(data)
                ntf.addfile(ti, io.BytesIO(data))

            add_nested("._Recovery.csv", b"\x00\x05\x16\x07APPLEDOUBLE_BINARY_JUNK")
            add_nested("Recovery.csv", b"recoveryReason,recoveryType\nBeaconLoss,Reassoc\n")
        nested_tgz_bytes = nested_buf.getvalue()

        # 3. Create a truncated/renamed .gz tarball (no .tar.gz suffix, no timestamp in outer filename)
        #    with colon-timestamped WiFi files and AppleDouble ._* inside
        trunc_gz = self.tmp / "wechat_truncated_iP.gz"
        root_prefix = "sysdiagnose_2026.12.25_13-19-20+0800_iPhone-OS_iPhone_24C69"
        sv_bytes = plistlib.dumps(
            {"ProductName": "iPhone OS", "ProductVersion": "27.3", "ProductBuildVersion": "24C69"}
        )
        with tarfile.open(trunc_gz, "w:gz") as tf:
            def add_member(rel_name: str, data: bytes) -> None:
                ti = tarfile.TarInfo(name=f"{root_prefix}/{rel_name}")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))

            add_member("logs/SystemVersion/SystemVersion.plist", sv_bytes)
            add_member(
                "ioreg/IODeviceTree.txt",
                b'"IOPlatformSerialNumber" = "TESTWINCOLON1"\n"model" = <"iPhone18,1">\n',
            )
            add_member("WiFi/._Entity_2026-12-25_13:19:47.595_WiFiStat.csv.tgz", b"\x00\x05\x16\x07JUNK")
            add_member("WiFi/Entity_2026-12-25_13:19:47.595_Recovery.csv.tgz", nested_tgz_bytes)
            add_member("errors/NUL.txt", b"non-critical error log\n")

        dev, snap, existed = ingest_path(trunc_gz, self.paths, self.kb, self.reg, move=False)
        self.assertFalse(existed)
        self.assertEqual(dev.serial, "TESTWINCOLON1")
        self.assertEqual(dev.platform, "iphone")
        # Timestamp must be recovered from internal tar root directory, not file download mtime
        self.assertEqual(snap.captured_at, "2026-12-25T13:19:20+08:00")
        self.assertIn("2026-12-25_131920_iOS27.3_24C69", snap.snapshot_id)

        archived_gz = self.paths.root / snap.raw_path / snap.archive_filename
        res = analyze_snapshot(dev, snap, archived_gz, self.paths, self.kb, self.wh, self.reg, keep_extracted=True)
        self.assertEqual(res.sections["network"]["wifi"]["recovery_total"], 1)

        # 4. CLI must distinguish local filesystem OSError from corrupt archive errors
        err_buf = io.StringIO()
        out_buf = io.StringIO()
        with (
            mock.patch("sysdiag_lens.cli.analyze_snapshot", side_effect=OSError(22, "Invalid argument")),
            contextlib.redirect_stdout(out_buf),
            contextlib.redirect_stderr(err_buf),
        ):
            rc_err = main(["--root", str(self.tmp), "analyze", "TESTWINCOLON1"])
        self.assertEqual(rc_err, 1)
        self.assertIn("本地文件系统读写或解压路径失败", err_buf.getvalue())
        self.assertNotIn("压缩包可能已截断或损坏", err_buf.getvalue())

        # 5. Simulate _winapi.CreateJunction creating an empty dir then failing (e.g. on exFAT):
        #    empty dir must be removed and replaced by .link.json
        fake_winapi = types.SimpleNamespace()

        def _failing_junction(src: str, dst: str) -> None:
            Path(dst).mkdir(parents=True, exist_ok=True)
            raise OSError(1, "Incorrect function (non-NTFS volume)")

        fake_winapi.CreateJunction = _failing_junction
        link_base = self.paths.by_name_dir / "exfat_test__TESTWINCOLON1"
        dev_dir = self.paths.raw_dir / "iphone" / "TESTWINCOLON1"
        with (
            mock.patch("sysdiag_lens.config_loader.os.name", "nt"),
            mock.patch.object(Path, "symlink_to", side_effect=OSError(1314, "Privilege not held")),
            mock.patch.dict(sys.modules, {"_winapi": fake_winapi}),
        ):
            self.reg._create_by_name_link(link_base, dev_dir, "data/raw/iphone/TESTWINCOLON1", "TESTWINCOLON1")
        self.assertFalse(link_base.exists())
        self.assertTrue((self.paths.by_name_dir / "exfat_test__TESTWINCOLON1.link.json").is_file())

        # 6. Single non-critical member OSError during extraction is skipped & logged without aborting snapshot
        from sysdiag_lens.ingest.archive_reader import SnapshotReader

        cache_tol = self.tmp / "cache_member_oserror"
        orig_open = Path.open

        def _flaky_open(path_self: Path, mode: str = "r", *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
            if "wb" in mode and "NUL.txt" in path_self.name:
                raise OSError(22, "Simulated Windows filename/MAX_PATH failure on non-critical member")
            return orig_open(path_self, mode, *args, **kwargs)  # type: ignore[arg-type]

        reader_tol = SnapshotReader(trunc_gz, cache_dir=cache_tol)
        with mock.patch.object(Path, "open", _flaky_open):
            extracted_root = reader_tol.ensure_extracted()
        self.assertIsNotNone(extracted_root)
        self.assertEqual(len(reader_tol.extraction_warnings), 1)
        self.assertTrue((cache_tol / "ioreg/IODeviceTree.txt").is_file())


if __name__ == "__main__":
    unittest.main()
