# Contributing to SysDiagLens

欢迎提交 Issue 与 Pull Request！本项目特别鼓励社区协作完善 Apple 全家桶型号、供应商前缀与跨系统版本解析规则。

## 最受欢迎的贡献方向

1. **补充型号字典** (`config/models.json`)：新增 iPhone / iPad / Mac / Apple Watch / AirPods / Apple Pencil 型号、SoC 与销售地区码。
2. **补充供应商代码与分级** (`config/suppliers.json`)：补充新批次屏幕、电池、摄像头模组、DRAM、NAND JEDEC ID 或供应商前缀（请尽量附公开拆解或权威来源说明）。
3. **补充机型 BOM 对比档案** (`config/bom_catalog.json`)：补充更多 iPhone / iPad / MacBook 机型的同配置多供应商差异说明。
4. **适配新系统/新平台解析器** (`src/sysdiag_lens/parsers/`)：例如 macOS `pmset`/`system_profiler`/SSD SMART、iPadOS/watchOS 专属指标。

## 隐私规范（非常重要！）

- **绝对不要**在代码、测试用例、Issue 或 PR 中提交任何真实的 `sysdiagnose` 压缩包、`.ips` 原始日志、设备序列号、IMEI、MAC 地址或真实个人应用使用记录。
- 编写单元测试时，请统一使用明显的虚拟占位序列号（例如 `TESTSN0001`、`G9N00000000000TEST`）。

## 本地开发与测试

```bash
# 运行全部单元测试（零第三方依赖，Python 3.11+ 直接运行）
python3 -m unittest discover -s tests -v

# 同步打包内置知识库并更新脱敏 Demo 页面（修改 config/*.json 或 html_dashboard.py 后必跑）
python3 scripts/generate_demo.py
python3 scripts/generate_demo.py --check
```
