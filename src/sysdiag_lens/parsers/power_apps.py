"""App power consumption, screen time, subsystem breakdown, and wakeups parser."""
from __future__ import annotations

import datetime
from typing import Any

from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.parsers import connect_sqlite_ro, list_tables, pick_primary_sqlite, table_columns

SUBSYSTEM_KEYS = (
    "CPU",
    "GPU",
    "DisplayDynamic",
    "SOCDisplay",
    "DRAM",
    "BB",
    "WiFi-Data",
    "AudioSpeaker",
    "AudioCodec",
    "Bluetooth",
    "Camera",
    "GPS",
    "RestOfSOC",
    "VDEC",
    "Autolock",
)


def _extract_app_list(app_array: list[dict[str, Any]]) -> list[dict[str, Any]]:
    apps: list[dict[str, Any]] = []
    total_energy = sum(float(a.get("PLBatteryUIAppEnergyUsedKey") or 0.0) for a in app_array) or 1.0
    for a in app_array:
        energy_used = float(a.get("PLBatteryUIAppEnergyUsedKey") or 0.0)
        energy_pct = a.get("PLBatteryUIAppEnergyValueKey")
        fg_sec = float(a.get("PLBatteryUIAppForegroundRuntimeKey") or 0.0)
        bg_sec = float(a.get("PLBatteryUIAppBackgroundRuntimeKey") or 0.0)
        fg_plug_sec = float(a.get("PLBatteryUIAppForegroundPluggedInRuntimeKey") or 0.0)
        bg_plug_sec = float(a.get("PLBatteryUIAppBackgroundPluggedInRuntimeKey") or 0.0)
        subsystems = {k: round(float(a[k]), 2) for k in SUBSYSTEM_KEYS if isinstance(a.get(k), (int, float)) and a[k] > 0}
        top_sub = max(subsystems.items(), key=lambda kv: kv[1])[0] if subsystems else ""
        apps.append(
            {
                "name": str(a.get("PLBatteryUIAppNameKey") or a.get("PLBatteryUIAppBundleIDKey") or "Unknown"),
                "bundle_id": str(a.get("PLBatteryUIAppBundleIDKey") or ""),
                "energy_pct_ios": int(energy_pct) if energy_pct is not None else 0,
                "energy_share_pct": round(energy_used / total_energy * 100.0, 2),
                "energy_used": round(energy_used, 2),
                "fg_min": round(fg_sec / 60.0, 1),
                "bg_min": round(bg_sec / 60.0, 1),
                "fg_plugged_min": round(fg_plug_sec / 60.0, 1),
                "bg_plugged_min": round(bg_plug_sec / 60.0, 1),
                "top_subsystem": top_sub,
                "subsystems": subsystems,
            }
        )
    apps.sort(key=lambda x: (-x["energy_used"], -x["fg_min"]))
    return apps


def _parse_battery_ui_plist(reader: SnapshotReader) -> dict[str, Any]:
    plist = reader.read_plist("logs/BatteryUIPlist/BatteryUISysdiagnose.plist")
    if not isinstance(plist, dict):
        return {}

    out: dict[str, Any] = {}
    bd = plist.get("Breakdown", {})
    if isinstance(bd, dict):
        out["data_duration_days"] = round(float(bd.get("PLBatteryUIDataDurationKey") or 0) / 86400.0, 1)
        day_range = bd.get("PLBatteryUIQueryRangeDayKey", {})
        week_range = bd.get("PLBatteryUIQueryRangeWeekKey", {})
        if isinstance(day_range, dict) and isinstance(day_range.get("PLBatteryUIAppArrayKey"), list):
            out["apps_24h"] = _extract_app_list(day_range["PLBatteryUIAppArrayKey"])
        if isinstance(week_range, dict) and isinstance(week_range.get("PLBatteryUIAppArrayKey"), list):
            out["apps_10d"] = _extract_app_list(week_range["PLBatteryUIAppArrayKey"])

        # Aggregate subsystem totals across 24h (or 10d)
        source_apps = out.get("apps_10d") or out.get("apps_24h") or []
        sub_totals: dict[str, float] = {}
        for a in source_apps:
            for sk, sv in a.get("subsystems", {}).items():
                sub_totals[sk] = round(sub_totals.get(sk, 0.0) + sv, 2)
        out["subsystem_totals"] = dict(sorted(sub_totals.items(), key=lambda kv: -kv[1]))

    # Last charge info
    lc = plist.get("PLBatteryUILastChargeKey", {})
    if isinstance(lc, dict) and lc.get("PLBatteryUITimestampKey"):
        out["last_charge"] = {
            "level_pct": lc.get("PLBatteryUILevelKey"),
            "timestamp": datetime.datetime.fromtimestamp(float(lc["PLBatteryUITimestampKey"])).astimezone().isoformat(timespec="seconds"),
        }

    # 24h Graph
    gr = plist.get("Graph", {})
    g24 = gr.get("PLBatteryUIGraph24hrs", {}) if isinstance(gr, dict) else {}
    if isinstance(g24, dict):
        levels = g24.get("PLBatteryUIBatteryLevelsKey", [])
        if isinstance(levels, list):
            out["graph_24h_levels"] = [
                {"slot": i, "level": int(p[0]), "flags": int(p[1]) if len(p) > 1 else 0}
                for i, p in enumerate(levels)
                if isinstance(p, (list, tuple)) and len(p) >= 1 and int(p[0]) >= 0
            ]
        son = g24.get("PLBatteryUIScreenOnTimeKey", {}).get("PLBatteryUIGraphHourly", [])
        soff = g24.get("PLBatteryUIScreenOffTimeKey", {}).get("PLBatteryUIGraphHourly", [])
        if isinstance(son, list):
            valid_on = [int(x) for x in son if isinstance(x, (int, float)) and x >= 0]
            valid_off = [int(x) for x in soff if isinstance(x, (int, float)) and x >= 0] if isinstance(soff, list) else []
            out["screen_on_24h_min"] = round(sum(valid_on) / 60.0, 1)
            out["screen_off_24h_min"] = round(sum(valid_off) / 60.0, 1)
            out["hourly_screen_on_min"] = [round(int(x) / 60.0, 1) if x >= 0 else 0 for x in son]

    return out


def _parse_plsql_power_extras(reader: SnapshotReader) -> dict[str, Any]:
    """Supplement with PLSQL AppRunTime, PowerAssertions, Sleep/Wake, and Network usage per process."""
    plsql_db = pick_primary_sqlite(reader.glob("logs/powerlogs/*.PLSQL"))
    if plsql_db is None:
        return {}

    out: dict[str, Any] = {}
    try:
        with connect_sqlite_ro(plsql_db) as con:
            tables = list_tables(con)

            # Top background runtime apps over PLSQL retention window (daily buckets)
            if "PLAppTimeService_Aggregate_AppRunTime" in tables:
                cols = table_columns(con, "PLAppTimeService_Aggregate_AppRunTime")
                if {"BundleID", "ScreenOnTime", "BackgroundTime", "timeInterval"}.issubset(cols):
                    rows = con.execute(
                        """
                        SELECT BundleID,
                               ROUND(SUM(ScreenOnTime)/60.0, 1) AS fg_min,
                               ROUND(SUM(BackgroundTime)/60.0, 1) AS bg_min,
                               ROUND(SUM(COALESCE(BackgroundAudioPlayingTime,0) + COALESCE(BackgroundAudioNowPlayingTime,0))/60.0, 1) AS audio_min,
                               ROUND(SUM(COALESCE(BackgroundLocationTime,0))/60.0, 1) AS loc_min
                        FROM PLAppTimeService_Aggregate_AppRunTime
                        WHERE timeInterval = 86400.0 AND BundleID IS NOT NULL
                        GROUP BY BundleID
                        ORDER BY bg_min DESC
                        LIMIT 25
                        """
                    ).fetchall()
                    out["top_background_apps"] = [
                        {"bundle_id": r[0], "fg_min": r[1], "bg_min": r[2], "audio_min": r[3], "loc_min": r[4]}
                        for r in rows
                        if (r[2] or 0) > 0
                    ]

            # Top network traffic consumers from PLProcessNetworkAgent_EventInterval_UsageDiff
            if "PLProcessNetworkAgent_EventInterval_UsageDiff" in tables:
                cols = table_columns(con, "PLProcessNetworkAgent_EventInterval_UsageDiff")
                if {"ProcessName", "WifiIn", "WifiOut", "CellIn", "CellOut"}.issubset(cols):
                    rows = con.execute(
                        """
                        SELECT ProcessName,
                               ROUND((SUM(COALESCE(WifiIn,0)) + SUM(COALESCE(WifiOut,0))) / 1048576.0, 2) AS wifi_mb,
                               ROUND((SUM(COALESCE(CellIn,0)) + SUM(COALESCE(CellOut,0))) / 1048576.0, 2) AS cell_mb
                        FROM PLProcessNetworkAgent_EventInterval_UsageDiff
                        WHERE ProcessName IS NOT NULL
                        GROUP BY ProcessName
                        ORDER BY (wifi_mb + cell_mb) DESC
                        LIMIT 20
                        """
                    ).fetchall()
                    out["top_network_processes"] = [
                        {"process": r[0], "wifi_mb": r[1], "cell_mb": r[2], "total_mb": round((r[1] or 0) + (r[2] or 0), 2)}
                        for r in rows
                        if ((r[1] or 0) + (r[2] or 0)) > 0
                    ]

            # Sleep / Wake transitions count
            if "PLSleepWakeAgent_EventForward_PowerState" in tables:
                cols = table_columns(con, "PLSleepWakeAgent_EventForward_PowerState")
                if "State" in cols:
                    states = con.execute(
                        'SELECT State, COUNT(*) FROM "PLSleepWakeAgent_EventForward_PowerState" GROUP BY State'
                    ).fetchall()
                    out["power_state_transitions"] = {str(s): c for s, c in states}
    except Exception:
        pass
    return out


def parse_power_apps(reader: SnapshotReader) -> dict[str, Any]:
    if reader.source_type == "ips_file":
        return {}
    bui = _parse_battery_ui_plist(reader)
    extras = _parse_plsql_power_extras(reader)
    return {**bui, **extras}
