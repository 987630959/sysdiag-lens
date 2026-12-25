# Security & Privacy Policy (安全与隐私策略)

## 1. 100% Offline Runtime & Important Privacy Boundaries (本地离线设计与关键隐私边界)

**SysDiagLens** (`sysdiag-lens`) runs 100% locally using the Python 3.11+ standard library:
- **Zero telemetry / zero network requests**: The `sysdiag-lens` CLI itself makes no outbound network requests; diagnostic archives, SQLite databases, and generated HTML/Markdown/JSON reports stay on your local disk unless you move or share them.
- **Self-contained offline HTML**: All generated dashboards embed CSS, SVG charts, and JavaScript inline with zero external CDN dependencies.

### ⚠️ Important Boundary 1: Screenshot Redaction Is Visual-Only (`序列号打码` 仅限显示层，不修改源码)
- Both single-device (`dashboard.html`) and fleet (`fleet_dashboard.html`) dashboards provide a `🔓 序列号打码 (截图分享)` toggle in the top bar.
- **This toggle only masks visible DOM text for taking screenshots.** It **does NOT remove or encrypt** raw serial numbers stored inside the HTML source code (`window.__REPORT_DATA__` and `data-raw` attributes), nor does it redact `report.md` or `analysis.json`.
- **Do NOT share raw `.html`, `.md`, or `.json` report files publicly** or send them to untrusted third parties—only share screenshots taken while redaction mode is enabled.

### ⚠️ Important Boundary 2: Cloud AI Assistants Transmit Context Externally (使用云端 AI 助手会外传隐私数据)
- Although `sysdiag-lens` itself is 100% offline, **if you instruct a cloud-backed AI assistant or IDE agent** (such as Antigravity, Claude Code, Codex, Cursor, WorkBuddy, or web chat LLMs) **to read files inside `inbox/`, `data/`, or `reports/`**, the text read by that assistant—including device/component serial numbers, installed app names, power usage logs, and accessory metadata—**will be transmitted to that AI provider's cloud servers** according to their privacy policy.
- If you require strict air-gapped privacy, run `./sysdiag-lens` directly in your local terminal without a cloud AI agent, or pair it exclusively with a local offline LLM.

---

## 2. Protecting Your Personal Data in Issues & PRs (提交 Issue 时的隐私保护提醒)

`sysdiagnose` archives and `.ips` logs exported from your personal devices contain sensitive identifiers (device serial numbers, MLB/component serials, UDIDs, Wi-Fi MAC/SSID logs, and app usage history).

- **NEVER** attach raw `sysdiagnose_*.tar.gz` archives, `.PLSQL` / `.EPSQL` databases, `dashboard.html` / `report.md` / `analysis.json` files, or unredacted `.ips` files to public GitHub Issues or Pull Requests.
- When reporting a missing hardware supplier code, **only paste the 3-character prefix** (e.g., `G9N`, `F5D`) or JEDEC ID (e.g., `0x98`), and replace remaining serial characters with `0` or `*` (e.g., `G9N00000000000TEST`).

---

## 3. Rights-Holder Correction & Takedown Requests (权利人勘误与移除联系渠道)

All model identifiers and supplier code mappings in `config/*.json` are compiled from public standards (e.g., JEDEC JEP106), published hardware teardowns, and community-contributed public samples. If you are a trademark or content rights holder and wish to request a factual correction or removal of any entry, please open an issue or submit a private request via **[GitHub Private Vulnerability / Advisory Reporting](https://github.com/987630959/sysdiag-lens/security/advisories/new)**.

---

## 4. Reporting a Security Vulnerability (报告安全漏洞)

Because users may occasionally analyze diagnostic archives shared by friends, customers, or team members, we treat the following issues as security vulnerabilities:
- Archive extraction path traversal (TarSlip) or resource exhaustion
- Cross-site scripting (XSS) in generated HTML dashboards from untrusted log strings
- Command or SQL injection when querying diagnostic files

If you discover a security vulnerability, **please do not open a public issue**. Instead, report it privately via **[GitHub Private Vulnerability Reporting](https://github.com/987630959/sysdiag-lens/security/advisories/new)**. We will acknowledge receipt and release a fix promptly.
