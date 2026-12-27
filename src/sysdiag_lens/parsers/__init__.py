"""Telemetry parsers for Apple sysdiagnose and .ips diagnostic files."""
from __future__ import annotations

import contextlib
import datetime
import sqlite3
from pathlib import Path
from typing import Any, Iterator


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def open_sqlite_ro(db_path: Path) -> sqlite3.Connection:
    resolved = db_path.resolve().as_uri()
    try:
        return sqlite3.connect(f"{resolved}?mode=ro", uri=True)
    except sqlite3.OperationalError:
        return sqlite3.connect(f"{resolved}?immutable=1", uri=True)


@contextlib.contextmanager
def connect_sqlite_ro(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a read-only SQLite connection and deterministically close it on exit."""
    con = open_sqlite_ro(db_path)
    try:
        yield con
    finally:
        con.close()


def pick_primary_sqlite(candidates: list[Path]) -> Path | None:
    """Select the primary Powerlog/EPSQL file (prefer CurrentPowerlog / largest non-empty DB)."""
    valid = [p for p in candidates if p.is_file()]
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]

    def _rank(p: Path) -> tuple[int, int, str]:
        low = p.name.lower()
        is_current = 1 if "current" in low else 0
        not_archived = 0 if ("archive" in low or "quarantine" in low) else 1
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        return (is_current + not_archived, size, p.name)

    return max(valid, key=_rank)


def list_tables(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def table_columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in con.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()]


def get_time_offset(con: sqlite3.Connection, candidates: tuple[str, ...]) -> float:
    """Return latest monotonic->unix system time offset from Apple Powerlog/EPSQL."""
    tables = list_tables(con)
    for t in candidates:
        if t in tables:
            cols = table_columns(con, t)
            if "system" in cols:
                row = con.execute(
                    f"SELECT system FROM {_quote_ident(t)} WHERE system IS NOT NULL ORDER BY ROWID DESC LIMIT 1"
                ).fetchone()
                if row and row[0] is not None:
                    return float(row[0])
    return 0.0


def ts_to_iso(ts: float | None, offset: float = 0.0) -> str:
    if ts is None:
        return ""
    real = float(ts) + float(offset)
    if real < 946684800 or real > 4102444800:  # sanity: 2000..2100
        return ""
    return datetime.datetime.fromtimestamp(real).astimezone().isoformat(timespec="seconds")


def ts_to_date(ts: float | None, offset: float = 0.0) -> str:
    iso = ts_to_iso(ts, offset)
    return iso[:10] if iso else ""
