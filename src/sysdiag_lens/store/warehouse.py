"""SQLite historical warehouse storing devices, snapshots, components, accessories, battery history, and findings."""
from __future__ import annotations

import contextlib
import datetime
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from sysdiag_lens.models import AnalysisResult

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS devices (
    serial TEXT PRIMARY KEY,
    serial_known INTEGER NOT NULL DEFAULT 1,
    platform TEXT NOT NULL,
    model_id TEXT DEFAULT '',
    model_name TEXT DEFAULT '',
    soc TEXT DEFAULT '',
    soc_name TEXT DEFAULT '',
    region_code TEXT DEFAULT '',
    region_name TEXT DEFAULT '',
    model_number TEXT DEFAULT '',
    regulatory_model TEXT DEFAULT '',
    memory_gb REAL,
    disk_gb REAL,
    alias TEXT DEFAULT '',
    note TEXT DEFAULT '',
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    latest_os_version TEXT DEFAULT '',
    latest_build_version TEXT DEFAULT '',
    latest_health_score INTEGER
);

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id TEXT PRIMARY KEY,
    device_serial TEXT NOT NULL,
    platform TEXT NOT NULL,
    source_type TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    os_version TEXT DEFAULT '',
    build_version TEXT DEFAULT '',
    raw_path TEXT DEFAULT '',
    sha256 TEXT DEFAULT '',
    health_score INTEGER,
    sub_scores_json TEXT DEFAULT '{}',
    summary_json TEXT DEFAULT '{}',
    analyzed_at TEXT NOT NULL,
    FOREIGN KEY (device_serial) REFERENCES devices(serial)
);

CREATE TABLE IF NOT EXISTS device_components (
    device_serial TEXT NOT NULL,
    slot TEXT NOT NULL,
    category TEXT NOT NULL,
    display_label TEXT NOT NULL,
    raw_serial TEXT DEFAULT '',
    prefix TEXT DEFAULT '',
    model TEXT DEFAULT '',
    supplier TEXT DEFAULT '',
    tier TEXT DEFAULT 'Unknown',
    tier_label TEXT DEFAULT '',
    tier_score INTEGER DEFAULT 75,
    confidence TEXT DEFAULT 'raw_only',
    fdr_verified INTEGER,
    notes TEXT DEFAULT '',
    source_file TEXT DEFAULT '',
    extra_json TEXT DEFAULT '{}',
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_snapshot_id TEXT NOT NULL,
    PRIMARY KEY (device_serial, slot),
    FOREIGN KEY (device_serial) REFERENCES devices(serial)
);

CREATE TABLE IF NOT EXISTS component_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_serial TEXT NOT NULL,
    slot TEXT NOT NULL,
    display_label TEXT NOT NULL,
    old_serial TEXT,
    new_serial TEXT,
    old_supplier TEXT,
    new_supplier TEXT,
    detected_at TEXT NOT NULL,
    snapshot_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accessories (
    host_serial TEXT NOT NULL,
    accessory_key TEXT NOT NULL,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    model TEXT DEFAULT '',
    serial TEXT DEFAULT '',
    firmware TEXT DEFAULT '',
    manufacturer TEXT DEFAULT '',
    metrics_json TEXT DEFAULT '{}',
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_snapshot_id TEXT NOT NULL,
    PRIMARY KEY (host_serial, accessory_key),
    FOREIGN KEY (host_serial) REFERENCES devices(serial)
);

CREATE TABLE IF NOT EXISTS battery_daily (
    device_serial TEXT NOT NULL,
    date TEXT NOT NULL,
    cycle_count INTEGER,
    max_capacity_pct INTEGER,
    nominal_capacity INTEGER,
    qmax0 INTEGER,
    weighted_ra INTEGER,
    charging_voltage INTEGER,
    source_snapshot_id TEXT NOT NULL,
    PRIMARY KEY (device_serial, date),
    FOREIGN KEY (device_serial) REFERENCES devices(serial)
);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id TEXT NOT NULL,
    device_serial TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    recommendation TEXT DEFAULT '',
    metric_value TEXT DEFAULT '',
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(snapshot_id)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_device_time ON snapshots(device_serial, captured_at);
CREATE INDEX IF NOT EXISTS idx_battery_daily_device_date ON battery_daily(device_serial, date);
CREATE INDEX IF NOT EXISTS idx_findings_snapshot ON findings(snapshot_id);
"""


class AnalyticsWarehouse:
    """Persistent SQLite analytics store supporting single-snapshot, trend, diff, and fleet views."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(SCHEMA_SQL)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def resolve_serial(self, serial_or_alias: str) -> str:
        """Resolve a serial or user-defined remark alias to the canonical device serial in warehouse."""
        q = (serial_or_alias or "").strip()
        if not q:
            return q
        with self._connect() as con:
            row = con.execute("SELECT serial FROM devices WHERE serial = ?", (q,)).fetchone()
            if row:
                return str(row["serial"])
            row = con.execute("SELECT serial FROM devices WHERE LOWER(serial) = LOWER(?)", (q,)).fetchone()
            if row:
                return str(row["serial"])
            row = con.execute(
                "SELECT serial FROM devices WHERE LOWER(alias) = LOWER(?) ORDER BY last_seen_at DESC LIMIT 1",
                (q,),
            ).fetchone()
            if row:
                return str(row["serial"])
        return q

    def update_device_alias(self, serial: str, alias: str | None = None, note: str | None = None) -> None:
        with self._connect() as con:
            row = con.execute("SELECT serial FROM devices WHERE serial = ?", (serial,)).fetchone()
            if not row:
                return
            if alias is not None:
                con.execute("UPDATE devices SET alias = ? WHERE serial = ?", (alias, serial))
            if note is not None:
                con.execute("UPDATE devices SET note = ? WHERE serial = ?", (note, serial))

    def save_analysis(self, result: AnalysisResult) -> list[dict[str, Any]]:
        """
        Idempotently upsert device, snapshot, components (with change detection!),
        accessories, daily battery history, and findings.
        Returns any newly detected hardware component replacement records.
        """
        dev = result.device
        snap = result.snapshot
        now = datetime.datetime.now().isoformat(timespec="seconds")
        captured = snap.captured_at or now
        changes: list[dict[str, Any]] = []

        # Build compact summary_json for fast cross-snapshot comparison
        batt_cur = result.sections.get("battery", {}).get("current", {})
        stor_sum = result.sections.get("storage", {}).get("summary", {})
        nand = result.sections.get("storage", {}).get("nand_health", {})
        therm = result.sections.get("thermal", {}).get("thermal_model", {})
        stab_exit = result.sections.get("stability", {}).get("process_exits", {})
        wifi = result.sections.get("network", {}).get("wifi", {})
        power = result.sections.get("power_apps", {})
        hw_sum = result.sections.get("hardware", {})

        compact_summary = {
            "cycle_count": batt_cur.get("cycle_count"),
            "ios_health_pct": batt_cur.get("ios_reported_health_pct"),
            "real_health_pct": batt_cur.get("real_nominal_health_pct"),
            "nominal_capacity_mah": batt_cur.get("nominal_capacity_mah"),
            "design_capacity_mah": batt_cur.get("design_capacity_mah"),
            "weighted_ra_mohm": batt_cur.get("weighted_ra_mohm"),
            "storage_total_gb": stor_sum.get("container_total_gb"),
            "storage_avail_gb": stor_sum.get("container_avail_gb"),
            "storage_used_pct": stor_sum.get("container_used_pct"),
            "nand_eol_pct": nand.get("max_eol_percent"),
            "nand_grown_bad_blocks": nand.get("grown_bad_blocks"),
            "temp_max_c": result.sections.get("battery", {}).get("recent_telemetry", {}).get("temp_max_c") or therm.get("temp_max_c"),
            "temp_avg_c": result.sections.get("battery", {}).get("recent_telemetry", {}).get("temp_avg_c") or therm.get("temp_avg_c"),
            "sys_power_avg_w": therm.get("sys_power_avg_w"),
            "jetsam_kills": stab_exit.get("jetsam_kills"),
            "signal_crashes": stab_exit.get("signal_crashes"),
            "wifi_recoveries": wifi.get("recovery_total"),
            "wifi_roams": wifi.get("roam_total"),
            "screen_on_24h_min": power.get("screen_on_24h_min"),
            "avg_supplier_score": hw_sum.get("avg_supplier_score"),
            "component_count": len(result.components),
            "accessory_count": len(result.accessories),
        }

        with self._connect() as con:
            # 1. Upsert device (pass raw `captured` so SQL compares chronological order accurately)
            con.execute(
                """
                INSERT INTO devices (
                    serial, serial_known, platform, model_id, model_name, soc, soc_name,
                    region_code, region_name, model_number, regulatory_model, memory_gb, disk_gb,
                    alias, note, first_seen_at, last_seen_at, latest_os_version, latest_build_version, latest_health_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(serial) DO UPDATE SET
                    platform=CASE WHEN excluded.last_seen_at >= devices.last_seen_at OR devices.platform IN ('', 'unknown') THEN excluded.platform ELSE devices.platform END,
                    model_id=CASE WHEN excluded.model_id != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.model_id = '') THEN excluded.model_id ELSE devices.model_id END,
                    model_name=CASE WHEN excluded.model_name != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.model_name = '') THEN excluded.model_name ELSE devices.model_name END,
                    soc=CASE WHEN excluded.soc != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.soc = '') THEN excluded.soc ELSE devices.soc END,
                    soc_name=CASE WHEN excluded.soc_name != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.soc_name = '') THEN excluded.soc_name ELSE devices.soc_name END,
                    region_code=CASE WHEN excluded.region_code != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.region_code = '') THEN excluded.region_code ELSE devices.region_code END,
                    region_name=CASE WHEN excluded.region_name != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.region_name = '') THEN excluded.region_name ELSE devices.region_name END,
                    model_number=CASE WHEN excluded.model_number != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.model_number = '') THEN excluded.model_number ELSE devices.model_number END,
                    regulatory_model=CASE WHEN excluded.regulatory_model != '' AND (excluded.last_seen_at >= devices.last_seen_at OR devices.regulatory_model = '') THEN excluded.regulatory_model ELSE devices.regulatory_model END,
                    memory_gb=CASE WHEN excluded.memory_gb IS NOT NULL AND (excluded.last_seen_at >= devices.last_seen_at OR devices.memory_gb IS NULL) THEN excluded.memory_gb ELSE devices.memory_gb END,
                    disk_gb=CASE WHEN excluded.disk_gb IS NOT NULL AND (excluded.last_seen_at >= devices.last_seen_at OR devices.disk_gb IS NULL) THEN excluded.disk_gb ELSE devices.disk_gb END,
                    alias=CASE WHEN excluded.alias != '' THEN excluded.alias ELSE devices.alias END,
                    note=CASE WHEN excluded.note != '' THEN excluded.note ELSE devices.note END,
                    first_seen_at=MIN(devices.first_seen_at, excluded.first_seen_at),
                    last_seen_at=MAX(devices.last_seen_at, excluded.last_seen_at),
                    latest_os_version=CASE WHEN (excluded.last_seen_at >= devices.last_seen_at OR devices.latest_os_version = '') AND excluded.latest_os_version != '' THEN excluded.latest_os_version ELSE devices.latest_os_version END,
                    latest_build_version=CASE WHEN (excluded.last_seen_at >= devices.last_seen_at OR devices.latest_build_version = '') AND excluded.latest_build_version != '' THEN excluded.latest_build_version ELSE devices.latest_build_version END,
                    latest_health_score=CASE WHEN excluded.last_seen_at >= devices.last_seen_at OR devices.latest_health_score IS NULL THEN excluded.latest_health_score ELSE devices.latest_health_score END
                """,
                (
                    dev.serial,
                    1 if dev.serial_known else 0,
                    dev.platform,
                    dev.model_id,
                    dev.model_name,
                    dev.soc,
                    dev.soc_name,
                    dev.region_code,
                    dev.region_name,
                    dev.model_number,
                    dev.regulatory_model,
                    dev.memory_gb,
                    dev.disk_gb,
                    dev.alias,
                    dev.note,
                    captured,
                    captured,
                    dev.os_version,
                    dev.build_version,
                    result.health_score,
                ),
            )

            # 2. Upsert snapshot
            con.execute(
                """
                INSERT OR REPLACE INTO snapshots (
                    snapshot_id, device_serial, platform, source_type, captured_at,
                    os_version, build_version, raw_path, sha256, health_score,
                    sub_scores_json, summary_json, analyzed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap.snapshot_id,
                    dev.serial,
                    snap.platform,
                    snap.source_type,
                    captured,
                    snap.os_version,
                    snap.build_version,
                    snap.raw_path,
                    snap.sha256,
                    result.health_score,
                    json.dumps(result.sub_scores, ensure_ascii=False),
                    json.dumps(compact_summary, ensure_ascii=False),
                    now,
                ),
            )

            # 3. Upsert device_components + detect chronological hardware serial changes
            for comp in result.components:
                prev = con.execute(
                    "SELECT raw_serial, supplier, first_seen_at, last_seen_at, last_snapshot_id FROM device_components WHERE device_serial=? AND slot=?",
                    (dev.serial, comp.slot),
                ).fetchone()
                is_newer = (not prev) or (captured >= (prev["last_seen_at"] or ""))
                if (
                    prev
                    and is_newer
                    and prev["raw_serial"]
                    and comp.raw_serial
                    and prev["raw_serial"] != comp.raw_serial
                    and prev["last_snapshot_id"] != snap.snapshot_id
                ):
                    change = {
                        "device_serial": dev.serial,
                        "slot": comp.slot,
                        "display_label": comp.display_label,
                        "old_serial": prev["raw_serial"],
                        "new_serial": comp.raw_serial,
                        "old_supplier": prev["supplier"],
                        "new_supplier": comp.supplier,
                        "detected_at": captured,
                        "snapshot_id": snap.snapshot_id,
                    }
                    changes.append(change)
                    con.execute(
                        """
                        INSERT INTO component_changes (
                            device_serial, slot, display_label, old_serial, new_serial,
                            old_supplier, new_supplier, detected_at, snapshot_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            dev.serial,
                            comp.slot,
                            comp.display_label,
                            prev["raw_serial"],
                            comp.raw_serial,
                            prev["supplier"],
                            comp.supplier,
                            captured,
                            snap.snapshot_id,
                        ),
                    )
                fdr_v = None if comp.fdr_verified is None else (1 if comp.fdr_verified else 0)
                con.execute(
                    """
                    INSERT INTO device_components (
                        device_serial, slot, category, display_label, raw_serial, prefix,
                        model, supplier, tier, tier_label, tier_score, confidence,
                        fdr_verified, notes, source_file, extra_json,
                        first_seen_at, last_seen_at, last_snapshot_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(device_serial, slot) DO UPDATE SET
                        category=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.category ELSE device_components.category END,
                        display_label=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.display_label ELSE device_components.display_label END,
                        raw_serial=CASE WHEN excluded.raw_serial != '' AND (excluded.last_seen_at >= device_components.last_seen_at OR device_components.raw_serial = '') THEN excluded.raw_serial ELSE device_components.raw_serial END,
                        prefix=CASE WHEN excluded.prefix != '' AND (excluded.last_seen_at >= device_components.last_seen_at OR device_components.prefix = '') THEN excluded.prefix ELSE device_components.prefix END,
                        model=CASE WHEN excluded.model != '' AND (excluded.last_seen_at >= device_components.last_seen_at OR device_components.model = '') THEN excluded.model ELSE device_components.model END,
                        supplier=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.supplier ELSE device_components.supplier END,
                        tier=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.tier ELSE device_components.tier END,
                        tier_label=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.tier_label ELSE device_components.tier_label END,
                        tier_score=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.tier_score ELSE device_components.tier_score END,
                        confidence=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.confidence ELSE device_components.confidence END,
                        fdr_verified=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN COALESCE(excluded.fdr_verified, device_components.fdr_verified) ELSE COALESCE(device_components.fdr_verified, excluded.fdr_verified) END,
                        notes=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.notes ELSE device_components.notes END,
                        source_file=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.source_file ELSE device_components.source_file END,
                        extra_json=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.extra_json ELSE device_components.extra_json END,
                        first_seen_at=MIN(device_components.first_seen_at, excluded.first_seen_at),
                        last_seen_at=MAX(device_components.last_seen_at, excluded.last_seen_at),
                        last_snapshot_id=CASE WHEN excluded.last_seen_at >= device_components.last_seen_at THEN excluded.last_snapshot_id ELSE device_components.last_snapshot_id END
                    """,
                    (
                        dev.serial,
                        comp.slot,
                        comp.category,
                        comp.display_label,
                        comp.raw_serial,
                        comp.prefix,
                        comp.model,
                        comp.supplier,
                        comp.tier,
                        comp.tier_label,
                        comp.tier_score,
                        comp.confidence,
                        fdr_v,
                        comp.notes,
                        comp.source_file,
                        json.dumps(comp.extra, ensure_ascii=False),
                        captured,
                        captured,
                        snap.snapshot_id,
                    ),
                )

            # 4. Upsert accessories (paired Watch, AirPods, Adapters, MagSafe, MFi)
            for acc in result.accessories:
                seen_at = acc.last_seen_at or captured
                con.execute(
                    """
                    INSERT INTO accessories (
                        host_serial, accessory_key, category, name, model, serial,
                        firmware, manufacturer, metrics_json, first_seen_at, last_seen_at, last_snapshot_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(host_serial, accessory_key) DO UPDATE SET
                        name=CASE WHEN excluded.last_seen_at >= accessories.last_seen_at THEN excluded.name ELSE accessories.name END,
                        model=CASE WHEN excluded.model != '' AND (excluded.last_seen_at >= accessories.last_seen_at OR accessories.model = '') THEN excluded.model ELSE accessories.model END,
                        serial=CASE WHEN excluded.serial != '' AND (excluded.last_seen_at >= accessories.last_seen_at OR accessories.serial = '') THEN excluded.serial ELSE accessories.serial END,
                        firmware=CASE WHEN excluded.firmware != '' AND (excluded.last_seen_at >= accessories.last_seen_at OR accessories.firmware = '') THEN excluded.firmware ELSE accessories.firmware END,
                        manufacturer=CASE WHEN excluded.manufacturer != '' AND (excluded.last_seen_at >= accessories.last_seen_at OR accessories.manufacturer = '') THEN excluded.manufacturer ELSE accessories.manufacturer END,
                        metrics_json=CASE WHEN excluded.last_seen_at >= accessories.last_seen_at THEN excluded.metrics_json ELSE accessories.metrics_json END,
                        first_seen_at=MIN(accessories.first_seen_at, excluded.first_seen_at),
                        last_seen_at=MAX(accessories.last_seen_at, excluded.last_seen_at),
                        last_snapshot_id=CASE WHEN excluded.last_seen_at >= accessories.last_seen_at THEN excluded.last_snapshot_id ELSE accessories.last_snapshot_id END
                    """,
                    (
                        dev.serial,
                        acc.accessory_key,
                        acc.category,
                        acc.name,
                        acc.model,
                        acc.serial,
                        acc.firmware,
                        acc.manufacturer,
                        json.dumps(acc.metrics, ensure_ascii=False),
                        seen_at,
                        seen_at,
                        snap.snapshot_id,
                    ),
                )

            # 5. Upsert deduplicated daily battery history
            for day in result.sections.get("battery", {}).get("daily_history", []):
                d = day.get("date")
                if not d:
                    continue
                con.execute(
                    """
                    INSERT INTO battery_daily (
                        device_serial, date, cycle_count, max_capacity_pct, nominal_capacity,
                        qmax0, weighted_ra, charging_voltage, source_snapshot_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(device_serial, date) DO UPDATE SET
                        cycle_count=COALESCE(excluded.cycle_count, battery_daily.cycle_count),
                        max_capacity_pct=COALESCE(excluded.max_capacity_pct, battery_daily.max_capacity_pct),
                        nominal_capacity=COALESCE(excluded.nominal_capacity, battery_daily.nominal_capacity),
                        qmax0=COALESCE(excluded.qmax0, battery_daily.qmax0),
                        weighted_ra=COALESCE(excluded.weighted_ra, battery_daily.weighted_ra),
                        charging_voltage=COALESCE(excluded.charging_voltage, battery_daily.charging_voltage),
                        source_snapshot_id=excluded.source_snapshot_id
                    """,
                    (
                        dev.serial,
                        d,
                        day.get("cycle_count"),
                        day.get("max_capacity_pct"),
                        day.get("nominal_capacity"),
                        day.get("qmax0"),
                        day.get("weighted_ra"),
                        day.get("charging_voltage"),
                        snap.snapshot_id,
                    ),
                )

            # 6. Replace findings for this snapshot
            con.execute("DELETE FROM findings WHERE snapshot_id = ?", (snap.snapshot_id,))
            for f in result.findings:
                con.execute(
                    """
                    INSERT INTO findings (
                        snapshot_id, device_serial, category, severity, title, detail, recommendation, metric_value
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (snap.snapshot_id, dev.serial, f.category, f.severity, f.title, f.detail, f.recommendation, f.metric_value),
                )

        return changes

    def list_devices(self) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                """
                SELECT d.*,
                       (SELECT COUNT(*) FROM snapshots s WHERE s.device_serial = d.serial) AS snapshot_count,
                       (SELECT COUNT(*) FROM device_components c WHERE c.device_serial = d.serial) AS component_count,
                       (SELECT COUNT(*) FROM accessories a WHERE a.host_serial = d.serial) AS accessory_count
                FROM devices d
                ORDER BY d.last_seen_at DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_device_components(self, serial: str) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT * FROM device_components WHERE device_serial = ? ORDER BY category, slot",
                (serial,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["extra"] = json.loads(d.pop("extra_json") or "{}")
                out.append(d)
            return out

    def get_all_accessories(self, host_serial: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as con:
            if host_serial:
                rows = con.execute(
                    "SELECT * FROM accessories WHERE host_serial = ? ORDER BY category, last_seen_at DESC",
                    (host_serial,),
                ).fetchall()
            else:
                rows = con.execute("SELECT * FROM accessories ORDER BY host_serial, category, last_seen_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
                out.append(d)
            return out

    def get_device_trend(self, serial: str) -> dict[str, Any]:
        with self._connect() as con:
            dev = con.execute("SELECT * FROM devices WHERE serial = ?", (serial,)).fetchone()
            if not dev:
                return {}
            snaps = [dict(r) for r in con.execute("SELECT * FROM snapshots WHERE device_serial = ? ORDER BY captured_at ASC", (serial,)).fetchall()]
            for s in snaps:
                s["sub_scores"] = json.loads(s.pop("sub_scores_json") or "{}")
                s["summary"] = json.loads(s.pop("summary_json") or "{}")
            batt = [dict(r) for r in con.execute("SELECT * FROM battery_daily WHERE device_serial = ? ORDER BY date ASC", (serial,)).fetchall()]
            changes = [dict(r) for r in con.execute("SELECT * FROM component_changes WHERE device_serial = ? ORDER BY detected_at DESC", (serial,)).fetchall()]
            comps = self.get_device_components(serial)
            accs = self.get_all_accessories(serial)
            return {
                "device": dict(dev),
                "snapshots": snaps,
                "battery_daily": batt,
                "components": comps,
                "component_changes": changes,
                "accessories": accs,
            }

    def compare_snapshots(self, snap_a_id: str, snap_b_id: str) -> dict[str, Any]:
        with self._connect() as con:
            ra = con.execute("SELECT * FROM snapshots WHERE snapshot_id = ?", (snap_a_id,)).fetchone()
            rb = con.execute("SELECT * FROM snapshots WHERE snapshot_id = ?", (snap_b_id,)).fetchone()
            if not ra or not rb:
                raise ValueError("One or both snapshot IDs not found in warehouse.")
            a, b = dict(ra), dict(rb)
            sa = json.loads(a.pop("summary_json") or "{}")
            sb = json.loads(b.pop("summary_json") or "{}")
            a["summary"], b["summary"] = sa, sb
            a["sub_scores"] = json.loads(a.pop("sub_scores_json") or "{}")
            b["sub_scores"] = json.loads(b.pop("sub_scores_json") or "{}")

            deltas: dict[str, Any] = {}
            for k in sorted(set(sa.keys()) | set(sb.keys())):
                va, vb = sa.get(k), sb.get(k)
                if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                    deltas[k] = {"before": va, "after": vb, "delta": round(vb - va, 2)}
                elif va != vb:
                    deltas[k] = {"before": va, "after": vb, "delta": None}
            return {"before": a, "after": b, "deltas": deltas}

    def get_fleet_overview(self) -> dict[str, Any]:
        devices = self.list_devices()
        enriched_devices = []
        with self._connect() as con:
            for d in devices:
                latest_snap = con.execute(
                    "SELECT * FROM snapshots WHERE device_serial = ? ORDER BY captured_at DESC LIMIT 1",
                    (d["serial"],),
                ).fetchone()
                snap_info = {}
                if latest_snap:
                    snap_info = dict(latest_snap)
                    snap_info["sub_scores"] = json.loads(snap_info.pop("sub_scores_json") or "{}")
                    snap_info["summary"] = json.loads(snap_info.pop("summary_json") or "{}")
                d["latest_snapshot"] = snap_info
                d["components"] = self.get_device_components(d["serial"])
                enriched_devices.append(d)
        accessories = self.get_all_accessories()
        return {
            "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "device_count": len(enriched_devices),
            "accessory_count": len(accessories),
            "devices": enriched_devices,
            "accessories": accessories,
        }
