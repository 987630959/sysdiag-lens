"""Deep battery health, degradation history, internal resistance, and charging parser."""
from __future__ import annotations

import csv
import datetime
import io
import json
import re
from typing import Any

from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.parsers import list_tables, open_sqlite_ro, table_columns, get_time_offset, ts_to_date, ts_to_iso


def _parse_apple_smart_battery(reader: SnapshotReader) -> dict[str, Any]:
    """Extract live hardware battery metrics from ioreg/IOService.txt AppleSmartBattery."""
    iosvc = reader.read_text("ioreg/IOService.txt") or reader.read_text("ioreg.txt") or ""
    if not iosvc:
        return {}
    m = re.search(r"\+-o AppleSmartBattery\s+<[^>]+>([\s\S]{0,18000})", iosvc)
    block = m.group(1) if m else ""
    if not block:
        return {}

    out: dict[str, Any] = {}
    int_keys = [
        "CycleCount",
        "DesignCapacity",
        "NominalChargeCapacity",
        "AppleRawMaxCapacity",
        "AppleRawCurrentCapacity",
        "FullChargeCapacity",
        "CurrentCapacity",
        "AbsoluteCapacity",
        "Voltage",
        "InstantAmperage",
        "Temperature",
        "Qmax",
        "CellVoltage",
        "DailyMaxSoc",
        "DailyMinSoc",
        "WeightedRa",
        "MaximumTemperature",
        "MinimumTemperature",
        "NCCMin",
        "NCCMax",
        "TotalOperatingTime",
        "AverageTemperature",
    ]
    for k in int_keys:
        mk = re.search(rf'"{k}"\s*=\s*(-?\d+)', block)
        if mk:
            out[k] = int(mk.group(1))

    m_sn = re.search(r'"Serial"\s*=\s*"([A-Za-z0-9]{8,24})"', block)
    if m_sn:
        out["Serial"] = m_sn.group(1)

    # Convert temperatures in tenths/hundredths of °C if needed
    if "MaximumTemperature" in out and out["MaximumTemperature"] > 100:
        out["LifetimeMaxTempC"] = round(out["MaximumTemperature"] / 10.0, 1)
    if "Temperature" in out and out["Temperature"] > 200:
        # ioreg Temperature is in 0.01 K on macOS or 0.01 C on iOS (e.g. 3050 = 30.50 C)
        val = out["Temperature"]
        out["CurrentTempC"] = round((val / 100.0 - 273.15) if val > 20000 else (val / 100.0), 2)

    return out


def _parse_battery_health_log(reader: SnapshotReader) -> dict[str, Any]:
    text = reader.read_text("logs/BatteryHealth/BatteryHealth.log")
    if not text:
        return {}
    out: dict[str, Any] = {}
    for key, out_k in [
        ("Maximum Capacity Percent", "max_capacity_percent"),
        ("Battery Service State", "service_state"),
        ("Battery Service Flags", "service_flags"),
    ]:
        m = re.search(rf'"{key}"\s*=\s*(\d+)', text)
        if m:
            out[out_k] = int(m.group(1))
    return out


def _parse_epsql(reader: SnapshotReader) -> dict[str, Any]:
    """Parse EPSQL for multi-year daily battery degradation, factory info, and swell metrics."""
    epsql_files = reader.glob("logs/powerlogs/*.EPSQL")
    if not epsql_files:
        return {}

    out: dict[str, Any] = {"daily_history": [], "factory": {}, "swell": {}}
    try:
        con = open_sqlite_ro(epsql_files[0])
        tables = list_tables(con)
        offset = get_time_offset(con, ("PPTStorageOperator_TimeOffset_1095_1",))

        # 1. Factory / Once table
        for t in tables:
            if "BDC_Once" in t:
                cols = table_columns(con, t)
                row = con.execute(f'SELECT * FROM "{t}" ORDER BY ROWID DESC LIMIT 1').fetchone()
                if row:
                    r = dict(zip(cols, row))
                    out["factory"] = {
                        "design_capacity": r.get("DesignCapacity"),
                        "chem_id": r.get("ChemID"),
                        "eeee": r.get("EEEE"),
                        "yww": r.get("YWW"),
                        "gas_gauge_fw": r.get("GasGaugeFirmwareVersion"),
                    }
                break

        # 2. Date of first use (DOFU)
        for t in ("BatteryMetrics_BatteryConfig_1_1", "BatteryTrustedData_Daily_365_1"):
            if t in tables:
                cols = table_columns(con, t)
                dofu_col = "DOFU" if "DOFU" in cols else ("TrustedDateOfFirstUse" if "TrustedDateOfFirstUse" in cols else None)
                if dofu_col:
                    row = con.execute(f'SELECT "{dofu_col}" FROM "{t}" WHERE "{dofu_col}" IS NOT NULL ORDER BY ROWID DESC LIMIT 1').fetchone()
                    if row and row[0]:
                        ts = float(row[0])
                        if ts > 946684800:
                            out["factory"]["first_use_date"] = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d")
                            break

        # 3. Daily degradation history (deduplicated by date, keeping latest row per day)
        daily_by_date: dict[str, dict[str, Any]] = {}
        daily_table = next((t for t in tables if "BDC_Daily" in t), None)
        if daily_table:
            cols = table_columns(con, daily_table)
            want = [c for c in ("timestamp", "CycleCount", "MaxCapacityPercent", "NominalChargeCapacity", "Qmax0", "WeightedRa", "ChargingVoltage") if c in cols]
            if "timestamp" in want:
                q = f'SELECT {",".join(f""" "{c}" """.strip() for c in want)} FROM "{daily_table}" ORDER BY timestamp ASC'
                for row in con.execute(q):
                    r = dict(zip(want, row))
                    d = ts_to_date(r.get("timestamp"), offset)
                    if not d:
                        continue
                    daily_by_date[d] = {
                        "date": d,
                        "cycle_count": r.get("CycleCount"),
                        "max_capacity_pct": r.get("MaxCapacityPercent"),
                        "nominal_capacity": r.get("NominalChargeCapacity"),
                        "qmax0": r.get("Qmax0"),
                        "weighted_ra": r.get("WeightedRa"),
                        "charging_voltage": r.get("ChargingVoltage"),
                    }

        # Supplement with TrustedData if BDC_Daily was empty
        if not daily_by_date and "BatteryTrustedData_Daily_365_1" in tables:
            for row in con.execute(
                'SELECT timestamp, TrustedCycleCount, TrustedMaximumCapacity, TrustedLifeTimeMaxWRdc '
                'FROM "BatteryTrustedData_Daily_365_1" ORDER BY timestamp ASC'
            ):
                d = ts_to_date(row[0], offset)
                if d:
                    daily_by_date[d] = {
                        "date": d,
                        "cycle_count": row[1],
                        "max_capacity_pct": row[2],
                        "nominal_capacity": None,
                        "qmax0": None,
                        "weighted_ra": row[3],
                        "charging_voltage": None,
                    }

        out["daily_history"] = [daily_by_date[d] for d in sorted(daily_by_date.keys())]

        # 4. Weekly operating hours
        weekly_table = next((t for t in tables if "BDC_Weekly" in t), None)
        if weekly_table:
            cols = table_columns(con, weekly_table)
            if "TotalOperatingTime" in cols:
                row = con.execute(f'SELECT TotalOperatingTime, BatteryAuth FROM "{weekly_table}" ORDER BY ROWID DESC LIMIT 1').fetchone()
                if row:
                    out["total_operating_hours"] = row[0]
                    out["battery_auth"] = row[1]

        # 5. Swell / Longevity prediction
        swell_table = next((t for t in tables if "CafeSwellDaily" in t), None)
        if swell_table:
            cols = table_columns(con, swell_table)
            if "longevityPredict" in cols:
                row = con.execute(f'SELECT longevityPredict, VCafe, mCafe FROM "{swell_table}" ORDER BY ROWID DESC LIMIT 1').fetchone()
                if row:
                    out["swell"] = {
                        "longevity_predict": round(float(row[0]), 3) if row[0] is not None else None,
                        "v_cafe": row[1],
                        "m_cafe": row[2],
                    }

        con.close()
    except Exception:
        pass

    return out


def _parse_bdc_csvs(reader: SnapshotReader) -> list[dict[str, Any]]:
    """Fallback/supplement parser for logs/BatteryBDC/BDC_Daily_*.csv."""
    by_date: dict[str, dict[str, Any]] = {}
    for csv_path in reader.glob("logs/BatteryBDC/BDC_Daily_*.csv"):
        try:
            text = csv_path.read_text(encoding="utf-8", errors="replace")
            for row in csv.DictReader(io.StringIO(text)):
                ts = (row.get("TimeStamp") or "").strip()
                if len(ts) < 10:
                    continue
                d = ts[:10]
                def _int(k: str) -> int | None:
                    v = (row.get(k) or "").strip()
                    return int(float(v)) if v else None
                by_date[d] = {
                    "date": d,
                    "cycle_count": _int("CycleCount"),
                    "max_capacity_pct": _int("MaxCapacityPercent"),
                    "nominal_capacity": _int("NominalChargeCapacity"),
                    "qmax0": _int("Qmax0"),
                    "weighted_ra": _int("WeightedRa"),
                    "charging_voltage": _int("ChargingVoltage"),
                }
        except Exception:
            continue
    return [by_date[d] for d in sorted(by_date.keys())]


def _parse_plsql_battery(reader: SnapshotReader) -> dict[str, Any]:
    """Parse recent battery telemetry, charging sessions, smart charging, and adapters from PLSQL."""
    plsql_files = reader.glob("logs/powerlogs/*.PLSQL")
    if not plsql_files:
        return {}

    out: dict[str, Any] = {
        "recent_series": [],
        "adapters": [],
        "charging_sessions_count": 0,
        "mitigation_state": None,
        "smart_charging": {},
    }
    try:
        con = open_sqlite_ro(plsql_files[0])
        tables = list_tables(con)
        offset = get_time_offset(con, ("PLStorageOperator_EventForward_TimeOffset",))

        if "PLBatteryAgent_EventBackward_Battery" in tables:
            cols = table_columns(con, "PLBatteryAgent_EventBackward_Battery")
            want = [c for c in ("timestamp", "Level", "RawLevel", "Voltage", "InstantAmperage", "Temperature", "IsCharging", "ExternalConnected", "CycleCount", "DesignCapacity", "AppleRawMaxCapacity", "NominalChargeCapacity") if c in cols]
            rows = con.execute(f'SELECT {",".join(want)} FROM "PLBatteryAgent_EventBackward_Battery" ORDER BY timestamp ASC').fetchall()
            if rows:
                dicts = [dict(zip(want, r)) for r in rows]
                temps = [float(d["Temperature"]) for d in dicts if d.get("Temperature") is not None and -10 < float(d["Temperature"]) < 90]
                volts = [int(d["Voltage"]) for d in dicts if d.get("Voltage") is not None and int(d["Voltage"]) > 2000]
                out["recent_sample_count"] = len(dicts)
                out["recent_start"] = ts_to_iso(dicts[0].get("timestamp"), offset)
                out["recent_end"] = ts_to_iso(dicts[-1].get("timestamp"), offset)
                if temps:
                    out["temp_min_c"] = round(min(temps), 2)
                    out["temp_avg_c"] = round(sum(temps) / len(temps), 2)
                    out["temp_max_c"] = round(max(temps), 2)
                    out["samples_over_40c"] = sum(1 for t in temps if t >= 40.0)
                    out["samples_over_45c"] = sum(1 for t in temps if t >= 45.0)
                if volts:
                    out["voltage_min_mv"] = min(volts)
                    out["voltage_max_mv"] = max(volts)
                # Downsample to <= 120 points for compact report charts
                step = max(1, len(dicts) // 120)
                out["recent_series"] = [
                    {
                        "t": ts_to_iso(d.get("timestamp"), offset),
                        "level": round(float(d["Level"]), 1) if d.get("Level") is not None else None,
                        "temp_c": round(float(d["Temperature"]), 1) if d.get("Temperature") is not None else None,
                        "charging": int(d.get("IsCharging") or 0),
                    }
                    for d in dicts[::step]
                ]

        if "PLBatteryAgent_EventForward_AdapterDetails" in tables:
            cols = table_columns(con, "PLBatteryAgent_EventForward_AdapterDetails")
            want = [c for c in ("timestamp", "Watts", "isWireless", "Manufacturer", "Model", "AdapterPowerTier") if c in cols]
            rows = con.execute(f'SELECT {",".join(want)} FROM "PLBatteryAgent_EventForward_AdapterDetails" ORDER BY timestamp DESC').fetchall()
            grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
            for r in rows:
                d = dict(zip(want, r))
                watts = d.get("Watts") or 0
                wireless = bool(d.get("isWireless"))
                mfr = (d.get("Manufacturer") or "").strip()
                mdl = (d.get("Model") or "").strip()
                if watts == 0 and not wireless and not mfr and not mdl:
                    continue
                k = (watts, wireless, mfr, mdl)
                if k not in grouped:
                    grouped[k] = {
                        "watts": watts,
                        "is_wireless": wireless,
                        "manufacturer": mfr or ("无线充电器" if wireless else "USB-C PD 充电器"),
                        "model": mdl,
                        "count": 0,
                        "last_seen": ts_to_iso(d.get("timestamp"), offset),
                    }
                grouped[k]["count"] += 1
            out["adapters"] = sorted(grouped.values(), key=lambda x: (-x["count"], -x["watts"]))

        if "PLBatteryAgent_EventInterval_Charging" in tables:
            out["charging_sessions_count"] = con.execute('SELECT COUNT(*) FROM "PLBatteryAgent_EventInterval_Charging"').fetchone()[0]

        if "PLBatteryAgent_EventForward_MitigationState" in tables:
            row = con.execute('SELECT MitigationState, MitigationDisabled FROM "PLBatteryAgent_EventForward_MitigationState" ORDER BY ROWID DESC LIMIT 1').fetchone()
            if row:
                out["mitigation_state"] = {"state": row[0], "disabled": row[1]}

        if "PLBatteryAgent_EventForward_SmartCharging" in tables:
            cols = table_columns(con, "PLBatteryAgent_EventForward_SmartCharging")
            row = con.execute('SELECT * FROM "PLBatteryAgent_EventForward_SmartCharging" ORDER BY ROWID DESC LIMIT 1').fetchone()
            if row:
                r = dict(zip(cols, row))
                out["smart_charging"] = {
                    "charge_limit_soc": r.get("chargeLimitTargetSoC"),
                    "recommended_limit": r.get("recommendedChargeLimit"),
                    "is_limited": r.get("isLimited"),
                    "is_engaged": r.get("isEngaged"),
                }

        con.close()
    except Exception:
        pass
    return out


def _first_not_none(*vals: Any) -> Any:
    for v in vals:
        if v is not None:
            return v
    return None


def _parse_ips_battery(reader: SnapshotReader) -> dict[str, Any]:
    """Extract battery telemetry from standalone Analytics-*.ips files if present."""
    if reader.source_type != "ips_file":
        return {}
    with reader.source_path.open("rb") as f:
        raw = f.read(32 * 1024 * 1024).decode("utf-8", errors="replace")
    metrics: dict[str, Any] = {}
    for line in raw.splitlines()[1:]:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        msg = rec.get("message") if isinstance(rec.get("message"), dict) else rec
        if not isinstance(msg, dict):
            continue
        for src_k, dst_k in [
            ("last_value_CycleCount", "cycle_count"),
            ("cycle_count", "cycle_count"),
            ("last_value_NominalChargeCapacity", "nominal_capacity"),
            ("last_value_AppleRawMaxCapacity", "raw_max_capacity"),
            ("last_value_MaximumCapacityPercent", "max_capacity_pct"),
            ("last_value_MaximumTemperature", "max_temp_raw"),
            ("last_value_MinimumTemperature", "min_temp_raw"),
            ("last_value_DesignCapacity", "design_capacity"),
        ]:
            if src_k in msg and msg[src_k] is not None:
                metrics[dst_k] = msg[src_k]
    return metrics


def parse_battery(reader: SnapshotReader) -> dict[str, Any]:
    """Unified battery parser combining ioreg, BatteryHealth, EPSQL, BatteryBDC CSV, PLSQL, and IPS."""
    if reader.source_type == "ips_file":
        ips_b = _parse_ips_battery(reader)
        return {"source": "ips", "current": ips_b, "daily_history": [], "adapters": []}

    smart = _parse_apple_smart_battery(reader)
    health_log = _parse_battery_health_log(reader)
    epsql = _parse_epsql(reader)
    bdc_csv = _parse_bdc_csvs(reader)
    plsql = _parse_plsql_battery(reader)

    # Merge daily history (EPSQL primary + BDC CSV supplement)
    merged_daily: dict[str, dict[str, Any]] = {}
    for row in bdc_csv:
        merged_daily[row["date"]] = row
    for row in epsql.get("daily_history", []):
        merged_daily[row["date"]] = row
    daily_history = [merged_daily[d] for d in sorted(merged_daily.keys())]

    latest_hist = daily_history[-1] if daily_history else {}
    first_hist = daily_history[0] if daily_history else {}

    design_cap = _first_not_none(smart.get("DesignCapacity"), epsql.get("factory", {}).get("design_capacity"))
    nominal_cap = _first_not_none(smart.get("NominalChargeCapacity"), latest_hist.get("nominal_capacity"))
    raw_max_cap = _first_not_none(smart.get("AppleRawMaxCapacity"), smart.get("FullChargeCapacity"))
    qmax = _first_not_none(smart.get("Qmax"), latest_hist.get("qmax0"))
    cycle_count = _first_not_none(smart.get("CycleCount"), latest_hist.get("cycle_count"))
    max_cap_pct = _first_not_none(health_log.get("max_capacity_percent"), latest_hist.get("max_capacity_pct"))
    weighted_ra = _first_not_none(smart.get("WeightedRa"), latest_hist.get("weighted_ra"))

    real_health_pct = round(nominal_cap / design_cap * 100.0, 2) if (nominal_cap and design_cap) else None
    raw_health_pct = round(raw_max_cap / design_cap * 100.0, 2) if (raw_max_cap and design_cap) else None

    # Degradation rate estimation
    degradation: dict[str, Any] = {}
    if len(daily_history) >= 2:
        c0 = first_hist.get("cycle_count")
        c1 = latest_hist.get("cycle_count")
        n0 = first_hist.get("nominal_capacity")
        n1 = latest_hist.get("nominal_capacity")
        r0 = first_hist.get("weighted_ra")
        r1 = latest_hist.get("weighted_ra")
        degradation["span_start"] = first_hist["date"]
        degradation["span_end"] = latest_hist["date"]
        degradation["days_recorded"] = len(daily_history)
        if c0 is not None and c1 is not None and c1 > c0:
            dc = c1 - c0
            degradation["cycles_gained"] = dc
            try:
                d0 = datetime.date.fromisoformat(first_hist["date"])
                d1 = datetime.date.fromisoformat(latest_hist["date"])
                days_span = max(1, (d1 - d0).days)
                degradation["avg_cycles_per_day"] = round(dc / days_span, 2)
                degradation["projected_cycles_per_year"] = round(dc / days_span * 365.0, 0)
            except Exception:
                pass
            if n0 and n1 and design_cap:
                lost_mah = n0 - n1
                degradation["capacity_lost_mah"] = lost_mah
                degradation["loss_pct_per_100_cycles"] = round((lost_mah / design_cap) * 100.0 / (dc / 100.0), 2)
                # Predict cycles until 80% real health
                target_mah = design_cap * 0.80
                if lost_mah > 0 and n1 > target_mah:
                    mah_per_cycle = lost_mah / dc
                    rem_cycles = int((n1 - target_mah) / mah_per_cycle)
                    degradation["est_remaining_cycles_to_80pct"] = rem_cycles
                    degradation["est_total_cycles_at_80pct"] = int(c1 + rem_cycles)
        if r0 and r1:
            degradation["ra_start_mohm"] = r0
            degradation["ra_latest_mohm"] = r1
            degradation["ra_delta_mohm"] = r1 - r0

    return {
        "current": {
            "serial": smart.get("Serial", ""),
            "cycle_count": cycle_count,
            "design_capacity_mah": design_cap,
            "nominal_capacity_mah": nominal_cap,
            "raw_max_capacity_mah": raw_max_cap,
            "qmax_mah": qmax,
            "ios_reported_health_pct": max_cap_pct,
            "real_nominal_health_pct": real_health_pct,
            "real_raw_health_pct": raw_health_pct,
            "weighted_ra_mohm": weighted_ra,
            "voltage_mv": smart.get("Voltage") or smart.get("CellVoltage"),
            "current_soc_pct": smart.get("CurrentCapacity"),
            "current_temp_c": smart.get("CurrentTempC"),
            "lifetime_max_temp_c": smart.get("LifetimeMaxTempC"),
            "service_state": health_log.get("service_state"),
            "service_flags": health_log.get("service_flags"),
            "total_operating_hours": epsql.get("total_operating_hours"),
            "battery_auth": epsql.get("battery_auth"),
        },
        "factory": epsql.get("factory", {}),
        "swell": epsql.get("swell", {}),
        "degradation": degradation,
        "daily_history": daily_history,
        "recent_telemetry": {k: v for k, v in plsql.items() if k != "adapters"},
        "adapters": plsql.get("adapters", []),
    }
