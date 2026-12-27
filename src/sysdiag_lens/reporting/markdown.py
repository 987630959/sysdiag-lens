"""Markdown diagnostic report generators for single snapshot, device trend, and multi-device fleet."""
from __future__ import annotations

from typing import Any

from sysdiag_lens.models import AnalysisResult

SEV_BADGE = {
    "critical": "🔴 严重",
    "warning": "🟠 警告",
    "info": "🔵 提示",
    "good": "🟢 良好",
}

SUBSCORE_LABELS = {
    "battery": "电池健康",
    "storage": "存储与闪存",
    "thermal": "温控表现",
    "stability": "系统稳定性",
    "network": "网络与 Wi-Fi",
    "hardware": "硬件供应链",
}


def _bar(score: int, width: int = 16) -> str:
    filled = max(0, min(width, round(score / 100 * width)))
    return "█" * filled + "░" * (width - filled)


def _fmt(val: Any, suffix: str = "", default: str = "-") -> str:
    if val is None or val == "":
        return default
    return f"{val}{suffix}"


def _tb_or_gb(byte_val: int | None) -> str:
    if byte_val is None:
        return "-"
    tb = byte_val / (1024**4)
    if tb >= 1.0:
        return f"{tb:.2f} TB"
    gb = byte_val / (1024**3)
    return f"{gb:.2f} GB"


def render_snapshot_markdown(result: AnalysisResult) -> str:
    dev = result.device
    snap = result.snapshot
    sec = result.sections
    lines: list[str] = []

    lines.append(f"# SysDiagLens 设备深度诊断报告 — {dev.display_name}")
    lines.append("")
    lines.append(f"- **报告生成时间**：`{result.generated_at}`")
    lines.append(f"- **快照 ID**：`{snap.snapshot_id}`（采集于 `{snap.captured_at}`）")
    lines.append(f"- **综合健康评分**：**{result.health_score} / 100**")
    if dev.alias or dev.note:
        lines.append(f"- **设备备注**：`{dev.alias or '-'}`" + (f" — {dev.note}" if dev.note else ""))
    else:
        lines.append(f"- **设备备注**：_(未设置，可运行 `./sysdiag-lens device rename {dev.serial} \"你的备注名\"` 添加)_")
    lines.append("")

    # 1. Device Identity & Sub-scores
    lines.append("## 1. 设备画像与综合评分")
    lines.append("")
    lines.append("| 项目 | 数值 | 项目 | 数值 |")
    lines.append("| :--- | :--- | :--- | :--- |")
    lines.append(f"| 序列号 | `{dev.serial}` | 平台 / 型号 | {dev.platform.upper()} · {dev.model_name or dev.model_id} (`{dev.model_id or '-'}`) |")
    lines.append(f"| 系统版本 | {dev.product_name or dev.platform} **{dev.os_version or '-'}** (`{dev.build_version or '-'}`) | 芯片 (SoC) | {dev.soc_name or '-'} (`{dev.soc or '-'}`) |")
    lines.append(f"| 销售地区 | {dev.region_name or '-'} (`{dev.region_code or '-'}`) | 型号/监管编号 | `{dev.model_number or '-'}` / `{dev.regulatory_model or '-'}` |")
    lines.append(f"| 内存 / 容量 | {_fmt(dev.memory_gb, ' GB')} / {_fmt(dev.disk_gb, ' GB')} | 数据源类型 | `{snap.source_type}` |")
    lines.append("")

    if result.sub_scores:
        lines.append("### 各维度评分")
        lines.append("")
        lines.append("| 维度 | 评分 | 可视化 |")
        lines.append("| :--- | :---: | :--- |")
        for k, sc in result.sub_scores.items():
            lines.append(f"| {SUBSCORE_LABELS.get(k, k)} | **{sc}** / 100 | `{_bar(sc)}` |")
        lines.append("")

    # 2. Prioritized Findings
    lines.append("## 2. 核心诊断发现与建议")
    lines.append("")
    if result.findings:
        for f in result.findings:
            badge = SEV_BADGE.get(f.severity, f.severity)
            mv = f"（`{f.metric_value}`）" if f.metric_value else ""
            lines.append(f"- **{badge}** · **{f.title}**{mv}")
            lines.append(f"  - 详情：{f.detail}")
            if f.recommendation:
                lines.append(f"  - 建议：{f.recommendation}")
    else:
        lines.append("_暂无显著异常发现。_")
    lines.append("")

    # 3. Hardware Components & Supplier Rating (BOM)
    hw = sec.get("hardware", {})
    lines.append("## 3. 硬件零部件与供应商评级（BOM 体检）")
    lines.append("")
    if result.components:
        fdr = hw.get("fdr", {})
        if fdr:
            lines.append(
                f"- **供应链综合得分**：**{_fmt(hw.get('avg_supplier_score'), ' / 100')}**（共识别 {len(result.components)} 项部件）"
            )
            lines.append(
                f"- **原厂出厂封存校验 (FDR)**：ApTicket = `{fdr.get('ap_ticket', '-')}`，"
                f"已验证属性 {fdr.get('verified_properties_count', 0)} 项，封存时间 `{fdr.get('seal_date', '-')}`"
            )
            lines.append("")
        lines.append("| 部件 | 供应商判定 | 评级 | 序列号 / 型号 | 代码 | FDR原厂校验 | 说明 |")
        lines.append("| :--- | :--- | :---: | :--- | :---: | :---: | :--- |")
        for c in result.components:
            sn_or_mdl = f"`{c.raw_serial}`" if c.raw_serial else (f"`{c.model}`" if c.model else "-")
            if c.raw_serial and c.model:
                sn_or_mdl = f"`{c.model}` / `{c.raw_serial}`"
            fdr_str = "✅ 一致" if c.fdr_verified is True else ("⚠️ 不一致" if c.fdr_verified is False else "-")
            lines.append(
                f"| {c.display_label} | {c.supplier} | **{c.tier}** ({c.tier_label}) | {sn_or_mdl} | `{c.prefix or '-'}` | {fdr_str} | {c.notes} |"
            )
        lines.append("")
        lines.append("> 注：供应商前缀映射基于 `config/suppliers.json` 知识库维护，标为 `未收录` 的代码会保留原始序列号方便你后续补充，绝不臆测。")

        model_bom = hw.get("model_bom") or {}
        if model_bom.get("subsystems"):
            lines.append("")
            lines.append(f"### 同机型多供应商 BOM 差异明细（{model_bom.get('family', '')}）")
            lines.append("")
            lines.append(f"> **{model_bom.get('headline', '')}**")
            lines.append("")
            for sub in model_bom["subsystems"]:
                hits = sub.get("matched_suppliers") or []
                hit_tag = (
                    "★ 本机命中：" + " / ".join(f"{m['supplier']} ({m['tier']})" for m in hits)
                    if hits
                    else ("日志未暴露颗粒厂" if not sub.get("detectable") else "已读取控制器/健康度")
                )
                lines.append("<details>")
                lines.append(
                    f"<summary><strong>{sub['title']}</strong> — {hit_tag} · 差异感知：{sub['perceptibility_label']}</summary>"
                )
                lines.append("")
                lines.append(f"- **机型规格**：{sub.get('spec', '-')}")
                lines.append(f"- **概要**：{sub.get('summary', '')}")
                lines.append(f"- **识别机制**：{sub.get('detect_note', '')}")
                lines.append("")
                lines.append("| 供应商与代码 | 梯队 | 供货角色 | 工艺/参数差异 | 特点 | 特性权衡/注意 |")
                lines.append("| :--- | :---: | :--- | :--- | :--- | :--- |")
                for s in sub.get("suppliers", []):
                    mark = "★ " if s.get("matched") else ""
                    codes = " / ".join(f"`{x}`" for x in s.get("codes", []))
                    lines.append(
                        f"| {mark}**{s['name']}** ({codes}) | **{s['tier']}** | {s['role']} | {s['tech_diff']} | {s['pros']} | {s['cons']} |"
                    )
                if sub.get("rational_advice"):
                    lines.append("")
                    lines.append(f"> 💡 **理性解读**：{sub['rational_advice']}")
                lines.append("")
                lines.append("</details>")
                lines.append("")
    else:
        lines.append("_当前快照未包含 `ioreg` 硬件明细（例如独立 `.ips` 日志）。_")
    lines.append("")

    if result.component_changes:
        lines.append("### ⚠️ 检测到部件序列号变更记录")
        lines.append("")
        for ch in result.component_changes:
            lines.append(
                f"- **{ch['display_label']}**：`{ch['old_serial']}` ({ch['old_supplier']}) → `{ch['new_serial']}` ({ch['new_supplier']})（检测于 `{ch['detected_at']}`）"
            )
        lines.append("")

    # 4. Paired Accessories
    lines.append("## 4. 日志中发现的配套配件信息")
    lines.append("")
    if result.accessories:
        lines.append("| 类别 | 配件名称 | 型号 | 序列号 | 固件 / 系统 | 制造商 | 最近活跃 | 附加信息 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for a in result.accessories:
            extra_s = ", ".join(f"{k}={v}" for k, v in a.metrics.items() if k != "events")[:80]
            lines.append(
                f"| `{a.category}` | {a.name} | `{a.model or '-'}` | `{a.serial or '-'}` | `{a.firmware or '-'}` | {a.manufacturer or '-'} | `{a.last_seen_at[:19] if a.last_seen_at else '-'}` | {extra_s or '-'} |"
            )
    else:
        lines.append("_未在本次日志中发现已记录的配套配件。_")
    lines.append("")

    # 5. Battery Deep Dive
    batt = sec.get("battery", {})
    bcur = batt.get("current", {})
    bfac = batt.get("factory", {})
    bdeg = batt.get("degradation", {})
    brec = batt.get("recent_telemetry", {})
    lines.append("## 5. 电池深度体检与衰减趋势")
    lines.append("")
    if bcur:
        lines.append("| 指标 | 数值 | 指标 | 数值 |")
        lines.append("| :--- | :--- | :--- | :--- |")
        lines.append(f"| 循环次数 | **{_fmt(bcur.get('cycle_count'), ' 次')}** | 首次启用日期 (DOFU) | `{bfac.get('first_use_date', '-')}` (生产周码 `{bfac.get('yww', '-')}`) |")
        lines.append(f"| iOS 显示最大容量 | **{_fmt(bcur.get('ios_reported_health_pct'), '%')}** | 实测标称健康度 | **{_fmt(bcur.get('real_nominal_health_pct'), '%')}**（原始满充 {_fmt(bcur.get('real_raw_health_pct'), '%')}） |")
        lines.append(f"| 设计容量 / 标称容量 | {_fmt(bcur.get('design_capacity_mah'), ' mAh')} / {_fmt(bcur.get('nominal_capacity_mah'), ' mAh')} | 原始满充 / Qmax | {_fmt(bcur.get('raw_max_capacity_mah'), ' mAh')} / {_fmt(bcur.get('qmax_mah'), ' mAh')} |")
        lines.append(f"| 电池内阻 (WeightedRa) | {_fmt(bcur.get('weighted_ra_mohm'), ' mΩ')} | 累计运行小时 | {_fmt(bcur.get('total_operating_hours'), ' h')} |")
        lines.append(f"| 生命周期最高温度 | {_fmt(bcur.get('lifetime_max_temp_c'), '°C')} | 近期温度 (均/峰) | {_fmt(brec.get('temp_avg_c'), '°C')} / {_fmt(brec.get('temp_max_c'), '°C')} |")
        lines.append(f"| 日均循环 / 年均预估 | {_fmt(bdeg.get('avg_cycles_per_day'), ' 次/天')} / {_fmt(bdeg.get('projected_cycles_per_year'), ' 次/年')} | 预计降至 80% 循环 | {_fmt(bdeg.get('est_total_cycles_at_80pct'), ' 次')}（余约 {_fmt(bdeg.get('est_remaining_cycles_to_80pct'), ' 次')}） |")
        lines.append("")
        if bdeg.get("days_recorded"):
            lines.append(
                f"- **历史记录跨度**：`{bdeg.get('span_start')}` ~ `{bdeg.get('span_end')}`（共 **{bdeg.get('days_recorded')}** 天完整日记录，"
                f"每百次循环衰减约 **{_fmt(bdeg.get('loss_pct_per_100_cycles'), '%')}**，内阻变化 {_fmt(bdeg.get('ra_start_mohm'))} → {_fmt(bdeg.get('ra_latest_mohm'), ' mΩ')}）。"
            )
        swell = batt.get("swell", {})
        if swell.get("longevity_predict") is not None:
            lines.append(f"- **BatteryIntelligence 寿命/鼓包模型**：`longevityPredict = {swell['longevity_predict']}`")
        smart_chg = brec.get("smart_charging", {})
        if smart_chg:
            lines.append(
                f"- **智能充电策略**：目标上限 `{_fmt(smart_chg.get('charge_limit_soc'), '%')}`，系统推荐上限 `{_fmt(smart_chg.get('recommended_limit'), '%')}`，已限充={smart_chg.get('is_limited')}"
            )
        lines.append("")
    else:
        lines.append("_暂无电池详细数据。_")
        lines.append("")

    # 6. Power & App Consumption
    pwr = sec.get("power_apps", {})
    lines.append("## 6. 耗电大户与 App 行为分析")
    lines.append("")
    if pwr:
        if pwr.get("screen_on_24h_min") is not None:
            lines.append(
                f"- **近 24 小时亮屏**：**{round(pwr['screen_on_24h_min']/60, 2)} 小时**（{pwr['screen_on_24h_min']} 分钟），"
                f"熄屏活跃：{pwr.get('screen_off_24h_min', '-')} 分钟"
            )
        lc = pwr.get("last_charge", {})
        if lc:
            lines.append(f"- **最近一次充电**：`{lc.get('timestamp', '-')}` 充至 **{lc.get('level_pct', '-')}%**")
        lines.append("")

        for label, key in [("近 10 天 Top 15 耗电 App", "apps_10d"), ("近 24 小时 Top 15 耗电 App", "apps_24h")]:
            apps = pwr.get(key) or []
            if apps:
                lines.append(f"### {label}")
                lines.append("")
                lines.append("| App 名称 | Bundle ID | 耗电占比 | 前台 (分) | 后台 (分) | 主要耗电子系统 |")
                lines.append("| :--- | :--- | :---: | :---: | :---: | :--- |")
                for a in apps[:15]:
                    lines.append(
                        f"| {a['name']} | `{a['bundle_id']}` | **{a['energy_share_pct']}%** (iOS:{a['energy_pct_ios']}%) | {a['fg_min']} | {a['bg_min']} | `{a['top_subsystem'] or '-'}` |"
                    )
                lines.append("")

        subs = pwr.get("subsystem_totals", {})
        if subs:
            top_sub_s = "、".join(f"`{k}` ({v})" for k, v in list(subs.items())[:8])
            lines.append(f"- **子系统累计能耗排行**：{top_sub_s}")
            lines.append("")

        top_net = pwr.get("top_network_processes", [])
        if top_net:
            lines.append("### Top 10 流量消耗进程 (Powerlog 周期)")
            lines.append("")
            lines.append("| 进程 | Wi-Fi (MB) | 蜂窝 (MB) | 合计 (MB) |")
            lines.append("| :--- | :---: | :---: | :---: |")
            for np in top_net[:10]:
                lines.append(f"| `{np['process']}` | {np['wifi_mb']} | {np['cell_mb']} | **{np['total_mb']}** |")
            lines.append("")
    else:
        lines.append("_暂无 Powerlog / BatteryUI 耗电明细。_")
        lines.append("")

    # 7. Thermal & System Power
    therm = sec.get("thermal", {})
    tm = therm.get("thermal_model", {})
    lines.append("## 7. 温控与整机功耗")
    lines.append("")
    if tm or therm.get("smc_sensors"):
        if tm:
            lines.append(
                f"- **充电热模型采样 (ThermalModel)**（{tm.get('samples', 0)} 点，`{tm.get('start', '-')}` ~ `{tm.get('end', '-')}`）："
                f"温度 最低 {_fmt(tm.get('temp_min_c'), '°C')} / 均温 **{_fmt(tm.get('temp_avg_c'), '°C')}** / 峰值 **{_fmt(tm.get('temp_max_c'), '°C')}**"
            )
            lines.append(
                f"- **充电阶段功率统计**：输入总功率平均 **{_fmt(tm.get('sys_power_avg_w'), ' W')}** / 峰值 **{_fmt(tm.get('sys_power_max_w'), ' W')}**，"
                f"电池充入峰值 **{_fmt(tm.get('batt_power_max_w'), ' W')}**，"
                f"SoC 封装功耗平均 {_fmt(tm.get('pkg_power_avg_w'), ' W')} / 峰值 {_fmt(tm.get('pkg_power_max_w'), ' W')}"
            )
        lines.append(f"- **口袋过热保护触发记录**：`{therm.get('hot_in_pocket_events', 0)}` 次")
        lines.append("")
    else:
        lines.append("_暂无温控数据。_")
        lines.append("")

    # 8. Storage & NAND
    stor = sec.get("storage", {})
    ssum = stor.get("summary", {})
    nh = stor.get("nand_health", {})
    io_s = hw.get("storage_io_stats", {})
    lines.append("## 8. 存储空间与闪存健康")
    lines.append("")
    if ssum or nh:
        if ssum:
            lines.append(
                f"- **APFS 容器**：总计 **{_fmt(ssum.get('container_total_gb'), ' GB')}**，"
                f"已用 **{_fmt(ssum.get('container_used_gb'), ' GB')}**（**{_fmt(ssum.get('container_used_pct'), '%')}**），"
                f"剩余 **{_fmt(ssum.get('container_avail_gb'), ' GB')}**"
            )
            if ssum.get("mac_data_gb") is not None and ssum.get("mobile_user_data_gb") is None:
                lines.append(
                    f"- **主要卷占用**：数据卷 (`/System/Volumes/Data`) {_fmt(ssum.get('mac_data_gb'), ' GB')}，"
                    f"系统镜像 (`/`) {_fmt(ssum.get('root_os_gb'), ' GB')}，"
                    f"虚拟内存 (`/System/Volumes/VM`) {_fmt(ssum.get('mac_vm_gb'), ' GB')}，"
                    f"Preboot {_fmt(ssum.get('preboot_gb'), ' GB')}"
                )
            else:
                lines.append(
                    f"- **主要卷占用**：用户数据 (`/private/var/mobile`) {_fmt(ssum.get('mobile_user_data_gb'), ' GB')}，"
                    f"系统/应用数据 (`/private/var`) {_fmt(ssum.get('var_system_data_gb'), ' GB')}，"
                    f"系统镜像 (`/`) {_fmt(ssum.get('root_os_gb'), ' GB')}，Preboot {_fmt(ssum.get('preboot_gb'), ' GB')}"
                )
        if nh:
            lines.append(
                f"- **NAND 闪存健康 (ASPSnapshots)**：新增坏块 **{nh.get('grown_bad_blocks', '-')}** 个，"
                f"出厂坏块 {nh.get('factory_bad_blocks', '-')} 个，最大擦写周期 {nh.get('max_band_cycles', '-')}，寿命消耗 EOL **{nh.get('max_eol_percent', '-')}%**"
            )
        if io_s:
            lines.append(
                f"- **本次启动以来磁盘 I/O**：累计读取 {_tb_or_gb(io_s.get('bytes_read'))}，"
                f"写入 {_tb_or_gb(io_s.get('bytes_written'))}，读写错误 {io_s.get('errors_read', 0)} / {io_s.get('errors_written', 0)}"
            )
        if stor.get("cache_delete_total_events"):
            lines.append(
                f"- **CacheDelete 空间清理历史**：共触发 {stor['cache_delete_total_events']} 次，累计清理 {stor.get('cache_delete_total_purged_gb', 0)} GB"
            )
        if stor.get("icloud_error_count"):
            lines.append(f"- **iCloud Drive (`brctl`) 错误日志**：{stor['icloud_error_count']} 条")
        lines.append("")
    else:
        lines.append("_暂无存储数据。_")
        lines.append("")

    # 9. Stability & Memory
    stab = sec.get("stability", {})
    vm = stab.get("memory_vm_stat", {})
    js = stab.get("jetsam_snapshot", {})
    exits = stab.get("process_exits", {})
    cr = stab.get("crashes", {})
    lines.append("## 9. 内存、稳定性与崩溃统计")
    lines.append("")
    if vm:
        lines.append(
            f"- **内存快照 (`vm_stat`)**：空闲 {vm.get('free_mb', '-')} MB · 活跃 {vm.get('active_mb', '-')} MB · "
            f"非活跃 {vm.get('inactive_mb', '-')} MB · 联动 {vm.get('wired_mb', '-')} MB · 压缩 {vm.get('compressed_mb', '-')} MB"
        )
    if js:
        lines.append(f"- **进程总数**：{js.get('process_count', 0)} 个，总内存占用 {js.get('total_footprint_mb', 0)} MB")
    if exits:
        lines.append(
            f"- **Powerlog 进程终止统计**：Jetsam 杀后台 **{exits.get('jetsam_kills', 0)}** 次 · "
            f"Signal 崩溃/信号终止 **{exits.get('signal_crashes', 0)}** 次 · RunningBoard 终止 **{exits.get('runningboard_kills', 0)}** 次"
        )
    if cr.get("historical_crash_types"):
        cr_s = "、".join(f"{k}: {v}" for k, v in cr["historical_crash_types"].items())
        lines.append(f"- **历史崩溃与资源异常类型**：{cr_s}")
    lines.append("")

    if js.get("top_memory_processes"):
        lines.append("### Top 10 内存占用进程 (采集瞬间)")
        lines.append("")
        lines.append("| 进程名 | 当前占用 (MB) | 峰值 (MB) | Jetsam 优先级 | FD 数 |")
        lines.append("| :--- | :---: | :---: | :--- | :---: |")
        for p in js["top_memory_processes"][:10]:
            lines.append(f"| `{p['name']}` | **{p['footprint_mb']}** | {p['peak_mb']} | {p['priority']} | {p['fds']} |")
        lines.append("")

    # 10. Network & Wi-Fi
    net = sec.get("network", {})
    wifi = net.get("wifi", {})
    ifaces = net.get("interfaces", {})
    lines.append("## 10. Wi-Fi 与网络诊断")
    lines.append("")
    if wifi or ifaces:
        if wifi:
            if wifi.get("band_hours"):
                bh = "、".join(f"{k}: {v}h" for k, v in wifi["band_hours"].items())
                lines.append(f"- **Wi-Fi 频段使用时长**：{bh}")
            lines.append(
                f"- **Wi-Fi 漫游质量**：总计 {wifi.get('roam_total', 0)} 次，"
                f"平均延迟 {_fmt(wifi.get('roam_latency_avg_ms'), ' ms')}（最大 {_fmt(wifi.get('roam_latency_max_ms'), ' ms')}），"
                f"延迟漫游 {wifi.get('roam_late_count', 0)} 次，乒乓漫游 {wifi.get('roam_ping_pong_count', 0)} 次"
            )
            lines.append(f"- **Wi-Fi 自动恢复触发**：共 {wifi.get('recovery_total', 0)} 次")
            if wifi.get("recovery_reasons"):
                rr = "、".join(f"`{x['reason']}` ({x['count']}次)" for x in wifi["recovery_reasons"][:5])
                lines.append(f"  - 恢复原因 Top：{rr}")
        if ifaces:
            lines.append(
                f"- **网络接口**：总计 {ifaces.get('total_interfaces', 0)} 个，活跃 VPN/隧道 (`utun`) {ifaces.get('active_utun_vpn_tunnels', 0)} 个"
            )
        lines.append("")
    else:
        lines.append("_暂无网络诊断数据。_")
        lines.append("")

    _append_disclaimer_footer(lines)
    return "\n".join(lines)


def _append_disclaimer_footer(lines: list[str]) -> None:
    lines.extend(
        [
            "---",
            "",
            "> **免责声明与数据说明**：本报告由独立开源工具 **SysDiagLens** 在本地离线解析生成。所有健康评分、寿命预测及硬件 BOM 信息整理自用户设备导出的诊断日志、JEDEC 公开标准及公开硬件拆解/社区统计资料，仅供技术研究与日常自检参考，不代表任何官方检测结论，亦不构成产品质量评判或退换货依据。本 Markdown 文件包含完整未脱敏序列号，请勿直接公开发布原文件。",
            ">",
            "> **商标声明**：SysDiagLens 与 Apple Inc. 及其关联公司无任何官方隶属、授权、背书或合作关系。Apple、iPhone、iPad、Mac、MacBook Air、MacBook Pro、Mac mini、Mac Studio、iMac、Apple Watch、Apple Vision Pro、AirPods、Apple Pencil、MagSafe、iOS、iPadOS、macOS、watchOS、visionOS、ProMotion、True Tone、Face ID、AirDrop、iCloud、Finder 等均为 Apple Inc. 在美国及其他国家或地区的商标或注册商标；其余提及的第三方公司与产品名称均可能为各自权利人的商标。",
            "",
        ]
    )


def render_trend_markdown(trend: dict[str, Any]) -> str:
    dev = trend.get("device", {})
    snaps = trend.get("snapshots", [])
    batt = trend.get("battery_daily", [])
    comps = trend.get("components", [])
    changes = trend.get("component_changes", [])
    accs = trend.get("accessories", [])

    title = dev.get("alias") or dev.get("model_name") or dev.get("serial")
    lines = [
        f"# 单设备长期趋势报告 — {title} (`{dev.get('serial')}`)",
        "",
        f"- **型号 / 平台**：{dev.get('platform', '').upper()} · {dev.get('model_name') or dev.get('model_id')}（{dev.get('region_name') or dev.get('region_code') or '-'}）",
        f"- **已归档快照数**：**{len(snaps)}** 次（首次 `{dev.get('first_seen_at', '-')}`，最新 `{dev.get('last_seen_at', '-')}`）",
        f"- **最新系统版本**：{dev.get('latest_os_version', '-')} (`{dev.get('latest_build_version', '-')}`) · 最新健康分 **{dev.get('latest_health_score', '-')} / 100**",
        "",
        "## 历次快照对比",
        "",
        "| 快照 ID | 采集时间 | 系统 / Build | 健康分 | 循环 | 电池健康(iOS/实测) | 存储剩余 | 峰值温度 |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in snaps:
        sm = s.get("summary", {})
        lines.append(
            f"| `{s['snapshot_id']}` | `{s['captured_at'][:19]}` | {s['os_version']} (`{s['build_version']}`) | "
            f"**{s['health_score']}** | {_fmt(sm.get('cycle_count'))} | "
            f"{_fmt(sm.get('ios_health_pct'), '%')} / {_fmt(sm.get('real_health_pct'), '%')} | "
            f"{_fmt(sm.get('storage_avail_gb'), ' GB')} | {_fmt(sm.get('temp_max_c'), '°C')} |"
        )
    lines.append("")

    if batt:
        lines.append(f"## 电池历史记录摘要（共 {len(batt)} 天：`{batt[0]['date']}` ~ `{batt[-1]['date']}`）")
        lines.append("")
        lines.append(
            f"- 起始：`{batt[0]['date']}` — 循环 {batt[0].get('cycle_count')}，标称容量 {batt[0].get('nominal_capacity')} mAh，内阻 {batt[0].get('weighted_ra')} mΩ"
        )
        lines.append(
            f"- 最新：`{batt[-1]['date']}` — 循环 {batt[-1].get('cycle_count')}，标称容量 {batt[-1].get('nominal_capacity')} mAh，内阻 {batt[-1].get('weighted_ra')} mΩ"
        )
        lines.append("")

    if changes:
        lines.append("## 硬件部件变更历史")
        lines.append("")
        for ch in changes:
            lines.append(f"- `{ch['detected_at']}` **{ch['display_label']}**：`{ch['old_serial']}` → `{ch['new_serial']}`")
        lines.append("")

    if comps:
        lines.append(f"## 当前已登记硬件部件（{len(comps)} 项）")
        lines.append("")
        lines.append("| 部件 | 供应商 | 评级 | 序列号/型号 | 最近确认 |")
        lines.append("| :--- | :--- | :---: | :--- | :--- |")
        for c in comps:
            lines.append(f"| {c['display_label']} | {c['supplier']} | **{c['tier']}** | `{c['raw_serial'] or c['model'] or '-'}` | `{c['last_seen_at'][:19]}` |")
        lines.append("")

    if accs:
        lines.append(f"## 关联配件档案（{len(accs)} 项）")
        lines.append("")
        lines.append("| 类别 | 名称 | 型号 | 序列号 | 固件 | 最近活跃 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
        for a in accs:
            lines.append(f"| `{a['category']}` | {a['name']} | `{a['model'] or '-'}` | `{a['serial'] or '-'}` | `{a['firmware'] or '-'}` | `{a['last_seen_at'][:19]}` |")
        lines.append("")

    _append_disclaimer_footer(lines)
    return "\n".join(lines)


def render_fleet_markdown(fleet: dict[str, Any]) -> str:
    lines = [
        "# SysDiagLens 多设备与配件健康总览",
        "",
        f"- **更新时间**：`{fleet.get('generated_at', '-')}`",
        f"- **已纳管设备**：**{fleet.get('device_count', 0)}** 台 · **已发现关联配件**：**{fleet.get('accessory_count', 0)}** 件",
        "",
        "## 设备列表",
        "",
        "| 平台 | 序列号 | 备注名 | 型号 | 系统 | 健康分 | 电池(iOS/循环) | 剩余存储 | 快照数 | 配件数 |",
        "| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for d in fleet.get("devices", []):
        sm = d.get("latest_snapshot", {}).get("summary", {})
        lines.append(
            f"| {d['platform'].upper()} | `{d['serial']}` | {d.get('alias') or '-'} | {d.get('model_name') or d.get('model_id')} | "
            f"{d.get('latest_os_version') or '-'} (`{d.get('latest_build_version') or '-'}`) | **{d.get('latest_health_score', '-')}** | "
            f"{_fmt(sm.get('ios_health_pct'), '%')} / {_fmt(sm.get('cycle_count'), '次')} | "
            f"{_fmt(sm.get('storage_avail_gb'), ' GB')} | {d.get('snapshot_count', 0)} | {d.get('accessory_count', 0)} |"
        )
    lines.append("")

    accs = fleet.get("accessories", [])
    if accs:
        lines.append("## 全家桶关联配件清单")
        lines.append("")
        lines.append("| 所属主机 | 类别 | 名称 | 型号 | 序列号 | 固件 | 最近活跃 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for a in accs:
            lines.append(
                f"| `{a['host_serial']}` | `{a['category']}` | {a['name']} | `{a['model'] or '-'}` | `{a['serial'] or '-'}` | `{a['firmware'] or '-'}` | `{a['last_seen_at'][:19]}` |"
            )
        lines.append("")

    _append_disclaimer_footer(lines)
    return "\n".join(lines)
