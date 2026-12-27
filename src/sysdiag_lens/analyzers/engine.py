"""Unified analysis pipeline coordinating readers, parsers, rules, warehouse, and reporters."""
from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

from sysdiag_lens.analyzers.rules import evaluate_snapshot
from sysdiag_lens.config_loader import KnowledgeBase, LocalDeviceRegistry, ProjectPaths
from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.models import AnalysisResult, DeviceIdentity, SnapshotMeta
from sysdiag_lens.parsers.accessories import parse_accessories
from sysdiag_lens.parsers.battery import parse_battery
from sysdiag_lens.parsers.hardware import parse_hardware
from sysdiag_lens.parsers.network import parse_network
from sysdiag_lens.parsers.power_apps import parse_power_apps
from sysdiag_lens.parsers.stability import parse_stability
from sysdiag_lens.parsers.storage import parse_storage
from sysdiag_lens.parsers.thermal import parse_thermal
from sysdiag_lens.store.warehouse import AnalyticsWarehouse


def analyze_snapshot(
    device: DeviceIdentity,
    snapshot: SnapshotMeta,
    archive_path: Path,
    paths: ProjectPaths,
    kb: KnowledgeBase,
    warehouse: AnalyticsWarehouse,
    registry: LocalDeviceRegistry,
    *,
    keep_extracted: bool = True,
) -> AnalysisResult:
    """Run all applicable parsers and analyzers on an archived snapshot and persist to warehouse."""
    cache_dir = paths.extracted_dir / device.serial / snapshot.snapshot_id
    reader = SnapshotReader(archive_path, cache_dir=cache_dir)
    if reader.source_type == "sysdiagnose_tar":
        reader.ensure_extracted(include_logarchive=False)

    snapshot.capabilities = reader.detect_capabilities()

    # Refresh local alias/note
    reg = registry.get(device.serial)
    if reg:
        device.alias = reg.get("alias", device.alias)
        device.note = reg.get("note", device.note)

    # Execute all parsers
    components, hw_summary = parse_hardware(reader, device, kb)
    battery_data = parse_battery(reader, platform=device.platform)
    power_data = parse_power_apps(reader)
    thermal_data = parse_thermal(reader)
    storage_data = parse_storage(reader)
    stability_data = parse_stability(reader)
    network_data = parse_network(reader)
    accessories = parse_accessories(reader, device, kb, snapshot.captured_at)

    sections: dict[str, Any] = {
        "hardware": hw_summary,
        "battery": battery_data,
        "power_apps": power_data,
        "thermal": thermal_data,
        "storage": storage_data,
        "stability": stability_data,
        "network": network_data,
    }

    # Initial evaluation (before warehouse change detection)
    health_score, sub_scores, findings = evaluate_snapshot(sections, components, [])

    result = AnalysisResult(
        generated_at=datetime.datetime.now().isoformat(timespec="seconds"),
        device=device,
        snapshot=snapshot,
        health_score=health_score,
        sub_scores=sub_scores,
        findings=findings,
        components=components,
        component_changes=[],
        accessories=accessories,
        sections=sections,
    )

    # Persist into SQLite warehouse & detect any component serial changes vs prior snapshots
    changes = warehouse.save_analysis(result)
    if changes:
        result.component_changes = changes
        health_score, sub_scores, findings = evaluate_snapshot(sections, components, changes)
        result.health_score = health_score
        result.sub_scores = sub_scores
        result.findings = findings
        warehouse.save_analysis(result)

    # Update manifest.json with detected capabilities and enriched device info
    manifest_path = archive_path.parent / "manifest.json"
    if manifest_path.exists():
        try:
            mf = json.loads(manifest_path.read_text(encoding="utf-8"))
            mf["device"] = device.to_dict()
            mf["snapshot"] = snapshot.to_dict()
            manifest_path.write_text(json.dumps(mf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass

    if not keep_extracted and cache_dir.exists():
        import shutil
        shutil.rmtree(cache_dir, ignore_errors=True)

    return result
