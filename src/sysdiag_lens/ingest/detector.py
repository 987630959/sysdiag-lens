"""Fast metadata detection for iOS/iPadOS/macOS/watchOS sysdiagnose archives and standalone .ips files."""
from __future__ import annotations

import datetime
import hashlib
import json
import plistlib
import re
from pathlib import Path
from typing import Any

from sysdiag_lens.config_loader import KnowledgeBase
from sysdiag_lens.ingest.archive_reader import stream_read_tar_targets
from sysdiag_lens.models import DeviceIdentity

SYSDIAG_NAME_RE = re.compile(
    r"sysdiagnose_(?P<date>\d{4}\.\d{2}\.\d{2})_(?P<time>\d{2}-\d{2}-\d{2})(?P<tz>[+-]\d{4})?"
    r"_(?P<os>[^_]+)_(?P<dev>[^_]+)_(?P<build>[A-Za-z0-9]+)"
)
IPS_DATE_RE = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2})[-_](?P<time>\d{6})")


def decode_ioreg_hex_str(val: str) -> str:
    """Decode ioreg <hex...> bytes to printable ASCII string."""
    cleaned = re.sub(r"[^0-9a-fA-F]", "", val)
    if len(cleaned) < 2 or len(cleaned) % 2 != 0:
        return ""
    try:
        raw = bytes.fromhex(cleaned).split(b"\x00", 1)[0]
        return raw.decode("ascii", errors="ignore").strip()
    except Exception:
        return ""


def parse_ioreg_device_tree_identity(text: str) -> dict[str, str]:
    """Extract serial, model, SoC, region, regulatory model from IODeviceTree.txt."""
    out: dict[str, str] = {}
    if not text:
        return out

    m = re.search(r'"IOPlatformSerialNumber"\s*=\s*"([^"]+)"', text)
    if m:
        out["serial"] = m.group(1).strip()
    else:
        m = re.search(r'"serial-number"\s*=\s*<([0-9a-fA-F\s]+)>', text)
        if m:
            s = decode_ioreg_hex_str(m.group(1))
            if s:
                out["serial"] = s

    m = re.search(r'"model"\s*=\s*<"([^"]+)"', text)
    if not m:
        m = re.search(r'"model"\s*=\s*"([^"]+)"', text)
    if m:
        out["model_id"] = m.group(1).strip()

    m = re.search(r'"compatible"\s*=\s*<([^\n>]+)>', text)
    if m and not out.get("model_id"):
        for token in re.findall(r'"([^"]+)"', m.group(1)):
            if re.match(r"^(iPhone|iPad|Mac|Watch|RealityDevice|AppleTV)\d+,\d+", token):
                out["model_id"] = token
                break

    for key, field in [
        ("platform-name", "soc"),
        ("region-info", "region_code"),
        ("regulatory-model-number", "regulatory_model"),
        ("model-number", "model_number"),
    ]:
        m = re.search(rf'"{key}"\s*=\s*<([0-9a-fA-F\s]+)>', text)
        if m:
            decoded = decode_ioreg_hex_str(m.group(1))
            if decoded:
                out[field] = decoded
        else:
            m2 = re.search(rf'"{key}"\s*=\s*<?"([^"]+)"', text)
            if m2:
                out[field] = m2.group(1).strip()

    m = re.search(r'"target-sub-type"\s*=\s*<?"([^"]+)"', text) or re.search(r'"target-type"\s*=\s*<?"([^"]+)"', text)
    if m:
        out["target_type"] = m.group(1).strip()

    m = re.search(r'"OS Build Version"\s*=\s*"([^"]+)"', text)
    if m:
        out["build_version"] = m.group(1).strip()

    return out


def infer_platform(product_name: str, model_id: str, filename: str) -> str:
    combined = f"{product_name} {model_id} {filename}".lower()
    if "iphone" in combined:
        return "iphone"
    if "ipad" in combined:
        return "ipad"
    if "watch" in combined:
        return "watch"
    if "macos" in combined or "mac os" in combined or re.search(r"\bmac(book|mini|studio|pro|\d+,)", combined):
        return "mac"
    if "vision" in combined or "realitydevice" in combined:
        return "vision"
    return "unknown"


def parse_timestamp_from_filename(name: str) -> tuple[str, dict[str, str]]:
    """Extract ISO capture timestamp and fallback OS/build hints from Apple filename."""
    hints: dict[str, str] = {}
    m = SYSDIAG_NAME_RE.search(name)
    if m:
        date_s = m.group("date").replace(".", "-")
        time_s = m.group("time").replace("-", ":")
        tz = m.group("tz") or ""
        if tz and len(tz) == 5:
            tz = f"{tz[:3]}:{tz[3:]}"
        hints["os_hint"] = m.group("os")
        hints["dev_hint"] = m.group("dev")
        hints["build_hint"] = m.group("build")
        return f"{date_s}T{time_s}{tz}", hints

    m2 = IPS_DATE_RE.search(name)
    if m2:
        t = m2.group("time")
        return f"{m2.group('date')}T{t[:2]}:{t[2:4]}:{t[4:6]}", hints

    return "", hints


def parse_ips_metadata(ips_path: Path) -> tuple[dict[str, Any], str]:
    """Read header and key identity fields from standalone .ips / .ips.ca.synced files."""
    info: dict[str, Any] = {}
    captured_at = ""
    with ips_path.open("rb") as f:
        raw = f.read(16 * 1024 * 1024).decode("utf-8", errors="replace")
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return info, captured_at

    # Line 1 is normally JSON header
    try:
        hdr = json.loads(lines[0])
        if isinstance(hdr, dict):
            info["bug_type"] = str(hdr.get("bug_type", ""))
            info["app_name"] = str(hdr.get("app_name", ""))
            os_v = str(hdr.get("os_version", ""))
            # e.g. "iPhone OS 27.3 (24C69)" or "macOS 15.2 (24C101)"
            m = re.match(r"([A-Za-z ]+?)\s+([0-9.]+)\s*\(([^)]+)\)", os_v)
            if m:
                info["product_name"] = m.group(1).strip()
                info["os_version"] = m.group(2).strip()
                info["build_version"] = m.group(3).strip()
            if hdr.get("timestamp"):
                captured_at = str(hdr["timestamp"]).replace(" ", "T")
    except Exception:
        pass

    # Try full JSON body (bug_type 309 crash) or NDJSON lines (Analytics)
    rest = "\n".join(lines[1:])
    body_obj = None
    try:
        body_obj = json.loads(rest)
    except Exception:
        body_obj = None

    if isinstance(body_obj, dict):
        msg = body_obj.get("message") if isinstance(body_obj.get("message"), dict) else {}
        for src in (body_obj, msg):
            if not info.get("model_id"):
                for mk in ("modelCode", "deviceModel", "hardwareModel"):
                    if src.get(mk):
                        info["model_id"] = str(src[mk])
                        break
            if not info.get("serial"):
                for sk in ("SerialNumber", "serialNumber", "deviceSerialNumber"):
                    if src.get(sk):
                        info["serial"] = str(src[sk])
                        break
        if body_obj.get("captureTime") and not captured_at:
            captured_at = str(body_obj["captureTime"]).replace(" ", "T")
        os_dict = body_obj.get("osVersion")
        if isinstance(os_dict, dict):
            info.setdefault("build_version", str(os_dict.get("build", "")))
            train = str(os_dict.get("train", ""))
            m = re.match(r"([A-Za-z ]+?)\s+([0-9.]+)", train)
            if m:
                info.setdefault("product_name", m.group(1).strip())
                info.setdefault("os_version", m.group(2).strip())
    else:
        # NDJSON analytics scan for model/serial
        for ln in lines[1:300]:
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if not isinstance(rec, dict):
                continue
            msg = rec.get("message") if isinstance(rec.get("message"), dict) else rec
            for sk in ("SerialNumber", "serialNumber", "deviceSerialNumber"):
                if msg.get(sk) and not info.get("serial"):
                    info["serial"] = str(msg[sk])
            for mk in ("deviceModel", "modelCode", "hardwareModel"):
                if msg.get(mk) and not info.get("model_id"):
                    info["model_id"] = str(msg[mk])
            if info.get("serial") and info.get("model_id"):
                break

    return info, captured_at


def detect_source(
    source_path: Path,
    kb: KnowledgeBase,
    serial_override: str | None = None,
    platform_override: str | None = None,
) -> tuple[DeviceIdentity, str, str]:
    """
    Detect (DeviceIdentity, source_type, captured_at_iso) quickly without full extraction.
    """
    source_path = source_path.resolve()
    name = source_path.name
    captured_at, fn_hints = parse_timestamp_from_filename(name)
    meta: dict[str, Any] = {}
    source_type = "unknown"

    if source_path.is_dir():
        source_type = "sysdiagnose_dir"
        root = source_path
        children = [c for c in source_path.iterdir() if c.is_dir() and c.name.startswith("sysdiagnose_")]
        if len(children) == 1 and not (source_path / "ioreg").exists():
            root = children[0]
            if not captured_at:
                captured_at, fn_hints = parse_timestamp_from_filename(root.name)
        for p_rel in ("logs/SystemVersion/SystemVersion.plist", "SystemVersion.plist"):
            p = root / p_rel
            if p.exists():
                try:
                    sv = plistlib.loads(p.read_bytes())
                    meta["product_name"] = sv.get("ProductName", "")
                    meta["os_version"] = sv.get("ProductVersion", "")
                    meta["build_version"] = sv.get("ProductBuildVersion", "")
                    break
                except Exception:
                    pass
        for dt_rel in ("ioreg/IODeviceTree.txt", "ioreg/IOService.txt", "ioreg.txt"):
            p = root / dt_rel
            if p.exists():
                dt = parse_ioreg_device_tree_identity(p.read_text(encoding="utf-8", errors="replace")[:500_000])
                for k, v in dt.items():
                    meta.setdefault(k, v)
                if meta.get("serial") and meta.get("model_id"):
                    break
        fdr_p = root / "logs/FDR/FDRDiagnosticReport.plist"
        if not meta.get("serial") and fdr_p.exists():
            try:
                fdr = plistlib.loads(fdr_p.read_bytes())
                for item in fdr.get("VerifiedProperties", []):
                    if isinstance(item, dict) and "SrNm" in item:
                        meta["serial"] = str(item["SrNm"].get("LiveProperty", ""))
            except Exception:
                pass

    elif name.lower().endswith((".tar.gz", ".tgz", ".tar")):
        source_type = "sysdiagnose_tar"
        targets = (
            "logs/SystemVersion/SystemVersion.plist",
            "SystemVersion.plist",
            "ioreg/IODeviceTree.txt",
            "logs/FDR/FDRDiagnosticReport.plist",
        )
        blobs = stream_read_tar_targets(source_path, targets)
        for sv_key in ("logs/SystemVersion/SystemVersion.plist", "SystemVersion.plist"):
            if sv_key in blobs:
                try:
                    sv = plistlib.loads(blobs[sv_key])
                    meta["product_name"] = sv.get("ProductName", "")
                    meta["os_version"] = sv.get("ProductVersion", "")
                    meta["build_version"] = sv.get("ProductBuildVersion", "")
                    break
                except Exception:
                    pass
        if "ioreg/IODeviceTree.txt" in blobs:
            dt = parse_ioreg_device_tree_identity(blobs["ioreg/IODeviceTree.txt"].decode("utf-8", errors="replace"))
            for k, v in dt.items():
                meta.setdefault(k, v)
        if not meta.get("serial") and "logs/FDR/FDRDiagnosticReport.plist" in blobs:
            try:
                fdr = plistlib.loads(blobs["logs/FDR/FDRDiagnosticReport.plist"])
                for item in fdr.get("VerifiedProperties", []):
                    if isinstance(item, dict) and "SrNm" in item:
                        meta["serial"] = str(item["SrNm"].get("LiveProperty", ""))
            except Exception:
                pass

    elif ".ips" in name.lower() or name.lower().endswith(".json"):
        source_type = "ips_file"
        ips_meta, ips_ts = parse_ips_metadata(source_path)
        meta.update(ips_meta)
        if ips_ts and not captured_at:
            captured_at = ips_ts
    else:
        raise ValueError(f"Unsupported input file type: {source_path}")

    if not captured_at:
        mtime = datetime.datetime.fromtimestamp(source_path.stat().st_mtime)
        captured_at = mtime.isoformat(timespec="seconds")

    model_id = meta.get("model_id", "")
    product_name = meta.get("product_name", "") or fn_hints.get("os_hint", "")
    build_version = meta.get("build_version", "") or fn_hints.get("build_hint", "")
    os_version = meta.get("os_version", "")

    model_entry = kb.lookup_device_model(model_id) if model_id else {}
    platform = platform_override or model_entry.get("platform") or infer_platform(product_name, model_id, name)

    raw_serial = (serial_override or meta.get("serial") or "").strip()
    cleaned_serial = re.sub(r"[^A-Za-z0-9_-]", "", raw_serial).strip("_-") if raw_serial else ""
    if cleaned_serial:
        serial = cleaned_serial
        serial_known = True
    else:
        # Deterministic fallback when an .ips or stripped file has no valid serial
        tag = re.sub(r"[^A-Za-z0-9]", "", model_id or platform) or "DEVICE"
        h = hashlib.sha1(f"{platform}:{model_id}".encode()).hexdigest()[:6].upper()
        serial = f"UNSERIALIZED_{tag}_{h}"
        serial_known = False

    soc = meta.get("soc", "")
    soc_name = kb.lookup_soc(soc) if soc else model_entry.get("soc_hint", "")
    region_code = meta.get("region_code", "")
    region_name = kb.lookup_region(region_code) if region_code else ""

    identity = DeviceIdentity(
        serial=serial,
        serial_known=serial_known,
        platform=platform,
        model_id=model_id,
        model_name=model_entry.get("name", model_id),
        product_name=product_name,
        os_version=os_version,
        build_version=build_version,
        soc=soc,
        soc_name=soc_name,
        region_code=region_code,
        region_name=region_name,
        model_number=meta.get("model_number", ""),
        regulatory_model=meta.get("regulatory_model", ""),
        target_type=meta.get("target_type", ""),
    )
    return identity, source_type, captured_at
