"""Wi-Fi roaming/recovery/usage, networking interfaces/VPN, and Bluetooth parser."""
from __future__ import annotations

import csv
import io
import re
import tarfile
from collections import Counter
from pathlib import Path
from typing import Any

from sysdiag_lens.ingest.archive_reader import SnapshotReader, is_macos_metadata_artifact


def _read_csv_from_tgz(tgz_path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    try:
        with tarfile.open(tgz_path, "r:gz") as tf:
            for m in tf.getmembers():
                if m.isfile() and not is_macos_metadata_artifact(m.name):
                    f = tf.extractfile(m)
                    if f is not None:
                        text = f.read(16 * 1024 * 1024).decode("utf-8", errors="replace")
                        rows.extend(list(csv.DictReader(io.StringIO(text))))
    except Exception:
        pass
    return rows


def _parse_wifi_entities(reader: SnapshotReader) -> dict[str, Any]:
    out: dict[str, Any] = {}

    # 1. Recovery events (DNS failures, reassoc, link resets)
    rec_files = reader.glob("WiFi/Entity_*_Recovery.csv.tgz")
    if rec_files:
        rows = _read_csv_from_tgz(rec_files[-1])
        reasons = Counter((r.get("recoveryReason") or "Unknown").strip() for r in rows if r.get("recoveryReason"))
        types = Counter((r.get("recoveryType") or "Unknown").strip() for r in rows if r.get("recoveryType"))
        out["recovery_total"] = len(rows)
        out["recovery_reasons"] = [{"reason": k, "count": v} for k, v in reasons.most_common(10)]
        out["recovery_types"] = dict(types.most_common(10))

    # 2. Roam events (latency, late roams, ping-pong roams)
    roam_files = reader.glob("WiFi/Entity_*_Roam.csv.tgz")
    if roam_files:
        rows = _read_csv_from_tgz(roam_files[-1])
        latencies: list[float] = []
        late_roams = 0
        ping_pong = 0
        reasons = Counter()
        for r in rows:
            lat = r.get("roamLatencyMs", "")
            if lat:
                try:
                    latencies.append(float(lat))
                except ValueError:
                    pass
            if str(r.get("isLateRoam", "")).lower() in ("1", "true", "yes"):
                late_roams += 1
            if str(r.get("isPingPong", "")).lower() in ("1", "true", "yes"):
                ping_pong += 1
            if r.get("reason"):
                reasons[r["reason"]] += 1
        out["roam_total"] = len(rows)
        out["roam_late_count"] = late_roams
        out["roam_ping_pong_count"] = ping_pong
        if latencies:
            out["roam_latency_avg_ms"] = round(sum(latencies) / len(latencies), 1)
            out["roam_latency_max_ms"] = round(max(latencies), 1)
        out["roam_reasons"] = [{"reason": k, "count": v} for k, v in reasons.most_common(8)]

    # 3. Weekly band & signal usage
    usage_files = reader.glob("WiFi/Entity_*_UsageWeekly.csv.tgz")
    if usage_files:
        rows = _read_csv_from_tgz(usage_files[-1])
        band_secs: Counter[str] = Counter()
        rssi_buckets: Counter[str] = Counter()
        for r in rows:
            band = (r.get("band") or "Unknown").strip()
            try:
                secs = int(float(r.get("seconds") or 0))
            except ValueError:
                secs = 0
            band_secs[band] += secs
            rg = r.get("rssi_ge", "")
            rl = r.get("rssi_lt", "")
            if rg and rl:
                rssi_buckets[f"{rg}..{rl} dBm"] += secs
        out["band_hours"] = {k: round(v / 3600.0, 2) for k, v in band_secs.most_common()}
        out["rssi_hours"] = {k: round(v / 3600.0, 2) for k, v in rssi_buckets.most_common(6)}

    return out


def _parse_networking_interfaces(reader: SnapshotReader) -> dict[str, Any]:
    out: dict[str, Any] = {}
    ifcfg = reader.read_text("logs/Networking/ifconfig.txt", max_bytes=300_000)
    if ifcfg:
        ifaces = re.findall(r"^([a-z0-9]+):\s+flags=[^\n]+", ifcfg, re.M)
        active_ifaces = []
        utun_count = 0
        for m in re.finditer(r"^([a-z0-9]+):\s+flags=([0-9a-f]+)<([^>]+)>([\s\S]*?)(?=^[a-z0-9]+:\s+flags=|\Z)", ifcfg, re.M):
            name, _, flags, body = m.group(1), m.group(2), m.group(3), m.group(4)
            if name.startswith("utun") and "UP" in flags and ("inet " in body or "inet6 " in body):
                utun_count += 1
            if "UP" in flags and "RUNNING" in flags and ("inet " in body or "status: active" in body):
                active_ifaces.append(name)
        out["total_interfaces"] = len(ifaces)
        out["active_interfaces"] = active_ifaces[:15]
        out["active_utun_vpn_tunnels"] = utun_count

    bt = reader.read_text("logs/Bluetooth/CoreCapture/bluetooth_status.txt", max_bytes=100_000)
    if bt:
        out["bluetooth_status_lines"] = len(bt.splitlines())
    return out


def parse_network(reader: SnapshotReader) -> dict[str, Any]:
    if reader.source_type == "ips_file":
        return {}
    return {
        "wifi": _parse_wifi_entities(reader),
        "interfaces": _parse_networking_interfaces(reader),
    }
