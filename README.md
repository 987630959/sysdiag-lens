# SysDiagLens (`sysdiag-lens`)

> **本地离线、零依赖的 `sysdiagnose` 系统诊断、硬件 BOM 供应商透视与长期趋势分析工具**（支持 iPhone / iPad / Mac / Apple Watch 及日志关联配件）  
> Local, zero-dependency `sysdiagnose` & `.ips` analyzer, hardware BOM supplier inspector, battery/powerlog analyzer & offline interactive HTML dashboard for iOS, iPadOS, macOS & watchOS devices.

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Dependencies: None](https://img.shields.io/badge/Dependencies-Stdlib%20Only-16a34a)](#快速开始)
[![AI Agent Ready](https://img.shields.io/badge/AI%20Agent-AGENTS.md%20%7C%20CLAUDE.md-7c3aed)](#小白用户最省心用法交给你的-ai-助手)
[![Privacy: 100% Local](https://img.shields.io/badge/Privacy-100%25%20Offline%20Local-0071e3)](#隐私与安全承诺)
[![License: MIT](https://img.shields.io/badge/License-MIT-0ea5e9)](LICENSE)

---

## 为什么做 SysDiagLens？

日常想查看设备的真实硬件供应商（屏幕是三星 `G9N` 还是 LG `GH3`？内存是三星/海力士还是美光？闪存是铠侠 TLC 还是 QLC、有没有新增坏块？）、追踪跨年的电池容量与内阻衰减曲线，或者排查异常耗电与杀后台时，传统方案往往需要安装闭源付费软件、或在多个零散快捷指令之间来回切换。

**SysDiagLens** 直接解析你从自己设备导出的标准 `sysdiagnose` 压缩包（及日常 `.ips` 日志），**100% 本地离线运行、零第三方依赖、不上传任何数据**，一键输出 **Markdown 诊断报告**、**单文件离线交互式 HTML 仪表盘** 以及可长期沉淀跨设备趋势的 **SQLite 数仓**。

> 🎨 **在线示例看板（纯虚拟脱敏数据）**：仓库 `docs/index.html` 内置完整可交互示例（开启 GitHub Pages 后即可访问 https://987630959.github.io/sysdiag-lens/ ，也可本地直接双击 `docs/index.html` 体验）。

---

## 小白用户最省心用法：交给你的 AI 助手

不会敲命令行也没关系！本项目内置了完整的 [AGENTS.md](AGENTS.md) 与 [CLAUDE.md](CLAUDE.md) 通用操作手册，**开箱支持 Antigravity、Claude Code、Codex、Cursor、WorkBuddy 等主流 AI 编程/桌面助手**。

下载或克隆仓库后，用你的 AI 助手打开项目目录，直接说人话即可：
- 「**教我怎么从 iPhone 导出诊断日志**」→ AI 会一步步带你操作。
- 「**帮我分析一下桌面刚传过来的 `sysdiagnose_xxx.tar.gz`**」→ AI 会自动归档、分析、用通俗大白话总结你的屏幕/内存/闪存供应商、电池真实寿命与耗电大户，并打开可视化看板。
- 「**帮我把这台手机备注成“主力机”，再看看关联的耳机和手表状态**」→ AI 自动完成命令与汇报。

---

## 核心特性

### 1. 全维度硬件 BOM 与供应商识别（渐进式披露对比）
- **屏幕面板**：精确提取 `raw-panel-serial-number` / FDR `drp#` 前缀（Samsung `G9N`/`G9Q`/`G9P`、LG `GVC`/`GH3`、BOE `J5V` 等）并核验出厂 FDR 封存一致性。
- **运行内存 (DRAM)**：直接读取 `IODeviceTree` (`chosen`) 中的 `dram-vendor`、`dram-vendor-id` (JEDEC ID：`0x01` 三星 / `0x06` SK 海力士 / `0xFF` 美光)、`dram-type` 与精确物理容量。
- **闪存存储 (NAND / SSD)**：直接解析 `IOService` (`Controller Characteristics`) 中的底层颗粒厂商（`0x98` 铠侠/原东芝、`0xAD` 海力士、`0x45` 西数/闪迪、`0xEC` 三星）、`3-bit TLC / 4-bit QLC` 类型、通道与 Die 数，并结合 `ASPSnapshots` 实测**新增坏块数与寿命磨损 EOL%**。
- **电池 / 摄像头 / 基带 / 无线 / 传感器**：识别电池封装厂（德赛 `F5D` / 欣旺达 `F8Y` / 新普 `C3F`/`DTP` / 华普 `F9G`）、前后各颗摄像头模组厂（LG Innotek / 高伟电子 / 富士康）、基带、无线芯片及 Bosch/TDK 传感器。
- **主流 iPhone (13 ~ 18 系列) 渐进式 BOM 差异面板**：HTML 看板默认展示摘要与「★ 本机命中」高亮，点击任意硬件项展开同配置多供应商工艺差异、特性权衡与理性解读，并支持下拉切换对比其他主流机型；**跨快照若检测到部件序列号变更（如维修换屏/换电池）会自动告警留痕**。

### 2. 电池深度体检与跨年衰减曲线
- 融合 `AppleSmartBattery`、`BatteryHealth.log`、`BatteryBDC/*.csv` 与未加密的 `.EPSQL` / `.PLSQL` 数据库，还原**长达 1–3 年的逐日循环次数、标称容量、实测满充、`Qmax0`、电池内阻 `WeightedRa` 与预计降至 80% 的循环寿命预测**。
- 自动统计近期使用过的全部有线 USB-C PD 与无线 MagSafe 充电器功率分布。

### 3. 耗电大户、温控、存储、稳定性与网络全栈诊断
- **耗电与 App 行为**：解析 `BatteryUISysdiagnose.plist` 与 `.PLSQL`，输出近 24 小时 / 近 10 天 Top 耗电 App（前台/后台时长、CPU/Display/基带/Wi-Fi 子系统拆解）及 Top 流量进程。
- **温控与充电功率**：解析 `BatteryIntelligence_ThermalModel` 温度与充电输入/电池充入功率曲线、口袋过热记录与生命周期最高温度。
- **存储与稳定性**：APFS 各卷占用分布、`CacheDelete` 清理历史、`vm_stat` 内存压力、`jetsam_priority` Top 内存进程、Powerlog Jetsam/Signal/RunningBoard 终止统计与历史崩溃 `.ips` 归类。
- **Wi-Fi 与网络**：解析漫游延迟、乒乓漫游、DNS/重关联恢复次数与频段使用时长。
- **按需系统日志检索**：内置封装 macOS 原生 `/usr/bin/log show --archive`，按需检索 `system_logs.logarchive`，平时不解压占空间。

### 4. 自动发现并归档日志中的配套配件
- 从主机 `sysdiagnose` 中自动识别并持续更新关联的 **AirPods 充电盒/耳机**（型号、序列号、固件与日日志）、**已配对 Apple Watch**（型号、硬件代号、watchOS Build）、**各功率充电器** 与 **MagSafe / MFi 配件**。

### 5. 多设备按序列号归档 + 备注名便捷查找
- 原始数据按 `data/raw/<平台>/<序列号>/<快照ID>/` 固定只读归档，SHA-256 自动去重；
- 通过 `./sysdiag-lens device rename <序列号> "备注名"` 维护本机备注映射（`config/devices.local.json`），自动在 `data/by-name/` 同步友好软链接与 `data/raw/INDEX.md`，改名绝不破坏历史路径。

---

## 如何导出设备诊断日志（文字步骤）

### iPhone / iPad 导出完整 `sysdiagnose`（推荐，数据最全）
1. **触发抓取**：同时按住 **音量加 + 音量减 + 侧边电源键** 约 1–1.5 秒后松开（会感受到一次轻微震动，表示系统已开始后台打包）。
2. **等待生成**：保持设备正常亮屏或待机等待约 **2–5 分钟**，让系统完成压缩。
3. **找到文件**：打开 **设置 → 隐私与安全性 → 分析与改进 → 分析数据**。
4. **导出到电脑**：在列表顶部找到最新生成的 `sysdiagnose_YYYY.MM.DD_...tar.gz` 文件，点开后点击右上角 **分享**，通过 **隔空投送 (AirDrop)** 发送到 Mac（Windows 用户可通过数据线、iCloud 云盘或文件传输工具传到电脑），放入本项目的 `inbox/` 目录即可。

### iPhone / iPad 导出日常轻量 `.ips` 日志（可选，仅日常追踪电池/崩溃）
1. 打开 **设置 → 隐私与安全性 → 分析与改进 → 分析数据**。
2. 找到最新的 `Analytics-YYYY-MM-DD-....ips.ca.synced` 或某个 App 崩溃 `.ips` 文件，发送到电脑并放入 `inbox/`。

### Mac 导出 `sysdiagnose`
1. **快捷键方式**：同时按下 **`Command + Option + Control + Shift + .`（句点键）**，屏幕闪烁一次后等待 2–5 分钟，Finder 会自动弹出 `/private/var/tmp/` 目录并选中生成的 `sysdiagnose_*.tar.gz`。
2. **终端方式**：在终端执行 `sudo sysdiagnose -f ~/Desktop`（按提示输入开机密码并回车确认），完成后将桌面生成的 `.tar.gz` 移入 `inbox/`。

### Apple Watch 导出 `sysdiagnose`
1. 同时按住 Apple Watch 的 **数码表冠 + 侧边按钮** 约 1–1.5 秒松开；或直接触发已配对 iPhone 的 `sysdiagnose`（通常会自动附带已配对手表的配置与协同日志）。
2. 等待约 5–10 分钟后，在已配对 iPhone 的 **设置 → 隐私与安全性 → 分析与改进 → 分析数据** 中找到对应的 Watch `sysdiagnose_*.tar.gz` 并发送到电脑。

---

## 快速开始（命令行）

需要 **Python 3.11+**（零第三方依赖，无需 `pip install` 任何第三方包）：

#### 方式 A：克隆仓库零安装直接运行（推荐，方便 AI 助手协作与本地管理）

```bash
git clone https://github.com/987630959/sysdiag-lens.git
cd sysdiag-lens
```

- **macOS / Linux（终端）**：
  ```bash
  # 1) 将导出的 sysdiagnose_*.tar.gz 或 .ips 放入 inbox/ 后一键归档并分析
  ./sysdiag-lens ingest --analyze

  # 2) 或直接指定文件路径归档并分析（加 --copy 可保留原文件不移动）
  ./sysdiag-lens ingest "/path/to/sysdiagnose_xxx.tar.gz" --copy --analyze
  ```

- **Windows（PowerShell / CMD）**（在命令前加 `python` 即可直接运行）：
  ```powershell
  # 1) 将导出的 sysdiagnose_*.tar.gz 或 .ips 放入 inbox\ 后一键归档并分析
  python sysdiag-lens ingest --analyze

  # 2) 或直接指定文件路径归档并分析（加 --copy 可保留原文件不移动）
  python sysdiag-lens ingest "C:\Users\你的用户名\Downloads\sysdiagnose_xxx.tar.gz" --copy --analyze
  ```

#### 方式 B（可选）：通过 `pipx` / `pip` 全局安装命令行工具
安装后在 macOS / Linux / Windows 下均可直接运行 `sysdiag-lens`（默认工作目录位于 `~/.sysdiag-lens`）：

```bash
pipx install git+https://github.com/987630959/sysdiag-lens.git
sysdiag-lens ingest "/path/to/sysdiagnose_xxx.tar.gz" --copy --analyze
```

分析完成后，在 `reports/snapshots/<序列号>/<快照ID>/` 下会生成：
- `dashboard.html` — 单文件离线交互式 HTML 仪表盘（直接双击用浏览器打开，右上角内置**一键「序列号打码（截图分享）」**视觉遮盖开关）
- `report.md` — 结构化 Markdown 深度诊断报告
- `analysis.json` — 标准化 JSON 数据（便于二次开发或接入 Web 前端）

同时自动更新单设备历史趋势 `reports/trends/<序列号>/` 与多设备总览 `reports/fleet/fleet_dashboard.html`。

### 常用命令速查

> 💡 **Windows 用户提示**：在 PowerShell 或 CMD 中未全局安装时，只需把下方命令开头的 `./sysdiag-lens` 替换为 **`python sysdiag-lens`** 即可（例如 `python sysdiag-lens devices`）。

```bash
# 为设备序列号设置便于查找的备注名（后续各子命令均支持直接传序列号或备注名！）
./sysdiag-lens device rename <序列号> "主力 iPhone" --note "国行 256G"

# 查看全部纳管设备 / 硬件供应链 BOM / 日志发现的配套配件
./sysdiag-lens devices
./sysdiag-lens components [序列号或备注名]
./sysdiag-lens accessories [序列号或备注名]

# 重跑分析 / 查看单设备跨期趋势 / 对比系统升级前后两次快照 / 更新多设备总览
./sysdiag-lens analyze --all
./sysdiag-lens trend <序列号或备注名>
./sysdiag-lens compare <快照A> <快照B>
./sysdiag-lens fleet

# 按需解压 system_logs.logarchive 并调用 macOS 原生 log show 深度排障（仅 macOS 支持）
./sysdiag-lens logs <序列号、备注名或快照ID> --preset thermal --last 2h

# 清空 data/extracted/ 临时解压缓存释放硬盘空间（不影响原始包与已入库数据）
./sysdiag-lens clean
```

---

## 目录结构

```text
sysdiag-lens/
├── sysdiag-lens                   # 零安装 CLI 入口脚本
├── AGENTS.md                      # 通用 AI 助手使用与开发手册（Antigravity / Codex / Cursor / WorkBuddy）
├── CLAUDE.md                      # Claude Code 自动引导入口（指向 AGENTS.md）
├── SECURITY.md                    # 隐私与安全策略说明
├── config/
│   ├── models.json                # 设备、芯片、地区、配件型号字典
│   ├── suppliers.json             # 零部件供应商代码、JEDEC ID 与社区参考知识库
│   ├── bom_catalog.json           # 主流 iPhone (13~18) 同配置多供应商 BOM 对比档案
│   ├── devices.example.json       # 设备备注模板
│   └── devices.local.json         # 本机真实设备备注映射（已被 .gitignore 忽略）
├── docs/
│   └── index.html                 # 100% 虚构脱敏数据的交互式 Demo 看板（支持 GitHub Pages）
├── inbox/                         # 投递箱：新导出的日志丢这里（内容已被 .gitignore 忽略）
├── data/                          # 个人原始数据、按需缓存与 SQLite 数仓（整体 .gitignore）
│   ├── raw/<平台>/<序列号>/<快照ID>/
│   ├── by-name/                   # 按备注名自动生成的便捷软链接
│   ├── extracted/                 # 按需临时解压缓存（可随时 clean）
│   └── warehouse/sysdiag_lens.sqlite
├── reports/                       # 生成的个人诊断报告（整体 .gitignore）
├── src/sysdiag_lens/              # 模块化源码（含 pip/pipx 打包内置字典兜底 builtin_config）
├── scripts/generate_demo.py       # 脱敏 Demo 看板生成与知识库同步校验脚本
└── tests/                         # 单元测试（`python3 -m unittest discover -s tests -v`）
```

---

## 隐私与安全承诺（及重要使用边界）

- **工具本体 100% 本地离线运行**：`sysdiag-lens` 不包含任何联网请求或遥测上报逻辑，HTML 仪表盘所有图表与交互脚本均内嵌于单文件，断网可开。
- **⚠️「序列号打码」仅遮盖页面显示层，不修改源文件**：HTML 看板顶部的 `🔓 序列号打码 (截图分享)` 按钮**仅在浏览器显示层将整机、主板、闪存与配件序列号替换为掩码以便截图分享**，HTML 源码内的内嵌 JSON（`window.__REPORT_DATA__`）、DOM `data-raw` 属性以及同目录下的 `report.md` / `analysis.json` 仍保留完整原始序列号。**公开晒图时请仅分享截图，切勿直接将 `.html`、`.md` 或 `.json` 报告原文件发送给他人或上传至公开平台。**
- **⚠️ 交给云端 AI 助手解读时的隐私外传提示**：如果你使用云端 AI 编程/桌面助手（如 Antigravity、Claude Code、Codex、Cursor、WorkBuddy 等）读取 `inbox/`、`data/` 或 `reports/` 中的真实诊断日志与报告，**相关文件内容（包括设备序列号、应用耗电/使用列表、网络接口信息等）会随对话上下文外传至你所使用的云端 AI 服务商服务器**，受该 AI 服务商的隐私条款约束。若需严格杜绝数据上云，请直接在本地终端运行 `./sysdiag-lens` 命令查看离线看板，或仅配合纯本地离线大模型使用。
- **纵深 `.gitignore` 防护**：仓库 `.gitignore` 不仅忽略了 `inbox/`、`data/`、`reports/`、`config/devices.local.json`、`local-*.md`，还全局拦截了任意路径下的 `sysdiagnose_*`、`*.tar.gz`、`*.ips*`、`*.PLSQL`、`*.EPSQL`、`*.logarchive/`、`*.sqlite*` 等文件，防止个人隐私日志被误提交。详见 [SECURITY.md](SECURITY.md)。

---

## 免责、公开来源与商标声明

- **非官方独立声明与商标归属**：**SysDiagLens** 为独立第三方开源项目，**与 Apple Inc. 及其任何关联公司无任何官方隶属、授权、认证、背书或合作关系**。文档、代码及报告模板中提及的 **Apple、iPhone、iPad、Mac、MacBook、MacBook Air、MacBook Pro、Mac mini、Mac Studio、iMac、Apple Watch、Apple Vision Pro、AirPods、Apple Pencil、Apple TV、HomePod、MagSafe、iOS、iPadOS、macOS、watchOS、visionOS、ProMotion、True Tone、Face ID、Touch ID、AirDrop、iCloud、Finder、Safari** 等均为 Apple Inc. 在美国及其他国家或地区的商标或注册商标；其余提及的第三方企业、芯片与零部件品牌名称（如 Samsung、LG、BOE、SK Hynix、Micron、Kioxia、Toshiba、Western Digital、SanDisk、YMTC、Qualcomm、Snapdragon、Broadcom、Intel、Sony、Bosch、TDK、ATL、CosMX、Sunwoda、Desay、Simplo、Huapu、LG Innotek、Cowell、Foxconn、Sharp 等）均归各自权利人所有，仅用于客观描述兼容设备型号与公开硬件标识。
- **只读合规解析**：本工具仅对用户自主从本人合法持有设备导出的标准系统诊断文件进行本地只读解析，不涉及任何越狱、逆向解密、固件篡改或绕过系统安全机制的操作。
- **公开知识库来源与中立性说明**：`config/models.json`、`config/suppliers.json` 与 `config/bom_catalog.json` 中的映射关系与技术特性说明，全部整理自 **JEDEC 公开标准规范（JEP106）、公开发布的第三方硬件拆解报告及开源社区用户公开分享的统计样本**，不包含任何未公开或受保密协议（NDA）保护的内部资料。梯队标签与评分仅反映社区讨论关注度及自检参考，**不构成任何官方检测结论、产品质量优劣定性或售后退换货依据**；所有通过出厂校准与原厂校验的零部件均符合整机厂商质量标准。
- **权利人勘误与移除渠道（Notice & Takedown）**：若任何商标或内容权利人认为本项目知识库或文档中的某一条目存在事实偏差、表述不当或不便展示，欢迎通过 [GitHub Issues](https://github.com/987630959/sysdiag-lens/issues) 或私密的 [GitHub Private Security Advisory](https://github.com/987630959/sysdiag-lens/security/advisories/new) 联系维护者，我们核实后将第一时间予以更正或移除。

---

## 许可证

本项目基于 [MIT License](LICENSE) 开源。欢迎查看 [CONTRIBUTING.md](CONTRIBUTING.md) 一起完善更多机型与供应商数据！
