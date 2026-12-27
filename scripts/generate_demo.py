#!/usr/bin/env python3
"""Generate a 100% synthetic, privacy-safe demo HTML dashboard (docs/index.html) for GitHub Pages."""
from __future__ import annotations

import argparse
import datetime
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sysdiag_lens.analyzers.rules import evaluate_snapshot
from sysdiag_lens.config_loader import KnowledgeBase, ProjectPaths
from sysdiag_lens.models import AccessoryInfo, AnalysisResult, ComponentInfo, DeviceIdentity, SnapshotMeta
from sysdiag_lens.reporting.html_dashboard import render_snapshot_html


def build_synthetic_result() -> AnalysisResult:
    paths = ProjectPaths(ROOT)
    kb = KnowledgeBase(paths)

    device = DeviceIdentity(
        serial="DEMO00000001",
        serial_known=True,
        platform="iphone",
        model_id="iPhone18,1",
        model_name="iPhone 17 Pro",
        product_name="iPhone OS",
        os_version="27.3",
        build_version="24C69",
        soc="t8150",
        soc_name="Apple A19 Pro",
        region_code="CH/A",
        region_name="中国大陆国行",
        model_number="DEMO1",
        regulatory_model="A3523",
        memory_gb=12.0,
        disk_gb=256.0,
        alias="示例设备 (Demo)",
        note="100% 合成演示数据，不含任何真实个人隐私",
    )

    snapshot = SnapshotMeta(
        snapshot_id="2026-12-25_120000_iOS27.3_24C69_DEMO",
        device_serial=device.serial,
        platform="iphone",
        source_type="sysdiagnose_tar",
        captured_at="2026-12-25T12:00:00+08:00",
        os_version="27.3",
        build_version="24C69",
        capabilities=[
            "hardware_ioreg",
            "fdr_bom",
            "powerlog_plsql",
            "powerlog_epsql",
            "battery_ui",
            "storage_disks",
            "storage_nand_asp",
            "memory_jetsam",
            "wifi_stats",
            "airpods",
        ],
    )

    def mk(cat: str, slot: str, label: str, key: str, raw_sn: str = "", model: str = "", fdr: bool | None = None, src: str = "ioreg/IOService.txt") -> ComponentInfo:
        sup = kb.lookup_supplier(cat, key)
        return ComponentInfo(
            category=cat,
            slot=slot,
            display_label=label,
            raw_serial=raw_sn,
            prefix=key,
            model=model,
            supplier=sup["supplier"],
            tier=sup["tier"],
            tier_label=sup["tier_label"],
            tier_score=sup["tier_score"],
            confidence=sup["confidence"],
            fdr_verified=fdr,
            notes=sup["notes"],
            source_file=src,
        )

    components = [
        mk("display_panel", "display_panel", "屏幕面板 (OLED/LCD)", "G9N", "G9N00000000000DEMO", fdr=True),
        mk("cover_glass", "cover_glass", "屏幕盖板玻璃", "FXR", "FXR00000000000DEMO"),
        mk("dram", "dram_memory", "运行内存 (DRAM)", "samsung", model="12GB LPDDR5 · Samsung (JEDEC 0x01)", src="ioreg/IODeviceTree.txt (chosen)"),
        mk("storage_nand", "storage_ssd", "闪存 / SSD 存储", "kioxia", "000000000000demo", "APPLE SSD AP0256Z · tlc_3d_g5_2p_512 · 3-bit TLC", fdr=True, src="ioreg/IOService.txt + ASPSnapshots"),
        mk("battery_pack", "battery_pack", "电池封装模组", "F5D", "F5D00000000000DEMO"),
        mk("battery_cell", "battery_cell", "电池电芯/制造批次", "GWL", "GWL00000000000DEMO"),
        mk("camera_module", "camera_rear_main", "后置主摄模组", "DNM", "DNM00000000000DEMO"),
        mk("camera_module", "camera_rear_ultrawide", "后置超广角模组", "GCF", "GCF00000000001DEMO"),
        mk("camera_module", "camera_rear_tele", "后置长焦模组", "F0W", "F0W00000000000DEMO"),
        mk("camera_module", "camera_front", "前置摄像头模组", "GCF", "GCF00000000002DEMO"),
        mk("taptic_engine", "taptic_engine", "Taptic Engine 线性马达", "GH9", "GH900000000000DEMO", fdr=True),
        mk("wireless_chip", "wireless_chip", "Wi-Fi / 蓝牙无线芯片", "centauri", model="Centauri (Apple N1)"),
        mk("baseband", "baseband_modem", "蜂窝基带芯片", "qualcomm", model="Snapdragon X80 / FW 2.30.06"),
        mk("sensors", "sensor_bosch", "惯性/环境传感器 (Bosch)", "bosch", model="Bosch"),
        mk("sensors", "sensor_tdk", "惯性/环境传感器 (TDK)", "tdk", model="TDK"),
    ]

    # Synthetic 180-day battery curve
    start_day = datetime.date(2026, 6, 28)
    daily_history = []
    for i in range(180):
        d = (start_day + datetime.timedelta(days=i)).isoformat()
        cycles = int(i * 0.85)
        nom = int(4030 - i * 1.45 + 12 * math.sin(i / 11.0))
        pct = min(100, max(92, round(nom / 3945 * 100)))
        ra = int(78 + i * 0.065 + 2 * math.cos(i / 9.0))
        daily_history.append(
            {
                "date": d,
                "cycle_count": cycles,
                "max_capacity_pct": pct,
                "nominal_capacity": nom,
                "qmax0": nom + 160,
                "weighted_ra": ra,
                "charging_voltage": 4440,
            }
        )

    recent_series = []
    t0 = datetime.datetime(2026, 12, 24, 12, 0)
    for i in range(48):
        t = (t0 + datetime.timedelta(minutes=30 * i)).isoformat(timespec="seconds")
        lvl = max(18, min(100, int(96 - (i % 24) * 3.1 + (28 if i >= 36 else 0))))
        temp = round(25.5 + 5.5 * abs(math.sin(i / 6.0)) + (6.0 if i in (36, 37) else 0.0), 1)
        recent_series.append({"t": t, "level": lvl, "temp_c": temp, "charging": 1 if i >= 36 else 0})

    thermal_series = []
    for i in range(40):
        t = (t0 + datetime.timedelta(minutes=35 * i)).isoformat(timespec="seconds")
        temp = round(26.0 + 9.0 * abs(math.sin(i / 5.0)), 1)
        sys_w = round(4.5 + 18.0 * (abs(math.sin(i / 5.0)) ** 2), 2)
        thermal_series.append({"t": t, "temp_c": temp, "sys_w": sys_w, "pkg_w": round(0.4 + sys_w * 0.12, 2)})

    model_bom = kb.resolve_model_bom(device.model_id, components)
    bom_catalog = kb.get_bom_catalog_for_ui()

    sections = {
        "hardware": {
            "component_count": len(components),
            "avg_supplier_score": 93.8,
            "fdr": {"ap_ticket": "Trusted", "seal_date": "15/06/2026 08:00:00 GMT", "verified_properties_count": 13},
            "nand_asp_health": {"grown_bad_blocks": 0, "factory_bad_blocks": 42, "max_band_cycles": 1480, "max_eol_percent": 2},
            "storage_io_stats": {"bytes_read": 2_450_000_000_000, "bytes_written": 680_000_000_000, "errors_read": 0, "errors_written": 0},
            "model_bom": model_bom,
            "bom_catalog": bom_catalog,
        },
        "battery": {
            "current": {
                "serial": "F5D00000000000DEMO",
                "cycle_count": 152,
                "design_capacity_mah": 3945,
                "nominal_capacity_mah": 3772,
                "raw_max_capacity_mah": 3825,
                "qmax_mah": 3930,
                "ios_reported_health_pct": 96,
                "real_nominal_health_pct": 95.61,
                "real_raw_health_pct": 96.96,
                "weighted_ra_mohm": 90,
                "voltage_mv": 4280,
                "current_soc_pct": 88,
                "lifetime_max_temp_c": 43.2,
                "total_operating_hours": 4120,
            },
            "factory": {"first_use_date": "2026-06-28", "yww": "622", "design_capacity": 3945},
            "swell": {"longevity_predict": 2.91},
            "degradation": {
                "span_start": daily_history[0]["date"],
                "span_end": daily_history[-1]["date"],
                "days_recorded": len(daily_history),
                "cycles_gained": 152,
                "avg_cycles_per_day": 0.85,
                "projected_cycles_per_year": 310,
                "loss_pct_per_100_cycles": 2.85,
                "est_remaining_cycles_to_80pct": 548,
                "est_total_cycles_at_80pct": 700,
                "ra_start_mohm": 78,
                "ra_latest_mohm": 90,
                "ra_delta_mohm": 12,
            },
            "daily_history": daily_history,
            "recent_telemetry": {
                "temp_min_c": 21.4,
                "temp_avg_c": 27.8,
                "temp_max_c": 38.6,
                "samples_over_40c": 0,
                "samples_over_45c": 0,
                "recent_series": recent_series,
                "smart_charging": {"charge_limit_soc": 85, "recommended_limit": 85, "is_limited": 1},
            },
            "adapters": [
                {"watts": 35, "is_wireless": False, "manufacturer": "USB-C PD 充电器", "model": "35W Dual", "count": 14, "last_seen": "2026-12-25T08:30:00"},
                {"watts": 15, "is_wireless": True, "manufacturer": "MagSafe 无线充电器", "model": "Qi2 15W", "count": 9, "last_seen": "2026-12-24T23:15:00"},
            ],
        },
        "power_apps": {
            "screen_on_24h_min": 218.5,
            "screen_off_24h_min": 142.0,
            "last_charge": {"level_pct": 85, "timestamp": "2026-12-25T08:30:00+08:00"},
            "apps_10d": [
                {"name": "Safari", "bundle_id": "com.apple.mobilesafari", "energy_pct_ios": 26, "energy_share_pct": 25.8, "fg_min": 612.0, "bg_min": 12.0, "top_subsystem": "DisplayDynamic"},
                {"name": "Photos", "bundle_id": "com.apple.mobileslideshow", "energy_pct_ios": 18, "energy_share_pct": 17.9, "fg_min": 210.5, "bg_min": 145.0, "top_subsystem": "CPU"},
                {"name": "YouTube", "bundle_id": "com.google.ios.youtube", "energy_pct_ios": 16, "energy_share_pct": 16.2, "fg_min": 385.0, "bg_min": 4.2, "top_subsystem": "DisplayDynamic"},
                {"name": "Music", "bundle_id": "com.apple.Music", "energy_pct_ios": 11, "energy_share_pct": 10.8, "fg_min": 84.0, "bg_min": 420.0, "top_subsystem": "AudioCodec"},
                {"name": "Maps", "bundle_id": "com.apple.Maps", "energy_pct_ios": 9, "energy_share_pct": 9.1, "fg_min": 115.0, "bg_min": 36.0, "top_subsystem": "GPS"},
                {"name": "Camera", "bundle_id": "com.apple.camera", "energy_pct_ios": 8, "energy_share_pct": 8.4, "fg_min": 68.0, "bg_min": 2.0, "top_subsystem": "Camera"},
                {"name": "Mail", "bundle_id": "com.apple.mobilemail", "energy_pct_ios": 6, "energy_share_pct": 6.0, "fg_min": 92.0, "bg_min": 48.0, "top_subsystem": "WiFi-Data"},
                {"name": "Notes", "bundle_id": "com.apple.mobilenotes", "energy_pct_ios": 6, "energy_share_pct": 5.8, "fg_min": 124.0, "bg_min": 18.0, "top_subsystem": "CPU"},
            ],
            "apps_24h": [
                {"name": "Safari", "bundle_id": "com.apple.mobilesafari", "energy_pct_ios": 31, "energy_share_pct": 30.5, "fg_min": 74.0, "bg_min": 2.0, "top_subsystem": "DisplayDynamic"},
                {"name": "YouTube", "bundle_id": "com.google.ios.youtube", "energy_pct_ios": 24, "energy_share_pct": 24.2, "fg_min": 56.0, "bg_min": 0.5, "top_subsystem": "DisplayDynamic"},
                {"name": "Camera", "bundle_id": "com.apple.camera", "energy_pct_ios": 19, "energy_share_pct": 18.8, "fg_min": 22.0, "bg_min": 0.4, "top_subsystem": "Camera"},
                {"name": "Music", "bundle_id": "com.apple.Music", "energy_pct_ios": 14, "energy_share_pct": 14.1, "fg_min": 15.0, "bg_min": 68.0, "top_subsystem": "AudioCodec"},
                {"name": "Notes", "bundle_id": "com.apple.mobilenotes", "energy_pct_ios": 12, "energy_share_pct": 12.4, "fg_min": 34.0, "bg_min": 3.0, "top_subsystem": "CPU"},
            ],
            "subsystem_totals": {
                "DisplayDynamic": 14200.0,
                "CPU": 11850.0,
                "BB": 6420.0,
                "WiFi-Data": 4380.0,
                "GPU": 3910.0,
                "DRAM": 3420.0,
                "Camera": 2860.0,
                "AudioCodec": 1950.0,
            },
            "top_network_processes": [
                {"process": "com.google.ios.youtube", "wifi_mb": 1420.5, "cell_mb": 210.4, "total_mb": 1630.9},
                {"process": "com.apple.mobilesafari", "wifi_mb": 680.2, "cell_mb": 195.8, "total_mb": 876.0},
                {"process": "com.apple.mobileslideshow", "wifi_mb": 540.0, "cell_mb": 12.3, "total_mb": 552.3},
                {"process": "com.apple.Music", "wifi_mb": 310.4, "cell_mb": 145.6, "total_mb": 456.0},
            ],
        },
        "thermal": {
            "thermal_model": {
                "samples": 640,
                "start": "2026-12-18T08:00:00+08:00",
                "end": "2026-12-25T11:55:00+08:00",
                "temp_min_c": 20.5,
                "temp_avg_c": 29.2,
                "temp_max_c": 37.8,
                "sys_power_avg_w": 8.42,
                "sys_power_max_w": 28.60,
                "batt_power_max_w": 21.40,
                "pkg_power_avg_w": 0.48,
                "pkg_power_max_w": 5.20,
            },
            "thermal_series": thermal_series,
            "hot_in_pocket_events": 12,
        },
        "storage": {
            "summary": {
                "container_total_gb": 255.0,
                "container_avail_gb": 78.4,
                "container_used_gb": 176.6,
                "container_used_pct": 69.3,
                "root_os_gb": 9.2,
                "preboot_gb": 7.1,
                "var_system_data_gb": 54.3,
                "mobile_user_data_gb": 106.0,
            },
            "nand_health": {"grown_bad_blocks": 0, "factory_bad_blocks": 42, "max_band_cycles": 1480, "max_eol_percent": 2},
            "cache_delete_total_events": 18,
            "cache_delete_total_purged_gb": 24.6,
        },
        "stability": {
            "memory_vm_stat": {"free_mb": 420.5, "active_mb": 3420.0, "inactive_mb": 3110.0, "wired_mb": 1980.0, "compressed_mb": 1240.0},
            "jetsam_snapshot": {
                "process_count": 412,
                "total_footprint_mb": 7210.4,
                "top_memory_processes": [
                    {"name": "MobileSafari", "footprint_mb": 642.0, "peak_mb": 890.5, "priority": "FG", "fds": 210},
                    {"name": "backboardd", "footprint_mb": 418.2, "peak_mb": 710.0, "priority": "RenderServer", "fds": 28},
                    {"name": "SpringBoard", "footprint_mb": 298.5, "peak_mb": 395.0, "priority": "Home", "fds": 76},
                    {"name": "Photos", "footprint_mb": 265.0, "peak_mb": 440.2, "priority": "Freezer", "fds": 134},
                    {"name": "kernel_task", "footprint_mb": 228.4, "peak_mb": 680.0, "priority": "-", "fds": 0},
                ],
            },
            "crashes": {"total_ips_files": 1, "historical_crash_types": {"App/Daemon Crash": 8, "JetsamEvent": 4}},
            "process_exits": {
                "jetsam_kills": 842,
                "signal_crashes": 46,
                "runningboard_kills": 190,
                "top_jetsam_killed": [
                    {"process": "com.apple.WebKit.WebContent", "count": 112},
                    {"process": "com.apple.photos.ImageConversionService", "count": 64},
                    {"process": "com.apple.Safari.SafeBrowsing", "count": 41},
                ],
            },
        },
        "network": {
            "wifi": {
                "band_hours": {"5GHz": 142.5, "6GHz": 28.4, "2.4GHz": 3.2},
                "roam_total": 18,
                "roam_latency_avg_ms": 48.5,
                "roam_latency_max_ms": 142.0,
                "roam_late_count": 0,
                "roam_ping_pong_count": 1,
                "recovery_total": 3,
                "recovery_reasons": [{"reason": "DNSFailureRecovery-Reassoc-Only", "count": 3}],
            },
            "interfaces": {"total_interfaces": 18, "active_utun_vpn_tunnels": 2},
        },
    }

    accessories = [
        AccessoryInfo(
            accessory_key="DEMOAP000001",
            category="airpods",
            name="AirPods Pro 3 MagSafe 充电盒 (USB-C)",
            model="A3122",
            serial="DEMOAP000001",
            firmware="9B47",
            manufacturer="Apple Inc.",
            host_serial=device.serial,
            last_seen_at="2026-12-24T22:15:00",
            metrics={"daily_log_count": 64},
        ),
        AccessoryInfo(
            accessory_key="watch:Watch7,9:N218bAP",
            category="watch",
            name="Apple Watch Series 10 (46mm GPS)",
            model="Watch7,9",
            firmware="24S310",
            manufacturer="Apple Inc.",
            host_serial=device.serial,
            last_seen_at="2026-12-25T11:40:00",
            metrics={"hw_model": "N218bAP"},
        ),
        AccessoryInfo(
            accessory_key="adapter:wired:35W",
            category="adapter",
            name="35W 有线 USB-C/PD 充电器",
            model="35W",
            manufacturer="USB-C PD",
            host_serial=device.serial,
            last_seen_at="2026-12-25T08:30:00",
            metrics={"watts": 35, "is_wireless": False, "connect_events": 14},
        ),
        AccessoryInfo(
            accessory_key="adapter:wireless:15W",
            category="adapter",
            name="15W 无线/MagSafe 充电器",
            model="Qi2 15W",
            manufacturer="MagSafe",
            host_serial=device.serial,
            last_seen_at="2026-12-24T23:15:00",
            metrics={"watts": 15, "is_wireless": True, "connect_events": 9},
        ),
    ]

    score, sub_scores, findings = evaluate_snapshot(sections, components, [])
    return AnalysisResult(
        generated_at="2026-12-25T12:00:00",
        device=device,
        snapshot=snapshot,
        health_score=score,
        sub_scores=sub_scores,
        findings=findings,
        components=components,
        accessories=accessories,
        sections=sections,
    )


BUILTIN_CONFIG_FILES = ("models.json", "suppliers.json", "bom_catalog.json")


def _verify_js_syntax(html_text: str, label: str) -> None:
    import re
    import shutil
    import subprocess
    import tempfile

    node_bin = shutil.which("node")
    if not node_bin:
        return
    scripts = re.findall(r"<script>([\s\S]*?)</script>", html_text)
    assert scripts, f"No <script> block found in {label}"
    with tempfile.TemporaryDirectory() as tmpd:
        js_path = Path(tmpd) / "dashboard_check.js"
        js_path.write_text(scripts[0], encoding="utf-8", newline="\n")
        proc = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
        if proc.returncode != 0:
            raise AssertionError(f"JavaScript syntax error in {label}:\n{proc.stderr}")


def main() -> int:
    import re
    import shutil
    from sysdiag_lens.reporting.html_dashboard import render_fleet_html

    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="Generate privacy-safe demo HTML dashboard in docs/index.html")
    parser.add_argument("--check", action="store_true", help="Verify generation, sync, and JS syntax without writing")
    args = parser.parse_args()

    builtin_dir = ROOT / "src" / "sysdiag_lens" / "builtin_config"
    if not args.check:
        builtin_dir.mkdir(parents=True, exist_ok=True)
        for fname in BUILTIN_CONFIG_FILES:
            shutil.copyfile(ROOT / "config" / fname, builtin_dir / fname)

    result = build_synthetic_result()
    html_text = render_snapshot_html(result)
    fleet_html = render_fleet_html(
        {
            "generated_at": "2026-12-25T12:00:00",
            "device_count": 1,
            "accessory_count": len(result.accessories),
            "devices": [
                {
                    "platform": result.device.platform,
                    "serial": result.device.serial,
                    "alias": result.device.alias,
                    "model_name": result.device.model_name,
                    "model_id": result.device.model_id,
                    "latest_os_version": result.device.os_version,
                    "latest_build_version": result.device.build_version,
                    "latest_health_score": result.health_score,
                    "component_count": len(result.components),
                    "accessory_count": len(result.accessories),
                    "snapshot_count": 1,
                    "latest_snapshot": {"summary": {"ios_health_pct": 96, "real_health_pct": 95.61, "cycle_count": 152}},
                }
            ],
            "accessories": [a.to_dict() for a in result.accessories],
        }
    )

    assert "window.__REPORT_DATA__" in html_text
    assert "DEMO00000001" in html_text
    assert "bomModelSelect" in html_text
    assert "togglePrivacy" in html_text
    assert not re.findall(r"https?://[^\s\"'<>]+", html_text), "External URLs are forbidden in offline HTML dashboard"
    assert not re.findall(r"https?://[^\s\"'<>]+", fleet_html), "External URLs are forbidden in offline fleet dashboard"
    _verify_js_syntax(html_text, "snapshot_dashboard")
    _verify_js_syntax(fleet_html, "fleet_dashboard")

    out_path = ROOT / "docs" / "index.html"
    if args.check:
        for fname in BUILTIN_CONFIG_FILES:
            src_txt = (ROOT / "config" / fname).read_text(encoding="utf-8")
            pkg_txt = (builtin_dir / fname).read_text(encoding="utf-8")
            if src_txt != pkg_txt:
                raise SystemExit(
                    f"ERROR: src/sysdiag_lens/builtin_config/{fname} is out of sync with config/{fname}. "
                    "Run `python3 scripts/generate_demo.py` to synchronize."
                )
        if not out_path.is_file() or out_path.read_text(encoding="utf-8") != html_text:
            raise SystemExit(
                "ERROR: docs/index.html is out of sync with current templates/configs. "
                "Run `python3 scripts/generate_demo.py` to regenerate."
            )
        print(f"OK: Synthetic demo HTML, builtin configs, and JS syntax verified ({len(html_text)} bytes)")
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_text, encoding="utf-8", newline="\n")
    print(f"✓ Synced builtin_config/*.json and generated privacy-safe demo dashboard: {out_path} ({len(html_text)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
