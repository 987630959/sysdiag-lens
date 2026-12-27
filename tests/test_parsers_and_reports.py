"""Unit tests for Markdown and HTML dashboard rendering and diagnostic rules."""
from __future__ import annotations

import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sysdiag_lens.analyzers.rules import evaluate_snapshot
from sysdiag_lens.models import AccessoryInfo, AnalysisResult, ComponentInfo, DeviceIdentity, Finding, SnapshotMeta
from sysdiag_lens.reporting.html_dashboard import render_fleet_html, render_snapshot_html
from sysdiag_lens.reporting.markdown import render_fleet_markdown, render_snapshot_markdown, render_trend_markdown


class TestParsersAndReports(unittest.TestCase):
    def test_rules_and_report_rendering(self) -> None:
        sections = {
            "battery": {
                "current": {"cycle_count": 379, "design_capacity_mah": 3945, "nominal_capacity_mah": 3549, "ios_reported_health_pct": 90, "real_nominal_health_pct": 89.96, "weighted_ra_mohm": 96, "lifetime_max_temp_c": 52.6},
                "degradation": {"avg_cycles_per_day": 1.02, "projected_cycles_per_year": 372, "est_total_cycles_at_80pct": 750, "est_remaining_cycles_to_80pct": 371},
                "daily_history": [{"date": "2026-01-01", "cycle_count": 10, "max_capacity_pct": 100, "nominal_capacity": 4000, "weighted_ra": 80}, {"date": "2026-12-25", "cycle_count": 379, "max_capacity_pct": 90, "nominal_capacity": 3549, "weighted_ra": 96}],
                "recent_telemetry": {"temp_avg_c": 28.5, "temp_max_c": 48.7, "samples_over_45c": 5, "recent_series": [{"t": "2026-12-25T10:00:00", "level": 80, "temp_c": 28}, {"t": "2026-12-25T12:00:00", "level": 95, "temp_c": 32}]},
                "adapters": [{"watts": 45, "is_wireless": False, "manufacturer": "USB-C PD", "model": "", "count": 3, "last_seen": "2026-12-25T12:00:00"}],
            },
            "storage": {
                "summary": {"container_total_gb": 255.0, "container_avail_gb": 16.0, "container_used_gb": 239.0, "container_used_pct": 93.7, "mobile_user_data_gb": 123.0, "var_system_data_gb": 99.0, "root_os_gb": 9.1, "preboot_gb": 7.4},
                "nand_health": {"grown_bad_blocks": 0, "factory_bad_blocks": 53, "max_eol_percent": 3},
            },
            "thermal": {"thermal_model": {"temp_avg_c": 29.0, "temp_max_c": 42.0, "sys_power_avg_w": 2.4, "sys_power_max_w": 8.5}},
            "stability": {"process_exits": {"jetsam_kills": 3661, "signal_crashes": 552, "runningboard_kills": 613}},
            "network": {"wifi": {"recovery_total": 12, "roam_total": 45, "roam_latency_avg_ms": 22.0}},
            "hardware": {"avg_supplier_score": 93.5},
        }
        comps = [ComponentInfo(category="display_panel", slot="display_panel", display_label="屏幕面板", raw_serial="G9N123", prefix="G9N", supplier="Samsung Display", tier="S", tier_label="旗舰批次", tier_score=100, fdr_verified=True)]
        score, sub, findings = evaluate_snapshot(sections, comps, [])
        self.assertGreaterEqual(score, 50)
        self.assertLessEqual(score, 100)
        self.assertTrue(any(f.category == "storage" and f.severity == "warning" for f in findings))

        res = AnalysisResult(
            generated_at="2026-12-25T14:00:00",
            device=DeviceIdentity(serial="TESTSN0001", platform="iphone", model_id="iPhone18,1", model_name="iPhone 17 Pro", os_version="27.3", build_version="24C69"),
            snapshot=SnapshotMeta(snapshot_id="2026-12-25_131920_iOS27.3_24C69", device_serial="TESTSN0001", platform="iphone", source_type="sysdiagnose_tar", captured_at="2026-12-25T13:19:20+08:00"),
            health_score=score,
            sub_scores=sub,
            findings=findings,
            components=comps,
            accessories=[AccessoryInfo(accessory_key="TESTAP0001", category="airpods", name="AirPods Pro 3", model="A3122", serial="TESTAP0001", firmware="9B47", host_serial="TESTSN0001")],
            sections=sections,
        )
        md = render_snapshot_markdown(res)
        self.assertIn("Samsung Display", md)
        self.assertIn("AirPods Pro 3", md)
        self.assertIn("商标声明", md)
        self.assertIn("Apple Inc.", md)

        trend_md = render_trend_markdown({"device": {"serial": "TESTSN0001", "platform": "iphone"}, "snapshots": []})
        self.assertIn("商标声明", trend_md)

        fleet_md = render_fleet_markdown({"generated_at": "2026-12-25", "device_count": 0, "accessory_count": 0, "devices": [], "accessories": []})
        self.assertIn("商标声明", fleet_md)

        html_out = render_snapshot_html(res)
        self.assertIn("window.__REPORT_DATA__", html_out)
        self.assertIn("G9N123", html_out)
        self.assertIn('class="redactable"', html_out)
        self.assertIn("togglePrivacy()", html_out)
        self.assertIn("sysdiag_lens_theme", html_out)
        self.assertIn("商标声明", html_out)
        self.assertIn("site-footer", html_out)
        self.assertNotIn("</script></script>", html_out)

        fleet_html = render_fleet_html({"generated_at": "2026-12-25", "device_count": 1, "accessory_count": 1, "devices": [], "accessories": []})
        self.assertIn("SysDiagLens", fleet_html)
        self.assertIn("togglePrivacy()", fleet_html)
        self.assertIn("商标声明", fleet_html)

    def test_html_xss_escaping_and_allowlists(self) -> None:
        import json
        import re
        import shutil
        import subprocess

        xss_img = '<img src=x onerror="window.__XSS__=1">'
        xss_attr = 'S" onmouseover="window.__XSS__=2" data-x="'
        xss_script_break = '</script><script>window.__XSS__=3</script><!--'

        malicious_sections = {
            "battery": {
                "current": {
                    "cycle_count": xss_img,  # type: ignore[dict-item]
                    "ios_reported_health_pct": xss_img,  # type: ignore[dict-item]
                    "real_nominal_health_pct": xss_script_break,  # type: ignore[dict-item]
                    "weighted_ra_mohm": xss_img,  # type: ignore[dict-item]
                },
                "degradation": {"avg_cycles_per_day": xss_img},
                "daily_history": [],
                "recent_telemetry": {"temp_max_c": xss_img, "recent_series": []},
                "adapters": [{"watts": xss_img, "is_wireless": False, "manufacturer": xss_img, "model": xss_attr, "count": xss_img, "last_seen": xss_img}],
            },
            "storage": {
                "summary": {
                    "container_total_gb": xss_img,
                    "container_avail_gb": xss_img,
                    "container_used_pct": xss_img,
                    "mobile_user_data_gb": xss_img,
                },
                "nand_health": {"grown_bad_blocks": xss_img, "max_eol_percent": xss_img},
            },
            "power_apps": {
                "screen_on_24h_min": xss_img,
                "apps_10d": [{"name": xss_img, "bundle_id": xss_attr, "energy_pct_ios": xss_img, "energy_share_pct": xss_img, "fg_min": xss_img, "bg_min": xss_img, "top_subsystem": xss_img}],
                "subsystem_totals": {xss_img: xss_img},
                "top_network_processes": [{"process": xss_img, "wifi_mb": xss_img, "cell_mb": xss_img, "total_mb": xss_img}],
            },
            "stability": {
                "jetsam_snapshot": {"top_memory_processes": [{"name": xss_img, "footprint_mb": xss_img, "peak_mb": xss_img, "priority": xss_attr}]},
                "process_exits": {"jetsam_kills": xss_img, "top_jetsam_killed": [{"process": xss_img, "count": xss_img}]},
            },
            "hardware": {
                "avg_supplier_score": xss_img,
                "model_bom": {
                    "family": xss_img,
                    "headline": xss_img,
                    "subsystems": [
                        {
                            "key": "display",
                            "title": xss_img,
                            "spec": xss_img,
                            "detectable": True,
                            "detect_note": xss_img,
                            "perceptibility": "medium",
                            "perceptibility_label": xss_img,
                            "perceptibility_color": 'warn" onclick="window.__XSS__=4',
                            "summary": xss_img,
                            "rational_advice": xss_img,
                            "matched_suppliers": [],
                            "detected_components": [],
                            "suppliers": [
                                {
                                    "name": xss_img,
                                    "codes": [xss_img],
                                    "tier": xss_attr,
                                    "role": xss_img,
                                    "tech_diff": xss_img,
                                    "pros": xss_img,
                                    "cons": xss_img,
                                    "matched": True,
                                    "matched_parts": [xss_img],
                                }
                            ],
                        }
                    ],
                },
                "bom_catalog": {
                    "models": {"iPhone18,1": {"family": xss_img, "release_year": xss_img, "headline": xss_img, "blueprints": []}},
                    "blueprints": {},
                    "perceptibility_levels": {},
                },
            },
        }
        res = AnalysisResult(
            generated_at="2026-12-25T14:00:00",
            device=DeviceIdentity(serial='SN"><img src=x onerror=1>', platform="iphone", model_id="iPhone18,1", model_name=xss_img, memory_gb=xss_img, disk_gb=xss_img),  # type: ignore[arg-type]
            snapshot=SnapshotMeta(snapshot_id=xss_img, device_serial="TESTSN0001", platform="iphone", source_type="sysdiagnose_tar", captured_at=xss_img),
            health_score=xss_img,  # type: ignore[arg-type]
            sub_scores={xss_img: xss_img},  # type: ignore[dict-item]
            findings=[Finding(category="battery", severity='critical" onmouseover="window.__XSS__=5', title=xss_img, detail=xss_script_break, recommendation=xss_img, metric_value=xss_img)],
            components=[ComponentInfo(category="display_panel", slot="display_panel", display_label=xss_img, raw_serial=xss_attr, prefix=xss_img, supplier=xss_img, tier=xss_attr, tier_label=xss_img, tier_score=100, notes=xss_img)],
            accessories=[AccessoryInfo(accessory_key="A1", category=xss_img, name=xss_img, model=xss_attr, serial=xss_img, firmware=xss_img, host_serial="TESTSN0001", metrics={xss_img: xss_img})],
            sections=malicious_sections,
        )
        snap_html = render_snapshot_html(res)
        # Script tag breakout must be escaped
        self.assertEqual(len(re.findall(r"</script>", snap_html, flags=re.I)), 1)
        self.assertNotIn("<!--", snap_html.split("<script>", 1)[1])

        fleet_html = render_fleet_html(
            {
                "generated_at": xss_img,
                "device_count": xss_img,
                "accessory_count": xss_img,
                "devices": [
                    {
                        "platform": xss_img,
                        "serial": xss_attr,
                        "alias": xss_img,
                        "model_name": xss_img,
                        "model_id": "iPhone18,1",
                        "latest_os_version": xss_img,
                        "latest_build_version": xss_img,
                        "latest_health_score": xss_img,
                        "component_count": xss_img,
                        "accessory_count": xss_img,
                        "snapshot_count": xss_img,
                        "latest_snapshot": {
                            "summary": {
                                "ios_health_pct": xss_img,
                                "real_health_pct": xss_img,
                                "cycle_count": xss_img,
                                "storage_avail_gb": xss_img,
                                "storage_total_gb": xss_img,
                                "nand_eol_pct": xss_img,
                                "avg_supplier_score": xss_img,
                            }
                        },
                    }
                ],
                "accessories": [{"host_serial": xss_img, "category": xss_img, "name": xss_img, "model": xss_attr, "serial": xss_img, "firmware": xss_img, "last_seen_at": xss_img}],
            }
        )
        self.assertEqual(len(re.findall(r"</script>", fleet_html, flags=re.I)), 1)

        node_bin = shutil.which("node")
        if node_bin:
            # Execute the embedded dashboard scripts in a minimal DOM harness and inspect all rendered innerHTML outputs
            harness = r"""
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const elements = {};
function makeEl(id) {
  return {
    id, innerHTML: '', textContent: '', value: '__current__', dataset: { theme: 'light', tab: 'overview', raw: '', masked: '' },
    style: {},
    classList: { toggle(){}, add(){}, remove(){} },
    addEventListener(){},
    querySelectorAll(){ return []; },
    closest(){ return { classList: { toggle(){} } }; },
    parentElement: { querySelectorAll(){ return []; } },
    getBoundingClientRect(){ return { left: 0, top: 0, width: 100 }; },
    setAttribute(){}
  };
}
global.window = global;
global.localStorage = { getItem(){ return null; }, setItem(){} };
global.document = {
  title: '',
  documentElement: makeEl('html'),
  getElementById(id) { if (!elements[id]) elements[id] = makeEl(id); return elements[id]; },
  querySelectorAll() { return []; }
};
eval(script);
const out = {
  tierTest: typeof tierClass === 'function' ? tierClass('S" onmouseover="alert(1)') : 'N/A',
  sevTest: typeof sevClass === 'function' ? sevClass('critical" onclick="alert(1)') : 'N/A',
  percTest: typeof percClass === 'function' ? percClass('warn" onload="alert(1)') : 'N/A',
  rendered: Object.values(elements).map(e => e.innerHTML).join('\n')
};
console.log(JSON.stringify(out));
"""
            import tempfile

            with tempfile.TemporaryDirectory() as tmpd:
                h_path = Path(tmpd) / "harness.js"
                s_path = Path(tmpd) / "snap.html"
                f_path = Path(tmpd) / "fleet.html"
                h_path.write_text(harness, encoding="utf-8")
                s_path.write_text(snap_html, encoding="utf-8")
                f_path.write_text(fleet_html, encoding="utf-8")

                for target_p, is_snap in ((s_path, True), (f_path, False)):
                    proc = subprocess.run([node_bin, str(h_path), str(target_p)], capture_output=True, text=True, check=True)
                    payload = json.loads(proc.stdout)
                    rendered = payload["rendered"]
                    # Ensure no raw <img or <script tag or event-handler attribute breakout exists in rendered DOM HTML
                    self.assertNotIn("<img ", rendered)
                    self.assertNotIn("<script", rendered.lower())
                    self.assertNotIn('onmouseover="window.__XSS__', rendered)
                    self.assertNotIn('onclick="window.__XSS__', rendered)
                    self.assertNotIn('onerror="window.__XSS__', rendered)
                    if is_snap:
                        self.assertEqual(payload["tierTest"], "pill-Unknown")
                        self.assertEqual(payload["sevTest"], "info")
                        self.assertEqual(payload["percTest"], "info")

    def test_zero_cycle_battery_and_special_sqlite_uri(self) -> None:
        import contextlib
        import os
        import sqlite3
        import tempfile
        from sysdiag_lens.ingest.archive_reader import SnapshotReader
        from sysdiag_lens.parsers import list_tables, open_sqlite_ro
        from sysdiag_lens.parsers.battery import parse_battery

        with tempfile.TemporaryDirectory() as tmp:
            # '?' is forbidden in Windows filenames (WinError 123); still test spaces, '&', '#', '%' on Windows
            dir_name = "dir with spaces & #hash %25" if os.name == "nt" else "dir with spaces & #hash?query"
            root = Path(tmp) / dir_name
            (root / "ioreg").mkdir(parents=True)
            (root / "ioreg/IOService.txt").write_text(
                '+-o AppleSmartBattery  <class AppleSmartBattery, id 0x1>\n'
                '  "CycleCount" = 0\n'
                '  "DesignCapacity" = 3945\n'
                '  "NominalChargeCapacity" = 4010\n',
                encoding="utf-8",
            )
            batt = parse_battery(SnapshotReader(root))
            self.assertEqual(batt["current"]["cycle_count"], 0)
            self.assertEqual(batt["current"]["nominal_capacity_mah"], 4010)

            db_p = root / "test.PLSQL"
            with contextlib.closing(sqlite3.connect(db_p)) as con, con:
                con.execute("CREATE TABLE sample_tbl (id INTEGER)")
            with contextlib.closing(open_sqlite_ro(db_p)) as ro_con:
                self.assertIn("sample_tbl", list_tables(ro_con))

    def test_ips_battery_schema_normalization_and_timestamp(self) -> None:
        import json
        import tempfile
        from sysdiag_lens.config_loader import KnowledgeBase, ProjectPaths
        from sysdiag_lens.ingest.archive_reader import SnapshotReader
        from sysdiag_lens.ingest.detector import detect_source
        from sysdiag_lens.parsers.battery import parse_battery

        paths = ProjectPaths(Path(__file__).resolve().parents[1])
        kb = KnowledgeBase(paths)
        with tempfile.TemporaryDirectory() as tmp:
            ips_p = Path(tmp) / "Analytics-journal.ips.ca.synced"
            ips_p.write_text(
                json.dumps(
                    {
                        "bug_type": "193",
                        "os_version": "iPhone OS 27.3 (24C69)",
                        "timestamp": "2026-12-25 16:00:00.00 +0800",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "message": {
                            "SerialNumber": "TESTIPS0001",
                            "deviceModel": "iPhone18,1",
                            "last_value_CycleCount": 620,
                            "last_value_DesignCapacity": 3945,
                            "last_value_NominalChargeCapacity": 3050,
                            "last_value_AppleRawMaxCapacity": 3090,
                            "last_value_MaximumCapacityPercent": 78,
                            "last_value_WeightedRa": 168,
                            "last_value_MaximumTemperature": 512,
                        }
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            ident, src_type, captured_at = detect_source(ips_p, kb)
            self.assertEqual(src_type, "ips_file")
            self.assertEqual(ident.serial, "TESTIPS0001")
            self.assertEqual(captured_at, "2026-12-25T16:00:00+08:00")

            batt = parse_battery(SnapshotReader(ips_p))
            cur = batt["current"]
            self.assertEqual(cur["cycle_count"], 620)
            self.assertEqual(cur["ios_reported_health_pct"], 78)
            self.assertEqual(cur["nominal_capacity_mah"], 3050)
            self.assertEqual(cur["design_capacity_mah"], 3945)
            self.assertEqual(cur["real_nominal_health_pct"], 77.31)
            self.assertEqual(cur["weighted_ra_mohm"], 168)
            self.assertEqual(cur["lifetime_max_temp_c"], 51.2)

            score, sub_scores, findings = evaluate_snapshot({"battery": batt}, [], [])
            self.assertLess(score, 70)
            self.assertLess(sub_scores["battery"], 70)
            self.assertTrue(any(f.category == "battery" and f.severity == "critical" for f in findings))
            self.assertTrue(any(f.category == "thermal" and f.severity == "warning" for f in findings))

    def test_unified_log_timeout_and_nonzero_exit_handling(self) -> None:
        import subprocess
        import tempfile
        from unittest import mock
        from sysdiag_lens.ingest.archive_reader import SnapshotReader
        from sysdiag_lens.parsers.unified_log import query_unified_logs

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_log_bin = root / "fake_log"
            fake_log_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            (root / "system_logs.logarchive").mkdir()
            reader = SnapshotReader(root)

            with mock.patch("shutil.which", return_value=str(fake_log_bin)):
                with mock.patch(
                    "subprocess.run",
                    side_effect=subprocess.TimeoutExpired(cmd=["log", "show"], timeout=90),
                ):
                    res_timeout = query_unified_logs(reader, preset="thermal")
                    self.assertIn("超时", res_timeout.get("error", ""))

                with mock.patch(
                    "subprocess.run",
                    return_value=subprocess.CompletedProcess(
                        args=["log", "show"],
                        returncode=64,
                        stdout="",
                        stderr="log: invalid predicate syntax",
                    ),
                ):
                    res_err = query_unified_logs(reader, predicate="BAD PREDICATE")
                    self.assertIn("invalid predicate syntax", res_err.get("error", ""))


if __name__ == "__main__":
    unittest.main()
