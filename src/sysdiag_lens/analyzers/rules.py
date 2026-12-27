"""Diagnostic rules, anomaly detection, and 0-100 health scoring across all subsystems."""
from __future__ import annotations

from typing import Any

from sysdiag_lens.models import ComponentInfo, Finding


def _clamp(val: float) -> int:
    return max(0, min(100, int(round(val))))


def evaluate_snapshot(
    sections: dict[str, Any],
    components: list[ComponentInfo],
    component_changes: list[dict[str, Any]],
) -> tuple[int, dict[str, int], list[Finding]]:
    """Compute subsystem scores, overall health score, and prioritized Findings."""
    findings: list[Finding] = []
    sub_scores: dict[str, int] = {}

    # 1. Battery rules
    batt = sections.get("battery", {})
    bcur = batt.get("current", {})
    bdeg = batt.get("degradation", {})
    brec = batt.get("recent_telemetry", {})
    if bcur:
        score = 100.0
        ios_pct = bcur.get("ios_reported_health_pct")
        real_pct = bcur.get("real_nominal_health_pct")
        cycles = bcur.get("cycle_count")
        ra = bcur.get("weighted_ra_mohm")
        lt_max_t = bcur.get("lifetime_max_temp_c")

        eff_pct = real_pct if real_pct is not None else ios_pct
        if eff_pct is not None:
            if eff_pct < 80:
                score -= 35
                findings.append(
                    Finding(
                        category="battery",
                        severity="critical",
                        title="电池健康度已低于 80% 建议更换线",
                        detail=f"系统显示最大容量 {ios_pct}%，实际标称容量健康度 {real_pct}%（循环 {cycles} 次）。",
                        recommendation="建议尽快备份数据并预约 Apple 官方更换原装电池，避免意外关机或峰值性能受限。",
                        metric_value=f"{eff_pct}%",
                    )
                )
            elif eff_pct < 85:
                score -= 20
                findings.append(
                    Finding(
                        category="battery",
                        severity="warning",
                        title="电池进入明显衰减期（80%–85%）",
                        detail=f"系统显示最大容量 {ios_pct}%，实际标称容量 {bcur.get('nominal_capacity_mah')} mAh / 设计 {bcur.get('design_capacity_mah')} mAh（{real_pct}%），已循环 {cycles} 次。",
                        recommendation="建议开启 80%/85% 充电上限并避免边充边高负载使用，以减缓进一步衰减。",
                        metric_value=f"{eff_pct}%",
                    )
                )
            elif eff_pct < 92:
                score -= 8
                findings.append(
                    Finding(
                        category="battery",
                        severity="info",
                        title=f"电池健康度处于正常使用区间（{ios_pct}% / 实测 {real_pct}%）",
                        detail=(
                            f"已循环 {cycles} 次，标称可用容量 {bcur.get('nominal_capacity_mah')} mAh（设计 {bcur.get('design_capacity_mah')} mAh），"
                            + (f"预计约在第 {bdeg.get('est_total_cycles_at_80pct')} 次循环降至 80%。" if bdeg.get("est_total_cycles_at_80pct") else "")
                        ),
                        recommendation="保持避免高温充电即可，当前无需更换电池。",
                        metric_value=f"{ios_pct}% / {cycles}次",
                    )
                )
            else:
                findings.append(
                    Finding(
                        category="battery",
                        severity="good",
                        title="电池健康状态优秀",
                        detail=f"系统显示 {ios_pct}%（实测 {real_pct}%），循环 {cycles} 次。",
                        metric_value=f"{eff_pct}%",
                    )
                )

        if bdeg.get("avg_cycles_per_day") and bdeg["avg_cycles_per_day"] >= 0.95:
            score -= 5
            findings.append(
                Finding(
                    category="battery",
                    severity="info",
                    title=f"日均充电循环频率较高（{bdeg['avg_cycles_per_day']} 次/天）",
                    detail=f"按当前频率年均约 {int(bdeg.get('projected_cycles_per_year', 0))} 次循环，电池老化速度会快于轻度使用用户。",
                    recommendation="排查高耗电 App 与后台唤醒，可有效减少每日循环次数。",
                    metric_value=f"{bdeg['avg_cycles_per_day']}/天",
                )
            )

        if ra is not None and ra >= 150:
            score -= 10
            findings.append(
                Finding(
                    category="battery",
                    severity="warning",
                    title=f"电池内阻偏高（WeightedRa = {ra} mΩ）",
                    detail="内阻升高会导致高负载压降变大、冬季掉电加快和充电发热增加。",
                    recommendation="关注低温环境下是否出现电量跳变。",
                    metric_value=f"{ra} mΩ",
                )
            )

        if lt_max_t is not None and lt_max_t >= 48.0:
            score -= 8
            findings.append(
                Finding(
                    category="thermal",
                    severity="warning",
                    title=f"电池历史峰值温度偏高（{lt_max_t}°C）",
                    detail=f"AppleSmartBattery 生命周期记录的最高电池温度达到 {lt_max_t}°C（锂电池长期 >45°C 会加速化学衰减）。",
                    recommendation="避免夏季车内暴晒、或戴厚重保护壳边快充边玩大型游戏/视频通话。",
                    metric_value=f"{lt_max_t}°C",
                )
            )

        sub_scores["battery"] = _clamp(score)

    # 2. Storage & NAND rules
    stor = sections.get("storage", {})
    ssum = stor.get("summary", {})
    nand = stor.get("nand_health", {})
    if ssum or nand:
        score = 100.0
        avail_gb = ssum.get("container_avail_gb")
        used_pct = ssum.get("container_used_pct")
        if avail_gb is not None:
            if ssum.get("mac_data_gb") is not None:
                vol_detail = f"数据卷 (/System/Volumes/Data) {ssum['mac_data_gb']} GB"
                if ssum.get("root_os_gb") is not None:
                    vol_detail += f"，系统卷 (/) {ssum['root_os_gb']} GB"
            elif ssum.get("mobile_user_data_gb") is not None or ssum.get("var_system_data_gb") is not None:
                vol_detail = f"用户数据 {ssum.get('mobile_user_data_gb', '-')} GB，系统/var {ssum.get('var_system_data_gb', '-')} GB"
            else:
                vol_detail = f"总计已用 {ssum.get('container_used_gb', '-')} GB"

            if avail_gb < 10.0 or (used_pct is not None and used_pct >= 95.0):
                score -= 35
                findings.append(
                    Finding(
                        category="storage",
                        severity="critical",
                        title=f"可用存储空间严重不足（仅剩 {avail_gb} GB）",
                        detail=f"容器总容量 {ssum.get('container_total_gb')} GB，已用 {used_pct}%（{vol_detail}）。",
                        recommendation="请尽快释放至少 25–30 GB 空间；空间极低会导致 SSD 写入放大加剧、系统卡顿、虚拟内存交换受阻及系统更新失败风险。",
                        metric_value=f"剩 {avail_gb} GB ({used_pct}%)",
                    )
                )
            elif avail_gb < 20.0 or (used_pct is not None and used_pct >= 90.0):
                score -= 22
                findings.append(
                    Finding(
                        category="storage",
                        severity="warning",
                        title=f"可用存储空间偏紧（仅剩 {avail_gb} GB / 已用 {used_pct}%）",
                        detail=f"APFS 容器 {ssum.get('container_total_gb')} GB，已用 {used_pct}%（{vol_detail}）。",
                        recommendation="建议保持至少 10%–15%（约 25–35 GB）空闲空间，清理大型应用缓存或离线文件，降低闪存磨损并减少频繁 CacheDelete。",
                        metric_value=f"剩 {avail_gb} GB ({used_pct}%)",
                    )
                )
            else:
                findings.append(
                    Finding(
                        category="storage",
                        severity="good",
                        title=f"存储空间充足（可用 {avail_gb} GB）",
                        detail=f"APFS 容器总容量 {ssum.get('container_total_gb')} GB，已用 {used_pct}%。",
                        metric_value=f"剩 {avail_gb} GB",
                    )
                )

        gbb = nand.get("grown_bad_blocks")
        eol = nand.get("max_eol_percent")
        if gbb is not None:
            if gbb > 0:
                score -= 20
                findings.append(
                    Finding(
                        category="storage",
                        severity="warning",
                        title=f"NAND 闪存检测到 {gbb} 个新增坏块",
                        detail=f"ASPSnapshots 显示新增坏块 {gbb} 个（出厂坏块 {nand.get('factory_bad_blocks', '?')} 个），最大寿命磨损 EOL {eol}%。",
                        recommendation="建议开启自动 iCloud 或本地备份，持续追踪后续快照坏块是否继续增长。",
                        metric_value=f"{gbb} 坏块",
                    )
                )
            else:
                findings.append(
                    Finding(
                        category="storage",
                        severity="good",
                        title=f"NAND 闪存健康极佳（0 新增坏块，磨损 EOL {eol}%）",
                        detail=f"ASPSnapshots 显示运行至今无新增坏块，最大 Band 寿命消耗仅 {eol}%。",
                        metric_value=f"EOL {eol}%",
                    )
                )
        if eol is not None and eol >= 50:
            score -= 15

        sub_scores["storage"] = _clamp(score)

    # 3. Thermal rules
    therm = sections.get("thermal", {})
    tm = therm.get("thermal_model", {})
    recent_max_t = brec.get("temp_max_c")
    tm_max_t = tm.get("temp_max_c")
    peak_t = max([t for t in (recent_max_t, tm_max_t) if t is not None], default=None)
    if peak_t is not None or therm.get("hot_in_pocket_events"):
        score = 100.0
        if peak_t is not None:
            if peak_t >= 45.0:
                score -= 22
                findings.append(
                    Finding(
                        category="thermal",
                        severity="warning",
                        title=f"近期监测到高温峰值（{peak_t}°C）",
                        detail=f"Powerlog 近期电池/温控采样均温 {brec.get('temp_avg_c', tm.get('temp_avg_c'))}°C，峰值 {peak_t}°C，超 45°C 采样 {brec.get('samples_over_45c', 0)} 次；充电阶段输入功率峰值 {tm.get('sys_power_max_w', '?')} W（电池充入峰值 {tm.get('batt_power_max_w', '?')} W）。",
                        recommendation="检查高温时段是否叠加了 45W 快充与高负载应用（视频/游戏/5G 热点）。",
                        metric_value=f"峰值 {peak_t}°C",
                    )
                )
            elif peak_t >= 40.0:
                score -= 8
                findings.append(
                    Finding(
                        category="thermal",
                        severity="info",
                        title=f"近期有轻微温升（峰值 {peak_t}°C，均温 {brec.get('temp_avg_c', tm.get('temp_avg_c'))}°C）",
                        detail=f"整体温控处于正常区间，系统平均功耗 {tm.get('sys_power_avg_w', '?')} W。",
                        metric_value=f"峰值 {peak_t}°C",
                    )
                )
            else:
                findings.append(
                    Finding(
                        category="thermal",
                        severity="good",
                        title=f"温控表现优秀（均温 {brec.get('temp_avg_c', tm.get('temp_avg_c'))}°C，峰值 {peak_t}°C）",
                        detail="近期未出现明显过热采样。",
                        metric_value=f"峰值 {peak_t}°C",
                    )
                )
        if therm.get("hot_in_pocket_events", 0) > 20:
            score -= 5
        sub_scores["thermal"] = _clamp(score)

    # 4. Stability rules
    stab = sections.get("stability", {})
    exits = stab.get("process_exits", {})
    crashes = stab.get("crashes", {})
    if exits or crashes.get("total_ips_files") or crashes.get("historical_crash_types"):
        score = 100.0
        panics = crashes.get("historical_crash_types", {}).get("Kernel Panic", 0)
        sig_crashes = exits.get("signal_crashes", 0)
        jetsam_kills = exits.get("jetsam_kills", 0)
        if panics > 0:
            score -= 30
            findings.append(
                Finding(
                    category="stability",
                    severity="critical",
                    title=f"检测到 {panics} 次内核崩溃 (Kernel Panic) 记录",
                    detail="历史崩溃摘要中发现 Kernel Panic 日志。",
                    recommendation="如果频繁自动重启，建议排查系统版本更新或硬件传感器/主板故障。",
                    metric_value=f"{panics} 次",
                )
            )
        if sig_crashes >= 300:
            score -= 12
            top_sig = exits.get("top_signal_exits", [])
            top_str = "、".join(f"{x['process']}({x['count']}次)" for x in top_sig[:3])
            findings.append(
                Finding(
                    category="stability",
                    severity="info",
                    title=f"Powerlog 周期内记录 {sig_crashes} 次信号终止 / {jetsam_kills} 次 Jetsam 回收",
                    detail=f"高频信号终止进程：{top_str or '无'}；Jetsam 回收属于 iOS 常规内存管理，但过多前台杀后台可关注高内存 App。",
                    metric_value=f"Jetsam {jetsam_kills} / Signal {sig_crashes}",
                )
            )
        elif jetsam_kills > 0 or sig_crashes > 0:
            score -= 4
        sub_scores["stability"] = _clamp(score)

    # 5. Network / Wi-Fi rules
    net = sections.get("network", {})
    wifi = net.get("wifi", {})
    if wifi:
        score = 100.0
        rec_total = wifi.get("recovery_total", 0)
        late_roams = wifi.get("roam_late_count", 0)
        ping_pong = wifi.get("roam_ping_pong_count", 0)
        if rec_total >= 50:
            score -= 15
            top_r = wifi.get("recovery_reasons", [{}])[0]
            findings.append(
                Finding(
                    category="network",
                    severity="warning",
                    title=f"Wi-Fi 异常恢复次数较多（共 {rec_total} 次）",
                    detail=f"最常见恢复原因：{top_r.get('reason', '未知')}（{top_r.get('count', 0)} 次）。",
                    recommendation="若多为 DNSFailureRecovery，建议检查路由器 DNS、代理/VPN 配置或关闭不稳定频段切换。",
                    metric_value=f"{rec_total} 次",
                )
            )
        elif rec_total >= 15:
            score -= 6
            top_r = wifi.get("recovery_reasons", [{}])[0]
            findings.append(
                Finding(
                    category="network",
                    severity="info",
                    title=f"Wi-Fi 触发过 {rec_total} 次自动恢复",
                    detail=f"主要原因：{top_r.get('reason', '未知')}（{top_r.get('count', 0)} 次），漫游平均延迟 {wifi.get('roam_latency_avg_ms', '?')} ms。",
                    metric_value=f"{rec_total} 次",
                )
            )
        if ping_pong >= 15:
            score -= 8
            findings.append(
                Finding(
                    category="network",
                    severity="info",
                    title=f"检测到 {ping_pong} 次 Wi-Fi 乒乓漫游（Mesh/多 AP 反复切换）",
                    detail=f"总漫游 {wifi.get('roam_total', 0)} 次，延迟漫游 {late_roams} 次，乒乓漫游 {ping_pong} 次。",
                    recommendation="若家中有多台路由器/Mesh 节点，可适当调低发射功率或优化漫游阈值。",
                    metric_value=f"乒乓 {ping_pong} 次",
                )
            )
        sub_scores["network"] = _clamp(score)

    # 6. Hardware & Supplier BOM rules
    if components:
        rated = [c for c in components if c.tier != "Unknown"]
        hw_score = sum(c.tier_score for c in rated) / len(rated) if rated else 85.0
        sub_scores["hardware"] = _clamp(hw_score)

        # Highlight recognized components objectively without disparaging specific suppliers
        s_tier = [c for c in components if c.tier in ("S", "A+")]
        b_tier = [c for c in components if c.tier in ("B", "B+")]
        if s_tier:
            summary_parts = "、".join(f"{c.display_label}({c.supplier.split(' ')[0]} {c.tier})" for c in s_tier[:5])
            findings.append(
                Finding(
                    category="hardware",
                    severity="good",
                    title=f"硬件供应链部件识别完成（参考指数 {round(hw_score, 1)} / 100）",
                    detail=f"共识别 {len(components)} 项内部部件，其中 {len(s_tier)} 项命中高关注度主力批次：{summary_parts}。",
                    metric_value=f"{round(hw_score, 1)} 分",
                )
            )
        if b_tier:
            b_parts = "、".join(f"{c.display_label}({c.prefix} {c.supplier})" for c in b_tier)
            findings.append(
                Finding(
                    category="hardware",
                    severity="info",
                    title=f"包含 {len(b_tier)} 项常规/标准量产批次原厂部件",
                    detail=f"涉及：{b_parts}。所有通过原厂校准与 FDR 校验的供应商部件均符合整机出厂质量规范，日常使用与养护习惯的影响远大于批次差异。",
                    metric_value=f"{len(b_tier)} 项",
                )
            )

    # 7. Component replacement alerts across snapshots
    for ch in component_changes:
        findings.append(
            Finding(
                category="hardware",
                severity="warning",
                title=f"检测到硬件部件序列号变更：{ch['display_label']}",
                detail=f"由 `{ch['old_serial']}` ({ch['old_supplier']}) 变更为 `{ch['new_serial']}` ({ch['new_supplier']})。",
                recommendation="若你近期进行过官方维修/更换部件，此变更属正常记录；否则请核实设备维修历史。",
                metric_value="已变更",
            )
        )

    # Weighted overall score
    weights = {
        "battery": 0.28,
        "storage": 0.22,
        "thermal": 0.16,
        "stability": 0.14,
        "network": 0.10,
        "hardware": 0.10,
    }
    used_w = sum(weights[k] for k in sub_scores if k in weights)
    if used_w > 0:
        overall = _clamp(sum(sub_scores[k] * weights[k] for k in sub_scores if k in weights) / used_w)
    else:
        overall = 100

    # Sort findings: critical -> warning -> info -> good
    sev_order = {"critical": 0, "warning": 1, "info": 2, "good": 3}
    findings.sort(key=lambda f: sev_order.get(f.severity, 9))
    return overall, sub_scores, findings
