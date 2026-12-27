"""Self-contained, 100% offline interactive HTML dashboard generator (SVG charts + tabs + theme toggle)."""
from __future__ import annotations

import html
import json
from typing import Any

from sysdiag_lens.models import AnalysisResult


def _safe_json_for_script(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")


SNAPSHOT_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>__TITLE__</title>
<style>
  :root {
    --bg: #f5f5f7;
    --card: #ffffff;
    --card-alt: #fbfbfd;
    --text: #1d1d1f;
    --muted: #6e6e73;
    --border: rgba(0, 0, 0, 0.08);
    --accent: #0071e3;
    --accent-soft: rgba(0, 113, 227, 0.1);
    --good: #16a34a;
    --good-bg: rgba(22, 163, 74, 0.12);
    --warn: #d97706;
    --warn-bg: rgba(217, 119, 6, 0.12);
    --crit: #dc2626;
    --crit-bg: rgba(220, 38, 38, 0.12);
    --info: #2563eb;
    --info-bg: rgba(37, 99, 235, 0.10);
    --tier-s: #7c3aed;
    --tier-s-bg: rgba(124, 58, 237, 0.14);
    --shadow: 0 2px 14px rgba(0, 0, 0, 0.04);
    --radius: 16px;
  }
  [data-theme="dark"] {
    --bg: #0d0d0f;
    --card: #18181c;
    --card-alt: #202026;
    --text: #f5f5f7;
    --muted: #a1a1a6;
    --border: rgba(255, 255, 255, 0.10);
    --accent: #2997ff;
    --accent-soft: rgba(41, 151, 255, 0.16);
    --good: #34d399;
    --good-bg: rgba(52, 211, 153, 0.15);
    --warn: #fbbf24;
    --warn-bg: rgba(251, 191, 36, 0.16);
    --crit: #f87171;
    --crit-bg: rgba(248, 113, 113, 0.18);
    --info: #60a5fa;
    --info-bg: rgba(96, 165, 250, 0.15);
    --tier-s: #c084fc;
    --tier-s-bg: rgba(192, 132, 252, 0.18);
    --shadow: 0 4px 20px rgba(0, 0, 0, 0.35);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Helvetica Neue", sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }
  .topbar {
    position: sticky;
    top: 0;
    z-index: 50;
    backdrop-filter: blur(18px);
    -webkit-backdrop-filter: blur(18px);
    background: color-mix(in srgb, var(--card) 82%, transparent);
    border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 1280px;
    margin: 0 auto;
    padding: 14px 24px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-badge {
    width: 38px; height: 38px; border-radius: 11px;
    background: linear-gradient(135deg, #0071e3, #5e5ce6);
    color: #fff; font-weight: 700; display: grid; place-items: center; font-size: 18px;
  }
  .brand h1 { margin: 0; font-size: 18px; font-weight: 700; letter-spacing: -0.02em; }
  .brand .sub { font-size: 12px; color: var(--muted); }
  .controls { display: flex; align-items: center; gap: 8px; }
  .btn {
    border: 1px solid var(--border); background: var(--card); color: var(--text);
    padding: 7px 12px; border-radius: 10px; font-size: 13px; cursor: pointer;
    transition: all .15s;
  }
  .btn:hover { border-color: var(--accent); color: var(--accent); }
  .btn.active { background: var(--accent); color: #fff; border-color: var(--accent); }

  .tabs {
    max-width: 1280px; margin: 0 auto; padding: 0 24px 10px;
    display: flex; gap: 6px; overflow-x: auto;
  }
  .tab {
    border: none; background: transparent; color: var(--muted);
    padding: 8px 14px; border-radius: 10px; font-size: 13.5px; font-weight: 500;
    cursor: pointer; white-space: nowrap; transition: all .15s;
  }
  .tab:hover { background: var(--accent-soft); color: var(--text); }
  .tab.active { background: var(--accent); color: #fff; }

  .container { max-width: 1280px; margin: 22px auto 60px; padding: 0 24px; }
  .panel { display: none; animation: fadeIn .2s ease; }
  .panel.active { display: block; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }

  .grid { display: grid; gap: 16px; }
  .g-4 { grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }
  .g-3 { grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); }
  .g-2 { grid-template-columns: repeat(auto-fit, minmax(440px, 1fr)); }
  @media (max-width: 640px) { .g-2, .g-3 { grid-template-columns: 1fr; } }

  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 20px;
    box-shadow: var(--shadow);
  }
  .card h2 { margin: 0 0 14px; font-size: 16px; font-weight: 650; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .card h3 { margin: 0 0 10px; font-size: 14px; color: var(--muted); font-weight: 600; }
  .kpi-label { font-size: 12.5px; color: var(--muted); }
  .kpi-val { font-size: 28px; font-weight: 700; letter-spacing: -0.02em; margin: 4px 0 2px; }
  .kpi-sub { font-size: 12px; color: var(--muted); }

  .pill {
    display: inline-block; padding: 2px 9px; border-radius: 999px;
    font-size: 12px; font-weight: 600; vertical-align: middle;
  }
  .pill-good { background: var(--good-bg); color: var(--good); }
  .pill-warning { background: var(--warn-bg); color: var(--warn); }
  .pill-critical { background: var(--crit-bg); color: var(--crit); }
  .pill-info { background: var(--info-bg); color: var(--info); }
  .pill-S { background: var(--tier-s-bg); color: var(--tier-s); }
  .pill-Aplus, .pill-A { background: var(--good-bg); color: var(--good); }
  .pill-Aminus, .pill-Bplus, .pill-B { background: var(--warn-bg); color: var(--warn); }
  .pill-Unknown { background: var(--border); color: var(--muted); }

  .finding {
    border-left: 4px solid var(--info);
    background: var(--card-alt);
    border-radius: 10px;
    padding: 12px 14px;
    margin-bottom: 10px;
  }
  .finding.critical { border-left-color: var(--crit); }
  .finding.warning { border-left-color: var(--warn); }
  .finding.good { border-left-color: var(--good); }
  .finding-title { font-weight: 650; font-size: 14px; display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .finding-detail { font-size: 13px; color: var(--muted); margin-top: 4px; }
  .finding-rec { font-size: 12.5px; color: var(--accent); margin-top: 4px; }

  .score-row { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
  .score-label { width: 92px; font-size: 13px; color: var(--muted); }
  .score-track { flex: 1; height: 9px; background: var(--border); border-radius: 99px; overflow: hidden; }
  .score-fill { height: 100%; border-radius: 99px; transition: width .4s ease; }
  .score-num { width: 36px; text-align: right; font-weight: 650; font-size: 13px; }

  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { padding: 10px 10px; text-align: left; border-bottom: 1px solid var(--border); }
  th { font-size: 12px; color: var(--muted); font-weight: 600; cursor: pointer; user-select: none; white-space: nowrap; }
  th:hover { color: var(--accent); }
  code {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px; background: var(--card-alt); padding: 2px 6px; border-radius: 6px;
    border: 1px solid var(--border);
  }
  .search-input {
    border: 1px solid var(--border); background: var(--card-alt); color: var(--text);
    padding: 7px 12px; border-radius: 10px; font-size: 13px; width: 220px;
  }

  .chart-box { position: relative; width: 100%; min-height: 240px; }
  .chart-tooltip {
    position: absolute; pointer-events: none; background: var(--card);
    border: 1px solid var(--border); border-radius: 10px; padding: 8px 11px;
    font-size: 12px; box-shadow: 0 6px 20px rgba(0,0,0,0.18);
    display: none; z-index: 20; white-space: nowrap;
  }
  .hbar-row { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; font-size: 13px; }
  .hbar-name { width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hbar-track { flex: 1; height: 10px; background: var(--border); border-radius: 99px; overflow: hidden; }
  .hbar-fill { height: 100%; background: linear-gradient(90deg, #0071e3, #5e5ce6); border-radius: 99px; }
  .hbar-val { width: 78px; text-align: right; color: var(--muted); font-size: 12px; }

  .seg-bar { display: flex; height: 22px; border-radius: 10px; overflow: hidden; background: var(--border); margin: 12px 0; }
  .seg-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12.5px; color: var(--muted); }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 5px; }

  .acc-card {
    background: var(--card-alt); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
  }
  .acc-cat { font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--accent); font-weight: 700; }
  .acc-name { font-size: 15px; font-weight: 650; margin: 4px 0 8px; }
  .meta-kv { display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; font-size: 12.5px; color: var(--muted); }
  .meta-kv strong { color: var(--text); font-weight: 500; }
  .mt { margin-top: 16px; }

  /* Progressive-disclosure Model BOM Comparison */
  .bom-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 14px; }
  .bom-select {
    border: 1px solid var(--border); background: var(--card-alt); color: var(--text);
    padding: 7px 12px; border-radius: 10px; font-size: 13px; max-width: 100%;
  }
  .bom-headline {
    background: var(--accent-soft); border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
    border-radius: 12px; padding: 11px 14px; font-size: 13px; margin-bottom: 14px;
    display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; align-items: center;
  }
  .bom-item {
    border: 1px solid var(--border); border-radius: 14px; background: var(--card-alt);
    margin-bottom: 12px; overflow: hidden; transition: border-color .18s, box-shadow .18s;
  }
  .bom-item.open { border-color: color-mix(in srgb, var(--accent) 45%, var(--border)); box-shadow: var(--shadow); background: var(--card); }
  .bom-head {
    width: 100%; border: none; background: transparent; color: var(--text); text-align: left;
    padding: 15px 18px; cursor: pointer; display: flex; justify-content: space-between; align-items: flex-start; gap: 14px;
  }
  .bom-head:hover { background: color-mix(in srgb, var(--accent) 5%, transparent); }
  .bom-title { font-size: 15px; font-weight: 650; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .bom-spec { font-size: 12.5px; color: var(--muted); margin-top: 4px; }
  .bom-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; flex-shrink: 0; }
  .bom-chev {
    display: inline-flex; width: 26px; height: 26px; border-radius: 50%; align-items: center; justify-content: center;
    background: var(--border); font-size: 12px; transition: transform .2s ease; color: var(--muted);
  }
  .bom-item.open .bom-chev { transform: rotate(180deg); background: var(--accent-soft); color: var(--accent); }
  .bom-body { display: none; padding: 0 18px 18px; border-top: 1px solid var(--border); animation: fadeIn .18s ease; }
  .bom-item.open .bom-body { display: block; }
  .bom-intro { font-size: 13px; color: var(--text); margin: 12px 0 6px; }
  .bom-detect-note { font-size: 12px; color: var(--muted); margin-bottom: 12px; }
  .bom-row-hit { background: color-mix(in srgb, var(--accent) 9%, transparent); }
  .bom-hit-tag {
    display: inline-block; margin-top: 4px; padding: 2px 7px; border-radius: 6px;
    background: var(--accent); color: #fff; font-size: 11px; font-weight: 600;
  }
  .bom-advice {
    margin-top: 12px; padding: 10px 13px; border-radius: 10px; font-size: 12.5px;
    background: var(--info-bg); color: var(--text); border-left: 3px solid var(--info);
  }
  details.raw-bom-details {
    margin-top: 16px; border: 1px solid var(--border); border-radius: var(--radius);
    background: var(--card); box-shadow: var(--shadow); overflow: hidden;
  }
  details.raw-bom-details > summary {
    padding: 16px 20px; cursor: pointer; font-weight: 650; font-size: 15px;
    list-style: none; display: flex; align-items: center; justify-content: space-between;
  }
  details.raw-bom-details > summary::-webkit-details-marker { display: none; }
  details.raw-bom-details[open] > summary { border-bottom: 1px solid var(--border); }
  .raw-bom-inner { padding: 16px 20px 20px; }
  .site-footer {
    max-width: 1280px; margin: 0 auto 42px; padding: 18px 24px 0;
    border-top: 1px solid var(--border); color: var(--muted); font-size: 12px; line-height: 1.65;
  }
  .site-footer p { margin: 4px 0; }
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-inner">
    <div class="brand">
      <div class="brand-badge" aria-label="SysDiagLens">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><circle cx="11" cy="11" r="2.6"/><line x1="20" y1="20" x2="16.2" y2="16.2"/></svg>
      </div>
      <div>
        <h1 id="hdrTitle">SysDiagLens 设备诊断仪表盘</h1>
        <div class="sub" id="hdrSub"></div>
      </div>
    </div>
    <div class="controls">
      <button class="btn" id="privacyBtn" onclick="togglePrivacy()">🔓 序列号打码 (截图分享)</button>
      <button class="btn" id="themeBtn" onclick="toggleTheme()">切换深浅色</button>
    </div>
  </div>
  <nav class="tabs" id="tabs">
    <button class="tab active" data-tab="overview">总览与告警</button>
    <button class="tab" data-tab="hardware">硬件与供应商 BOM</button>
    <button class="tab" data-tab="battery">电池深度分析</button>
    <button class="tab" data-tab="power">耗电与 App</button>
    <button class="tab" data-tab="thermal_storage">温控与存储</button>
    <button class="tab" data-tab="stability_net">稳定性与网络</button>
    <button class="tab" data-tab="accessories">配套配件</button>
  </nav>
</header>

<main class="container">
  <section id="panel-overview" class="panel active"></section>
  <section id="panel-hardware" class="panel"></section>
  <section id="panel-battery" class="panel"></section>
  <section id="panel-power" class="panel"></section>
  <section id="panel-thermal_storage" class="panel"></section>
  <section id="panel-stability_net" class="panel"></section>
  <section id="panel-accessories" class="panel"></section>
</main>

<footer class="site-footer">
  <p><strong>免责声明与数据说明：</strong>本报告由独立开源工具 <strong>SysDiagLens</strong> 在本地离线解析生成。所有健康评分、寿命预测及硬件 BOM 信息整理自用户设备导出的诊断日志、JEDEC 公开标准及公开硬件拆解/社区统计资料，仅供技术研究与日常自检参考，不代表任何官方检测结论，亦不构成产品质量评判或退换货依据。注：「序列号打码」开关仅遮盖页面显示层以便截图，HTML 源文件内仍包含完整原始数据，请勿直接公开传播报告原文件。</p>
  <p><strong>商标声明：</strong>SysDiagLens 与 Apple Inc. 及其关联公司无任何官方隶属、授权、背书或合作关系。Apple、iPhone、iPad、Mac、MacBook Air、MacBook Pro、Mac mini、Mac Studio、iMac、Apple Watch、Apple Vision Pro、AirPods、Apple Pencil、MagSafe、iOS、iPadOS、macOS、watchOS、visionOS、ProMotion、True Tone、Face ID、AirDrop、iCloud、Finder 等均为 Apple Inc. 在美国及其他国家或地区的商标或注册商标；其余提及的第三方公司与产品名称均可能为各自权利人的商标。</p>
</footer>

<script>
window.__REPORT_DATA__ = __JSON_DATA__;

const DATA = window.__REPORT_DATA__;
const DEV = DATA.device || {};
const SNAP = DATA.snapshot || {};
const SEC = DATA.sections || {};

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function safeNum(v, fallback = 0) {
  if (v === null || v === undefined || v === '' || typeof v === 'boolean') return fallback;
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}
function fmt(v, suffix='') {
  return (v === null || v === undefined || v === '') ? '-' : `${esc(v)}${esc(suffix)}`;
}
function scoreColor(sc) {
  const n = safeNum(sc, 0);
  return n >= 85 ? 'var(--good)' : n >= 70 ? 'var(--warn)' : 'var(--crit)';
}
const TIER_CLASS_ALLOWLIST = new Set(['S', 'Aplus', 'A', 'Aminus', 'Bplus', 'B', 'Unknown']);
function tierClass(t) {
  const norm = String(t || 'Unknown').replace(/\+/g, 'plus').replace(/-/g, 'minus');
  return 'pill-' + (TIER_CLASS_ALLOWLIST.has(norm) ? norm : 'Unknown');
}
const SEV_CLASS_ALLOWLIST = new Set(['critical', 'warning', 'info', 'good']);
function sevClass(s) {
  const norm = String(s || 'info');
  return SEV_CLASS_ALLOWLIST.has(norm) ? norm : 'info';
}
const PERC_COLOR_ALLOWLIST = new Set(['good', 'warning', 'info', 'critical']);
function percClass(c) {
  const raw = String(c || 'info');
  const norm = raw === 'warn' ? 'warning' : raw;
  return PERC_COLOR_ALLOWLIST.has(norm) ? norm : 'info';
}

let privacyMasked = false;
function toggleTheme() {
  const el = document.documentElement;
  const next = el.dataset.theme === 'dark' ? 'light' : 'dark';
  el.dataset.theme = next;
  try { localStorage.setItem('sysdiag_lens_theme', next); } catch(e) {}
}
(function initPrefs(){
  try {
    const saved = localStorage.getItem('sysdiag_lens_theme');
    if (saved) document.documentElement.dataset.theme = saved;
    privacyMasked = localStorage.getItem('sysdiag_lens_privacy') === '1';
  } catch(e) {}
})();

function maskStr(raw, keepPrefix = 2) {
  const s = String(raw ?? '').trim();
  if (!s || s === '-') return s || '-';
  if (s.length <= keepPrefix) return '•'.repeat(s.length);
  return s.slice(0, keepPrefix) + '•'.repeat(Math.min(10, Math.max(4, s.length - keepPrefix)));
}

function redactable(raw, keepPrefix = 2) {
  const s = String(raw ?? '').trim();
  if (!s || s === '-') return esc(s || '-');
  const masked = maskStr(s, keepPrefix);
  return `<span class="redactable" data-raw="${esc(s)}" data-masked="${esc(masked)}">${esc(privacyMasked ? masked : s)}</span>`;
}

function applyPrivacyState() {
  document.querySelectorAll('.redactable').forEach(el => {
    el.textContent = privacyMasked ? el.dataset.masked : el.dataset.raw;
  });
  const base = DEV.model_name || DEV.model_id || (DEV.platform || '').toUpperCase() || 'SysDiagLens 设备诊断';
  const shownSn = DEV.serial ? (privacyMasked ? maskStr(DEV.serial, 2) : DEV.serial) : '';
  const hdr = DEV.alias
    ? `${DEV.alias} (${base}${shownSn ? ' · ' + shownSn : ''})`
    : (shownSn ? `${base} (${shownSn})` : base);
  document.getElementById('hdrTitle').textContent = hdr;
  document.title = `SysDiagLens 诊断仪表盘 — ${hdr}`;
  const btn = document.getElementById('privacyBtn');
  if (btn) {
    btn.classList.toggle('active', privacyMasked);
    btn.textContent = privacyMasked ? '🔒 已开启序列号打码' : '🔓 序列号打码 (截图分享)';
  }
}

function togglePrivacy() {
  privacyMasked = !privacyMasked;
  try { localStorage.setItem('sysdiag_lens_privacy', privacyMasked ? '1' : '0'); } catch(e) {}
  applyPrivacyState();
}

document.querySelectorAll('.tab').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('panel-' + btn.dataset.tab).classList.add('active');
  });
});

applyPrivacyState();
document.getElementById('hdrSub').textContent =
  `${DEV.product_name || DEV.platform} ${DEV.os_version || ''} (${DEV.build_version || ''}) · 采集于 ${SNAP.captured_at || ''} · 综合评分 ${DATA.health_score}/100`;

// ---------- Reusable Interactive SVG Line Chart ----------
function renderLineChart(containerId, seriesList, opts = {}) {
  const host = document.getElementById(containerId);
  if (!host) return;
  const isNum = v => v !== null && v !== undefined && v !== '' && !Number.isNaN(Number(v));
  const validSeries = seriesList.filter(s => s.points && s.points.filter(p => isNum(p.y)).length >= 2);
  if (!validSeries.length) {
    host.innerHTML = '<div class="kpi-sub">暂无足够时序数据绘制图表。</div>';
    return;
  }
  const W = 820, H = opts.height || 260, pad = {l: 52, r: 52, t: 18, b: 36};
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const primary = validSeries[0];
  const n = primary.points.length;

  function calcMinMax(pts, forceMin, forceMax) {
    const ys = pts.filter(p => isNum(p.y)).map(p => Number(p.y));
    let mn = forceMin !== undefined ? forceMin : Math.min(...ys);
    let mx = forceMax !== undefined ? forceMax : Math.max(...ys);
    if (mn === mx) { mn -= 1; mx += 1; }
    const m = (mx - mn) * 0.08;
    return [forceMin !== undefined ? mn : mn - m, forceMax !== undefined ? mx : mx + m];
  }

  const [y1Min, y1Max] = calcMinMax(primary.points, opts.y1Min, opts.y1Max);
  const secondary = validSeries[1];
  const [y2Min, y2Max] = secondary ? calcMinMax(secondary.points, opts.y2Min, opts.y2Max) : [0, 1];

  const xOf = i => pad.l + (i / Math.max(1, n - 1)) * iw;
  const y1Of = y => pad.t + ih - ((Number(y) - y1Min) / (y1Max - y1Min)) * ih;
  const y2Of = y => pad.t + ih - ((Number(y) - y2Min) / (y2Max - y2Min)) * ih;

  function buildPath(pts, yFn) {
    let d = '', firstIdx = -1, lastIdx = -1;
    pts.forEach((p, i) => {
      if (!isNum(p.y)) return;
      if (firstIdx < 0) firstIdx = i;
      lastIdx = i;
      d += (d ? ' L ' : 'M ') + xOf(i).toFixed(1) + ' ' + yFn(p.y).toFixed(1);
    });
    return { d, firstIdx, lastIdx };
  }

  const { d: p1, firstIdx, lastIdx } = buildPath(primary.points, y1Of);
  const area1 = p1 + ` L ${xOf(lastIdx).toFixed(1)} ${(pad.t+ih).toFixed(1)} L ${xOf(firstIdx).toFixed(1)} ${(pad.t+ih).toFixed(1)} Z`;
  const p2 = secondary ? buildPath(secondary.points, y2Of).d : '';

  let grid = '';
  for (let i = 0; i <= 4; i++) {
    const yy = pad.t + (ih / 4) * i;
    const val1 = (y1Max - (y1Max - y1Min) * (i / 4)).toFixed(opts.y1Dec ?? 0);
    grid += `<line x1="${pad.l}" y1="${yy}" x2="${W-pad.r}" y2="${yy}" stroke="var(--border)" stroke-dasharray="3,3"/>`;
    grid += `<text x="${pad.l-8}" y="${yy+4}" text-anchor="end" font-size="11" fill="var(--muted)">${val1}</text>`;
    if (secondary) {
      const val2 = (y2Max - (y2Max - y2Min) * (i / 4)).toFixed(opts.y2Dec ?? 0);
      grid += `<text x="${W-pad.r+8}" y="${yy+4}" text-anchor="start" font-size="11" fill="${secondary.color}">${val2}</text>`;
    }
  }
  const xTicks = [...new Set([0, Math.floor(n/3), Math.floor(2*n/3), n-1])];
  xTicks.forEach(idx => {
    const lbl = primary.points[idx]?.x || '';
    grid += `<text x="${xOf(idx)}" y="${H-10}" text-anchor="middle" font-size="11" fill="var(--muted)">${esc(lbl)}</text>`;
  });

  const gradId = 'g_' + containerId;
  host.innerHTML = `
    <div style="display:flex;gap:14px;flex-wrap:wrap;margin-bottom:8px;font-size:12px;color:var(--muted);">
      <span><span class="dot" style="background:${primary.color}"></span>${esc(primary.label)}</span>
      ${secondary ? `<span><span class="dot" style="background:${secondary.color}"></span>${esc(secondary.label)}</span>` : ''}
    </div>
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;overflow:visible;">
      <defs>
        <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${primary.color}" stop-opacity="0.28"/>
          <stop offset="100%" stop-color="${primary.color}" stop-opacity="0.01"/>
        </linearGradient>
      </defs>
      ${grid}
      <path d="${area1}" fill="url(#${gradId})"/>
      <path d="${p1}" fill="none" stroke="${primary.color}" stroke-width="2.2"/>
      ${secondary ? `<path d="${p2}" fill="none" stroke="${secondary.color}" stroke-width="2" stroke-dasharray="4,2"/>` : ''}
      <line id="${containerId}_cursor" x1="0" y1="${pad.t}" x2="0" y2="${pad.t+ih}" stroke="var(--muted)" stroke-width="1" stroke-dasharray="2,2" style="display:none"/>
      <circle id="${containerId}_dot1" r="4.5" fill="${primary.color}" stroke="#fff" stroke-width="1.5" style="display:none"/>
      ${secondary ? `<circle id="${containerId}_dot2" r="4.5" fill="${secondary.color}" stroke="#fff" stroke-width="1.5" style="display:none"/>` : ''}
      <rect id="${containerId}_hit" x="${pad.l}" y="${pad.t}" width="${iw}" height="${ih}" fill="transparent" style="cursor:crosshair"/>
    </svg>
    <div class="chart-tooltip" id="${containerId}_tip"></div>
  `;

  const hit = document.getElementById(containerId + '_hit');
  const tip = document.getElementById(containerId + '_tip');
  const cur = document.getElementById(containerId + '_cursor');
  const d1 = document.getElementById(containerId + '_dot1');
  const d2 = document.getElementById(containerId + '_dot2');

  hit.addEventListener('mousemove', e => {
    const rect = hit.getBoundingClientRect();
    const rel = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const idx = Math.round(rel * (n - 1));
    const pt1 = primary.points[idx];
    const pt2 = secondary ? secondary.points[idx] : null;
    if (!pt1) return;
    const cx = xOf(idx);
    cur.setAttribute('x1', cx); cur.setAttribute('x2', cx); cur.style.display = 'block';
    if (pt1.y !== null && pt1.y !== undefined) {
      d1.setAttribute('cx', cx); d1.setAttribute('cy', y1Of(pt1.y)); d1.style.display = 'block';
    }
    if (d2 && pt2 && pt2.y !== null && pt2.y !== undefined) {
      d2.setAttribute('cx', cx); d2.setAttribute('cy', y2Of(pt2.y)); d2.style.display = 'block';
    }
    let htmlTip = `<strong>${esc(pt1.fullX || pt1.x)}</strong><br/>${esc(primary.label)}: <strong>${fmt(pt1.y)}</strong>`;
    if (pt2 && pt2.y !== null && pt2.y !== undefined) {
      htmlTip += `<br/>${esc(secondary.label)}: <strong>${fmt(pt2.y)}</strong>`;
    }
    if (pt1.extra) htmlTip += `<br/><span style="color:var(--muted)">${esc(pt1.extra)}</span>`;
    tip.innerHTML = htmlTip;
    tip.style.display = 'block';
    const hostRect = host.getBoundingClientRect();
    let left = e.clientX - hostRect.left + 14;
    if (left + 210 > hostRect.width) left = e.clientX - hostRect.left - 210;
    tip.style.left = Math.max(4, left) + 'px';
    tip.style.top = Math.max(4, e.clientY - hostRect.top - 36) + 'px';
  });
  hit.addEventListener('mouseleave', () => {
    cur.style.display = 'none'; d1.style.display = 'none'; if (d2) d2.style.display = 'none'; tip.style.display = 'none';
  });
}

// ---------- 1. OVERVIEW TAB ----------
(function renderOverview() {
  const bcur = (SEC.battery || {}).current || {};
  const ssum = (SEC.storage || {}).summary || {};
  const hw = SEC.hardware || {};
  const pwr = SEC.power_apps || {};
  const subLabels = {battery:'电池健康', storage:'存储与闪存', thermal:'温控表现', stability:'系统稳定性', network:'网络与 Wi-Fi', hardware:'硬件供应链'};

  const hScore = Math.max(0, Math.min(100, safeNum(DATA.health_score, 0)));
  const r = 52, circ = 2 * Math.PI * r, off = circ * (1 - hScore / 100);
  const subRows = Object.entries(DATA.sub_scores || {}).map(([k, v]) => {
    const sv = Math.max(0, Math.min(100, safeNum(v, 0)));
    return `
    <div class="score-row">
      <div class="score-label">${esc(subLabels[k] || k)}</div>
      <div class="score-track"><div class="score-fill" style="width:${sv}%;background:${scoreColor(sv)}"></div></div>
      <div class="score-num" style="color:${scoreColor(sv)}">${sv}</div>
    </div>`;
  }).join('');

  const sevLabels = {critical:'严重', warning:'警告', info:'提示', good:'良好'};
  const findingsHtml = (DATA.findings || []).map(f => {
    const sev = sevClass(f.severity);
    return `
    <div class="finding ${sev}">
      <div class="finding-title">
        <span><span class="pill pill-${sev}">${esc(sevLabels[f.severity] || f.severity)}</span> ${esc(f.title)}</span>
        ${f.metric_value ? `<code>${esc(f.metric_value)}</code>` : ''}
      </div>
      <div class="finding-detail">${esc(f.detail)}</div>
      ${f.recommendation ? `<div class="finding-rec">💡 ${esc(f.recommendation)}</div>` : ''}
    </div>`;
  }).join('') || '<div class="kpi-sub">无异常告警</div>';

  const screenOnVal = (pwr.screen_on_24h_min !== undefined && pwr.screen_on_24h_min !== null && Number.isFinite(Number(pwr.screen_on_24h_min)))
    ? (Number(pwr.screen_on_24h_min) / 60).toFixed(1) + ' h'
    : '-';

  document.getElementById('panel-overview').innerHTML = `
    <div class="grid g-4">
      <div class="card">
        <div class="kpi-label">电池健康 / 循环</div>
        <div class="kpi-val">${fmt(bcur.ios_reported_health_pct, '%')}</div>
        <div class="kpi-sub">实测 ${fmt(bcur.real_nominal_health_pct, '%')} · ${fmt(bcur.cycle_count, ' 次循环')} · 内阻 ${fmt(bcur.weighted_ra_mohm, ' mΩ')}</div>
      </div>
      <div class="card">
        <div class="kpi-label">可用存储空间</div>
        <div class="kpi-val">${fmt(ssum.container_avail_gb, ' GB')}</div>
        <div class="kpi-sub">共 ${fmt(ssum.container_total_gb, ' GB')} · 已用 ${fmt(ssum.container_used_pct, '%')}</div>
      </div>
      <div class="card">
        <div class="kpi-label">硬件供应链评分</div>
        <div class="kpi-val">${fmt(hw.avg_supplier_score, ' 分')}</div>
        <div class="kpi-sub">识别 ${(DATA.components || []).length} 项内部部件 · ${(DATA.accessories || []).length} 件关联配件</div>
      </div>
      <div class="card">
        <div class="kpi-label">近 24h 亮屏时长</div>
        <div class="kpi-val">${screenOnVal}</div>
        <div class="kpi-sub">${fmt(pwr.screen_on_24h_min, ' 分钟')} · 峰值温度 ${fmt((SEC.battery?.recent_telemetry||{}).temp_max_c, '°C')}</div>
      </div>
    </div>

    <div class="grid g-2 mt">
      <div class="card">
        <h2>综合健康评分</h2>
        <div style="display:flex;align-items:center;gap:24px;flex-wrap:wrap;">
          <svg width="132" height="132" viewBox="0 0 132 132">
            <circle cx="66" cy="66" r="${r}" fill="none" stroke="var(--border)" stroke-width="11"/>
            <circle cx="66" cy="66" r="${r}" fill="none" stroke="${scoreColor(hScore)}" stroke-width="11"
              stroke-linecap="round" stroke-dasharray="${circ}" stroke-dashoffset="${off}" transform="rotate(-90 66 66)"/>
            <text x="66" y="64" text-anchor="middle" font-size="28" font-weight="700" fill="var(--text)">${hScore}</text>
            <text x="66" y="84" text-anchor="middle" font-size="11.5" fill="var(--muted)">健康总分</text>
          </svg>
          <div style="flex:1;min-width:220px;">${subRows}</div>
        </div>
      </div>

      <div class="card">
        <h2>设备档案</h2>
        <div class="meta-kv">
          <span>序列号</span><strong><code>${redactable(DEV.serial, 2)}</code></strong>
          <span>备注名</span><strong>${esc(DEV.alias || '未设置（可用 CLI rename 添加）')}</strong>
          <span>硬件型号</span><strong>${esc(DEV.model_name || DEV.model_id)} (<code>${esc(DEV.model_id)}</code>)</strong>
          <span>芯片 SoC</span><strong>${esc(DEV.soc_name || DEV.soc || '-')} (<code>${esc(DEV.soc || '-')}</code>)</strong>
          <span>内存 / 容量</span><strong>${fmt(DEV.memory_gb, ' GB')} / ${fmt(DEV.disk_gb, ' GB')}</strong>
          <span>销售地区</span><strong>${esc(DEV.region_name || '-')} (<code>${esc(DEV.region_code || '-')}</code> · <code>${esc(DEV.model_number || '-')}</code> / <code>${esc(DEV.regulatory_model || '-')}</code>)</strong>
          <span>系统版本</span><strong>${esc(DEV.product_name || DEV.platform)} ${esc(DEV.os_version)} (<code>${esc(DEV.build_version)}</code>)</strong>
          <span>快照 ID</span><strong><code>${esc(SNAP.snapshot_id)}</code></strong>
        </div>
      </div>
    </div>

    <div class="card mt">
      <h2>诊断发现与优化建议 <span class="kpi-sub">共 ${(DATA.findings||[]).length} 条</span></h2>
      ${findingsHtml}
    </div>
  `;
})();

// ---------- 2. HARDWARE & SUPPLIERS TAB (3-Tier Progressive Disclosure) ----------
(function renderHardware() {
  const comps = DATA.components || [];
  const hw = SEC.hardware || {};
  const fdr = hw.fdr || {};
  const changes = DATA.component_changes || [];
  const modelBom = hw.model_bom || {};
  const catalog = hw.bom_catalog || {};
  const catalogModels = catalog.models || {};
  const blueprints = catalog.blueprints || {};
  const percLevels = catalog.perceptibility_levels || {};

  const subIcons = {
    display: '🖥️',
    battery: '🔋',
    ram: '🧠',
    nand: '💾',
    camera: '📷',
    connectivity: '📡'
  };

  function buildSubsystemsForModel(selectedKey) {
    if (selectedKey === '__current__' && modelBom.subsystems && modelBom.subsystems.length) {
      return {
        isCurrent: true,
        family: modelBom.family,
        headline: modelBom.headline,
        subsystems: modelBom.subsystems
      };
    }
    const m = catalogModels[selectedKey];
    if (!m) return null;
    const subs = (m.blueprints || []).map(bpKey => {
      const bp = blueprints[bpKey];
      if (!bp) return null;
      const pKey = bp.perceptibility || 'minimal';
      const pInfo = percLevels[pKey] || { label: pKey, color: 'info' };
      return {
        key: bp.key,
        title: bp.title,
        spec: (m.specs || {})[bp.key] || '',
        detectable: !!bp.detectable,
        detect_note: bp.detect_note || '',
        perceptibility: pKey,
        perceptibility_label: pInfo.label,
        perceptibility_color: pInfo.color,
        summary: bp.summary || '',
        rational_advice: bp.rational_advice || '',
        matched_suppliers: [],
        detected_components: [],
        suppliers: (bp.suppliers || []).map(s => ({ ...s, matched: false, matched_parts: [] }))
      };
    }).filter(Boolean);
    return {
      isCurrent: false,
      family: m.family,
      headline: m.headline,
      subsystems: subs
    };
  }

  function renderBomAccordion(selectedKey) {
    const view = buildSubsystemsForModel(selectedKey);
    const box = document.getElementById('bomAccordionWrap');
    if (!box) return;
    if (!view || !view.subsystems.length) {
      box.innerHTML = '<div class="kpi-sub">当前设备暂未收录对应的机型 BOM 对比模板（可在下方查看本机全部实测硬件序列号）。</div>';
      return;
    }

    const headHtml = `
      <div class="bom-headline">
        <div><strong>${esc(view.family)}</strong> · ${esc(view.headline)}</div>
        <span class="pill ${view.isCurrent ? 'pill-S' : 'pill-info'}">${view.isCurrent ? '★ 当前分析机型（含本机命中高亮）' : '参考机型 BOM 对比视图'}</span>
      </div>`;

    const itemsHtml = view.subsystems.map((sub, idx) => {
      let matchBadge = '';
      if (view.isCurrent) {
        if (sub.matched_suppliers && sub.matched_suppliers.length) {
          const hitText = sub.matched_suppliers.map(m => `${m.supplier.split(' ')[0]} (${m.tier})`).join(' / ');
          matchBadge = `<span class="pill pill-S">★ 本机命中：${esc(hitText)}</span>`;
        } else if (sub.detected_components && sub.detected_components.length) {
          const dc = sub.detected_components[0];
          matchBadge = `<span class="pill pill-info">🔍 已测：${esc(dc.model || dc.supplier)}（颗粒厂未暴露）</span>`;
        } else if (!sub.detectable) {
          matchBadge = `<span class="pill pill-Unknown">🔒 日志不暴露厂商（纯机型 BOM 参考）</span>`;
        }
      }
      const percPill = `<span class="pill pill-${percClass(sub.perceptibility_color)}">差异感知：${esc(sub.perceptibility_label.split('（')[0])}</span>`;

      const rowsHtml = (sub.suppliers || []).map(s => `
        <tr class="${s.matched ? 'bom-row-hit' : ''}">
          <td>
            <strong>${esc(s.name)}</strong>
            <div class="kpi-sub">${(s.codes || []).map(c => `<code>${esc(c)}</code>`).join(' ')}</div>
            ${s.matched ? `<div class="bom-hit-tag">★ 本机命中 · ${esc((s.matched_parts || []).join('、'))}</div>` : ''}
          </td>
          <td><span class="pill ${tierClass(s.tier)}">${esc(s.tier)}</span></td>
          <td style="font-size:12.5px;">${esc(s.role)}</td>
          <td style="font-size:12.5px;">${esc(s.tech_diff)}</td>
          <td style="font-size:12.5px;color:var(--good);">${esc(s.pros)}</td>
          <td style="font-size:12.5px;color:var(--muted);">${esc(s.cons)}</td>
        </tr>`).join('');

      const defaultOpen = idx === 0 ? ' open' : '';
      return `
        <div class="bom-item${defaultOpen}" data-bom-idx="${idx}">
          <button type="button" class="bom-head" onclick="toggleBomItem(this)">
            <div>
              <div class="bom-title"><span>${subIcons[sub.key] || '⚙️'}</span><span>${esc(sub.title)}</span></div>
              <div class="bom-spec">${esc(sub.spec || sub.summary)}</div>
            </div>
            <div class="bom-right">
              ${matchBadge}
              ${percPill}
              <span class="bom-chev">▾</span>
            </div>
          </button>
          <div class="bom-body">
            <div class="bom-intro">${esc(sub.summary)}</div>
            <div class="bom-detect-note">📌 识别机制：${esc(sub.detect_note)} · 感知程度：<strong>${esc(sub.perceptibility_label)}</strong></div>
            <div class="table-wrap">
              <table>
                <thead>
                  <tr><th>供应商与识别代码</th><th>梯队</th><th>供货角色</th><th>核心工艺 / 参数差异</th><th>特点</th><th>特性权衡 / 注意事项</th></tr>
                </thead>
                <tbody>${rowsHtml}</tbody>
              </table>
            </div>
            ${sub.rational_advice ? `<div class="bom-advice">💡 <strong>理性解读：</strong>${esc(sub.rational_advice)}</div>` : ''}
          </div>
        </div>`;
    }).join('');

    box.innerHTML = headHtml + itemsHtml;
  }

  window.toggleBomItem = function(btn) {
    btn.closest('.bom-item').classList.toggle('open');
  };
  window.setAllBomOpen = function(open) {
    document.querySelectorAll('#bomAccordionWrap .bom-item').forEach(el => {
      el.classList.toggle('open', open);
    });
  };

  const renderRows = (list) => list.map(c => {
    const keepLen = (c.category === 'mlb' || c.category === 'storage_nand') ? 2 : 3;
    return `
    <tr>
      <td><strong>${esc(c.display_label)}</strong><div class="kpi-sub">${esc(c.category)}</div></td>
      <td>${esc(c.supplier)}</td>
      <td><span class="pill ${tierClass(c.tier)}">${esc(c.tier)} · ${esc(c.tier_label)}</span></td>
      <td>${c.raw_serial ? `<code>${redactable(c.raw_serial, keepLen)}</code>` : ''}${c.model ? ` <code>${esc(c.model)}</code>` : ''}</td>
      <td><code>${esc(c.prefix || '-')}</code></td>
      <td>${c.fdr_verified === true ? '<span class="pill pill-good">原厂一致</span>' : (c.fdr_verified === false ? '<span class="pill pill-warning">已变更</span>' : '-')}</td>
      <td style="max-width:300px;color:var(--muted);font-size:12.5px;">${esc(c.notes)}</td>
    </tr>`;
  }).join('');

  const modelOptions = [];
  if (modelBom.family) {
    modelOptions.push(`<option value="__current__">当前设备：${esc(modelBom.family)} (${esc(DEV.model_id)}) [含本机实测高亮]</option>`);
  }
  Object.entries(catalogModels).forEach(([mid, m]) => {
    modelOptions.push(`<option value="${esc(mid)}">参考对比：${esc(m.family)} (${esc(mid)} · ${esc(m.release_year || '')})</option>`);
  });

  document.getElementById('panel-hardware').innerHTML = `
    <div class="grid g-3">
      <div class="card">
        <div class="kpi-label">供应链综合评级</div>
        <div class="kpi-val">${fmt(hw.avg_supplier_score, ' / 100')}</div>
        <div class="kpi-sub">已识别 ${comps.length} 项内部硬件部件</div>
      </div>
      <div class="card">
        <div class="kpi-label">FDR 出厂封存校验</div>
        <div class="kpi-val">${esc(fdr.ap_ticket || '-')}</div>
        <div class="kpi-sub">校验通过 ${fmt(fdr.verified_properties_count, ' 项属性')} · 封存 ${esc(fdr.seal_date || '-')}</div>
      </div>
      <div class="card">
        <div class="kpi-label">部件更换检测</div>
        <div class="kpi-val">${changes.length === 0 ? '无变更' : changes.length + ' 项变更'}</div>
        <div class="kpi-sub">跨快照自动比对所有硬件序列号</div>
      </div>
    </div>

    ${modelOptions.length ? `
    <div class="card mt">
      <div class="bom-toolbar">
        <div>
          <h2 style="margin:0;">主流 iPhone 同配置多供应商 BOM 差异对比</h2>
          <div class="kpi-sub">渐进式披露：默认展示每项配置摘要与本机命中结论，点击任意硬件项展开供应商工艺、特性与理性建议</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <select id="bomModelSelect" class="bom-select">${modelOptions.join('')}</select>
          <button class="btn" onclick="setAllBomOpen(true)">全部展开</button>
          <button class="btn" onclick="setAllBomOpen(false)">全部收起</button>
        </div>
      </div>
      <div id="bomAccordionWrap"></div>
    </div>` : ''}

    <details class="raw-bom-details">
      <summary>
        <span>🔍 底层原始硬件部件序列号与 FDR 校验明细（共 ${comps.length} 项）</span>
        <span class="kpi-sub">点击展开 / 收起完整原始编码表 ▾</span>
      </summary>
      <div class="raw-bom-inner">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;flex-wrap:wrap;gap:8px;">
          <span class="kpi-sub">包含 ioreg / FDR / Powerlog 提取的原始部件序列号、前缀及来源</span>
          <input id="hwSearch" class="search-input" placeholder="筛选部件 / 供应商 / 序列号..." />
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>部件</th><th>供应商判定</th><th>梯队评级</th><th>序列号 / 型号</th><th>前缀</th><th>FDR 校验</th><th>说明</th></tr></thead>
            <tbody id="hwTbody">${renderRows(comps)}</tbody>
          </table>
        </div>
      </div>
    </details>
  `;

  if (modelOptions.length) {
    const sel = document.getElementById('bomModelSelect');
    renderBomAccordion(sel.value);
    sel.addEventListener('change', e => renderBomAccordion(e.target.value));
  }

  document.getElementById('hwSearch').addEventListener('input', e => {
    const q = e.target.value.trim().toLowerCase();
    const filtered = comps.filter(c => JSON.stringify(c).toLowerCase().includes(q));
    document.getElementById('hwTbody').innerHTML = renderRows(filtered);
  });
})();

// ---------- 3. BATTERY TAB ----------
(function renderBattery() {
  const batt = SEC.battery || {};
  const bcur = batt.current || {};
  const bfac = batt.factory || {};
  const bdeg = batt.degradation || {};
  const daily = batt.daily_history || [];
  const recent = (batt.recent_telemetry || {}).recent_series || [];
  const adapters = batt.adapters || [];

  document.getElementById('panel-battery').innerHTML = `
    <div class="grid g-4">
      <div class="card"><div class="kpi-label">循环次数</div><div class="kpi-val">${fmt(bcur.cycle_count, ' 次')}</div><div class="kpi-sub">日均 ${fmt(bdeg.avg_cycles_per_day, ' 次')} · 首次启用 ${esc(bfac.first_use_date || '-')}</div></div>
      <div class="card"><div class="kpi-label">标称容量 / 设计容量</div><div class="kpi-val">${fmt(bcur.nominal_capacity_mah, ' mAh')}</div><div class="kpi-sub">设计 ${fmt(bcur.design_capacity_mah, ' mAh')} · 原始满充 ${fmt(bcur.raw_max_capacity_mah, ' mAh')} · Qmax ${fmt(bcur.qmax_mah)}</div></div>
      <div class="card"><div class="kpi-label">电池内阻 (WeightedRa)</div><div class="kpi-val">${fmt(bcur.weighted_ra_mohm, ' mΩ')}</div><div class="kpi-sub">初始 ${fmt(bdeg.ra_start_mohm, ' mΩ')} → 最新 ${fmt(bdeg.ra_latest_mohm, ' mΩ')}</div></div>
      <div class="card"><div class="kpi-label">80% 寿命预测</div><div class="kpi-val">${fmt(bdeg.est_total_cycles_at_80pct, ' 次')}</div><div class="kpi-sub">约剩 ${fmt(bdeg.est_remaining_cycles_to_80pct, ' 次循环')} · 每百次衰减 ${fmt(bdeg.loss_pct_per_100_cycles, '%')}</div></div>
    </div>

    <div class="card mt">
      <h2>历史电池衰减曲线（标称容量 mAh vs 循环次数）
        <div>
          <button class="btn active" onclick="drawBattDaily('all', this)">全部 (${daily.length}天)</button>
          <button class="btn" onclick="drawBattDaily(90, this)">近90天</button>
          <button class="btn" onclick="drawBattDaily(30, this)">近30天</button>
        </div>
      </h2>
      <div class="chart-box" id="chartBattDaily"></div>
    </div>

    <div class="grid g-2 mt">
      <div class="card">
        <h2>电池内阻与健康百分比趋势</h2>
        <div class="chart-box" id="chartBattRa"></div>
      </div>
      <div class="card">
        <h2>近期电量与电池温度曲线 (PLSQL)</h2>
        <div class="chart-box" id="chartBattRecent"></div>
      </div>
    </div>

    <div class="card mt">
      <h2>近期使用过的充电器 / 适配器</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>功率 (W)</th><th>类型</th><th>厂商</th><th>型号</th><th>连接次数</th><th>最近一次</th></tr></thead>
          <tbody>
            ${adapters.map(a => `<tr><td><strong>${fmt(a.watts, 'W')}</strong></td><td>${a.is_wireless ? '无线/MagSafe' : '有线 USB-C'}</td><td>${esc(a.manufacturer)}</td><td>${esc(a.model || '-')}</td><td>${fmt(a.count)}</td><td><code>${esc((a.last_seen||'').slice(0,19))}</code></td></tr>`).join('') || '<tr><td colspan="6" class="kpi-sub">暂无记录</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>
  `;

  window.drawBattDaily = function(range, btn) {
    if (btn) {
      btn.parentElement.querySelectorAll('.btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
    }
    const sub = range === 'all' ? daily : daily.slice(-range);
    renderLineChart('chartBattDaily', [
      { label: '标称容量 (mAh)', color: '#0071e3', points: sub.map(d => ({ x: String(d.date || '').slice(5), fullX: d.date, y: d.nominal_capacity, extra: `iOS健康:${d.max_capacity_pct ?? '-'}% · 内阻:${d.weighted_ra ?? '-'}mΩ` })) },
      { label: '循环次数', color: '#f59e0b', points: sub.map(d => ({ x: String(d.date || '').slice(5), fullX: d.date, y: d.cycle_count })) }
    ]);
  };
  drawBattDaily('all');

  renderLineChart('chartBattRa', [
    { label: '电池内阻 WeightedRa (mΩ)', color: '#dc2626', points: daily.map(d => ({ x: String(d.date || '').slice(5), fullX: d.date, y: d.weighted_ra })) },
    { label: 'iOS 最大容量 (%)', color: '#16a34a', points: daily.map(d => ({ x: String(d.date || '').slice(5), fullX: d.date, y: d.max_capacity_pct })) }
  ]);

  renderLineChart('chartBattRecent', [
    { label: '电池电量 (%)', color: '#16a34a', points: recent.map(r => ({ x: String(r.t||'').slice(11,16), fullX: r.t, y: r.level })) },
    { label: '电池温度 (°C)', color: '#ea580c', points: recent.map(r => ({ x: String(r.t||'').slice(11,16), fullX: r.t, y: r.temp_c })) }
  ], { y1Min: 0, y1Max: 100, y2Dec: 1 });
})();

// ---------- 4. POWER & APPS TAB ----------
(function renderPower() {
  const pwr = SEC.power_apps || {};
  const apps10d = pwr.apps_10d || [];
  const apps24h = pwr.apps_24h || [];
  const subs = Object.entries(pwr.subsystem_totals || {});
  const topNet = pwr.top_network_processes || [];

  document.getElementById('panel-power').innerHTML = `
    <div class="grid g-2">
      <div class="card">
        <h2>耗电 Top 12 App
          <div>
            <button class="btn active" onclick="switchAppRange('10d', this)">近 10 天</button>
            <button class="btn" onclick="switchAppRange('24h', this)">近 24 小时</button>
          </div>
        </h2>
        <div id="appBars"></div>
      </div>
      <div class="card">
        <h2>硬件子系统能耗占比</h2>
        <div id="subBars"></div>
      </div>
    </div>

    <div class="card mt">
      <h2>App 耗电明细表
        <input id="appSearch" class="search-input" placeholder="搜索 App 或 Bundle ID..." />
      </h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>App</th><th>Bundle ID</th><th>实测占比</th><th>前台 (分)</th><th>后台 (分)</th><th>主耗电子系统</th></tr></thead>
          <tbody id="appTbody"></tbody>
        </table>
      </div>
    </div>

    <div class="card mt">
      <h2>流量消耗 Top 15 进程 (Powerlog 周期)</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>进程</th><th>Wi-Fi (MB)</th><th>蜂窝 (MB)</th><th>总计 (MB)</th></tr></thead>
          <tbody>
            ${topNet.slice(0,15).map(p => `<tr><td><code>${esc(p.process)}</code></td><td>${fmt(p.wifi_mb)}</td><td>${fmt(p.cell_mb)}</td><td><strong>${fmt(p.total_mb)}</strong></td></tr>`).join('') || '<tr><td colspan="4" class="kpi-sub">暂无数据</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>
  `;

  let currentApps = apps10d.length ? apps10d : apps24h;
  function paintApps(list) {
    const mx = Math.max(1, ...list.slice(0,12).map(a => safeNum(a.energy_share_pct, 0)));
    document.getElementById('appBars').innerHTML = list.slice(0,12).map(a => {
      const share = Math.max(0, safeNum(a.energy_share_pct, 0));
      const barW = Math.min(100, share / mx * 100).toFixed(1);
      return `
      <div class="hbar-row">
        <div class="hbar-name" title="${esc(a.bundle_id)}">${esc(a.name)}</div>
        <div class="hbar-track"><div class="hbar-fill" style="width:${barW}%"></div></div>
        <div class="hbar-val"><strong>${fmt(a.energy_share_pct, '%')}</strong> · ${fmt(a.fg_min, 'm')}</div>
      </div>`;
    }).join('') || '<div class="kpi-sub">暂无数据</div>';

    document.getElementById('appTbody').innerHTML = list.slice(0,40).map(a => `
      <tr>
        <td><strong>${esc(a.name)}</strong></td>
        <td><code>${esc(a.bundle_id)}</code></td>
        <td><strong>${fmt(a.energy_share_pct, '%')}</strong> <span class="kpi-sub">(iOS:${fmt(a.energy_pct_ios, '%')})</span></td>
        <td>${fmt(a.fg_min)}</td>
        <td>${fmt(a.bg_min)}</td>
        <td><code>${esc(a.top_subsystem || '-')}</code></td>
      </tr>`).join('');
  }

  window.switchAppRange = function(mode, btn) {
    btn.parentElement.querySelectorAll('.btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    currentApps = mode === '10d' ? apps10d : apps24h;
    paintApps(currentApps);
  };
  paintApps(currentApps);

  document.getElementById('appSearch').addEventListener('input', e => {
    const q = e.target.value.trim().toLowerCase();
    paintApps(currentApps.filter(a => (String(a.name || '') + ' ' + String(a.bundle_id || '')).toLowerCase().includes(q)));
  });

  const normSubs = subs.slice(0,10).map(([k, v]) => [k, Math.max(0, safeNum(v, 0))]);
  const maxSub = Math.max(1, ...normSubs.map(s => s[1]));
  const totalSub = subs.reduce((acc, s) => acc + Math.max(0, safeNum(s[1], 0)), 0) || 1;
  document.getElementById('subBars').innerHTML = normSubs.map(([k, v]) => `
    <div class="hbar-row">
      <div class="hbar-name">${esc(k)}</div>
      <div class="hbar-track"><div class="hbar-fill" style="width:${Math.min(100, v/maxSub*100).toFixed(1)}%;background:linear-gradient(90deg,#10b981,#06b6d4)"></div></div>
      <div class="hbar-val">${(v/totalSub*100).toFixed(1)}%</div>
    </div>`).join('') || '<div class="kpi-sub">暂无数据</div>';
})();

// ---------- 5. THERMAL & STORAGE TAB ----------
(function renderThermalStorage() {
  const therm = SEC.thermal || {};
  const tm = therm.thermal_model || {};
  const tser = therm.thermal_series || [];
  const stor = SEC.storage || {};
  const ssum = stor.summary || {};
  const nh = stor.nand_health || {};
  const tot = Math.max(0.001, safeNum(ssum.container_total_gb, 1));
  const hasMacData = (ssum.mac_data_gb !== undefined && ssum.mac_data_gb !== null) && (ssum.mobile_user_data_gb === undefined || ssum.mobile_user_data_gb === null);
  const segs = hasMacData ? [
    { label: '数据卷 (/System/Volumes/Data)', gb: Math.max(0, safeNum(ssum.mac_data_gb, 0)), color: '#0071e3' },
    { label: '虚拟内存 (/System/Volumes/VM)', gb: Math.max(0, safeNum(ssum.mac_vm_gb, 0)), color: '#8b5cf6' },
    { label: '系统镜像 & Preboot', gb: Math.max(0, safeNum(ssum.root_os_gb, 0) + safeNum(ssum.preboot_gb, 0)), color: '#f59e0b' },
    { label: '可用空间', gb: Math.max(0, safeNum(ssum.container_avail_gb, 0)), color: '#16a34a' },
  ] : [
    { label: '用户数据 (/private/var/mobile)', gb: Math.max(0, safeNum(ssum.mobile_user_data_gb, 0)), color: '#0071e3' },
    { label: '系统/App数据 (/private/var)', gb: Math.max(0, safeNum(ssum.var_system_data_gb, 0)), color: '#8b5cf6' },
    { label: '系统镜像 & Preboot', gb: Math.max(0, safeNum(ssum.root_os_gb, 0) + safeNum(ssum.preboot_gb, 0)), color: '#f59e0b' },
    { label: '可用空间', gb: Math.max(0, safeNum(ssum.container_avail_gb, 0)), color: '#16a34a' },
  ];

  document.getElementById('panel-thermal_storage').innerHTML = `
    <div class="card">
      <h2>存储空间分布（总计 ${fmt(ssum.container_total_gb, ' GB')} · 已用 ${fmt(ssum.container_used_pct, '%')}）</h2>
      <div class="seg-bar">
        ${segs.map(s => `<div style="width:${Math.min(100, s.gb/tot*100).toFixed(1)}%;background:${s.color}" title="${esc(s.label)}: ${s.gb.toFixed(1)} GB"></div>`).join('')}
      </div>
      <div class="seg-legend">
        ${segs.map(s => `<span><span class="dot" style="background:${s.color}"></span>${esc(s.label)}: <strong>${s.gb.toFixed(1)} GB</strong></span>`).join('')}
      </div>
      <div class="grid g-4 mt">
        <div class="acc-card"><div class="kpi-label">NAND 新增坏块</div><div class="kpi-val" style="font-size:22px">${fmt(nh.grown_bad_blocks)}</div><div class="kpi-sub">出厂坏块 ${fmt(nh.factory_bad_blocks)}</div></div>
        <div class="acc-card"><div class="kpi-label">NAND 磨损度 (EOL%)</div><div class="kpi-val" style="font-size:22px">${fmt(nh.max_eol_percent, '%')}</div><div class="kpi-sub">最大 Band 擦写 ${fmt(nh.max_band_cycles)} 次</div></div>
        <div class="acc-card"><div class="kpi-label">CacheDelete 清理</div><div class="kpi-val" style="font-size:22px">${fmt(stor.cache_delete_total_events, ' 次')}</div><div class="kpi-sub">累计释放 ${fmt(stor.cache_delete_total_purged_gb, ' GB')}</div></div>
        <div class="acc-card"><div class="kpi-label">充电输入均/峰功率</div><div class="kpi-val" style="font-size:22px">${fmt(tm.sys_power_avg_w, ' W')}</div><div class="kpi-sub">输入峰值 ${fmt(tm.sys_power_max_w, ' W')} · 充入峰值 ${fmt(tm.batt_power_max_w, ' W')}</div></div>
      </div>
    </div>

    <div class="card mt">
      <h2>充电热模型温度与输入功率曲线 (ThermalModel)</h2>
      <div class="chart-box" id="chartThermal"></div>
    </div>
  `;

  renderLineChart('chartThermal', [
    { label: '设备温度 (°C)', color: '#dc2626', points: tser.map(r => ({ x: String(r.t||'').slice(5,16), fullX: r.t, y: r.temp_c })) },
    { label: '充电输入功率 (W)', color: '#7c3aed', points: tser.map(r => ({ x: String(r.t||'').slice(5,16), fullX: r.t, y: r.sys_w })) }
  ], { y1Dec: 1, y2Dec: 2 });
})();

// ---------- 6. STABILITY & NETWORK TAB ----------
(function renderStabilityNet() {
  const stab = SEC.stability || {};
  const js = stab.jetsam_snapshot || {};
  const exits = stab.process_exits || {};
  const wifi = (SEC.network || {}).wifi || {};

  document.getElementById('panel-stability_net').innerHTML = `
    <div class="grid g-4">
      <div class="card"><div class="kpi-label">Jetsam 杀后台次数</div><div class="kpi-val">${fmt(exits.jetsam_kills)}</div><div class="kpi-sub">RunningBoard 终止 ${fmt(exits.runningboard_kills)} 次</div></div>
      <div class="card"><div class="kpi-label">Signal 异常终止</div><div class="kpi-val">${fmt(exits.signal_crashes)}</div><div class="kpi-sub">最近崩溃 .ips ${fmt((stab.crashes||{}).total_ips_files)} 份</div></div>
      <div class="card"><div class="kpi-label">Wi-Fi 漫游平均延迟</div><div class="kpi-val">${fmt(wifi.roam_latency_avg_ms, ' ms')}</div><div class="kpi-sub">漫游 ${fmt(wifi.roam_total)} 次 · 乒乓 ${fmt(wifi.roam_ping_pong_count)} 次</div></div>
      <div class="card"><div class="kpi-label">Wi-Fi 自动恢复触发</div><div class="kpi-val">${fmt(wifi.recovery_total, ' 次')}</div><div class="kpi-sub">${esc((wifi.recovery_reasons?.[0]||{}).reason || '正常')}</div></div>
    </div>

    <div class="grid g-2 mt">
      <div class="card">
        <h2>内存占用 Top 12 进程 (采集瞬间)</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>进程</th><th>当前 (MB)</th><th>峰值 (MB)</th><th>优先级</th></tr></thead>
            <tbody>
              ${(js.top_memory_processes||[]).slice(0,12).map(p => `<tr><td><code>${esc(p.name)}</code></td><td><strong>${fmt(p.footprint_mb)}</strong></td><td>${fmt(p.peak_mb)}</td><td>${esc(p.priority)}</td></tr>`).join('') || '<tr><td colspan="4" class="kpi-sub">暂无</td></tr>'}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h2>Jetsam 内存回收 Top 12 进程</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>进程</th><th>被回收次数</th></tr></thead>
            <tbody>
              ${(exits.top_jetsam_killed||[]).slice(0,12).map(p => `<tr><td><code>${esc(p.process)}</code></td><td><strong>${fmt(p.count)}</strong></td></tr>`).join('') || '<tr><td colspan="2" class="kpi-sub">暂无</td></tr>'}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;
})();

// ---------- 7. ACCESSORIES TAB ----------
(function renderAccessories() {
  const accs = DATA.accessories || [];
  document.getElementById('panel-accessories').innerHTML = `
    <div class="card">
      <h2>已从设备日志中自动发现并归档的配件 (${accs.length} 件)</h2>
      <div class="grid g-3">
        ${accs.map(a => `
          <div class="acc-card">
            <div class="acc-cat">${esc(a.category)}</div>
            <div class="acc-name">${esc(a.name)}</div>
            <div class="meta-kv">
              <span>型号</span><strong><code>${esc(a.model || '-')}</code></strong>
              <span>序列号</span><strong><code>${redactable(a.serial || '-', 2)}</code></strong>
              <span>固件/系统</span><strong><code>${esc(a.firmware || '-')}</code></strong>
              <span>厂商</span><strong>${esc(a.manufacturer || '-')}</strong>
              <span>最近活跃</span><strong>${esc((a.last_seen_at||'').slice(0,19) || '-')}</strong>
              ${Object.entries(a.metrics || {}).filter(([k]) => k !== 'events').map(([k,v]) => `<span>${esc(k)}</span><strong>${esc(v)}</strong>`).join('')}
            </div>
          </div>`).join('') || '<div class="kpi-sub">本次快照未发现配件记录。</div>'}
      </div>
    </div>
  `;
})();

// ---------- Generic DOM-Only Table Column Sorting ----------
if (typeof document.addEventListener === 'function') {
  document.addEventListener('click', e => {
    const th = e.target && typeof e.target.closest === 'function' ? e.target.closest('th') : null;
    if (!th) return;
    const table = th.closest('table');
    const tbody = table ? table.querySelector('tbody') : null;
    if (!tbody) return;
    const headers = Array.from(th.parentElement.children);
    const colIdx = headers.indexOf(th);
    if (colIdx < 0) return;
    const rows = Array.from(tbody.querySelectorAll('tr'));
    if (rows.length <= 1 || (rows[0].children.length <= 1)) return;
    const dir = th.dataset.sortDir === 'desc' ? 'asc' : 'desc';
    headers.forEach(h => { delete h.dataset.sortDir; });
    th.dataset.sortDir = dir;
    const parseCell = tr => {
      const txt = (tr.children[colIdx]?.textContent || '').trim();
      const m = txt.match(/^-?\d+(?:\.\d+)?/);
      return { txt, num: m ? Number(m[0]) : NaN };
    };
    rows.sort((a, b) => {
      const ca = parseCell(a), cb = parseCell(b);
      const cmp = (!Number.isNaN(ca.num) && !Number.isNaN(cb.num))
        ? (ca.num - cb.num)
        : ca.txt.localeCompare(cb.txt, 'zh-CN');
      return dir === 'asc' ? cmp : -cmp;
    });
    rows.forEach(r => tbody.appendChild(r));
  });
}
</script>
</body>
</html>
"""


def render_snapshot_html(result: AnalysisResult) -> str:
    title = html.escape(f"SysDiagLens 诊断仪表盘 — {result.device.display_name}")
    return (
        SNAPSHOT_HTML_TEMPLATE.replace("__TITLE__", title)
        .replace("__JSON_DATA__", _safe_json_for_script(result.to_dict()))
    )


FLEET_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>SysDiagLens — 多设备与配件健康总览</title>
<style>
  :root { --bg:#f5f5f7; --card:#fff; --alt:#fbfbfd; --text:#1d1d1f; --muted:#6e6e73; --border:rgba(0,0,0,.08); --accent:#0071e3; --good:#16a34a; --warn:#d97706; --crit:#dc2626; }
  [data-theme="dark"] { --bg:#0d0d0f; --card:#18181c; --alt:#202026; --text:#f5f5f7; --muted:#a1a1a6; --border:rgba(255,255,255,.1); --accent:#2997ff; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","PingFang SC",sans-serif; background:var(--bg); color:var(--text); }
  .wrap { max-width:1200px; margin:28px auto 60px; padding:0 24px; }
  .header { display:flex; justify-content:space-between; align-items:center; margin-bottom:20px; flex-wrap:wrap; gap:12px; }
  .controls { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:20px; margin-bottom:16px; }
  .grid { display:grid; gap:14px; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); }
  .dev-card { background:var(--alt); border:1px solid var(--border); border-radius:14px; padding:16px; }
  .badge { display:inline-block; padding:2px 9px; border-radius:999px; font-size:12px; font-weight:600; background:rgba(0,113,227,.12); color:var(--accent); }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { padding:10px; text-align:left; border-bottom:1px solid var(--border); }
  th { color:var(--muted); font-size:12px; }
  code { background:var(--card); padding:2px 6px; border-radius:6px; border:1px solid var(--border); font-size:12px; }
  .btn { border:1px solid var(--border); background:var(--card); color:var(--text); padding:7px 12px; border-radius:10px; font-size:13px; cursor:pointer; }
  .btn.active { background:var(--accent); color:#fff; border-color:var(--accent); }
  .site-footer { max-width:1200px; margin:0 auto 42px; padding:18px 24px 0; border-top:1px solid var(--border); color:var(--muted); font-size:12px; line-height:1.65; }
  .site-footer p { margin:4px 0; }
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div>
      <h1 style="margin:0;font-size:22px;">◎ SysDiagLens 多设备与配件健康总览</h1>
      <div id="sub" style="color:var(--muted);font-size:13px;margin-top:4px;"></div>
    </div>
    <div class="controls">
      <button class="btn" id="privacyBtn" onclick="togglePrivacy()">🔓 序列号打码 (截图分享)</button>
      <button class="btn" onclick="toggleTheme()">切换深浅色</button>
    </div>
  </div>
  <div id="devices" class="grid"></div>
  <div class="card" style="margin-top:18px;">
    <h2 style="margin-top:0;font-size:16px;">全部关联配件档案</h2>
    <div style="overflow-x:auto;"><table><thead><tr><th>所属设备</th><th>类别</th><th>配件名称</th><th>型号</th><th>序列号</th><th>固件</th><th>最近活跃</th></tr></thead><tbody id="accBody"></tbody></table></div>
  </div>
</div>
<footer class="site-footer">
  <p><strong>免责声明与数据说明：</strong>本总览由独立开源工具 <strong>SysDiagLens</strong> 在本地离线解析生成，所有指标与硬件 BOM 信息仅供技术研究与日常自检参考，不代表官方检测结论或退换货依据。「序列号打码」开关仅遮盖页面显示层以便截图，HTML 源文件内仍包含完整原始数据，请勿直接公开传播报告原文件。</p>
  <p><strong>商标声明：</strong>SysDiagLens 与 Apple Inc. 及其关联公司无任何官方隶属、授权、背书或合作关系。Apple、iPhone、iPad、Mac、MacBook Air、MacBook Pro、Mac mini、Mac Studio、iMac、Apple Watch、Apple Vision Pro、AirPods、Apple Pencil、MagSafe、iOS、iPadOS、macOS、watchOS、visionOS、ProMotion、True Tone、Face ID、AirDrop、iCloud、Finder 等均为 Apple Inc. 在美国及其他国家或地区的商标或注册商标；其余第三方品牌归各自权利人所有。</p>
</footer>
<script>
const FLEET = __JSON_DATA__;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (v, suffix='') => (v === null || v === undefined || v === '') ? '-' : `${esc(v)}${esc(suffix)}`;
let privacyMasked = false;
try {
  const savedTheme = localStorage.getItem('sysdiag_lens_theme');
  if (savedTheme) document.documentElement.dataset.theme = savedTheme;
  privacyMasked = localStorage.getItem('sysdiag_lens_privacy') === '1';
} catch(e) {}
function toggleTheme() {
  const el = document.documentElement;
  const next = el.dataset.theme === 'dark' ? 'light' : 'dark';
  el.dataset.theme = next;
  try { localStorage.setItem('sysdiag_lens_theme', next); } catch(e) {}
}
function maskStr(raw, keepPrefix = 2) {
  const s = String(raw ?? '').trim();
  if (!s || s === '-') return s || '-';
  if (s.length <= keepPrefix) return '•'.repeat(s.length);
  return s.slice(0, keepPrefix) + '•'.repeat(Math.min(10, Math.max(4, s.length - keepPrefix)));
}
function redactable(raw, keepPrefix = 2) {
  const s = String(raw ?? '').trim();
  if (!s || s === '-') return esc(s || '-');
  const masked = maskStr(s, keepPrefix);
  return `<span class="redactable" data-raw="${esc(s)}" data-masked="${esc(masked)}">${esc(privacyMasked ? masked : s)}</span>`;
}
function applyPrivacyState() {
  document.querySelectorAll('.redactable').forEach(el => {
    el.textContent = privacyMasked ? el.dataset.masked : el.dataset.raw;
  });
  const btn = document.getElementById('privacyBtn');
  if (btn) {
    btn.classList.toggle('active', privacyMasked);
    btn.textContent = privacyMasked ? '🔒 已开启序列号打码' : '🔓 序列号打码 (截图分享)';
  }
}
function togglePrivacy() {
  privacyMasked = !privacyMasked;
  try { localStorage.setItem('sysdiag_lens_privacy', privacyMasked ? '1' : '0'); } catch(e) {}
  applyPrivacyState();
}
document.getElementById('sub').textContent = `更新时间 ${FLEET.generated_at ?? '-'} · 已纳管 ${FLEET.device_count ?? 0} 台设备 · ${FLEET.accessory_count ?? 0} 件关联配件`;
document.getElementById('devices').innerHTML = (FLEET.devices || []).map(d => {
  const sm = (d.latest_snapshot || {}).summary || {};
  const sc = fmt(d.latest_health_score);
  const cardTitle = d.alias || d.model_name || d.model_id;
  return `<div class="dev-card">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <span class="badge">${esc((d.platform || '').toUpperCase())}</span>
      <strong style="font-size:20px;">${sc} / 100</strong>
    </div>
    <h3 style="margin:10px 0 4px;">${cardTitle ? esc(cardTitle) : redactable(d.serial, 2)}</h3>
    <div style="font-size:12.5px;color:var(--muted);margin-bottom:10px;">
      <code>${redactable(d.serial, 2)}</code> · ${esc(d.model_name || d.model_id)} · ${esc(d.latest_os_version)} (${esc(d.latest_build_version)})
    </div>
    <div style="font-size:13px;line-height:1.7;">
      电池：<strong>${fmt(sm.ios_health_pct, '%')}</strong>（实测 ${fmt(sm.real_health_pct, '%')}，${fmt(sm.cycle_count, ' 次循环')}）<br/>
      存储：剩余 <strong>${fmt(sm.storage_avail_gb, ' GB')}</strong> / ${fmt(sm.storage_total_gb, ' GB')}（NAND EOL ${fmt(sm.nand_eol_pct, '%')}）<br/>
      供应链：<strong>${fmt(sm.avg_supplier_score, ' 分')}</strong>（${fmt(d.component_count)} 部件 · ${fmt(d.accessory_count)} 配件 · ${fmt(d.snapshot_count)} 快照）
    </div>
  </div>`;
}).join('');
document.getElementById('accBody').innerHTML = (FLEET.accessories || []).map(a => `
  <tr>
    <td><code>${redactable(a.host_serial, 2)}</code></td>
    <td><code>${esc(a.category)}</code></td>
    <td><strong>${esc(a.name)}</strong></td>
    <td><code>${esc(a.model || '-')}</code></td>
    <td><code>${redactable(a.serial || '-', 2)}</code></td>
    <td><code>${esc(a.firmware || '-')}</code></td>
    <td><code>${esc((a.last_seen_at||'').slice(0,19))}</code></td>
  </tr>`).join('');
applyPrivacyState();
</script>
</body>
</html>
"""


def render_fleet_html(fleet: dict[str, Any]) -> str:
    return FLEET_HTML_TEMPLATE.replace("__JSON_DATA__", _safe_json_for_script(fleet))
