"""Storage, APFS volumes, NAND wear (ASPSnapshots), CacheDelete, and iCloud Drive parser."""
from __future__ import annotations

import re
from typing import Any

from sysdiag_lens.ingest.archive_reader import SnapshotReader


def _parse_size_gb(token: str) -> float | None:
    m = re.match(r"^([0-9.]+)([KMGTPB]i?)?$", token.strip(), re.I)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "B").upper().rstrip("I")
    factors = {
        "B": 1 / (1024**3),
        "K": 1 / (1024**2),
        "M": 1 / 1024,
        "G": 1.0,
        "T": 1024.0,
        "P": 1024.0**2,
    }
    return round(val * factors.get(unit, 1.0), 3)


def parse_storage(reader: SnapshotReader) -> dict[str, Any]:
    if reader.source_type == "ips_file":
        return {}

    out: dict[str, Any] = {
        "volumes": [],
        "summary": {},
        "cache_delete_events": [],
        "icloud_errors": [],
        "nand_health": {},
    }

    # 1. disks.txt (single df table on iOS, or multi-section diskutil + df output on macOS)
    disks_txt = reader.read_text("disks.txt")
    if disks_txt:
        volumes: list[dict[str, Any]] = []
        seen_mounts: set[str] = set()
        for line in disks_txt.splitlines():
            parts = line.split()
            if len(parts) < 6:
                continue
            fs = parts[0]
            if fs in ("Filesystem", "devfs", "map") or fs.startswith("lifs://"):
                continue
            if not re.match(r"^\d+%$", parts[4]):
                continue
            size_gb = _parse_size_gb(parts[1])
            used_gb = _parse_size_gb(parts[2])
            avail_gb = _parse_size_gb(parts[3])
            if size_gb is None:
                continue
            cap_pct = int(parts[4].rstrip("%"))
            if len(parts) >= 9 and re.match(r"^\d+%$", parts[7]) and parts[8].startswith("/"):
                mount = " ".join(parts[8:])
            elif parts[5].startswith("/"):
                mount = " ".join(parts[5:])
            else:
                continue
            if mount in seen_mounts:
                continue
            seen_mounts.add(mount)
            volumes.append(
                {
                    "filesystem": fs,
                    "mount": mount,
                    "size_gb": size_gb,
                    "used_gb": used_gb,
                    "avail_gb": avail_gb,
                    "capacity_pct": cap_pct,
                }
            )
        out["volumes"] = volumes

        # Compute container-level summary (APFS shares pool across /, /private/var, /System/Volumes/Data, etc.)
        big_vols = [v for v in volumes if (v["size_gb"] or 0) >= 16.0]
        if big_vols:
            container_gb = max(v["size_gb"] for v in big_vols)
            avail_candidates = [v["avail_gb"] for v in big_vols if v["avail_gb"] is not None]
            avail_gb = min(avail_candidates) if avail_candidates else None
            used_total_gb = round(container_gb - avail_gb, 2) if avail_gb is not None else None
            used_pct = round(used_total_gb / container_gb * 100.0, 1) if (used_total_gb is not None and container_gb > 0) else None

            by_mount = {v["mount"]: v for v in big_vols}
            preboot_used = (
                by_mount.get("/private/preboot", {}).get("used_gb")
                if "/private/preboot" in by_mount
                else by_mount.get("/System/Volumes/Preboot", {}).get("used_gb")
            )
            out["summary"] = {
                "container_total_gb": container_gb,
                "container_avail_gb": avail_gb,
                "container_used_gb": used_total_gb,
                "container_used_pct": used_pct,
                "root_os_gb": by_mount.get("/", {}).get("used_gb"),
                "preboot_gb": preboot_used,
                "var_system_data_gb": by_mount.get("/private/var", {}).get("used_gb"),
                "mobile_user_data_gb": by_mount.get("/private/var/mobile", {}).get("used_gb"),
                "mac_data_gb": by_mount.get("/System/Volumes/Data", {}).get("used_gb"),
                "mac_vm_gb": by_mount.get("/System/Volumes/VM", {}).get("used_gb"),
            }

    # 2. ASPSnapshots NAND health
    asp = reader.read_text("ASPSnapshots/asptool_snapshot.log", max_bytes=2_000_000)
    if asp:
        nh: dict[str, Any] = {}
        m = re.search(r"Grown Bad Blocks Count:\s*(\d+)", asp)
        if m:
            nh["grown_bad_blocks"] = int(m.group(1))
        m = re.search(r"Factory Bad Blocks Count:\s*(\d+)", asp)
        if m:
            nh["factory_bad_blocks"] = int(m.group(1))
        cycles = [int(x) for x in re.findall(r"Cycles:\s*(\d+)", asp)]
        eols = [int(x) for x in re.findall(r"EOL%:\s*(\d+)", asp)]
        if cycles:
            nh["max_band_cycles"] = max(cycles)
            nh["avg_band_cycles"] = round(sum(cycles) / len(cycles), 1)
        if eols:
            nh["max_eol_percent"] = max(eols)
            nh["avg_eol_percent"] = round(sum(eols) / len(eols), 1)
        out["nand_health"] = nh

    # 3. CacheDelete purge history
    cd = reader.read_text("logs/CacheDelete/CacheDeletePurgeHistory.txt")
    if cd:
        events: list[dict[str, Any]] = []
        total_purged_bytes = 0
        for line in cd.splitlines():
            parts = line.strip().split("|")
            if len(parts) >= 6:
                ts = parts[0].lstrip("P")
                vol = parts[1]
                try:
                    purged = int(parts[3])
                    requested = int(parts[4])
                    dur = float(parts[5])
                except ValueError:
                    continue
                total_purged_bytes += purged
                events.append(
                    {
                        "timestamp": ts[:19],
                        "volume": vol,
                        "urgency": parts[2],
                        "purged_gb": round(purged / (1024**3), 2),
                        "requested_gb": round(requested / (1024**3), 2),
                        "duration_s": round(dur, 1),
                    }
                )
        out["cache_delete_events"] = events[-20:]
        out["cache_delete_total_events"] = len(events)
        out["cache_delete_total_purged_gb"] = round(total_purged_bytes / (1024**3), 2)

    # 4. iCloud Drive (brctl) error summary
    br_err = reader.read_text("brctl/diagnose-errors.log", max_bytes=100_000)
    if br_err:
        err_lines = [ln.strip() for ln in br_err.splitlines() if ln.strip() and not ln.startswith("---")]
        out["icloud_error_count"] = len(err_lines)
        out["icloud_errors"] = err_lines[:10]

    return out
