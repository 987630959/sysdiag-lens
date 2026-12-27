"""Stability, memory pressure, Jetsam kills, process exits, and crash (.ips) parser."""
from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from typing import Any

from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.parsers import connect_sqlite_ro, list_tables, pick_primary_sqlite, table_columns

EXIT_REASON_NAMESPACES = {
    0: "Normal / Unspecified",
    1: "Jetsam (内存不足杀进程)",
    2: "Signal (崩溃/信号终止)",
    3: "Code Signing",
    4: "HangTracer (卡顿超时)",
    5: "Test",
    6: "DYLD",
    7: "LibXPC",
    8: "OS Fault",
    9: "LibSystem",
    10: "Foundation",
    11: "CoreAnimation",
    12: "CoreMedia",
    13: "Security",
    15: "RunningBoard (后台策略/看门狗终止)",
    18: "SpringBoard",
    20: "Watchdog (看门狗超时)",
}


def _parse_vm_stat(reader: SnapshotReader) -> dict[str, Any]:
    txt = reader.read_text("vm_stat.txt")
    if not txt:
        return {}
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return {}

    # Detect page size if mentioned (iOS ARM64 = 16384 bytes)
    page_size = 16384
    m_ps = re.search(r"page size of (\d+) bytes", txt, re.I)
    if m_ps:
        page_size = int(m_ps.group(1))

    # Format A: macOS key: value lines
    kv: dict[str, int] = {}
    for ln in lines:
        mk = re.match(r"^Pages ([^:]+):\s*(\d+)", ln)
        if mk:
            kv[mk.group(1).strip().lower()] = int(mk.group(2))
    if kv:
        to_mb = lambda pages: round(pages * page_size / (1024 * 1024), 1)
        return {
            "page_size_bytes": page_size,
            "free_mb": to_mb(kv.get("free", 0)),
            "active_mb": to_mb(kv.get("active", 0)),
            "inactive_mb": to_mb(kv.get("inactive", 0)),
            "wired_mb": to_mb(kv.get("wired down", 0)),
            "compressed_mb": to_mb(kv.get("occupied by compressor", 0)),
        }

    # Format B: iOS tabular vm_stat output (header row + numeric sample rows)
    header_idx = None
    for i, ln in enumerate(lines[:5]):
        if "free" in ln.lower() and "active" in ln.lower() and "wired" in ln.lower():
            header_idx = i
            break
    if header_idx is not None:
        headers = lines[header_idx].split()
        # Take the last numeric row
        num_rows = [ln.split() for ln in lines[header_idx + 1 :] if re.match(r"^\d+", ln)]
        if num_rows:
            last = num_rows[-1]
            # Align from left up to min length
            row_map = {h.lower(): int(v) for h, v in zip(headers, last) if v.isdigit()}
            to_mb = lambda pages: round(pages * page_size / (1024 * 1024), 1)
            return {
                "page_size_bytes": page_size,
                "samples": len(num_rows),
                "free_mb": to_mb(row_map.get("free", 0)),
                "active_mb": to_mb(row_map.get("active", 0)),
                "inactive_mb": to_mb(row_map.get("inactive", 0)),
                "wired_mb": to_mb(row_map.get("wired", 0)),
                "compressed_mb": to_mb(row_map.get("cmprssor", row_map.get("cmprssed", row_map.get("comp", row_map.get("compressor", 0))))),
                "compressed_pages_mb": to_mb(row_map.get("cmprssed", 0)),
            }
    return {}


def _parse_jetsam_priority(reader: SnapshotReader) -> dict[str, Any]:
    txt = reader.read_text("jetsam_priority.csv")
    if not txt:
        return {}
    procs: list[dict[str, Any]] = []
    priority_counts: Counter[str] = Counter()
    total_footprint_kb = 0
    for row in csv.DictReader(io.StringIO(txt)):
        name = (row.get("name") or "").strip()
        if not name:
            continue
        try:
            fp_kb = int(row.get("footprint") or 0)
            peak_kb = int(row.get("footprint_peak") or 0)
        except ValueError:
            fp_kb, peak_kb = 0, 0
        pname = (row.get("priority_name") or "").strip("() ") or str(row.get("priority", ""))
        priority_counts[pname] += 1
        total_footprint_kb += fp_kb
        procs.append(
            {
                "name": name,
                "pid": row.get("pid", ""),
                "priority": pname,
                "footprint_mb": round(fp_kb / 1024.0, 1),
                "peak_mb": round(peak_kb / 1024.0, 1),
                "fds": int(row["fds"]) if (row.get("fds") or "").isdigit() else 0,
            }
        )
    procs.sort(key=lambda x: -x["footprint_mb"])
    return {
        "process_count": len(procs),
        "total_footprint_mb": round(total_footprint_kb / 1024.0, 1),
        "priority_distribution": dict(priority_counts.most_common(10)),
        "top_memory_processes": procs[:20],
    }


def _parse_ips_crash_file(path_text: str, filename: str) -> dict[str, Any]:
    lines = [ln for ln in path_text.splitlines() if ln.strip()]
    hdr: dict[str, Any] = {}
    body: dict[str, Any] = {}
    if lines:
        try:
            hdr = json.loads(lines[0])
        except Exception:
            pass
        try:
            body = json.loads("\n".join(lines[1:]))
        except Exception:
            pass
    exc = body.get("exception", {}) if isinstance(body, dict) else {}
    term = body.get("termination", {}) if isinstance(body, dict) else {}
    return {
        "file": filename,
        "app_name": str(hdr.get("app_name") or body.get("procName") or filename),
        "bug_type": str(hdr.get("bug_type") or ""),
        "timestamp": str(hdr.get("timestamp") or body.get("captureTime") or ""),
        "exception_type": str(exc.get("type") or ""),
        "signal": str(exc.get("signal") or ""),
        "termination_namespace": str(term.get("namespace") or ""),
        "termination_reason": str(term.get("indicator") or term.get("reasons") or ""),
    }


def _parse_crashes(reader: SnapshotReader) -> dict[str, Any]:
    if reader.source_type == "ips_file":
        txt = reader.source_path.read_text(encoding="utf-8", errors="replace")
        rec = _parse_ips_crash_file(txt, reader.source_path.name)
        return {"recent_ips": [rec], "historical_crash_summary": [], "total_ips_files": 1}

    recent_ips: list[dict[str, Any]] = []
    for p in reader.glob("crashes_and_spins/*.ips*"):
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")[:500_000]
            recent_ips.append(_parse_ips_crash_file(txt, p.name))
        except Exception:
            continue

    # Parse summaries/crashes_and_spins.log (lists older crash/resource logs seen on device!)
    hist_counts: Counter[str] = Counter()
    hist_types: Counter[str] = Counter()
    summary_txt = reader.read_text("summaries/crashes_and_spins.log")
    if summary_txt:
        for m in re.finditer(r"/([^/\n,]+\.ips(?:\.[a-z]+)?)", summary_txt):
            fname = m.group(1)
            # Extract prefix before date e.g. AccessoryCrash-2026-12-07 or backupd.cpu_resource-2026-...
            proc = re.split(r"-\d{4}-\d{2}-\d{2}", fname)[0]
            hist_counts[proc] += 1
            if "cpu_resource" in fname:
                hist_types["CPU Resource Exc"] += 1
            elif "diskwrites_resource" in fname:
                hist_types["DiskWrites Resource Exc"] += 1
            elif "wakeups_resource" in fname:
                hist_types["Wakeups Resource Exc"] += 1
            elif "AccessoryCrash" in fname:
                hist_types["AccessoryCrash"] += 1
            elif "JetsamEvent" in fname:
                hist_types["JetsamEvent"] += 1
            elif "panic" in fname.lower():
                hist_types["Kernel Panic"] += 1
            elif "stacks-" in fname:
                hist_types["Stackshot"] += 1
            else:
                hist_types["App/Daemon Crash"] += 1

    return {
        "total_ips_files": len(recent_ips),
        "recent_ips": recent_ips[:20],
        "historical_crash_types": dict(hist_types.most_common()),
        "historical_top_processes": [{"name": k, "count": v} for k, v in hist_counts.most_common(15)],
    }


def _parse_plsql_process_exits(reader: SnapshotReader) -> dict[str, Any]:
    plsql_db = pick_primary_sqlite(reader.glob("logs/powerlogs/*.PLSQL"))
    if plsql_db is None:
        return {}
    out: dict[str, Any] = {}
    try:
        with connect_sqlite_ro(plsql_db) as con:
            tables = list_tables(con)
            if "PLProcessMonitorAgent_EventPoint_ProcessExit" in tables:
                cols = table_columns(con, "PLProcessMonitorAgent_EventPoint_ProcessExit")
                if {"ProcessName", "ReasonNamespace"}.issubset(cols):
                    ns_rows = con.execute(
                        'SELECT ReasonNamespace, COUNT(*) FROM "PLProcessMonitorAgent_EventPoint_ProcessExit" GROUP BY ReasonNamespace ORDER BY COUNT(*) DESC'
                    ).fetchall()
                    by_ns = []
                    jetsam_total = 0
                    signal_total = 0
                    rb_total = 0
                    for ns, cnt in ns_rows:
                        ns_int = int(ns) if ns is not None else -1
                        if ns_int == 1:
                            jetsam_total = cnt
                        elif ns_int == 2:
                            signal_total = cnt
                        elif ns_int == 15:
                            rb_total = cnt
                        by_ns.append(
                            {
                                "namespace_id": ns_int,
                                "namespace_name": EXIT_REASON_NAMESPACES.get(ns_int, f"Namespace {ns_int}"),
                                "count": cnt,
                            }
                        )
                    out["exit_by_namespace"] = by_ns
                    out["jetsam_kills"] = jetsam_total
                    out["signal_crashes"] = signal_total
                    out["runningboard_kills"] = rb_total

                    # Top Jetsam killed processes
                    top_jetsam = con.execute(
                        """
                        SELECT ProcessName, COUNT(*) as c
                        FROM PLProcessMonitorAgent_EventPoint_ProcessExit
                        WHERE ReasonNamespace = 1 AND ProcessName IS NOT NULL
                        GROUP BY ProcessName ORDER BY c DESC LIMIT 15
                        """
                    ).fetchall()
                    out["top_jetsam_killed"] = [{"process": r[0], "count": r[1]} for r in top_jetsam]

                    # Top Signal crashed processes
                    top_sig = con.execute(
                        """
                        SELECT ProcessName, ReasonCode, COUNT(*) as c
                        FROM PLProcessMonitorAgent_EventPoint_ProcessExit
                        WHERE ReasonNamespace = 2 AND ProcessName IS NOT NULL
                        GROUP BY ProcessName, ReasonCode ORDER BY c DESC LIMIT 15
                        """
                    ).fetchall()
                    out["top_signal_exits"] = [{"process": r[0], "signal_code": r[1], "count": r[2]} for r in top_sig]
    except Exception:
        pass
    return out


def parse_stability(reader: SnapshotReader) -> dict[str, Any]:
    return {
        "memory_vm_stat": _parse_vm_stat(reader) if reader.source_type != "ips_file" else {},
        "jetsam_snapshot": _parse_jetsam_priority(reader) if reader.source_type != "ips_file" else {},
        "crashes": _parse_crashes(reader),
        "process_exits": _parse_plsql_process_exits(reader) if reader.source_type != "ips_file" else {},
    }
