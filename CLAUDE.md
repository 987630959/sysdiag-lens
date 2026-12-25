# Claude Code Guide for SysDiagLens

Read and follow [AGENTS.md](AGENTS.md) for the complete end-user usage playbook and developer guidelines.

## Quick Reference
- **End-user analysis (zero setup, Python 3.11+ stdlib only)**:
  - `./sysdiag-lens ingest --analyze` (scans `inbox/`) or `./sysdiag-lens ingest "/path/to/sysdiagnose.tar.gz" --analyze`
  - `./sysdiag-lens devices` | `./sysdiag-lens components` | `./sysdiag-lens accessories` | `./sysdiag-lens fleet`
- **Development checks**:
  - `python3 -m unittest discover -s tests -v`
  - `python3 scripts/generate_demo.py`
- **Privacy**: Never commit or upload `data/`, `reports/`, `config/devices.local.json`, raw `sysdiagnose`/`*.ips` files, or real serial numbers.
