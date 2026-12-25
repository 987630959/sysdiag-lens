"""On-demand macOS `/usr/bin/log show --archive` wrapper for deep unified log diagnostics."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from sysdiag_lens.ingest.archive_reader import SnapshotReader

PRESET_PREDICATES: dict[str, str] = {
    "thermal": 'subsystem CONTAINS[c] "thermal" OR eventMessage CONTAINS[c] "thermal pressure" OR eventMessage CONTAINS[c] "CLTM"',
    "reboot": 'eventMessage CONTAINS[c] "shutdown" OR eventMessage CONTAINS[c] "BOOT_TIME" OR eventMessage CONTAINS[c] "panic" OR eventMessage CONTAINS[c] "watchdog"',
    "battery": 'subsystem CONTAINS[c] "power" OR subsystem CONTAINS[c] "battery" OR eventMessage CONTAINS[c] "SmartBattery"',
    "network": 'subsystem CONTAINS[c] "wifi" OR subsystem CONTAINS[c] "CommCenter" OR eventMessage CONTAINS[c] "DNSFailure"',
    "jetsam": 'eventMessage CONTAINS[c] "jetsam" OR eventMessage CONTAINS[c] "memorystatus"',
}


def query_unified_logs(
    reader: SnapshotReader,
    *,
    preset: str | None = None,
    predicate: str | None = None,
    last: str | None = "2h",
    limit: int = 200,
) -> dict[str, Any]:
    """Extract system_logs.logarchive on demand and run macOS native `log show`."""
    log_bin = shutil.which("log") or "/usr/bin/log"
    if not Path(log_bin).exists():
        return {"error": "macOS `/usr/bin/log` command not found on this host.", "lines": []}

    archive = reader.extract_logarchive()
    if archive is None or not archive.exists():
        return {"error": "No system_logs.logarchive present in this snapshot.", "lines": []}

    pred = predicate or PRESET_PREDICATES.get(preset or "", "")
    cmd = [log_bin, "show", "--archive", str(archive), "--style", "compact"]
    if last:
        cmd.extend(["--last", last])
    if pred:
        cmd.extend(["--predicate", pred])

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return {
        "command": " ".join(cmd),
        "returncode": proc.returncode,
        "total_matched": len(lines),
        "lines": lines[:limit],
        "stderr": proc.stderr.strip()[:500],
    }
