# SysDiagLens — AI Agent Usage & Development Guide

This repository (`sysdiag-lens`) is a **100% local, offline, zero-dependency (Python 3.11+ standard library)** diagnostic analyzer for `sysdiagnose` archives and `.ips` analytics/crash logs exported from iPhone, iPad, Mac, and Apple Watch devices (plus paired accessories such as AirPods and Apple Watch discovered in logs).

This guide serves **two audiences** seamlessly:
1. **End-User / Beginner Mode**: Helping any user (including non-technical users) export logs, run analysis, and understand their device health & hardware BOM in plain language.
2. **Developer / Contributor Mode**: Maintaining, extending, testing, and releasing this open-source project cleanly.

---

## Part 1 — Helping End Users & Beginners (Usage Playbook)

When the user asks to analyze their device, check hardware suppliers ("屏幕/内存/闪存/电池是什么牌子"), diagnose battery drain/overheating/storage, or doesn't know how to start:

### 1.1 Quick Environment Check
- Requires **Python 3.11+** only — no `pip install` or virtual environment needed.
- Always invoke the project launcher `./sysdiag-lens` from the repository root (or `PYTHONPATH=src python3 -m sysdiag_lens`).

### 1.2 Guiding Beginners to Export Logs (Text Steps)
If the user does not have a diagnostic file yet, give clear step-by-step instructions matching their device:
- **iPhone / iPad (`sysdiagnose`, recommended)**:
  1. Press and hold **Volume Up + Volume Down + Side/Power button** together for ~1–1.5 seconds, then release (you will feel a short vibration).
  2. Wait **2–5 minutes** for iOS/iPadOS to finish compressing the archive.
  3. Open **Settings → Privacy & Security → Analytics & Improvements → Analytics Data**.
  4. Find the newest `sysdiagnose_YYYY.MM.DD_...tar.gz` at the top, open it, tap **Share**, and **AirDrop** it to your Mac (or copy it into this repo's `inbox/` folder).
- **iPhone / iPad lightweight daily `.ips`**: In the same **Analytics Data** list, share `Analytics-YYYY-MM-DD-*.ips.ca.synced` or crash `.ips` files into `inbox/`.
- **Mac (`sysdiagnose`)**: Press **`Command + Option + Control + Shift + .`** (wait 2–5 min; Finder opens `/private/var/tmp/`), or run `sudo sysdiagnose -f ~/Desktop`, then pass the `.tar.gz` path or drop it into `inbox/`.
- **Apple Watch (`sysdiagnose`)**: Press and hold **Digital Crown + Side Button** for 1–1.5 seconds, wait 5–10 min, then export the Watch archive from the paired iPhone's **Analytics Data** list (note: an iPhone `sysdiagnose` also automatically reveals paired Watch & AirPods metadata).

### 1.3 User Intent → Command Mapping

| What the user wants | Command to run |
| :--- | :--- |
| Analyze files dropped into `inbox/` | `./sysdiag-lens ingest --analyze` |
| Analyze a specific file (Desktop / Downloads / anywhere) | `./sysdiag-lens ingest "/path/to/sysdiagnose_xxx.tar.gz" --analyze` (add `--copy` if the user wants to keep the original file in place) |
| Import a standalone `.ips` without serial inside | `./sysdiag-lens ingest "/path/to/file.ips" --serial <SERIAL> --platform iphone --analyze` |
| Set a friendly remark name (备注名) for a device | `./sysdiag-lens device rename <SERIAL> "Friendly Name" --note "Optional note"` |
| List all archived devices | `./sysdiag-lens devices` |
| View hardware BOM & supplier ratings | `./sysdiag-lens components [SERIAL]` |
| View paired accessories (AirPods, Watch, Chargers, MagSafe) | `./sysdiag-lens accessories [SERIAL]` |
| Re-run analysis on latest or all archived snapshots | `./sysdiag-lens analyze` or `./sysdiag-lens analyze --all` |
| Generate single-device longitudinal trend report | `./sysdiag-lens trend <SERIAL>` |
| Compare two snapshots (e.g., before vs. after OS update) | `./sysdiag-lens compare <SNAPSHOT_A> <SNAPSHOT_B>` |
| Update multi-device fleet overview | `./sysdiag-lens fleet` |
| On-demand macOS Unified Log search (`log show`) | `./sysdiag-lens logs <SERIAL_OR_SNAPSHOT> --preset thermal --last 2h` |
| Free temporary extracted cache (`data/extracted/`) | `./sysdiag-lens clean` |

### 1.4 Presenting Results to Beginners
After running `ingest --analyze` or `analyze`:
1. Read the generated `reports/snapshots/<SERIAL>/<SNAPSHOT_ID>/report.md` (or `analysis.json`).
2. Summarize clearly in plain, friendly language:
   - **Overall Health Score** & top warnings (e.g., low free storage, peak temperatures, high daily cycle rate).
   - **Hardware BOM Supplier Lottery**: Display panel (`G9N`/`GVC`/`GH3`...), DRAM (`Samsung`/`SK Hynix`/`Micron`), NAND flash (`Kioxia`/`SK Hynix`/`WD`/`Samsung`, TLC vs QLC, grown bad blocks, EOL%), Battery pack (`Desay`/`Sunwoda`/`Simplo`/`Huapu`), Camera modules, Wireless/Baseband — always remind beginners objectively that all genuine parts pass factory calibration and usage habits matter far more than battery/RAM/NAND brand.
   - **Battery Real Health**: iOS % vs. real nominal capacity (`mAh`), cycle count, `WeightedRa` internal resistance, and projected cycle life to 80%.
   - **Top Power-Hungry Apps** & **Discovered Paired Accessories**.
3. Give the user a direct clickable path to the offline interactive HTML dashboard (`reports/snapshots/<SERIAL>/<SNAPSHOT_ID>/dashboard.html`) and fleet dashboard (`reports/fleet/fleet_dashboard.html`). On macOS, you may offer to open it in their browser if they ask.

### 1.5 Non-Negotiable Privacy Rules (End-User & Dev)
- **Never** upload, post, or exfiltrate user `sysdiagnose` archives, `.ips` logs, reports, SQLite databases, serial numbers, IMEIs, or MAC addresses.
- **Never** `git add -f` anything inside `inbox/` (except `.gitkeep`), `data/`, `reports/`, or `config/devices.local.json`.
- Remember: archives are canonically stored by serial number under `data/raw/<platform>/<SERIAL>/<SNAPSHOT_ID>/`, while friendly aliases live in `config/devices.local.json` and symlinks in `data/by-name/`.

---

## Part 2 — Developer & Contributor Rules

### 2.1 Architecture & Design Principles
- **Zero third-party dependencies**: Keep core runtime 100% Python 3.11+ standard library (`sqlite3`, `plistlib`, `tarfile`, `json`, `csv`, `argparse`, `dataclasses`, `unittest`).
- **Offline single-file HTML dashboards**: `src/sysdiag_lens/reporting/html_dashboard.py` must remain 100% self-contained with zero external CDN scripts/fonts. Always escape `</` as `<\/` when embedding JSON in `<script>`.
- **Schema-adaptive parsers**: Apple changes `.PLSQL` / `.EPSQL` table names and columns across OS versions and platforms. Always inspect `sqlite_master` and `PRAGMA table_info` dynamically and degrade gracefully when optional files/tables are missing.
- **Data-driven knowledge bases**: Keep hardware models (`config/models.json`), supplier prefixes & JEDEC IDs (`config/suppliers.json`), and model BOM comparison matrices (`config/bom_catalog.json`) strictly declarative JSON. Never fabricate unknown supplier codes — report raw codes honestly as `Unknown`.
- **Trademark neutrality**: Refer to the project as **SysDiagLens** (`sysdiag-lens` / `sysdiag_lens`). Do not use Apple trademarks or the Unicode `U+F8FF` logo glyph as the project's brand name or logo.

### 2.2 Codebase Map
- `sysdiag-lens` — Zero-install CLI executable wrapper.
- `src/sysdiag_lens/cli.py` — Command-line entrypoint.
- `src/sysdiag_lens/models.py` — Core dataclasses (`DeviceIdentity`, `SnapshotMeta`, `ComponentInfo`, `AccessoryInfo`, `Finding`, `AnalysisResult`).
- `src/sysdiag_lens/config_loader.py` — Loads JSON knowledge bases, BOM matching, and local alias registry.
- `src/sysdiag_lens/ingest/` — `archive_reader.py` (lazy selective extraction), `detector.py` (fast metadata & serial detection), `importer.py` (SHA-256 deduplicated archival).
- `src/sysdiag_lens/parsers/` — Independent telemetry parsers (`hardware`, `battery`, `power_apps`, `thermal`, `storage`, `stability`, `network`, `accessories`, `unified_log`).
- `src/sysdiag_lens/analyzers/` — `rules.py` (scoring & findings) and `engine.py` (pipeline orchestration).
- `src/sysdiag_lens/store/warehouse.py` — SQLite warehouse (`data/warehouse/sysdiag_lens.sqlite`) storing devices, snapshots, components (with replacement change detection), accessories, longitudinal daily battery history, and findings.
- `src/sysdiag_lens/reporting/` — `markdown.py` and `html_dashboard.py`.
- `scripts/generate_demo.py` — Regenerates `docs/index.html` using 100% synthetic demo data for GitHub Pages.

### 2.3 Required Checks Before Commit / PR
1. Run all unit tests:
   ```bash
   python3 -m unittest discover -s tests -v
   ```
2. If you touched `html_dashboard.py`, `rules.py`, or `config/*.json`, regenerate and verify the synthetic demo page:
   ```bash
   python3 scripts/generate_demo.py
   ```
   (Validate embedded JavaScript syntax with `node --check` if Node.js is available.)
3. **Synthetic test data only**: Never place real device serials, IMEIs, MAC addresses, or real personal app logs in `tests/`, `scripts/`, `docs/`, or comments. Use unmistakable placeholders like `TESTSN0001` or `DEMO00000001`.
