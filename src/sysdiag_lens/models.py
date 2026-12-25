"""Core data models shared across ingest, parsers, analyzers, warehouse, and reporting."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class DeviceIdentity:
    """Canonical identity of an Apple device."""

    serial: str  # Primary key when available; fallback e.g. UNKNOWN_<model>_<hash>
    serial_known: bool = True
    platform: str = "unknown"  # iphone | ipad | mac | watch | vision | unknown
    model_id: str = ""  # e.g. iPhone18,1, Mac16,7, Watch7,2
    model_name: str = ""  # e.g. iPhone 17 Pro
    product_name: str = ""  # e.g. iPhone OS, macOS
    os_version: str = ""  # e.g. 27.3
    build_version: str = ""  # e.g. 24C69
    soc: str = ""  # e.g. t8150
    soc_name: str = ""  # e.g. Apple A19 Pro
    region_code: str = ""  # e.g. ZA/A
    region_name: str = ""  # e.g. 中国香港 / 澳门版
    model_number: str = ""  # e.g. MG8H4
    regulatory_model: str = ""  # e.g. A3523
    target_type: str = ""  # e.g. V53 / V53AP
    memory_gb: float | None = None
    disk_gb: float | None = None
    alias: str = ""  # User-friendly remark name (备注名字)
    note: str = ""  # Additional user notes

    @property
    def display_name(self) -> str:
        base = self.model_name or self.model_id or self.platform.upper()
        if self.alias:
            return f"{self.alias} ({base} · {self.serial})"
        return f"{base} ({self.serial})"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["display_name"] = self.display_name
        return d


@dataclass
class SnapshotMeta:
    """Metadata describing a single archived diagnostic capture."""

    snapshot_id: str  # e.g. 2026-12-25_131920_iOS27.3_24C69
    device_serial: str
    platform: str
    source_type: str  # sysdiagnose | ips_analytics | ips_crash | directory
    captured_at: str  # ISO-8601 string
    os_version: str = ""
    build_version: str = ""
    raw_path: str = ""  # Relative path from project root
    archive_filename: str = ""
    file_size_bytes: int = 0
    sha256: str = ""
    capabilities: list[str] = field(default_factory=list)
    ingested_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ComponentInfo:
    """Internal hardware component and supplier assessment."""

    category: str  # display_panel, battery_pack, camera_module, storage_nand, wireless_chip, baseband, taptic_engine, cover_glass, sensors, mlb
    slot: str  # Unique slot per device, e.g. display_panel, camera_rear_main, battery_pack
    display_label: str  # Chinese friendly label e.g. "屏幕面板"
    raw_serial: str = ""
    prefix: str = ""
    model: str = ""
    supplier: str = "未知 / 待补充"
    tier: str = "Unknown"  # S | A+ | A | A- | B+ | B | Unknown
    tier_label: str = "待补充/未收录"
    tier_score: int = 75
    confidence: str = "raw_only"  # confirmed | community_mapped | raw_only
    fdr_verified: bool | None = None
    notes: str = ""
    source_file: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AccessoryInfo:
    """External or paired Apple/third-party accessory found in device logs."""

    accessory_key: str  # Stable key: serial if known, else category:model:name
    category: str  # airpods | watch | adapter | magsafe | bluetooth | usb | other
    name: str
    model: str = ""
    serial: str = ""
    firmware: str = ""
    manufacturer: str = ""
    host_serial: str = ""
    last_seen_at: str = ""
    source_file: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Finding:
    """Actionable diagnostic insight, warning, or anomaly."""

    category: str  # battery | storage | thermal | stability | network | hardware | power | accessory
    severity: str  # critical | warning | info | good
    title: str
    detail: str
    recommendation: str = ""
    metric_value: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AnalysisResult:
    """Complete structured output of analyzing one snapshot (also JSON API schema)."""

    schema_version: str = "1.0"
    generated_at: str = ""
    device: DeviceIdentity = field(default_factory=lambda: DeviceIdentity(serial="UNKNOWN"))
    snapshot: SnapshotMeta = field(
        default_factory=lambda: SnapshotMeta(
            snapshot_id="", device_serial="UNKNOWN", platform="unknown", source_type="unknown", captured_at=""
        )
    )
    health_score: int = 100
    sub_scores: dict[str, int] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    components: list[ComponentInfo] = field(default_factory=list)
    component_changes: list[dict[str, Any]] = field(default_factory=list)
    accessories: list[AccessoryInfo] = field(default_factory=list)
    sections: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "device": self.device.to_dict(),
            "snapshot": self.snapshot.to_dict(),
            "health_score": self.health_score,
            "sub_scores": self.sub_scores,
            "findings": [f.to_dict() for f in self.findings],
            "components": [c.to_dict() for c in self.components],
            "component_changes": self.component_changes,
            "accessories": [a.to_dict() for a in self.accessories],
            "sections": self.sections,
        }
