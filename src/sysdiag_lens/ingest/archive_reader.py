"""Unified lazy archive/directory/IPS reader with selective extraction caching."""
from __future__ import annotations

import gzip
import json
import lzma
import os
import plistlib
import re
import shutil
import tarfile
import zlib
from pathlib import Path
from typing import Any, Callable, Iterable

# Selective extraction prefixes/files needed for comprehensive analysis
# (Excludes huge system_logs.logarchive unless explicitly requested via extract_logarchive)
DEFAULT_EXTRACT_PREFIXES = (
    "ioreg/",
    "logs/powerlogs/",
    "logs/BatteryHealth/",
    "logs/BatteryBDC/",
    "logs/BatteryUIPlist/",
    "logs/BatteryIntelligence/",
    "logs/AirPodPowerMetrics/",
    "logs/SystemVersion/",
    "logs/CacheDelete/",
    "logs/pmudiagnose/",
    "logs/Bluetooth/",
    "logs/Networking/",
    "logs/FDR/",
    "logs/OSAnalytics/",
    "logs/MobileBackup/",
    "logs/MobileSoftwareUpdate/",
    "logs/OTAUpdateLogs/",
    "ASPSnapshots/",
    "WiFi/",
    "crashes_and_spins/",
    "summaries/",
    "brctl/",
    "RunningBoard/",
    "FileProvider/",
    "errors/",
    "system_profiler/",
    "powermetrics/",
    "pmset/",
)

DEFAULT_EXTRACT_TOP_FILES = {
    "disks.txt",
    "apfs_stats.txt",
    "mount.txt",
    "vm_stat.txt",
    "zprint.txt",
    "jetsam_priority.csv",
    "jetsam_priority.txt",
    "taskSummary.csv",
    "taskinfo.txt",
    "ltop.txt",
    "ps.txt",
    "smcDiagnose.txt",
    "hpmDiagnose.txt",
    "sysctl.txt",
    "sysdiagnose.log",
    "spindump-nosymbols.txt",
    "tailspin-info.txt",
    "pmset_everything.txt",
    "pmset.txt",
    "powermetrics.txt",
    "ioreg.txt",
    "spx.txt",
    "system-profiler.txt",
    "SPHardwareDataType.txt",
    "SPPowerDataType.txt",
    "SystemVersion.plist",
}

TAR_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar")
COMPRESSED_FALLBACK_SUFFIXES = (".gz", ".xz", ".bz2")

ARCHIVE_STREAM_ERRORS = (tarfile.TarError, EOFError, zlib.error, gzip.BadGzipFile, lzma.LZMAError)

MAX_EXTRACT_MEMBER_BYTES = 512 * 1024 * 1024  # 512 MB safety cap per member against tar bombs

_WIN_ILLEGAL_CHARS_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
_WIN_RESERVED_NAME_RE = re.compile(r"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])$", re.I)


def is_tar_archive_name(name: str) -> bool:
    low = name.lower()
    if low.endswith(TAR_ARCHIVE_SUFFIXES):
        return True
    # Handle sysdiagnose_*.tar.gz filenames truncated by WeChat/transfer tools into sysdiagnose_*.gz
    if low.startswith("sysdiagnose") and low.endswith(COMPRESSED_FALLBACK_SUFFIXES) and ".ips" not in low:
        return True
    return False


def _tar_stream_mode(path: Path) -> str:
    low = path.name.lower()
    if low.endswith((".tar.gz", ".tgz", ".gz")):
        return "r|gz"
    if low.endswith((".tar.xz", ".txz", ".xz")):
        return "r|xz"
    if low.endswith((".tar.bz2", ".tbz2", ".bz2")):
        return "r|bz2"
    return "r|"


def is_tar_archive_path(path: Path) -> bool:
    """Detect whether path is a tar archive, including renamed/truncated .gz/.xz/.bz2 tarballs."""
    name = path.name
    if is_tar_archive_name(name):
        return True
    low = name.lower()
    if low.endswith(COMPRESSED_FALLBACK_SUFFIXES) and ".ips" not in low and path.is_file():
        try:
            with tarfile.open(path, _tar_stream_mode(path)) as tf:
                return tf.next() is not None
        except (*ARCHIVE_STREAM_ERRORS, OSError):
            return False
    return False


def is_macos_metadata_artifact(rel_path: str) -> bool:
    """Return True for macOS Finder / AppleDouble resource-fork files (._*, .DS_Store, __MACOSX)."""
    if not rel_path:
        return False
    for part in rel_path.replace("\\", "/").split("/"):
        if not part:
            continue
        if part in (".DS_Store", "__MACOSX") or part.startswith("._"):
            return True
    return False


def sanitize_rel_path_for_fs(rel_path: str, *, force_windows: bool = False) -> str:
    """Sanitize archive-internal POSIX paths (e.g. colons in WiFi timestamps) for Windows NTFS/Win32."""
    if not rel_path or (os.name != "nt" and not force_windows):
        return rel_path
    out_parts: list[str] = []
    for seg in rel_path.replace("\\", "/").split("/"):
        if not seg:
            continue
        if seg in (".", ".."):
            out_parts.append(seg)
            continue
        cleaned = _WIN_ILLEGAL_CHARS_RE.sub("_", seg).rstrip(" .")
        if not cleaned:
            cleaned = "_"
        stem = cleaned.split(".", 1)[0]
        if _WIN_RESERVED_NAME_RE.match(stem):
            cleaned = f"_{cleaned}"
        out_parts.append(cleaned)
    return "/".join(out_parts)


def _win_io_path(path: Path) -> Path:
    """Add extended-length \\\\?\\ prefix on Windows when path approaches 260-char MAX_PATH."""
    if os.name != "nt":
        return path
    s = str(path)
    if len(s) >= 240 and not s.startswith("\\\\?\\"):
        if s.startswith("\\\\"):
            return Path("\\\\?\\UNC\\" + s[2:])
        return Path("\\\\?\\" + s)
    return path


def _split_archive_root(member_name: str) -> tuple[str, str]:
    """Split (top_sysdiagnose_folder, inner_rel_path) from a tar member name."""
    normalized = member_name.replace("\\", "/")
    clean = normalized.lstrip("./")
    parts = clean.split("/", 1)
    if len(parts) == 2 and parts[0].startswith("sysdiagnose_"):
        return parts[0], parts[1].lstrip("/")
    if len(parts) == 1 and parts[0].startswith("sysdiagnose_"):
        return parts[0], ""
    return "", clean


def _strip_root(member_name: str) -> str:
    """Strip the leading archive root folder (e.g. sysdiagnose_.../foo -> foo)."""
    return _split_archive_root(member_name)[1]


def _should_extract_default(rel_path: str) -> bool:
    if not rel_path or rel_path.endswith("/") or is_macos_metadata_artifact(rel_path):
        return False
    if rel_path.startswith(("system_logs.logarchive/", "logs/system_logs.logarchive/")):
        return False
    if rel_path in DEFAULT_EXTRACT_TOP_FILES:
        return True
    return any(rel_path.startswith(p) for p in DEFAULT_EXTRACT_PREFIXES)


def _safe_extract_member(
    tf: tarfile.TarFile,
    member: tarfile.TarInfo,
    dest_path: Path,
    cache_root: Path,
    max_bytes: int = MAX_EXTRACT_MEMBER_BYTES,
    skipped_errors: list[str] | None = None,
) -> bool:
    """
    Safely extract a single regular file from tar with strict path containment and size cap.
    Stream/decompression errors propagate so corrupt archives fail fast; local destination
    filesystem OSErrors on a single member are recorded and skipped when skipped_errors is given.
    """
    if not member.isfile():
        return False
    resolved_dest = dest_path.resolve()
    if not resolved_dest.is_relative_to(cache_root) or resolved_dest == cache_root:
        return False
    if member.size > max_bytes:
        return False

    src = tf.extractfile(member)
    if src is None:
        return False

    dst = None
    io_dest = _win_io_path(resolved_dest)
    try:
        with src:
            try:
                _win_io_path(resolved_dest.parent).mkdir(parents=True, exist_ok=True)
                dst = io_dest.open("wb")
            except OSError as exc:
                if skipped_errors is not None:
                    skipped_errors.append(f"{member.name}: {exc}")
                    return False
                raise

            written = 0
            write_failed_exc: OSError | None = None
            try:
                while True:
                    # Read from tar stream outside OSError suppression so corrupt gzip/xz/tar raises
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        break
                    try:
                        dst.write(chunk)
                    except OSError as exc:
                        if skipped_errors is not None:
                            write_failed_exc = exc
                            break
                        raise
            finally:
                try:
                    dst.close()
                except OSError as exc:
                    if skipped_errors is None:
                        raise
                    write_failed_exc = write_failed_exc or exc

            if write_failed_exc is not None:
                try:
                    io_dest.unlink(missing_ok=True)
                except OSError:
                    pass
                skipped_errors.append(f"{member.name}: {write_failed_exc}")  # type: ignore[union-attr]
                return False
    except ARCHIVE_STREAM_ERRORS:
        try:
            io_dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


class SnapshotReader:
    """Provides clean path-based access to either a sysdiagnose tar archive, directory, or standalone .ips file."""

    def __init__(self, source_path: Path, cache_dir: Path | None = None) -> None:
        self.source_path = source_path.resolve()
        self.cache_dir = cache_dir.resolve() if cache_dir else None
        self.source_type = self._detect_type()
        self.extraction_warnings: list[str] = []
        self._root_dir: Path | None = None
        if self.source_type == "sysdiagnose_dir":
            self._root_dir = self._resolve_dir_root(self.source_path)

    def _detect_type(self) -> str:
        name = self.source_path.name.lower()
        if self.source_path.is_dir():
            return "sysdiagnose_dir"
        if is_tar_archive_path(self.source_path):
            return "sysdiagnose_tar"
        if ".ips" in name or name.endswith(".json"):
            return "ips_file"
        return "unknown"

    @staticmethod
    def _resolve_dir_root(directory: Path) -> Path:
        children = [c for c in directory.iterdir() if c.is_dir() and c.name.startswith("sysdiagnose_")]
        if len(children) == 1 and not (directory / "ioreg").exists() and not (directory / "ioreg.txt").exists():
            return children[0]
        return directory

    def ensure_extracted(self, include_logarchive: bool = False) -> Path | None:
        """Selectively extract core telemetry files from tar into cache_dir in a single streaming pass."""
        if self.source_type == "sysdiagnose_dir":
            return self._root_dir
        if self.source_type != "sysdiagnose_tar":
            return None
        if self.cache_dir is None:
            raise ValueError("cache_dir is required to extract tar archives")

        marker = self.cache_dir / (".extracted_full" if include_logarchive else ".extracted_core")
        if marker.exists():
            self._root_dir = self.cache_dir
            return self.cache_dir

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_root = self.cache_dir.resolve()
        mode = _tar_stream_mode(self.source_path)
        self.extraction_warnings.clear()
        with tarfile.open(self.source_path, mode) as tf:
            for member in tf:
                if not member.isfile():
                    continue
                rel = _strip_root(member.name)
                if not rel or ".." in Path(rel).parts or is_macos_metadata_artifact(rel):
                    continue
                want = _should_extract_default(rel) or (
                    include_logarchive and rel.startswith(("system_logs.logarchive/", "logs/system_logs.logarchive/"))
                )
                if not want:
                    continue
                safe_rel = sanitize_rel_path_for_fs(rel)
                if not safe_rel or ".." in Path(safe_rel).parts:
                    continue
                target = (cache_root / safe_rel).resolve()
                if not target.is_relative_to(cache_root) or target == cache_root:
                    continue
                try:
                    if target.exists() and target.stat().st_size == member.size:
                        continue
                except OSError:
                    pass
                _safe_extract_member(tf, member, target, cache_root, skipped_errors=self.extraction_warnings)

        marker.write_text("ok\n", encoding="utf-8")
        if include_logarchive:
            (self.cache_dir / ".extracted_core").write_text("ok\n", encoding="utf-8")
        self._root_dir = self.cache_dir
        return self.cache_dir

    def extract_logarchive(self) -> Path | None:
        """On-demand extraction of system_logs.logarchive for macOS `log show --archive` queries."""
        root: Path | None = None
        if self.source_type == "sysdiagnose_dir":
            root = self._root_dir
        elif self.source_type == "sysdiagnose_tar":
            root = self.ensure_extracted(include_logarchive=True)
        if root:
            for candidate in (root / "system_logs.logarchive", root / "logs" / "system_logs.logarchive"):
                if candidate.exists():
                    return candidate
        return None

    def get_root(self) -> Path | None:
        if self._root_dir is None and self.source_type == "sysdiagnose_tar":
            self.ensure_extracted(include_logarchive=False)
        return self._root_dir

    def resolve(self, rel_path: str) -> Path | None:
        root = self.get_root()
        if root is None:
            return None
        p = root / rel_path
        if p.exists():
            return p
        if os.name == "nt":
            san = sanitize_rel_path_for_fs(rel_path)
            if san != rel_path:
                p_san = root / san
                if p_san.exists():
                    return p_san
        return None

    def glob(self, pattern: str) -> list[Path]:
        root = self.get_root()
        if root is None:
            return []
        return [
            p
            for p in sorted(root.glob(pattern))
            if not is_macos_metadata_artifact(p.relative_to(root).as_posix())
        ]

    def read_text(self, rel_path: str, max_bytes: int | None = None) -> str | None:
        p = self.resolve(rel_path)
        if p is None or not p.is_file():
            return None
        with p.open("rb") as f:
            raw = f.read(max_bytes) if max_bytes is not None else f.read()
        return raw.decode("utf-8", errors="replace")

    def read_plist(self, rel_path: str) -> Any | None:
        p = self.resolve(rel_path)
        if p is None or not p.is_file():
            return None
        try:
            with p.open("rb") as f:
                return plistlib.load(f)
        except Exception:
            return None

    def read_json(self, rel_path: str) -> Any | None:
        txt = self.read_text(rel_path)
        if txt is None:
            return None
        try:
            return json.loads(txt)
        except Exception:
            return None

    def detect_capabilities(self) -> list[str]:
        """List available diagnostic subsystems in this snapshot."""
        if self.source_type == "ips_file":
            return ["ips"]
        root = self.get_root()
        if root is None:
            return []
        caps: list[str] = []
        checks: list[tuple[str, Iterable[str]]] = [
            ("hardware_ioreg", ["ioreg/IOService.txt", "ioreg/IODeviceTree.txt", "ioreg.txt"]),
            ("fdr_bom", ["logs/FDR/FDRDiagnosticReport.plist"]),
            ("powerlog_plsql", [p.relative_to(root).as_posix() for p in self.glob("logs/powerlogs/*.PLSQL")]),
            ("powerlog_epsql", [p.relative_to(root).as_posix() for p in self.glob("logs/powerlogs/*.EPSQL")]),
            ("battery_bdc", [p.relative_to(root).as_posix() for p in self.glob("logs/BatteryBDC/*.csv")[:1]]),
            ("battery_ui", ["logs/BatteryUIPlist/BatteryUISysdiagnose.plist"]),
            ("battery_health", ["logs/BatteryHealth/BatteryHealth.log"]),
            ("storage_disks", ["disks.txt", "apfs_stats.txt"]),
            ("storage_nand_asp", ["ASPSnapshots/asptool_snapshot.log"]),
            ("memory_jetsam", ["vm_stat.txt", "jetsam_priority.csv"]),
            ("thermal_smc", ["smcDiagnose.txt", "logs/pmudiagnose/pmudiagnose.txt"]),
            ("crashes", ["crashes_and_spins", "summaries/crashes_and_spins.log"]),
            ("wifi_stats", [p.relative_to(root).as_posix() for p in self.glob("WiFi/Entity_*.tgz")[:1]]),
            ("networking", ["logs/Networking/ifconfig.txt", "logs/Networking/netstat.txt"]),
            ("airpods", [p.relative_to(root).as_posix() for p in self.glob("logs/AirPodPowerMetrics/*")[:1]]),
            ("mac_power", ["pmset_everything.txt", "pmset.txt", "powermetrics.txt", "system_profiler", "SPHardwareDataType.txt", "SPPowerDataType.txt", "spx.txt"]),
        ]
        for cap, paths in checks:
            if any((root / rel).exists() for rel in paths):
                caps.append(cap)
        return caps


def stream_read_tar_targets(
    tar_path: Path,
    target_suffixes: tuple[str, ...],
    *,
    stop_when: Callable[[dict[str, bytes]], bool] | None = None,
) -> dict[str, bytes]:
    """Fast single-pass streaming scan of a tar archive stopping early once targets or stop_when are satisfied."""
    results: dict[str, bytes] = {}
    remaining = set(target_suffixes)
    max_mtime = 0
    mode = _tar_stream_mode(tar_path)
    with tarfile.open(tar_path, mode) as tf:
        for member in tf:
            root_dir, rel = _split_archive_root(member.name)
            if root_dir and "__tar_root_dir__" not in results:
                results["__tar_root_dir__"] = root_dir.encode("utf-8")
            if 946684800 < getattr(member, "mtime", 0) < 4102444800 and not is_macos_metadata_artifact(rel):
                max_mtime = max(max_mtime, int(member.mtime))
            if not member.isfile():
                continue
            if is_macos_metadata_artifact(rel):
                continue
            matched_keys = [suf for suf in remaining if rel == suf or rel.endswith("/" + suf)]
            if matched_keys:
                f = tf.extractfile(member)
                data = f.read(4 * 1024 * 1024) if f is not None else b""
                for suf in matched_keys:
                    results[suf] = data
                    remaining.discard(suf)
                if stop_when is not None and stop_when(results):
                    break
            if not remaining:
                break
    if max_mtime > 0:
        results["__tar_mtime__"] = str(max_mtime).encode("ascii")
    return results
