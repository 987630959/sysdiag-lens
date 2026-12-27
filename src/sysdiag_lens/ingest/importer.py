"""Archive importer: organizes sysdiagnose archives and .ips logs by platform/serial/snapshot."""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from sysdiag_lens.config_loader import KnowledgeBase, LocalDeviceRegistry, ProjectPaths
from sysdiag_lens.ingest.archive_reader import is_macos_metadata_artifact
from sysdiag_lens.ingest.detector import detect_source
from sysdiag_lens.models import DeviceIdentity, SnapshotMeta


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    if path.is_dir():
        for p in sorted(path.rglob("*")):
            if p.is_file():
                rel_posix = p.relative_to(path).as_posix()
                if is_macos_metadata_artifact(rel_posix):
                    continue
                h.update(rel_posix.encode())
                h.update(str(p.stat().st_size).encode())
        return h.hexdigest()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_snapshot_id(captured_at: str, platform: str, os_version: str, build_version: str, source_type: str) -> str:
    """Create a sortable, human-readable snapshot folder ID."""
    # Extract YYYY-MM-DD and HHMMSS from ISO timestamp
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})", captured_at)
    if m:
        ts_part = f"{m.group(1)}_{m.group(2)}{m.group(3)}{m.group(4)}"
    else:
        ts_part = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    os_prefix_map = {
        "iphone": "iOS",
        "ipad": "iPadOS",
        "mac": "macOS",
        "watch": "watchOS",
        "vision": "visionOS",
    }
    os_tag = os_prefix_map.get(platform, platform)
    parts = [ts_part]
    if os_version:
        parts.append(f"{os_tag}{os_version}")
    if build_version:
        parts.append(build_version)
    if source_type == "ips_file":
        parts.append("ips")
    return "_".join(re.sub(r"[^A-Za-z0-9._-]", "", p) for p in parts if p)


def find_existing_by_sha256(raw_dir: Path, sha256: str) -> Path | None:
    if not raw_dir.exists():
        return None
    for mf in raw_dir.rglob("manifest.json"):
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
            if data.get("snapshot", {}).get("sha256") == sha256:
                return mf.parent
        except Exception:
            continue
    return None


def ingest_path(
    source_path: Path,
    paths: ProjectPaths,
    kb: KnowledgeBase,
    registry: LocalDeviceRegistry,
    *,
    move: bool = True,
    serial_override: str | None = None,
    platform_override: str | None = None,
    alias: str | None = None,
    note: str | None = None,
    force: bool = False,
) -> tuple[DeviceIdentity, SnapshotMeta, bool]:
    """
    Archive one sysdiagnose tar.gz, extracted directory, or .ips file under:
      data/raw/<platform>/<serial>/<snapshot_id>/
    Returns (device_identity, snapshot_meta, already_existed).
    """
    paths.ensure_dirs()
    source_path = source_path.resolve()
    if not source_path.exists():
        raise FileNotFoundError(f"Source not found: {source_path}")

    sha256 = compute_sha256(source_path)
    if not force:
        existing_dir = find_existing_by_sha256(paths.raw_dir, sha256)
        if existing_dir is not None:
            mf = json.loads((existing_dir / "manifest.json").read_text(encoding="utf-8"))
            dev = DeviceIdentity(**{k: v for k, v in mf["device"].items() if k != "display_name"})
            if alias is not None or note is not None:
                reg_entry = registry.set_alias(dev.serial, alias=alias, note=note)
                dev.alias = reg_entry.get("alias", dev.alias)
                dev.note = reg_entry.get("note", dev.note)
            snap = SnapshotMeta(**mf["snapshot"])
            return dev, snap, True

    device, source_type, captured_at = detect_source(
        source_path, kb, serial_override=serial_override, platform_override=platform_override
    )

    # Register/merge local alias & note
    reg_entry = registry.ensure_registered(
        serial=device.serial,
        platform=device.platform,
        model_id=device.model_id,
        model_name=device.model_name,
        region=device.region_code,
    )
    if alias is not None or note is not None:
        reg_entry = registry.set_alias(device.serial, alias=alias, note=note)
    device.alias = reg_entry.get("alias", "")
    device.note = reg_entry.get("note", "")

    snap_id = build_snapshot_id(captured_at, device.platform, device.os_version, device.build_version, source_type)
    dest_dir = paths.raw_dir / device.platform / device.serial / snap_id
    # Avoid snapshot folder collision (e.g. multiple .ips files in same second)
    if dest_dir.exists() and not force:
        suffix = 2
        while (paths.raw_dir / device.platform / device.serial / f"{snap_id}_{suffix}").exists():
            suffix += 1
        snap_id = f"{snap_id}_{suffix}"
        dest_dir = paths.raw_dir / device.platform / device.serial / snap_id

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_item = (dest_dir / source_path.name).resolve()
    same_path = source_path == dest_item

    if not same_path and (dest_item.exists() or dest_item.is_symlink()):
        if dest_item.is_dir() and not dest_item.is_symlink():
            shutil.rmtree(dest_item)
        else:
            dest_item.unlink()

    if source_path.is_dir():
        if not same_path:
            if move:
                shutil.move(str(source_path), str(dest_item))
            else:
                shutil.copytree(source_path, dest_item, dirs_exist_ok=True)
        size_bytes = sum(
            p.stat().st_size
            for p in dest_item.rglob("*")
            if p.is_file() and not is_macos_metadata_artifact(p.relative_to(dest_item).as_posix())
        )
    else:
        if not same_path:
            if move:
                shutil.move(str(source_path), str(dest_item))
            else:
                shutil.copy2(source_path, dest_item)
        size_bytes = dest_item.stat().st_size

    snapshot = SnapshotMeta(
        snapshot_id=snap_id,
        device_serial=device.serial,
        platform=device.platform,
        source_type=source_type,
        captured_at=captured_at,
        os_version=device.os_version,
        build_version=device.build_version,
        raw_path=dest_dir.relative_to(paths.root).as_posix(),
        archive_filename=source_path.name,
        file_size_bytes=size_bytes,
        sha256=sha256,
        capabilities=[],
        ingested_at=datetime.datetime.now().isoformat(timespec="seconds"),
    )

    manifest = {
        "schema_version": "1.0",
        "device": device.to_dict(),
        "snapshot": snapshot.to_dict(),
    }
    (dest_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    registry.sync_by_name_links_and_index()
    return device, snapshot, False


def discover_archived_snapshots(paths: ProjectPaths) -> list[tuple[DeviceIdentity, SnapshotMeta, Path]]:
    """Return all archived snapshots under data/raw/ sorted by captured_at ascending."""
    results: list[tuple[DeviceIdentity, SnapshotMeta, Path]] = []
    if not paths.raw_dir.exists():
        return results
    registry = LocalDeviceRegistry(paths)
    local_map = registry.load()
    for mf_path in sorted(paths.raw_dir.rglob("manifest.json")):
        try:
            data = json.loads(mf_path.read_text(encoding="utf-8"))
            dev_d = {k: v for k, v in data["device"].items() if k != "display_name"}
            dev = DeviceIdentity(**dev_d)
            if dev.serial in local_map:
                dev.alias = local_map[dev.serial].get("alias", dev.alias)
                dev.note = local_map[dev.serial].get("note", dev.note)
            snap = SnapshotMeta(**data["snapshot"])
            archive_path = mf_path.parent / snap.archive_filename
            results.append((dev, snap, archive_path))
        except Exception:
            continue
    results.sort(key=lambda x: x[1].captured_at)
    return results
