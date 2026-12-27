"""Thermal pressure, system power (Watts), pocket heat, and SMC sensor parser."""
from __future__ import annotations

import re
from typing import Any

from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.parsers import connect_sqlite_ro, get_time_offset, list_tables, pick_primary_sqlite, table_columns, ts_to_iso


def parse_thermal(reader: SnapshotReader) -> dict[str, Any]:
    if reader.source_type == "ips_file":
        return {}

    out: dict[str, Any] = {
        "thermal_model": {},
        "thermal_series": [],
        "peak_power_pressure": {},
        "hot_in_pocket_events": 0,
        "smc_sensors": [],
    }

    plsql_db = pick_primary_sqlite(reader.glob("logs/powerlogs/*.PLSQL"))
    if plsql_db is not None:
        try:
            with connect_sqlite_ro(plsql_db) as con:
                tables = list_tables(con)
                offset = get_time_offset(con, ("PLStorageOperator_EventForward_TimeOffset",))

                # 1. BatteryIntelligence_ThermalModel_Sample_*
                tm_table = next((t for t in tables if "ThermalModel_Sample" in t), None)
                if tm_table:
                    cols = table_columns(con, tm_table)
                    want = [c for c in ("timestamp", "Temp", "Ambient", "SystemPower", "PackagePower", "BatteryPower", "CRate", "Voltage") if c in cols]
                    rows = con.execute(f'SELECT {",".join(want)} FROM "{tm_table}" ORDER BY timestamp ASC').fetchall()
                    if rows:
                        dicts = [dict(zip(want, r)) for r in rows]
                        temps = [float(d["Temp"]) for d in dicts if d.get("Temp") is not None]
                        sys_p = [float(d["SystemPower"]) for d in dicts if d.get("SystemPower") is not None]
                        pkg_p = [float(d["PackagePower"]) for d in dicts if d.get("PackagePower") is not None]
                        bat_p = [float(d["BatteryPower"]) for d in dicts if d.get("BatteryPower") is not None]
                        out["thermal_model"] = {
                            "samples": len(dicts),
                            "start": ts_to_iso(dicts[0].get("timestamp"), offset),
                            "end": ts_to_iso(dicts[-1].get("timestamp"), offset),
                            "temp_min_c": round(min(temps), 2) if temps else None,
                            "temp_avg_c": round(sum(temps) / len(temps), 2) if temps else None,
                            "temp_max_c": round(max(temps), 2) if temps else None,
                            "sys_power_avg_w": round(sum(sys_p) / len(sys_p), 2) if sys_p else None,
                            "sys_power_max_w": round(max(sys_p), 2) if sys_p else None,
                            "batt_power_max_w": round(max(bat_p), 2) if bat_p else None,
                            "pkg_power_avg_w": round(sum(pkg_p) / len(pkg_p), 2) if pkg_p else None,
                            "pkg_power_max_w": round(max(pkg_p), 2) if pkg_p else None,
                            "hot_samples_over_40c": sum(1 for t in temps if t >= 40.0),
                        }
                        step = max(1, len(dicts) // 100)
                        out["thermal_series"] = [
                            {
                                "t": ts_to_iso(d.get("timestamp"), offset),
                                "temp_c": round(float(d["Temp"]), 1) if d.get("Temp") is not None else None,
                                "sys_w": round(float(d["SystemPower"]), 2) if d.get("SystemPower") is not None else None,
                                "pkg_w": round(float(d["PackagePower"]), 2) if d.get("PackagePower") is not None else None,
                            }
                            for d in dicts[::step]
                        ]

                # 2. HotInPocket events
                hip_table = next((t for t in tables if "HotInPocket" in t), None)
                if hip_table:
                    cols = table_columns(con, hip_table)
                    if "status" in cols:
                        out["hot_in_pocket_events"] = con.execute(f'SELECT COUNT(*) FROM "{hip_table}" WHERE status != 0').fetchone()[0]

                # 3. Peak Power Pressure (PPMStatsPeakPowerPressure)
                ppp_table = "PLIOReportAgent_EventBackward_PPMStatsPeakPowerPressure"
                if ppp_table in tables:
                    cols = table_columns(con, ppp_table)
                    agg_cols = [c for c in ("PPPNotif_0", "PPPNotif_1", "PPPNotif_2", "PPPNotif_3") if c in cols]
                    if agg_cols:
                        q = "SELECT " + ", ".join(f'SUM(COALESCE("{c}", 0))' for c in agg_cols) + f' FROM "{ppp_table}"'
                        vals = con.execute(q).fetchone()
                        if vals:
                            out["peak_power_pressure"] = {
                                c: round(float(v or 0), 2) for c, v in zip(agg_cols, vals)
                            }

                # 4. System Stress Signal
                stress_table = "PLIOReportAgent_EventBackward_PPMStatsSystemStressSignal"
                if stress_table in tables:
                    cols = table_columns(con, stress_table)
                    if "SyStress_1" in cols:
                        row = con.execute(f'SELECT SUM(COALESCE(SyStress_0,0)), SUM(COALESCE(SyStress_1,0)) FROM "{stress_table}"').fetchone()
                        if row:
                            out["system_stress"] = {
                                "normal_time": round(float(row[0] or 0), 2),
                                "stressed_time": round(float(row[1] or 0), 2),
                            }
        except Exception:
            pass

    # 5. SMC sensor snapshot (smcDiagnose.txt)
    smc = reader.read_text("smcDiagnose.txt", max_bytes=200_000)
    if smc:
        sensors: list[dict[str, Any]] = []
        for m in re.finditer(r"^\s*([A-Za-z0-9_.\- ]{3,40})\s*[:=]\s*([0-9]+\.[0-9]+)\s*(?:C|°C)?\b", smc, re.M):
            name = m.group(1).strip()
            val = float(m.group(2))
            if 5.0 <= val <= 105.0 and any(k in name.lower() for k in ("temp", "therm", "die", "batt", "pmu", "soc", "skin", "t")):
                sensors.append({"sensor": name, "temp_c": round(val, 2)})
        if sensors:
            sensors.sort(key=lambda x: -x["temp_c"])
            out["smc_sensors"] = sensors[:15]

    return out
