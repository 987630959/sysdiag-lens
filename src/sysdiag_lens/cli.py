"""Command-line interface for sysdiag-lens."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from sysdiag_lens.analyzers.engine import analyze_snapshot
from sysdiag_lens.config_loader import KnowledgeBase, LocalDeviceRegistry, ProjectPaths
from sysdiag_lens.ingest.archive_reader import ARCHIVE_STREAM_ERRORS, SnapshotReader
from sysdiag_lens.ingest.importer import discover_archived_snapshots, ingest_path

ARCHIVE_CORRUPT_ERRORS = ARCHIVE_STREAM_ERRORS
from sysdiag_lens.models import AnalysisResult
from sysdiag_lens.parsers.unified_log import PRESET_PREDICATES, query_unified_logs
from sysdiag_lens.reporting.html_dashboard import render_fleet_html, render_snapshot_html
from sysdiag_lens.reporting.markdown import render_fleet_markdown, render_snapshot_markdown, render_trend_markdown
from sysdiag_lens.store.warehouse import AnalyticsWarehouse


def _write_snapshot_reports(result: AnalysisResult, paths: ProjectPaths) -> dict[str, Path]:
    out_dir = paths.snapshot_reports_dir / result.device.serial / result.snapshot.snapshot_id
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "report.md"
    html_path = out_dir / "dashboard.html"
    json_path = out_dir / "analysis.json"

    md_path.write_text(render_snapshot_markdown(result), encoding="utf-8")
    html_path.write_text(render_snapshot_html(result), encoding="utf-8")
    json_path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"markdown": md_path, "html": html_path, "json": json_path}


def _write_trend_and_fleet_reports(serial: str, paths: ProjectPaths, warehouse: AnalyticsWarehouse) -> None:
    trend = warehouse.get_device_trend(serial)
    if trend:
        tdir = paths.trend_reports_dir / serial
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "trend.md").write_text(render_trend_markdown(trend), encoding="utf-8")
        (tdir / "trend.json").write_text(json.dumps(trend, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    fleet = warehouse.get_fleet_overview()
    paths.fleet_reports_dir.mkdir(parents=True, exist_ok=True)
    (paths.fleet_reports_dir / "fleet.md").write_text(render_fleet_markdown(fleet), encoding="utf-8")
    (paths.fleet_reports_dir / "fleet_dashboard.html").write_text(render_fleet_html(fleet), encoding="utf-8")
    (paths.fleet_reports_dir / "fleet.json").write_text(json.dumps(fleet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _resolve_device_serial(target: str, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> str:
    q = (target or "").strip()
    if not q:
        return q
    resolved = wh.resolve_serial(q)
    if resolved != q:
        return resolved
    return reg.resolve_serial(q)


def _cmd_ingest(args: argparse.Namespace, paths: ProjectPaths, kb: KnowledgeBase, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> int:
    paths.ensure_dirs()
    targets: list[Path] = []
    auto_inbox = not bool(args.paths)
    if args.paths:
        targets = [Path(p).expanduser().resolve() for p in args.paths]
    else:
        for item in sorted(paths.inbox_dir.iterdir()):
            if item.name.startswith("."):
                continue
            targets.append(item)

    if not targets:
        print(f"inbox 目录为空 ({paths.inbox_dir})，请将 sysdiagnose*.tar.gz 或 .ips 文件放入 inbox/ 或直接传路径。")
        return 0

    ingested: list[tuple[Any, Any, Path]] = []
    had_error = False
    for p in targets:
        print(f"→ 正在识别并归档：{p.name}")
        try:
            dev, snap, existed = ingest_path(
                p,
                paths,
                kb,
                reg,
                move=not args.copy,
                serial_override=args.serial,
                platform_override=args.platform,
                alias=args.alias,
                note=args.note,
                force=args.force,
            )
        except ARCHIVE_CORRUPT_ERRORS as exc:
            print(f"  [错误] 压缩包损坏或不完整，无法读取：{p.name} ({type(exc).__name__}: {exc})", file=sys.stderr)
            had_error = True
            continue
        except (FileNotFoundError, ValueError) as exc:
            if auto_inbox:
                print(f"  [跳过] 非受支持的诊断文件：{p.name} ({exc})")
                continue
            print(f"  [错误] {exc}", file=sys.stderr)
            had_error = True
            continue
        except OSError as exc:
            print(f"  [错误] 文件读取或归档失败：{p.name} ({type(exc).__name__}: {exc})", file=sys.stderr)
            had_error = True
            continue
        status = "已存在（跳过重复）" if existed else "归档成功"
        print(f"  [{status}] 设备={dev.display_name} | 平台={dev.platform} | 快照={snap.snapshot_id}")
        print(f"  归档路径：{paths.root / snap.raw_path}")
        archive_p = paths.root / snap.raw_path / snap.archive_filename
        ingested.append((dev, snap, archive_p))

    analyzed_ok = 0
    if args.analyze:
        for dev, snap, archive_p in ingested:
            print(f"\n→ 正在分析：{dev.display_name} / {snap.snapshot_id} ...")
            try:
                res = analyze_snapshot(dev, snap, archive_p, paths, kb, wh, reg, keep_extracted=not args.no_keep_extracted)
            except ARCHIVE_CORRUPT_ERRORS as exc:
                print(
                    f"  [错误] 压缩包损坏或已截断，无法解压：{archive_p.name} ({type(exc).__name__}: {exc})",
                    file=sys.stderr,
                )
                had_error = True
                continue
            except OSError as exc:
                print(
                    f"  [错误] 本地文件系统读写或解压路径失败：{archive_p.name} ({type(exc).__name__}: {exc})",
                    file=sys.stderr,
                )
                had_error = True
                continue
            rep = _write_snapshot_reports(res, paths)
            _write_trend_and_fleet_reports(dev.serial, paths, wh)
            analyzed_ok += 1
            print(f"  综合健康评分：{res.health_score} / 100 | 硬件部件：{len(res.components)} 项 | 关联配件：{len(res.accessories)} 件")
            print(f"  Markdown 报告：{rep['markdown']}")
            print(f"  交互式仪表盘：{rep['html']}")
        if had_error and analyzed_ok == 0:
            return 1
    return 1 if (had_error and not ingested) else 0


def _cmd_analyze(args: argparse.Namespace, paths: ProjectPaths, kb: KnowledgeBase, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> int:
    snaps = discover_archived_snapshots(paths)
    if not snaps:
        print("尚未归档任何快照。请先运行 `./sysdiag-lens ingest <路径>`。")
        return 1

    selected = snaps
    if args.target and not args.all:
        t = args.target.strip()
        resolved_s = _resolve_device_serial(t, reg, wh)
        selected = [
            item
            for item in snaps
            if item[0].serial in (t, resolved_s)
            or item[0].alias.lower() == t.lower()
            or item[1].snapshot_id == t
            or t in item[1].snapshot_id
        ]
        if not selected:
            print(f"未找到匹配的设备或快照：{t}")
            return 1
    elif not args.all:
        # Default: analyze the latest archived snapshot
        selected = [snaps[-1]]

    touched_serials: set[str] = set()
    had_error = False
    for dev, snap, archive_p in selected:
        print(f"→ 正在分析：{dev.display_name} / {snap.snapshot_id} ...")
        try:
            res = analyze_snapshot(dev, snap, archive_p, paths, kb, wh, reg, keep_extracted=not args.no_keep_extracted)
        except ARCHIVE_CORRUPT_ERRORS as exc:
            print(
                f"  [错误] 压缩包损坏或已截断，无法解压：{archive_p.name} ({type(exc).__name__}: {exc})",
                file=sys.stderr,
            )
            had_error = True
            continue
        except OSError as exc:
            print(
                f"  [错误] 本地文件系统读写或解压路径失败：{archive_p.name} ({type(exc).__name__}: {exc})",
                file=sys.stderr,
            )
            had_error = True
            continue
        rep = _write_snapshot_reports(res, paths)
        touched_serials.add(dev.serial)
        print(f"  健康分：{res.health_score}/100 | 部件：{len(res.components)} | 配件：{len(res.accessories)} | 发现：{len(res.findings)}")
        print(f"  Markdown：{rep['markdown']}")
        print(f"  HTML 看板：{rep['html']}")

    for s in touched_serials:
        _write_trend_and_fleet_reports(s, paths, wh)
    if touched_serials:
        print(f"\n✓ 全家桶总览已更新：{paths.fleet_reports_dir / 'fleet_dashboard.html'}")
    return 1 if (had_error and not touched_serials) else 0


def _cmd_device(args: argparse.Namespace, paths: ProjectPaths, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> int:
    target_serial = _resolve_device_serial(args.serial, reg, wh)
    if args.device_cmd == "rename":
        entry = reg.set_alias(target_serial, alias=args.alias, note=args.note)
        wh.update_device_alias(target_serial, alias=args.alias, note=args.note)
        _write_trend_and_fleet_reports(target_serial, paths, wh)
        print(f"✓ 已更新设备 {target_serial}：备注名=\"{entry.get('alias', '')}\"，备注=\"{entry.get('note', '')}\"")
        print(f"  快捷软链目录已同步：{paths.by_name_dir}")
        return 0
    if args.device_cmd == "show":
        trend = wh.get_device_trend(target_serial)
        if not trend:
            print(f"数仓中未找到设备：{args.serial}")
            return 1
        print(json.dumps(trend["device"], ensure_ascii=False, indent=2))
        return 0
    return 1


def _cmd_devices(paths: ProjectPaths, wh: AnalyticsWarehouse) -> int:
    devs = wh.list_devices()
    if not devs:
        print("数仓中暂无已分析设备。")
        return 0
    print(f"{'平台':<7} {'序列号':<14} {'备注名':<16} {'型号':<20} {'系统':<14} {'健康分':>6} {'快照':>4} {'部件':>4} {'配件':>4}")
    print("-" * 100)
    for d in devs:
        os_str = f"{d.get('latest_os_version','')}({d.get('latest_build_version','')})"
        print(
            f"{d['platform']:<7} {d['serial']:<14} {(d.get('alias') or '-'):<16} "
            f"{(d.get('model_name') or d.get('model_id') or '-'):<20} {os_str:<14} "
            f"{str(d.get('latest_health_score','-')):>6} {d['snapshot_count']:>4} {d['component_count']:>4} {d['accessory_count']:>4}"
        )
    return 0


def _cmd_components(args: argparse.Namespace, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> int:
    devs = wh.list_devices()
    if args.serial:
        resolved = _resolve_device_serial(args.serial, reg, wh)
        serials = [resolved]
    else:
        serials = [d["serial"] for d in devs]
    if not serials:
        print("数仓中暂无已分析设备。")
        return 0
    for s in serials:
        comps = wh.get_device_components(s)
        if not comps and args.serial:
            print(f"未找到设备 {args.serial} 的硬件部件记录。")
            return 1
        print(f"\n=== 设备 {s} 硬件部件与供应商 ({len(comps)} 项) ===")
        for c in comps:
            fdr = "原厂一致" if c.get("fdr_verified") == 1 else ("已变更" if c.get("fdr_verified") == 0 else "-")
            print(f"  [{c['tier']:<2}] {c['display_label']:<18} | {c['supplier']:<28} | {c['raw_serial'] or c['model'] or '-':<20} | FDR:{fdr}")
    return 0


def _cmd_accessories(args: argparse.Namespace, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> int:
    target_serial = _resolve_device_serial(args.serial, reg, wh) if args.serial else None
    accs = wh.get_all_accessories(target_serial)
    if not accs:
        print("暂无已记录的配件信息。")
        return 0
    print(f"{'所属主机':<14} {'类别':<10} {'名称':<30} {'型号':<10} {'序列号':<14} {'固件':<10} {'最近活跃'}")
    print("-" * 112)
    for a in accs:
        print(
            f"{a['host_serial']:<14} {a['category']:<10} {a['name']:<30} "
            f"{(a.get('model') or '-'):<10} {(a.get('serial') or '-'):<14} {(a.get('firmware') or '-'):<10} {(a.get('last_seen_at') or '')[:19]}"
        )
    return 0


def _cmd_trend(args: argparse.Namespace, paths: ProjectPaths, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> int:
    target_serial = _resolve_device_serial(args.serial, reg, wh)
    trend = wh.get_device_trend(target_serial)
    if not trend:
        print(f"未找到设备 {args.serial} 的历史记录。")
        return 1
    _write_trend_and_fleet_reports(target_serial, paths, wh)
    out = paths.trend_reports_dir / target_serial / "trend.md"
    print(out.read_text(encoding="utf-8"))
    print(f"✓ 趋势报告已保存：{out}")
    return 0


def _cmd_compare(args: argparse.Namespace, wh: AnalyticsWarehouse) -> int:
    try:
        diff = wh.compare_snapshots(args.snap_a, args.snap_b)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(f"对比：{diff['before']['snapshot_id']} ({diff['before']['os_version']})  →  {diff['after']['snapshot_id']} ({diff['after']['os_version']})")
    print(f"健康分：{diff['before']['health_score']} → {diff['after']['health_score']}")
    print("-" * 72)
    for k, v in diff["deltas"].items():
        d_str = f" ({v['delta']:+})" if v["delta"] is not None else ""
        print(f"  {k:<26}: {v['before']}  →  {v['after']}{d_str}")
    return 0


def _cmd_fleet(paths: ProjectPaths, wh: AnalyticsWarehouse) -> int:
    fleet = wh.get_fleet_overview()
    paths.fleet_reports_dir.mkdir(parents=True, exist_ok=True)
    md_p = paths.fleet_reports_dir / "fleet.md"
    html_p = paths.fleet_reports_dir / "fleet_dashboard.html"
    md_p.write_text(render_fleet_markdown(fleet), encoding="utf-8")
    html_p.write_text(render_fleet_html(fleet), encoding="utf-8")
    print(md_p.read_text(encoding="utf-8"))
    print(f"✓ 全家桶仪表盘：{html_p}")
    return 0


def _cmd_logs(args: argparse.Namespace, paths: ProjectPaths, reg: LocalDeviceRegistry, wh: AnalyticsWarehouse) -> int:
    snaps = discover_archived_snapshots(paths)
    q = args.snapshot.strip()
    resolved_s = _resolve_device_serial(q, reg, wh)
    matched = [
        s
        for s in snaps
        if q in s[1].snapshot_id
        or s[0].serial in (q, resolved_s)
        or (s[0].alias and s[0].alias.lower() == q.lower())
    ]
    if not matched:
        print(f"未找到快照或设备：{args.snapshot}")
        return 1
    dev, snap, archive_p = matched[-1]
    reader = SnapshotReader(archive_p, cache_dir=paths.extracted_dir / dev.serial / snap.snapshot_id)
    try:
        res = query_unified_logs(reader, preset=args.preset, predicate=args.predicate, last=args.last, limit=args.limit)
    except (*ARCHIVE_CORRUPT_ERRORS, OSError) as exc:
        print(f"错误：解压或读取日志归档失败（压缩包可能已损坏）：{archive_p.name} ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 1
    if res.get("error"):
        print(f"错误：{res['error']}", file=sys.stderr)
        return 1
    print(f"命令：{res['command']}\n匹配行数：{res['total_matched']}（展示前 {len(res['lines'])} 行）\n")
    for ln in res["lines"]:
        print(ln)
    return 0


def _cmd_clean(paths: ProjectPaths) -> int:
    if not paths.extracted_dir.exists():
        print("没有可清理的临时解压缓存。")
        return 0
    total_bytes = sum(p.stat().st_size for p in paths.extracted_dir.rglob("*") if p.is_file())
    shutil.rmtree(paths.extracted_dir)
    paths.extracted_dir.mkdir(parents=True, exist_ok=True)
    print(f"✓ 已清空临时解压缓存 data/extracted/，释放 {total_bytes / (1024 * 1024):.1f} MB（原始归档与数仓数据完整保留）。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sysdiag-lens", description="SysDiagLens — 多设备系统诊断、硬件 BOM 供应链与长期趋势分析工具")
    p.add_argument("--root", type=Path, default=None, help="项目根目录（默认自动检测）")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="自动识别并按序列号归档 sysdiagnose 或 .ips 文件")
    p_ing.add_argument("paths", nargs="*", help="待归档文件或目录路径（省略则自动扫描 inbox/）")
    p_ing.add_argument("--copy", action="store_true", help="复制而非移动源文件")
    p_ing.add_argument("--serial", help="手动指定设备序列号（适用于无序列号的独立 .ips）")
    p_ing.add_argument("--platform", choices=["iphone", "ipad", "mac", "watch", "vision"], help="手动指定设备平台")
    p_ing.add_argument("--alias", help="同时为该设备设置备注名字")
    p_ing.add_argument("--note", help="同时为该设备添加备注说明")
    p_ing.add_argument("--force", action="store_true", help="强制重新归档（跳过 SHA256 去重）")
    p_ing.add_argument("--analyze", action="store_true", help="归档后立即运行全套分析并输出报告")
    p_ing.add_argument("--no-keep-extracted", action="store_true", help="分析后立即删除临时解压缓存")

    p_an = sub.add_parser("analyze", help="分析已归档的快照并生成 Markdown + HTML 交互仪表盘")
    p_an.add_argument("target", nargs="?", help="序列号、备注名或快照 ID（省略默认分析最新快照）")
    p_an.add_argument("--all", action="store_true", help="重跑全部已归档快照")
    p_an.add_argument("--no-keep-extracted", action="store_true", help="分析完清理临时解压缓存")

    p_dev = sub.add_parser("device", help="管理设备备注名字与档案")
    dev_sub = p_dev.add_subparsers(dest="device_cmd", required=True)
    p_ren = dev_sub.add_parser("rename", help="为设备序列号设置便于查找的备注名字与说明")
    p_ren.add_argument("serial", help="设备序列号（或现有备注名）")
    p_ren.add_argument("alias", help="备注名字（例如：主力 iPhone / 工作 MBP）")
    p_ren.add_argument("--note", default=None, help="补充说明（例如：港版 256G）")
    p_show = dev_sub.add_parser("show", help="查看单个设备档案 JSON")
    p_show.add_argument("serial", help="设备序列号或备注名")

    sub.add_parser("devices", help="列出全部已纳管设备")

    p_comp = sub.add_parser("components", help="查看设备内部硬件部件与供应商评级")
    p_comp.add_argument("serial", nargs="?", help="可选：筛选指定设备序列号或备注名")

    p_acc = sub.add_parser("accessories", help="查看日志中发现的全部配套配件")
    p_acc.add_argument("serial", nargs="?", help="可选：筛选指定主机序列号或备注名")

    p_tr = sub.add_parser("trend", help="生成并查看单设备跨时间趋势报告")
    p_tr.add_argument("serial", help="设备序列号或备注名")

    p_cmp = sub.add_parser("compare", help="对比两次快照指标变化（如升级 iOS/macOS 前后）")
    p_cmp.add_argument("snap_a", help="前一次快照 ID")
    p_cmp.add_argument("snap_b", help="后一次快照 ID")

    sub.add_parser("fleet", help="生成多设备全家桶总览报告与 HTML 仪表盘")

    p_log = sub.add_parser("logs", help="按需解压 system_logs.logarchive 并调用 macOS log show 深度排障")
    p_log.add_argument("snapshot", help="快照 ID、设备序列号或备注名")
    p_log.add_argument("--preset", choices=list(PRESET_PREDICATES.keys()), default="thermal", help="预设排障主题")
    p_log.add_argument("--predicate", default=None, help="自定义 NSPredicate 过滤条件")
    p_log.add_argument("--last", default="2h", help="回溯时长，例如 30m / 2h / 1d")
    p_log.add_argument("--limit", type=int, default=150, help="最多显示行数")

    sub.add_parser("clean", help="清空 data/extracted/ 临时解压缓存以释放空间")
    return p


def _ensure_utf8_stdio() -> None:
    """Prevent UnicodeEncodeError on Windows terminals / CI runners using legacy codepages (e.g. cp1252/cp936)."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                enc = (getattr(stream, "encoding", None) or "").lower().replace("_", "-")
                if enc != "utf-8":
                    reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    paths = ProjectPaths(args.root)
    paths.ensure_dirs()
    kb = KnowledgeBase(paths)
    reg = LocalDeviceRegistry(paths)
    wh = AnalyticsWarehouse(paths.warehouse_db)

    if args.cmd == "ingest":
        return _cmd_ingest(args, paths, kb, reg, wh)
    if args.cmd == "analyze":
        return _cmd_analyze(args, paths, kb, reg, wh)
    if args.cmd == "device":
        return _cmd_device(args, paths, reg, wh)
    if args.cmd == "devices":
        return _cmd_devices(paths, wh)
    if args.cmd == "components":
        return _cmd_components(args, reg, wh)
    if args.cmd == "accessories":
        return _cmd_accessories(args, reg, wh)
    if args.cmd == "trend":
        return _cmd_trend(args, paths, reg, wh)
    if args.cmd == "compare":
        return _cmd_compare(args, wh)
    if args.cmd == "fleet":
        return _cmd_fleet(paths, wh)
    if args.cmd == "logs":
        return _cmd_logs(args, paths, reg, wh)
    if args.cmd == "clean":
        return _cmd_clean(paths)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
