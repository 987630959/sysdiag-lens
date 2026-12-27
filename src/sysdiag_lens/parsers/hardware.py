"""Hardware component & supplier intelligence parser (ioreg, FDR BOM, ASPSnapshots, PLConfig, macOS)."""
from __future__ import annotations

import re
from typing import Any

from sysdiag_lens.config_loader import KnowledgeBase
from sysdiag_lens.ingest.archive_reader import SnapshotReader
from sysdiag_lens.ingest.detector import decode_ioreg_hex_str
from sysdiag_lens.models import ComponentInfo, DeviceIdentity
from sysdiag_lens.parsers import connect_sqlite_ro, list_tables, pick_primary_sqlite, table_columns


def _make_component(
    kb: KnowledgeBase,
    *,
    category: str,
    slot: str,
    display_label: str,
    raw_serial: str = "",
    lookup_key: str = "",
    model: str = "",
    fdr_verified: bool | None = None,
    source_file: str = "",
    extra: dict[str, Any] | None = None,
    override_notes: str = "",
) -> ComponentInfo:
    key = lookup_key or (raw_serial[:3] if len(raw_serial) >= 3 else raw_serial)
    sup = kb.lookup_supplier(category, key)
    notes = override_notes or sup.get("notes", "")
    return ComponentInfo(
        category=category,
        slot=slot,
        display_label=display_label,
        raw_serial=raw_serial,
        prefix=key[:16],
        model=model,
        supplier=sup.get("supplier", "未知"),
        tier=sup.get("tier", "Unknown"),
        tier_label=sup.get("tier_label", "待补充/未收录"),
        tier_score=int(sup.get("tier_score", 75)),
        confidence=sup.get("confidence", "raw_only"),
        fdr_verified=fdr_verified,
        notes=notes,
        source_file=source_file,
        extra=extra or {},
    )


def _parse_fdr_bom(reader: SnapshotReader) -> tuple[dict[str, str], dict[str, Any]]:
    """Parse Apple Factory Data Reset sealed properties (factory original BOM)."""
    fdr = reader.read_plist("logs/FDR/FDRDiagnosticReport.plist")
    if not isinstance(fdr, dict):
        return {}, {}
    props: dict[str, str] = {}
    for item in fdr.get("VerifiedProperties", []):
        if isinstance(item, dict):
            for k, v in item.items():
                if isinstance(v, dict) and "LiveProperty" in v:
                    props[k] = str(v["LiveProperty"])
    meta = {
        "ap_ticket": str(fdr.get("ApTicket", "")),
        "seal_date": str(fdr.get("SealDate", "")),
        "verified_properties_count": len(props),
        "verified_data_count": len(fdr.get("VerifiedData", [])),
        "failure_data_count": len(fdr.get("FailureData", [])),
    }
    return props, meta


def _parse_asp_nand_health(reader: SnapshotReader) -> dict[str, Any]:
    """Parse ASPSnapshots/asptool_snapshot.log for NAND bad blocks, wear cycles, and EOL%."""
    text = reader.read_text("ASPSnapshots/asptool_snapshot.log", max_bytes=2_000_000)
    if not text:
        return {}
    out: dict[str, Any] = {}
    m = re.search(r"Grown Bad Blocks Count:\s*(\d+)", text)
    if m:
        out["grown_bad_blocks"] = int(m.group(1))
    m = re.search(r"Factory Bad Blocks Count:\s*(\d+)", text)
    if m:
        out["factory_bad_blocks"] = int(m.group(1))
    cycles = [int(x) for x in re.findall(r"Cycles:\s*(\d+)", text)]
    eols = [int(x) for x in re.findall(r"EOL%:\s*(\d+)", text)]
    if cycles:
        out["max_band_cycles"] = max(cycles)
        out["avg_band_cycles"] = round(sum(cycles) / len(cycles), 1)
    if eols:
        out["max_eol_percent"] = max(eols)
        out["avg_eol_percent"] = round(sum(eols) / len(eols), 1)
    return out


def parse_hardware(
    reader: SnapshotReader,
    device: DeviceIdentity,
    kb: KnowledgeBase,
) -> tuple[list[ComponentInfo], dict[str, Any]]:
    """Extract hardware components, supplier ratings, and enrich DeviceIdentity."""
    components: list[ComponentInfo] = []
    fdr_props, fdr_meta = _parse_fdr_bom(reader)
    asp_health = _parse_asp_nand_health(reader)

    iosvc = reader.read_text("ioreg/IOService.txt") or reader.read_text("ioreg.txt") or ""
    dtree = reader.read_text("ioreg/IODeviceTree.txt") or ""

    # 1. Display Panel & Cover Glass
    panel_raw = ""
    m = re.search(r'"raw-panel-serial-number"\s*=\s*<"([^"]+)"', iosvc)
    if m:
        panel_raw = m.group(1).strip()
    elif "drp#" in fdr_props:
        panel_raw = decode_ioreg_hex_str(fdr_props["drp#"])
    if panel_raw:
        short_sn = panel_raw.split("+", 1)[0]
        fdr_panel = decode_ioreg_hex_str(fdr_props.get("drp#", "")).split("+", 1)[0]
        components.append(
            _make_component(
                kb,
                category="display_panel",
                slot="display_panel",
                display_label="屏幕面板 (OLED/LCD)",
                raw_serial=short_sn,
                lookup_key=short_sn[:3],
                fdr_verified=(bool(fdr_panel) and fdr_panel == short_sn),
                source_file="ioreg/IOService.txt",
                extra={"full_panel_id_len": len(panel_raw)},
            )
        )

    m_cg = re.search(r'"coverglass-serial-number"\s*=\s*<"([^"]+)"', iosvc)
    if m_cg:
        cg_sn = m_cg.group(1).split("+", 1)[0].strip()
        components.append(
            _make_component(
                kb,
                category="cover_glass",
                slot="cover_glass",
                display_label="屏幕盖板玻璃",
                raw_serial=cg_sn,
                lookup_key=cg_sn[:3],
                source_file="ioreg/IOService.txt",
            )
        )

    # 2. Battery Pack & Cell ManufacturerData
    m_batt_block = re.search(r"\+-o AppleSmartBattery\s+<[^>]+>([\s\S]{0,12000})", iosvc)
    batt_block = m_batt_block.group(1) if m_batt_block else iosvc
    m_bsn = re.search(r'"Serial"\s*=\s*"([A-Za-z0-9]{10,24})"', batt_block)
    if m_bsn:
        bsn = m_bsn.group(1).strip()
        components.append(
            _make_component(
                kb,
                category="battery_pack",
                slot="battery_pack",
                display_label="电池封装模组",
                raw_serial=bsn,
                lookup_key=bsn[:3],
                source_file="ioreg/IOService.txt (AppleSmartBattery)",
            )
        )
    m_mdata = re.search(r'"ManufacturerData"\s*=\s*<([0-9a-fA-F\s]+)>', batt_block)
    if m_mdata:
        mdata_str = decode_ioreg_hex_str(m_mdata.group(1))
        if mdata_str and len(mdata_str) >= 3:
            components.append(
                _make_component(
                    kb,
                    category="battery_cell",
                    slot="battery_cell",
                    display_label="电池电芯/制造批次",
                    raw_serial=mdata_str,
                    lookup_key=mdata_str[:3],
                    source_file="ioreg/IOService.txt (ManufacturerData)",
                )
            )

    # 2.5. DRAM Memory (from IODeviceTree.txt chosen node: dram-vendor / dram-vendor-id / dram-type / dram-size)
    dram_vendor_str = ""
    dram_vendor_id: int | None = None
    dram_type = ""
    dram_size_gb: float | None = None

    m_dv = re.search(r'"dram-vendor"\s*=\s*<([0-9a-fA-F\s]+)>', dtree)
    if m_dv:
        dram_vendor_str = decode_ioreg_hex_str(m_dv.group(1))
    else:
        m_dv2 = re.search(r'"dram-vendor"\s*=\s*<?"([^"]+)"', dtree)
        if m_dv2:
            dram_vendor_str = m_dv2.group(1).strip()

    m_dvid = re.search(r'"dram-vendor-id"\s*=\s*<([0-9a-fA-F]+)>', dtree)
    if m_dvid:
        try:
            dram_vendor_id = int.from_bytes(bytes.fromhex(m_dvid.group(1)), "little")
        except Exception:
            pass

    m_dtype = re.search(r'"dram-type"\s*=\s*<?"([^"]+)"', dtree)
    if m_dtype:
        dram_type = m_dtype.group(1).strip()

    m_dsize = re.search(r'"dram-size"\s*=\s*<([0-9a-fA-F]+)>', dtree)
    if m_dsize:
        try:
            dbytes = int.from_bytes(bytes.fromhex(m_dsize.group(1)), "little")
            if dbytes > 0:
                dram_size_gb = round(dbytes / (1024**3), 1)
                device.memory_gb = dram_size_gb
        except Exception:
            pass

    jedec_dram_map = {0x01: "samsung", 0x06: "hynix", 0xFF: "micron", 0x03: "micron", 0x05: "nanya"}
    if dram_vendor_str or dram_vendor_id is not None:
        dram_key = ""
        v_low = dram_vendor_str.lower()
        for kw in ("samsung", "hynix", "micron", "nanya"):
            if kw in v_low:
                dram_key = kw
                break
        if not dram_key and dram_vendor_id is not None:
            dram_key = jedec_dram_map.get(dram_vendor_id, f"0x{dram_vendor_id:02x}")
        dram_id_hex = f"0x{dram_vendor_id:02x}" if dram_vendor_id is not None else ""
        size_part = f"{int(dram_size_gb) if dram_size_gb and dram_size_gb.is_integer() else dram_size_gb}GB " if dram_size_gb else ""
        dram_model = f"{size_part}{dram_type or 'LPDDR'} · {dram_vendor_str or dram_key} (JEDEC {dram_id_hex})".strip()
        components.append(
            _make_component(
                kb,
                category="dram",
                slot="dram_memory",
                display_label="运行内存 (DRAM)",
                lookup_key=dram_key or dram_id_hex,
                model=dram_model,
                source_file="ioreg/IODeviceTree.txt (chosen)",
                extra={
                    "dram_vendor_raw": dram_vendor_str,
                    "dram_vendor_id": dram_id_hex,
                    "dram_type": dram_type,
                    "dram_size_gb": dram_size_gb,
                },
            )
        )

    # 3. SSD / NAND Storage (Controller + exact NAND particle vendor & TLC/QLC cell type!)
    ssd_model = ""
    ssd_serial = fdr_props.get("nuid", "")
    m_ssd = re.search(r'"Model Number"\s*=\s*"([^"]*SSD[^"]*)"', iosvc, re.I)
    if not m_ssd:
        m_ssd = re.search(r'"Product Name"\s*=\s*"([^"]*APPLE SSD[^"]*)"', iosvc, re.I)
    if m_ssd:
        ssd_model = m_ssd.group(1).strip()
    m_ssdsn = re.search(r'"Serial Number"\s*=\s*"([0-9a-fA-F]{12,32})"', iosvc)
    if m_ssdsn and not ssd_serial:
        ssd_serial = m_ssdsn.group(1).strip()

    # Parse Controller Characteristics for exact NAND particle vendor, marketing name, TLC/QLC, dies, JEDEC ID
    nand_cc: dict[str, Any] = {}
    m_cc = re.search(r'"Controller Characteristics"\s*=\s*\{([^\n}]+)\}', iosvc)
    if m_cc:
        cc_body = m_cc.group(1)
        for ck, out_k in [
            ("vendor-name", "nand_vendor_raw"),
            ("nand-marketing-name", "nand_marketing_name"),
            ("firmware-version", "firmware_version"),
            ("msp-version", "msp_version"),
            ("chip-id", "nand_chip_id"),
            ("Encryption Type", "encryption_type"),
        ]:
            mc = re.search(rf'"{ck}"\s*=\s*"([^"]+)"', cc_body)
            if mc:
                nand_cc[out_k] = mc.group(1).strip()
        for ck, out_k in [
            ("default-bits-per-cell", "bits_per_cell"),
            ("num-bus", "num_bus"),
            ("capacity", "capacity_bytes"),
        ]:
            mc = re.search(rf'"{ck}"\s*=\s*(\d+)', cc_body)
            if mc:
                nand_cc[out_k] = int(mc.group(1))
        mc_mid = re.search(r'"manufacturer-id"\s*=\s*<([0-9a-fA-F]+)>', cc_body)
        if mc_mid and len(mc_mid.group(1)) >= 2:
            nand_cc["nand_jedec_id"] = f"0x{mc_mid.group(1)[:2].lower()}"
        mc_dies = re.search(r'"dies-per-bus"\s*=\s*\(([^)]+)\)', cc_body)
        if mc_dies:
            nand_cc["dies_per_bus"] = mc_dies.group(1).strip()

    # Extract disk read/write bytes from IOBlockStorageDriver statistics
    io_stats: dict[str, Any] = {}
    m_stat = re.search(r'"Statistics"\s*=\s*\{([^}]+)\}', iosvc)
    if m_stat:
        stat_body = m_stat.group(1)
        for k, out_k in [
            (r"Bytes \(Read\)", "bytes_read"),
            (r"Bytes \(Write\)", "bytes_written"),
            (r"Operations \(Read\)", "ops_read"),
            (r"Operations \(Write\)", "ops_written"),
            (r"Errors \(Read\)", "errors_read"),
            (r"Errors \(Write\)", "errors_written"),
        ]:
            ms = re.search(rf'"{k}"\s*=\s*(\d+)', stat_body)
            if ms:
                io_stats[out_k] = int(ms.group(1))

    if ssd_model or ssd_serial or nand_cc:
        nand_key = "apple_nvme"
        vraw = (nand_cc.get("nand_vendor_raw") or "").lower()
        jedec_nand = (nand_cc.get("nand_jedec_id") or "").lower()
        jedec_nand_map = {"0x98": "kioxia", "0xad": "hynix", "0x45": "wd", "0xec": "samsung", "0x9b": "ymtc"}
        for kw, mapped in [("kioxia", "kioxia"), ("toshiba", "kioxia"), ("hynix", "hynix"), ("samsung", "samsung"), ("sandisk", "wd"), ("western", "wd"), ("ymtc", "ymtc")]:
            if kw in vraw or kw in ssd_model.lower():
                nand_key = mapped
                break
        if nand_key == "apple_nvme" and jedec_nand in jedec_nand_map:
            nand_key = jedec_nand_map[jedec_nand]

        bpc = nand_cc.get("bits_per_cell")
        cell_label = {1: "SLC", 2: "MLC", 3: "3-bit TLC", 4: "4-bit QLC"}.get(bpc, "")
        mkt = nand_cc.get("nand_marketing_name", "")
        full_ssd_model = " · ".join(p for p in [ssd_model, mkt, cell_label] if p)

        extra_ssd = {**asp_health, **io_stats, **nand_cc}
        detail_bits = []
        if nand_cc.get("nand_vendor_raw") or jedec_nand:
            detail_bits.append(f"底层颗粒：{nand_cc.get('nand_vendor_raw', '-')} (JEDEC {jedec_nand or '-'} / {cell_label or '-'})")
        if nand_cc.get("num_bus") and nand_cc.get("dies_per_bus"):
            detail_bits.append(f"{nand_cc['num_bus']} 通道 Dies=({nand_cc['dies_per_bus']})")
        if "grown_bad_blocks" in asp_health or "max_eol_percent" in asp_health:
            detail_bits.append(
                f"实测健康：新增坏块 {asp_health.get('grown_bad_blocks', '?')}，出厂坏块 {asp_health.get('factory_bad_blocks', '?')}，磨损 EOL {asp_health.get('max_eol_percent', '?')}%"
            )
        comp = _make_component(
            kb,
            category="storage_nand",
            slot="storage_ssd",
            display_label="闪存 / SSD 存储",
            raw_serial=ssd_serial,
            lookup_key=nand_key,
            model=full_ssd_model,
            fdr_verified=(bool(fdr_props.get("nuid")) and fdr_props.get("nuid") == ssd_serial),
            source_file="ioreg/IOService.txt (Controller Characteristics) + ASPSnapshots",
            extra=extra_ssd,
        )
        if detail_bits:
            comp.notes = f"{comp.notes} {'；'.join(detail_bits)}。".strip()
        components.append(comp)

    # 4. Camera Modules (Rear Main, Ultra-Wide, Telephoto, Front, Face ID IR)
    cam_specs = [
        ("BackCameraModuleSerialNumString", "camera_rear_main", "后置主摄模组"),
        ("BackSuperWideCameraModuleSerialNumString", "camera_rear_ultrawide", "后置超广角模组"),
        ("BackTeleCameraModuleSerialNumString", "camera_rear_tele", "后置长焦模组"),
        ("FrontCameraModuleSerialNumString", "camera_front", "前置摄像头模组"),
        ("FrontIRCameraModuleSerialNumString", "camera_front_ir", "原深感红外摄像头 (Face ID)"),
    ]
    for key_name, slot, label in cam_specs:
        mc = re.search(rf'"{key_name}"\s*=\s*"([^"]+)"', iosvc)
        if mc:
            sn = mc.group(1).strip()
            components.append(
                _make_component(
                    kb,
                    category="camera_module",
                    slot=slot,
                    display_label=label,
                    raw_serial=sn,
                    lookup_key=sn[:3],
                    source_file="ioreg/IOService.txt",
                )
            )

    m_dot = re.search(r'"FrontIRStructuredLightProjectorSerialNumString"\s*=\s*"([^"]+)"', iosvc)
    if m_dot:
        sn = m_dot.group(1).strip()
        components.append(
            _make_component(
                kb,
                category="camera_module",
                slot="faceid_dot_projector",
                display_label="原深感点阵投影器 (Face ID)",
                raw_serial=sn,
                lookup_key=sn[:3],
                source_file="ioreg/IOService.txt",
                override_notes="Apple 原装结构光点阵投影器序列号。",
            )
        )

    # 5. Taptic Engine (Haptics)
    arc_sn = fdr_props.get("arc#", "")
    m_arc = re.search(r'"ModuleSerial"\s*=\s*"([^"]+)"', iosvc)
    if m_arc and not arc_sn:
        arc_sn = m_arc.group(1).split("+", 1)[0].strip()
    if arc_sn:
        components.append(
            _make_component(
                kb,
                category="taptic_engine",
                slot="taptic_engine",
                display_label="Taptic Engine 线性马达",
                raw_serial=arc_sn,
                lookup_key=arc_sn[:3],
                fdr_verified=(bool(fdr_props.get("arc#")) and fdr_props.get("arc#") == arc_sn),
                source_file="logs/FDR + ioreg/IOService.txt",
            )
        )

    # 6. Wireless Chip (Wi-Fi / BT) & Baseband Modem (from IOService + PLSQL)
    wireless_key = ""
    wireless_model = ""
    if re.search(r'"Vendor"\s*=\s*"Centauri"', iosvc):
        wireless_key = "centauri"
        wireless_model = "Centauri (Apple N1)"
    elif re.search(r"AppleBCMWLAN|Broadcom", iosvc, re.I):
        wireless_key = "broadcom"
        wireless_model = "Broadcom WLAN/BT"

    baseband_id = ""
    baseband_fw = ""
    baseband_key = ""

    plsql_db = pick_primary_sqlite(reader.glob("logs/powerlogs/*.PLSQL"))
    if plsql_db is not None:
        try:
            with connect_sqlite_ro(plsql_db) as con:
                tables = list_tables(con)
                if "PLWifiAgent_EventForward_ModuleInfo" in tables:
                    cols = table_columns(con, "PLWifiAgent_EventForward_ModuleInfo")
                    row = con.execute("SELECT * FROM PLWifiAgent_EventForward_ModuleInfo ORDER BY ROWID DESC LIMIT 1").fetchone()
                    if row:
                        rdict = dict(zip(cols, row))
                        chip_info = str(rdict.get("ChipInfo") or "").strip()
                        mod_info = str(rdict.get("ModuleInfo") or "").strip()
                        if chip_info:
                            wireless_model = f"{wireless_model} / {chip_info}" if wireless_model else chip_info
                            if not wireless_key:
                                wireless_key = chip_info.lower()
                        if mod_info:
                            wireless_model = f"{wireless_model} ({mod_info})".strip()

                if "PLConfigAgent_EventNone_Config" in tables:
                    cols = table_columns(con, "PLConfigAgent_EventNone_Config")
                    row = con.execute("SELECT * FROM PLConfigAgent_EventNone_Config ORDER BY ROWID DESC LIMIT 1").fetchone()
                    if row:
                        rdict = dict(zip(cols, row))
                        if rdict.get("Baseband"):
                            baseband_id = str(rdict["Baseband"])
                        if rdict.get("BasebandFirmware"):
                            baseband_fw = str(rdict["BasebandFirmware"])
                        if rdict.get("MemorySize") and device.memory_gb is None:
                            try:
                                # iOS reports usable GiB (e.g. 11 -> 12GB nominal, 7 -> 8GB)
                                raw_mem = float(rdict["MemorySize"])
                                device.memory_gb = 12.0 if 10.5 <= raw_mem <= 12.0 else (8.0 if 7.0 <= raw_mem <= 8.0 else raw_mem)
                            except Exception:
                                pass
                        if rdict.get("DeviceDiskSize") and device.disk_gb is None:
                            try:
                                device.disk_gb = float(rdict["DeviceDiskSize"])
                            except Exception:
                                pass
                        if rdict.get("Device_SoC") and not device.soc:
                            device.soc = str(rdict["Device_SoC"])
                            device.soc_name = kb.lookup_soc(device.soc)

                if any("BBMav" in t for t in tables):
                    baseband_key = "qualcomm"
                elif any("BBAgent" in t for t in tables) and not baseband_key:
                    baseband_key = "apple" if "ice" not in iosvc.lower() else "intel"
        except Exception:
            pass

    if wireless_key or wireless_model:
        components.append(
            _make_component(
                kb,
                category="wireless_chip",
                slot="wireless_chip",
                display_label="Wi-Fi / 蓝牙无线芯片",
                model=wireless_model,
                lookup_key=wireless_key,
                source_file="ioreg/IOService.txt + PLSQL",
            )
        )

    if baseband_id or baseband_key:
        components.append(
            _make_component(
                kb,
                category="baseband",
                slot="baseband_modem",
                display_label="蜂窝基带芯片",
                model=f"ID {baseband_id} / FW {baseband_fw}".strip(" /"),
                lookup_key=baseband_key or "qualcomm",
                source_file="PLSQL (PLConfigAgent / PLBBAgent)",
                extra={"baseband_id": baseband_id, "firmware": baseband_fw},
            )
        )

    # 7. Sensors (Bosch / TDK)
    found_sensors: list[str] = []
    for vendor in ("Bosch", "TDK"):
        if re.search(rf'"manufacturer"\s*=\s*"{vendor}"', iosvc, re.I):
            found_sensors.append(vendor)
    for vendor in found_sensors:
        components.append(
            _make_component(
                kb,
                category="sensors",
                slot=f"sensor_{vendor.lower()}",
                display_label=f"惯性/环境传感器 ({vendor})",
                model=vendor,
                lookup_key=vendor.lower(),
                source_file="ioreg/IOService.txt",
            )
        )

    # 8. Motherboard MLB
    mlb_sn = fdr_props.get("mlb#", "")
    if not mlb_sn:
        m_mlb = re.search(r'"mlb-serial-number"\s*=\s*<([0-9a-fA-F\s]+)>', dtree)
        if m_mlb:
            mlb_sn = decode_ioreg_hex_str(m_mlb.group(1))
    if mlb_sn:
        components.append(
            ComponentInfo(
                category="mlb",
                slot="motherboard_mlb",
                display_label="主板 (MLB)",
                raw_serial=mlb_sn,
                prefix=mlb_sn[:3],
                supplier="Apple 原厂主板",
                tier="A+",
                tier_label="原厂校验",
                tier_score=92,
                confidence="confirmed",
                fdr_verified=(bool(fdr_props.get("mlb#")) and fdr_props.get("mlb#") == mlb_sn),
                notes="用于追踪是否更换过主板。",
                source_file="ioreg/IODeviceTree.txt + FDR",
            )
        )

    # 9. macOS system_profiler support (when analyzing Mac sysdiagnose)
    sp_hw = (
        reader.read_text("system_profiler/SPHardwareDataType.txt")
        or reader.read_text("SPHardwareDataType.txt")
        or reader.read_text("spx.txt", max_bytes=400_000)
        or reader.read_text("system-profiler.txt", max_bytes=400_000)
        or ""
    )
    if sp_hw:
        m_chip = re.search(r"Chip:\s*(.+)", sp_hw)
        if m_chip and not device.soc_name:
            device.soc_name = m_chip.group(1).strip()
        m_mem = re.search(r"Memory:\s*(\d+)\s*GB", sp_hw)
        if m_mem and device.memory_gb is None:
            device.memory_gb = float(m_mem.group(1))

    # Compute overall supplier rating summary
    rated = [c for c in components if c.tier != "Unknown"]
    avg_supplier_score = round(sum(c.tier_score for c in rated) / len(rated), 1) if rated else None
    tier_counts: dict[str, int] = {}
    for c in components:
        tier_counts[c.tier] = tier_counts.get(c.tier, 0) + 1

    model_bom = kb.resolve_model_bom(device.model_id, components) if device.model_id else {}
    bom_catalog = kb.get_bom_catalog_for_ui() if device.platform == "iphone" else {}

    summary = {
        "component_count": len(components),
        "avg_supplier_score": avg_supplier_score,
        "tier_counts": tier_counts,
        "fdr": fdr_meta,
        "nand_asp_health": asp_health,
        "storage_io_stats": io_stats,
        "model_bom": model_bom,
        "bom_catalog": bom_catalog,
    }
    return components, summary
