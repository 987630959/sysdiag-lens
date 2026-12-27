"""Configuration, model dictionary, supplier rating DB, and local device registry."""
from __future__ import annotations

import importlib.resources
import json
import os
import re
import stat
from pathlib import Path
from typing import Any


def _is_repo_root(candidate: Path) -> bool:
    return (candidate / "pyproject.toml").is_file() and (candidate / "config").is_dir()


def find_project_root(start: Path | None = None) -> Path:
    """Locate the sysdiag-lens workspace root directory safely for both git checkouts and pip/pipx installs."""
    if start is not None:
        resolved = Path(start).expanduser().resolve()
        for candidate in [resolved, *resolved.parents]:
            if _is_repo_root(candidate):
                return candidate
        return resolved

    env_root = os.environ.get("SYSDIAG_LENS_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()

    cur = Path.cwd().resolve()
    for candidate in [cur, *cur.parents]:
        if _is_repo_root(candidate):
            return candidate

    # If running from a source checkout (src/sysdiag_lens/config_loader.py -> repo root), use it;
    # otherwise (e.g. installed in site-packages via pip/pipx), use ~/.sysdiag-lens in user's home.
    pkg_grandparent = Path(__file__).resolve().parents[2]
    if _is_repo_root(pkg_grandparent):
        return pkg_grandparent
    return (Path.home() / ".sysdiag-lens").resolve()


class ProjectPaths:
    """Standard project directory layout."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = find_project_root(root)
        self.config_dir = self.root / "config"
        self.inbox_dir = self.root / "inbox"
        self.data_dir = self.root / "data"
        self.raw_dir = self.data_dir / "raw"
        self.by_name_dir = self.data_dir / "by-name"
        self.extracted_dir = self.data_dir / "extracted"
        self.warehouse_dir = self.data_dir / "warehouse"
        self.warehouse_db = self.warehouse_dir / "sysdiag_lens.sqlite"
        self.reports_dir = self.root / "reports"
        self.snapshot_reports_dir = self.reports_dir / "snapshots"
        self.trend_reports_dir = self.reports_dir / "trends"
        self.fleet_reports_dir = self.reports_dir / "fleet"

        self.models_file = self.config_dir / "models.json"
        self.suppliers_file = self.config_dir / "suppliers.json"
        self.bom_catalog_file = self.config_dir / "bom_catalog.json"
        self.devices_local_file = self.config_dir / "devices.local.json"

    def ensure_dirs(self) -> None:
        for d in [
            self.inbox_dir,
            self.raw_dir,
            self.by_name_dir,
            self.extracted_dir,
            self.warehouse_dir,
            self.snapshot_reports_dir,
            self.trend_reports_dir,
            self.fleet_reports_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)


class KnowledgeBase:
    """Loads models.json, suppliers.json, and bom_catalog.json (workspace override or packaged fallback)."""

    def __init__(self, paths: ProjectPaths) -> None:
        self.paths = paths
        self.models: dict[str, Any] = self._load_json(paths.models_file, "models.json")
        self.suppliers: dict[str, Any] = self._load_json(paths.suppliers_file, "suppliers.json")
        self.bom_catalog: dict[str, Any] = self._load_json(paths.bom_catalog_file, "bom_catalog.json")
        self.tiers: dict[str, dict[str, Any]] = self.suppliers.get("_meta", {}).get("tiers", {})

    @staticmethod
    def _load_json(path: Path, builtin_filename: str) -> dict[str, Any]:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        try:
            res = importlib.resources.files("sysdiag_lens.builtin_config").joinpath(builtin_filename)
            return json.loads(res.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def lookup_device_model(self, model_id: str) -> dict[str, Any]:
        return self.models.get("devices", {}).get(model_id, {})

    def lookup_soc(self, soc: str) -> str:
        return self.models.get("socs", {}).get(soc.lower(), soc)

    def lookup_region(self, region: str) -> str:
        return self.models.get("regions", {}).get(region.upper(), region)

    def lookup_accessory_model(self, model_code: str) -> dict[str, Any]:
        return self.models.get("accessories", {}).get(model_code.upper(), {})

    def lookup_supplier(self, category: str, key: str) -> dict[str, Any]:
        """Look up supplier info by exact prefix/keyword; gracefully handle unknown keys."""
        cat_map: dict[str, Any] = self.suppliers.get(category, {})
        if not key:
            return self._unknown_result("")
        # Try exact match (case-sensitive, uppercase, lowercase) and 3-char prefix
        candidates = [key, key.upper(), key.lower()]
        if len(key) >= 3:
            candidates.extend([key[:3].upper(), key[:3].lower()])
        for cand in candidates:
            if cand in cat_map:
                entry = dict(cat_map[cand])
                tier = entry.get("tier", "Unknown")
                tmeta = self.tiers.get(tier, {"label": "待补充/未收录", "score": 75})
                entry["tier_label"] = tmeta.get("label", tier)
                entry["tier_score"] = int(tmeta.get("score", 75))
                return entry
        # Substring fallback for vendor keywords like kioxia/hynix/broadcom/qualcomm/bosch/tdk
        key_l = key.lower()
        for k, v in cat_map.items():
            if len(k) >= 4 and k.lower() in key_l:
                entry = dict(v)
                tier = entry.get("tier", "Unknown")
                tmeta = self.tiers.get(tier, {"label": "待补充/未收录", "score": 75})
                entry["tier_label"] = tmeta.get("label", tier)
                entry["tier_score"] = int(tmeta.get("score", 75))
                return entry
        return self._unknown_result(key)

    def _unknown_result(self, key: str) -> dict[str, Any]:
        tmeta = self.tiers.get("Unknown", {"label": "待补充/未收录", "score": 75})
        return {
            "supplier": f"未收录供应商代码 ({key})" if key else "未知",
            "tier": "Unknown",
            "tier_label": tmeta.get("label", "待补充/未收录"),
            "tier_score": int(tmeta.get("score", 75)),
            "confidence": "raw_only",
            "notes": "该代码尚未收录在 config/suppliers.json 中，可自行补充映射。",
        }

    def _find_bom_model_entry(self, model_id: str) -> tuple[str, dict[str, Any] | None]:
        models = self.bom_catalog.get("models", {})
        if model_id in models:
            return model_id, models[model_id]
        for mid, entry in models.items():
            if model_id in entry.get("aliases", []):
                return mid, entry
        return "", None

    def resolve_model_bom(self, model_id: str, components: list[Any]) -> dict[str, Any]:
        """Resolve model-specific BOM supplier matrix and match against this device's detected components."""
        if not self.bom_catalog:
            return {}
        canonical_id, entry = self._find_bom_model_entry(model_id)
        if not entry:
            return {}

        blueprints = self.bom_catalog.get("component_blueprints", {})
        perc_meta = self.bom_catalog.get("_meta", {}).get("perceptibility_levels", {})
        comp_by_slot = {c.slot: c for c in components}

        subsystems: list[dict[str, Any]] = []
        for bp_key in entry.get("blueprints", []):
            bp = blueprints.get(bp_key)
            if not bp:
                continue
            sub_key = bp["key"]
            match_slots = bp.get("match_slots", [])
            detected_comps = [comp_by_slot[s] for s in match_slots if s in comp_by_slot]

            # Match each supplier option against actual detected components on this device
            matched_summary: list[dict[str, Any]] = []
            supplier_rows: list[dict[str, Any]] = []
            for sup in bp.get("suppliers", []):
                codes_l = [str(x).lower() for x in sup.get("codes", [])]
                slot_filter = sup.get("match_slot")
                hits: list[str] = []
                for dc in detected_comps:
                    if slot_filter and dc.slot != slot_filter:
                        continue
                    pref_l = (dc.prefix or "").lower()
                    sup_l = (dc.supplier or "").lower()
                    mdl_l = (dc.model or "").lower()
                    if any(c == pref_l or (len(c) >= 4 and (c in sup_l or c in mdl_l)) for c in codes_l):
                        tag = f"{dc.display_label} ({dc.prefix or dc.model})"
                        if tag not in hits:
                            hits.append(tag)
                if hits:
                    matched_summary.append({"supplier": sup["name"], "tier": sup["tier"], "parts": hits})
                supplier_rows.append({**sup, "matched": bool(hits), "matched_parts": hits})

            # Fallback detected info for components whose controller/health is known even if NAND vendor isn't exposed
            detected_fallback = [
                {
                    "label": dc.display_label,
                    "supplier": dc.supplier,
                    "tier": dc.tier,
                    "prefix": dc.prefix,
                    "serial": dc.raw_serial,
                    "model": dc.model,
                    "notes": dc.notes,
                }
                for dc in detected_comps
            ]

            p_key = bp.get("perceptibility", "minimal")
            p_info = perc_meta.get(p_key, {"label": p_key, "color": "info"})

            subsystems.append(
                {
                    "key": sub_key,
                    "title": bp["title"],
                    "spec": entry.get("specs", {}).get(sub_key, ""),
                    "detectable": bool(bp.get("detectable", False)),
                    "detect_note": bp.get("detect_note", ""),
                    "perceptibility": p_key,
                    "perceptibility_label": p_info.get("label", p_key),
                    "perceptibility_color": p_info.get("color", "info"),
                    "summary": bp.get("summary", ""),
                    "rational_advice": bp.get("rational_advice", ""),
                    "matched_suppliers": matched_summary,
                    "detected_components": detected_fallback,
                    "suppliers": supplier_rows,
                }
            )

        return {
            "matched_model_id": canonical_id,
            "requested_model_id": model_id,
            "family": entry.get("family", ""),
            "release_year": entry.get("release_year"),
            "headline": entry.get("headline", ""),
            "subsystems": subsystems,
        }

    def get_bom_catalog_for_ui(self) -> dict[str, Any]:
        """Return compact catalog for optional cross-model BOM comparison in the HTML dashboard."""
        if not self.bom_catalog:
            return {}
        return {
            "perceptibility_levels": self.bom_catalog.get("_meta", {}).get("perceptibility_levels", {}),
            "blueprints": self.bom_catalog.get("component_blueprints", {}),
            "models": self.bom_catalog.get("models", {}),
        }


class LocalDeviceRegistry:
    """Manages config/devices.local.json (serial -> alias/note), symlinks, and INDEX.md."""

    def __init__(self, paths: ProjectPaths) -> None:
        self.paths = paths
        self.file = paths.devices_local_file

    def load(self) -> dict[str, dict[str, Any]]:
        if not self.file.exists():
            return {}
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return data.get("devices", {})
        except Exception:
            return {}

    def save(self, devices: dict[str, dict[str, Any]]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "_comment": "本机设备序列号与备注名映射（已加入 .gitignore，不会上传）。可直接编辑 alias/note，或使用 `./sysdiag-lens device rename <序列号> <备注名>` 修改。",
            "devices": devices,
        }
        self.file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def get(self, serial: str) -> dict[str, Any]:
        return self.load().get(serial, {})

    def ensure_registered(
        self,
        serial: str,
        platform: str = "",
        model_id: str = "",
        model_name: str = "",
        region: str = "",
    ) -> dict[str, Any]:
        """Ensure a serial exists in devices.local.json with editable alias & note fields."""
        devices = self.load()
        entry = devices.get(serial)
        changed = False
        if entry is None:
            entry = {
                "alias": "",
                "note": "",
                "platform": platform,
                "model_id": model_id,
                "model_name": model_name,
                "region": region,
                "tags": [],
            }
            devices[serial] = entry
            changed = True
        else:
            for k, v in [("platform", platform), ("model_id", model_id), ("model_name", model_name), ("region", region)]:
                if v and entry.get(k) != v:
                    entry[k] = v
                    changed = True
        if changed:
            self.save(devices)
        return entry

    def set_alias(self, serial: str, alias: str | None = None, note: str | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        devices = self.load()
        entry = devices.setdefault(serial, {"alias": "", "note": "", "platform": "", "model_id": "", "model_name": "", "region": "", "tags": []})
        if alias is not None:
            entry["alias"] = alias.strip()
        if note is not None:
            entry["note"] = note.strip()
        if tags is not None:
            entry["tags"] = tags
        self.save(devices)
        self.sync_by_name_links_and_index()
        return entry

    def resolve_serial(self, target: str) -> str:
        """Resolve a user-supplied serial or alias to a canonical serial if matched in local registry."""
        q = (target or "").strip()
        if not q:
            return q
        devices = self.load()
        if q in devices:
            return q
        q_low = q.lower()
        for serial in devices:
            if serial.lower() == q_low:
                return serial
        for serial, meta in devices.items():
            alias = (meta.get("alias") or "").strip()
            if alias and alias.lower() == q_low:
                return serial
        return q

    @staticmethod
    def _safe_link_name(name: str) -> str:
        return re.sub(r'[\\/:*?"<>|]+', "_", name).strip()

    @staticmethod
    def _esc_md_cell(val: str) -> str:
        return val.replace("|", "\\|").replace("\n", " ").strip()

    @staticmethod
    def _is_link_or_junction(path: Path) -> bool:
        if path.is_symlink():
            return True
        is_junc = getattr(path, "is_junction", None)
        if callable(is_junc) and is_junc():
            return True
        if os.name == "nt":
            try:
                st = os.lstat(path)
                return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            except OSError:
                return False
        return False

    @classmethod
    def _remove_by_name_entry(cls, existing: Path) -> None:
        if cls._is_link_or_junction(existing):
            if os.name == "nt" and not existing.is_symlink():
                os.rmdir(existing)
            else:
                try:
                    existing.unlink()
                except OSError:
                    os.rmdir(existing)
        elif existing.is_file() and existing.name.endswith(".link.json"):
            existing.unlink()
        elif existing.is_dir():
            # Remove any empty directory left over from a failed CreateJunction attempt (os.rmdir never deletes non-empty dirs)
            try:
                os.rmdir(existing)
            except OSError:
                pass

    @classmethod
    def _create_by_name_link(cls, link_path: Path, dev_dir: Path, rel_dir: str, serial: str) -> None:
        rel_target = os.path.relpath(dev_dir, link_path.parent)
        try:
            link_path.symlink_to(rel_target, target_is_directory=True)
            return
        except OSError:
            pass
        if os.name == "nt":
            try:
                import _winapi  # type: ignore[import-not-found]

                _winapi.CreateJunction(str(dev_dir.resolve()), str(link_path))
                return
            except Exception:
                # _winapi.CreateJunction creates dst directory before setting reparse point;
                # remove the empty directory if setting the junction reparse point failed.
                try:
                    if not cls._is_link_or_junction(link_path) and link_path.is_dir():
                        os.rmdir(link_path)
                except OSError:
                    pass
        pointer_path = link_path.parent / f"{link_path.name}.link.json"
        pointer_path.write_text(
            json.dumps({"serial": serial, "target": rel_dir}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def sync_by_name_links_and_index(self) -> None:
        """Keep data/by-name/ symlinks and data/raw/INDEX.md synchronized for easy browsing."""
        self.paths.ensure_dirs()
        devices = self.load()

        # Refresh data/by-name symlinks / Windows junctions / fallback pointers
        for existing in self.paths.by_name_dir.iterdir():
            try:
                self._remove_by_name_entry(existing)
            except OSError:
                pass

        rows: list[str] = [
            "# SysDiagLens 设备归档索引 (自动生成)",
            "",
            "> 原始归档按 `data/raw/<平台>/<序列号>/<快照ID>/` 固定存放；修改备注名不会破坏任何历史路径。",
            "> 设置备注名命令：`./sysdiag-lens device rename <序列号> \"你的备注名\" --note \"说明\"`",
            "",
            "| 平台 | 序列号 | 备注名 (Alias) | 型号 | 地区 | 备注 | 归档目录 | 快照数 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: |",
        ]

        # Discover actual raw device folders
        discovered: dict[str, tuple[str, Path]] = {}
        if self.paths.raw_dir.exists():
            for plat_dir in sorted(self.paths.raw_dir.iterdir()):
                if not plat_dir.is_dir():
                    continue
                for dev_dir in sorted(plat_dir.iterdir()):
                    if dev_dir.is_dir():
                        discovered[dev_dir.name] = (plat_dir.name, dev_dir)

        all_serials = sorted(set(devices.keys()) | set(discovered.keys()))
        for serial in all_serials:
            meta = devices.get(serial, {})
            plat, dev_dir = discovered.get(serial, (meta.get("platform", "unknown"), None))
            snap_count = 0
            rel_dir = "-"
            if dev_dir and dev_dir.exists():
                snap_count = sum(1 for p in dev_dir.iterdir() if p.is_dir())
                rel_dir = dev_dir.relative_to(self.paths.root).as_posix()
                # Write device_info.json inside the serial folder for Finder readability
                info_path = dev_dir / "device_info.json"
                info_path.write_text(
                    json.dumps({"serial": serial, **meta}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                # Create friendly directory link in data/by-name/
                alias = meta.get("alias", "").strip()
                link_label = alias or meta.get("model_name") or meta.get("model_id") or serial
                link_name = self._safe_link_name(f"{link_label}__{serial}")
                link_path = self.paths.by_name_dir / link_name
                self._create_by_name_link(link_path, dev_dir, rel_dir, serial)

            alias_disp = self._esc_md_cell(meta.get("alias") or "") or "_(未设置)_"
            model_disp = self._esc_md_cell(meta.get("model_name") or meta.get("model_id") or "-")
            region_disp = self._esc_md_cell(meta.get("region") or "-")
            note_disp = self._esc_md_cell(meta.get("note") or "-")
            rows.append(
                f"| {plat} | `{serial}` | {alias_disp} | {model_disp} | {region_disp} | {note_disp} | `{rel_dir}` | {snap_count} |"
            )

        (self.paths.raw_dir / "INDEX.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
