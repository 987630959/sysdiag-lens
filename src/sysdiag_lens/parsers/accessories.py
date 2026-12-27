"""Paired & connected accessories parser (AirPods, Apple Watch, Power Adapters, MagSafe/USB/HID)."""
from __future__ import annotations

import json
import re
from typing import Any

from sysdiag_lens.config_loader import KnowledgeBase
from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.models import AccessoryInfo, DeviceIdentity
from sysdiag_lens.parsers import connect_sqlite_ro, get_time_offset, list_tables, pick_primary_sqlite, table_columns, ts_to_iso


def parse_accessories(
    reader: SnapshotReader,
    device: DeviceIdentity,
    kb: KnowledgeBase,
    captured_at: str,
) -> list[AccessoryInfo]:
    """Discover all paired & attached accessories from device logs so they can be persisted & tracked."""
    if reader.source_type == "ips_file":
        return []

    found: dict[str, AccessoryInfo] = {}

    # 1. AirPods (logs/AirPodPowerMetrics/*)
    airpod_groups: dict[tuple[str, str], dict[str, Any]] = {}
    for p in reader.glob("logs/AirPodPowerMetrics/*"):
        if not p.is_file():
            continue
        # Filename pattern: A3122-EXAMPLE000-2026-11-27-23-30-14-com.apple.Bluetooth.AccessoryCase.pif_daily.log
        m = re.match(r"^(A\d{4})-([A-Za-z0-9]+)-(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})-", p.name)
        if not m:
            continue
        model_code, serial, ts_raw = m.group(1), m.group(2), m.group(3)
        ts_iso = f"{ts_raw[:10]}T{ts_raw[11:13]}:{ts_raw[14:16]}:{ts_raw[17:19]}"
        key = (model_code, serial)
        grp = airpod_groups.setdefault(
            key,
            {
                "model": model_code,
                "serial": serial,
                "firmware": "",
                "log_count": 0,
                "first_seen": ts_iso,
                "last_seen": ts_iso,
                "event_types": set(),
            },
        )
        grp["log_count"] += 1
        if ts_iso < grp["first_seen"]:
            grp["first_seen"] = ts_iso
        if ts_iso > grp["last_seen"]:
            grp["last_seen"] = ts_iso
        # Read firmware from the latest or first sample (files contain large base64 data field)
        if not grp["firmware"] or ts_iso == grp["last_seen"]:
            try:
                head = p.read_text(encoding="utf-8", errors="replace")[:1000]
                m_sw = re.search(r'"sw_version"\s*:\s*"([^"]+)"', head)
                if m_sw:
                    grp["firmware"] = m_sw.group(1)
                m_ev = re.search(r'"EventName"\s*:\s*"([^"]+)"', head)
                if m_ev:
                    grp["event_types"].add(m_ev.group(1))
            except Exception:
                pass

    for (model_code, serial), grp in airpod_groups.items():
        acc_meta = kb.lookup_accessory_model(model_code)
        name = acc_meta.get("name", f"AirPods 配件 ({model_code})")
        acc_key = serial or f"airpods:{model_code}"
        found[acc_key] = AccessoryInfo(
            accessory_key=acc_key,
            category="airpods",
            name=name,
            model=model_code,
            serial=serial,
            firmware=grp["firmware"],
            manufacturer="Apple Inc.",
            host_serial=device.serial,
            last_seen_at=grp["last_seen"],
            source_file="logs/AirPodPowerMetrics/",
            metrics={
                "daily_log_count": grp["log_count"],
                "first_log_at": grp["first_seen"],
                "last_log_at": grp["last_seen"],
                "events": sorted(grp["event_types"]),
            },
        )

    # 2. Paired Apple Watch & Chargers & MFi/MagSafe Accessories from PLSQL
    plsql_db = pick_primary_sqlite(reader.glob("logs/powerlogs/*.PLSQL"))
    if plsql_db is not None:
        try:
            with connect_sqlite_ro(plsql_db) as con:
                tables = list_tables(con)
                offset = get_time_offset(con, ("PLStorageOperator_EventForward_TimeOffset",))

                # 2a. Paired Apple Watch (PLConfigAgent_EventNone_PairedDeviceConfig)
                if "PLConfigAgent_EventNone_PairedDeviceConfig" in tables:
                    cols = table_columns(con, "PLConfigAgent_EventNone_PairedDeviceConfig")
                    for row in con.execute('SELECT * FROM "PLConfigAgent_EventNone_PairedDeviceConfig" ORDER BY ROWID DESC'):
                        r = dict(zip(cols, row))
                        dev_code = str(r.get("Device") or "").strip()
                        if not dev_code:
                            continue
                        mdl_info = kb.lookup_device_model(dev_code)
                        name = mdl_info.get("name", dev_code)
                        build = str(r.get("Build") or "")
                        hw = str(r.get("HWModel") or "")
                        seen_ts = ts_to_iso(r.get("timestamp"), offset) or captured_at
                        acc_key = f"watch:{dev_code}:{hw}"
                        if acc_key not in found:
                            found[acc_key] = AccessoryInfo(
                                accessory_key=acc_key,
                                category="watch",
                                name=name,
                                model=dev_code,
                                serial="",
                                firmware=build,
                                manufacturer="Apple Inc.",
                                host_serial=device.serial,
                                last_seen_at=seen_ts,
                                source_file="PLSQL (PLConfigAgent_EventNone_PairedDeviceConfig)",
                                metrics={"hw_model": hw, "watchos_build": build},
                            )

                # 2b. Chargers / Power Adapters (PLBatteryAgent_EventForward_AdapterDetails)
                if "PLBatteryAgent_EventForward_AdapterDetails" in tables:
                    cols = table_columns(con, "PLBatteryAgent_EventForward_AdapterDetails")
                    want = [c for c in ("timestamp", "Watts", "isWireless", "Manufacturer", "Model", "AdapterPowerTier") if c in cols]
                    grouped_ad: dict[tuple[Any, ...], dict[str, Any]] = {}
                    for row in con.execute(f'SELECT {",".join(want)} FROM "PLBatteryAgent_EventForward_AdapterDetails" ORDER BY timestamp DESC'):
                        r = dict(zip(want, row))
                        watts = int(r.get("Watts") or 0)
                        wireless = bool(r.get("isWireless"))
                        mfr = str(r.get("Manufacturer") or "").strip()
                        mdl = str(r.get("Model") or "").strip()
                        if watts == 0 and not wireless and not mfr and not mdl:
                            continue
                        gk = (watts, wireless, mfr, mdl)
                        if gk not in grouped_ad:
                            grouped_ad[gk] = {
                                "watts": watts,
                                "is_wireless": wireless,
                                "manufacturer": mfr,
                                "model": mdl,
                                "sessions": 0,
                                "last_seen": ts_to_iso(r.get("timestamp"), offset) or captured_at,
                            }
                        grouped_ad[gk]["sessions"] += 1

                    for gk, g in grouped_ad.items():
                        kind_label = "无线/MagSafe 充电器" if g["is_wireless"] else "有线 USB-C/PD 充电器"
                        name = f"{g['manufacturer'] + ' ' if g['manufacturer'] else ''}{g['watts']}W {kind_label}".strip()
                        acc_key = f"adapter:{'wireless' if g['is_wireless'] else 'wired'}:{g['watts']}W:{g['manufacturer']}:{g['model']}"
                        found[acc_key] = AccessoryInfo(
                            accessory_key=acc_key,
                            category="adapter",
                            name=name,
                            model=g["model"] or f"{g['watts']}W",
                            serial="",
                            firmware="",
                            manufacturer=g["manufacturer"] or "未上报厂商 (标准 USB-PD/Qi)",
                            host_serial=device.serial,
                            last_seen_at=g["last_seen"],
                            source_file="PLSQL (PLBatteryAgent_EventForward_AdapterDetails)",
                            metrics={"watts": g["watts"], "is_wireless": g["is_wireless"], "connect_events": g["sessions"]},
                        )

                # 2c. MFi / IAP Accessories (PLXPCAgent_EventForward_Accessory)
                if "PLXPCAgent_EventForward_Accessory" in tables:
                    cols = table_columns(con, "PLXPCAgent_EventForward_Accessory")
                    for row in con.execute('SELECT * FROM "PLXPCAgent_EventForward_Accessory" ORDER BY timestamp DESC'):
                        r = dict(zip(cols, row))
                        name = str(r.get("IAPAppAccessoryNameKey") or "").strip()
                        mfr = str(r.get("IAPAppAccessoryManufacturerKey") or "").strip()
                        mdl = str(r.get("IAPAppAccessoryModelNumberKey") or "").strip()
                        sn = str(r.get("IAPAppAccessorySerialNumberKey") or "").strip()
                        fw = str(r.get("IAPAppAccessoryFirmwareRevisionKey") or "").strip()
                        if not any(x and x != "None" for x in (name, mfr, mdl, sn)):
                            continue
                        acc_key = sn if (sn and sn != "None") else f"iap:{mfr}:{mdl}:{name}"
                        if acc_key not in found:
                            found[acc_key] = AccessoryInfo(
                                accessory_key=acc_key,
                                category="mfi",
                                name=name if name != "None" else f"{mfr} {mdl}".strip(),
                                model=mdl if mdl != "None" else "",
                                serial=sn if sn != "None" else "",
                                firmware=fw if fw != "None" else "",
                                manufacturer=mfr if mfr != "None" else "",
                                host_serial=device.serial,
                                last_seen_at=ts_to_iso(r.get("timestamp"), offset) or captured_at,
                                source_file="PLSQL (PLXPCAgent_EventForward_Accessory)",
                                metrics={},
                            )

                # 2d. NFC / MagSafe Accessories (PLNfcAgent_EventInterval_AccessoryPower)
                if "PLNfcAgent_EventInterval_AccessoryPower" in tables:
                    cnt = con.execute('SELECT COUNT(*) FROM "PLNfcAgent_EventInterval_AccessoryPower"').fetchone()[0]
                    if cnt > 0:
                        acc_key = f"magsafe_nfc:{device.serial}"
                        found[acc_key] = AccessoryInfo(
                            accessory_key=acc_key,
                            category="magsafe",
                            name="MagSafe / NFC 磁吸配件活动",
                            model="NFC/MagSafe",
                            serial="",
                            firmware="",
                            manufacturer="Apple / MFM",
                            host_serial=device.serial,
                            last_seen_at=captured_at,
                            source_file="PLSQL (PLNfcAgent_EventInterval_AccessoryPower)",
                            metrics={"nfc_accessory_power_events": cnt},
                        )
        except Exception:
            pass

    return list(found.values())
