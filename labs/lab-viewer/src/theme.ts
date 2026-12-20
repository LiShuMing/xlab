/**
 * Shared Anthropic-editorial warm-paper CSS theme, top navigation chrome,
 * and progressive client enhancements shared by DASHBOARD.html, ROADMAP.html,
 * and CHANGELOG.html.
 */

export type ActiveNavTab = "dashboard" | "roadmap" | "changelog" | "single";

export function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export function slugifyHeading(text: string): string {
  return (
    text
      .toLowerCase()
      .replace(/[`*_~]/g, "")
      .replace(/[^\p{L}\p{N}]+/gu, "-")
      .replace(/^-|-$/g, "") || "section"
  );
}

export function renderTopbarHtml(active: ActiveNavTab, rightChip?: string): string {
  const brandIcon = `<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20" /><path d="M8 7h8M8 11h6" /></svg>`;
  const navItem = (href: string, label: string, key: ActiveNavTab) =>
    `<a href="${href}"${active === key ? ' class="is-current" aria-current="page"' : ""}>${label}</a>`;

  const navLinks =
    active === "single"
      ? ""
      : `<nav class="topbar-nav" aria-label="站点导航">${navItem("DASHBOARD.html", "基准报告", "dashboard")}${navItem("ROADMAP.html", "路线图", "roadmap")}${navItem("CHANGELOG.html", "变更记录", "changelog")}</nav>`;

  const chipHtml = rightChip ? `<span class="topbar-chip">${escapeHtml(rightChip)}</span>` : "";

  return `<header class="topbar">
  <div class="topbar-inner">
    <a class="brand" href="DASHBOARD.html">${brandIcon}<span>xlab</span><span class="brand-sep">/</span><span class="brand-sub">Labs Journal</span></a>
    <div class="topbar-right">
      ${chipHtml}
      ${navLinks}
      <button type="button" class="theme-btn" data-theme-toggle aria-pressed="false">☾ 夜间纸面</button>
    </div>
  </div>
</header>`;
}

export function renderFooterHtml(note: string): string {
  return `<footer class="report-footer">
    <span>${note}</span>
    <span><a href="DASHBOARD.html">基准报告</a> · <a href="ROADMAP.html">路线图</a> · <a href="CHANGELOG.html">变更记录</a></span>
  </footer>`;
}

// Ultra-subtle uncoated cotton book-paper grain (100% offline SVG data URI)
const PAPER_GRAIN_URI =
  "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.82' numOctaves='3' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='180' height='180' filter='url(%23n)' opacity='0.032'/%3E%3C/svg%3E\")";

export const PAPER_THEME_CSS = `
  /* Anthropic-inspired warm editorial book-paper palette + generous Latin/CJK typography */
  :root {
    --font-serif: "Charter", "Iowan Old Style", "Newsreader", "Source Serif 4", Georgia, "Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", "STSong", serif;
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Noto Sans CJK SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", sans-serif;
    --font-mono: "JetBrains Mono", "SF Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;

    /* Warm oat / uncoated book-paper light mode (default) */
    --bg: #f4f1ea;
    --bg-glow: #faf7f0;
    --card: #fcfaf5;
    --subtle: #efeae0;
    --hover: #e9e3d5;
    --border: #ddd5c5;
    --border-soft: #eae3d4;
    --ink: #1a1816;
    --ink-2: #38332c;
    --muted: #696054;
    --nav-bg: rgba(244, 241, 234, 0.92);
    --table-head: rgba(239, 234, 224, 0.96);

    /* Signature warm terracotta + harmonious book-print pigments */
    --accent: #c96442;
    --accent-hover: #a84d2f;
    --accent-soft: rgba(201, 100, 66, 0.12);
    --accent-indigo: #c45d3b;
    --accent-emerald: #3f6f54;
    --accent-amber: #a86b1d;
    --accent-sky: #3b6478;
    --accent-slate: #696054;

    --bar-track: #e8e2d5;
    --bar-muted: #c2b9a8;
    --chart-grid: #e3dccd;
    --chart-grid-strong: #cdc4b2;
    --cell-bar: rgba(201, 100, 66, 0.11);
    --paper-sheen: inset 0 1px 0 rgba(255, 255, 255, 0.7);
    --shadow-paper: 0 1px 3px rgba(52, 40, 24, 0.055), 0 4px 14px rgba(52, 40, 24, 0.03);
  }
  html[data-theme="dark"] {
    /* Warm sepia-charcoal evening study mode (opt-in) */
    --bg: #1e1c19;
    --bg-glow: #25221e;
    --card: #26231f;
    --subtle: #2f2b25;
    --hover: #38332c;
    --border: #433c33;
    --border-soft: #363029;
    --ink: #f3efe6;
    --ink-2: #d6cfc2;
    --muted: #a89f90;
    --nav-bg: rgba(30, 28, 25, 0.92);
    --table-head: rgba(47, 43, 37, 0.96);

    --accent: #e08260;
    --accent-hover: #ec997b;
    --accent-soft: rgba(224, 130, 96, 0.16);
    --accent-indigo: #e08260;
    --accent-emerald: #74b088;
    --accent-amber: #dca24c;
    --accent-sky: #74acc6;
    --accent-slate: #a89f90;

    --bar-track: #322d27;
    --bar-muted: #5d5549;
    --chart-grid: #37312b;
    --chart-grid-strong: #51493f;
    --cell-bar: rgba(224, 130, 96, 0.16);
    --paper-sheen: inset 0 1px 0 rgba(255, 248, 236, 0.04);
    --shadow-paper: 0 1px 3px rgba(0, 0, 0, 0.24);
  }
  [data-accent="indigo"] { --domain-accent: var(--accent-indigo); --cell-bar: color-mix(in srgb, var(--accent-indigo) 11%, transparent); }
  [data-accent="emerald"] { --domain-accent: var(--accent-emerald); --cell-bar: color-mix(in srgb, var(--accent-emerald) 12%, transparent); }
  [data-accent="amber"] { --domain-accent: var(--accent-amber); --cell-bar: color-mix(in srgb, var(--accent-amber) 12%, transparent); }
  [data-accent="sky"] { --domain-accent: var(--accent-sky); --cell-bar: color-mix(in srgb, var(--accent-sky) 12%, transparent); }
  [data-accent="slate"] { --domain-accent: var(--accent-slate); --cell-bar: color-mix(in srgb, var(--accent-slate) 11%, transparent); }

  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  [id] { scroll-margin-top: 86px; }
  body {
    margin: 0;
    background-color: var(--bg);
    background-image:
      ${PAPER_GRAIN_URI},
      radial-gradient(ellipse 110% 55% at 50% 0%, var(--bg-glow) 0%, var(--bg) 72%);
    background-attachment: fixed;
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: 18px;
    line-height: 1.85;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { color: var(--accent-hover); text-decoration: underline; text-underline-offset: 3px; }
  a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }

  /* Sticky Warm Paper Top Bar */
  .topbar {
    position: sticky;
    top: 0;
    z-index: 30;
    height: 66px;
    background: var(--nav-bg);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 1500px;
    height: 100%;
    margin: 0 auto;
    padding: 0 28px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 18px;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    color: var(--ink);
    font-family: var(--font-serif);
    font-weight: 700;
    font-size: 20px;
    letter-spacing: -0.01em;
  }
  .brand:hover { color: var(--ink); text-decoration: none; }
  .brand-sep { color: var(--border); font-weight: 400; }
  .brand-sub { color: var(--muted); font-family: var(--font-sans); font-weight: 500; font-size: 16px; }
  .topbar-right { display: flex; align-items: center; gap: 18px; font-size: 16px; }
  .topbar-chip {
    font-family: var(--font-mono);
    font-size: 14.5px;
    color: var(--muted);
    background: var(--subtle);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 4px 14px;
    white-space: nowrap;
  }
  .topbar-nav { display: flex; align-items: center; gap: 6px; }
  .topbar-nav a {
    color: var(--ink-2);
    font-weight: 500;
    padding: 6px 14px;
    border-radius: 8px;
    transition: background 0.14s ease, color 0.14s ease;
  }
  .topbar-nav a:hover { background: var(--hover); color: var(--ink); text-decoration: none; }
  .topbar-nav a.is-current {
    background: var(--accent-soft);
    color: var(--accent);
    font-weight: 600;
  }
  .theme-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: var(--card);
    color: var(--ink-2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 6px 14px;
    font-family: var(--font-sans);
    font-size: 15px;
    font-weight: 500;
    cursor: pointer;
    box-shadow: var(--paper-sheen);
  }
  .theme-btn:hover { background: var(--hover); color: var(--ink); }

  /* Two-Column Editorial Book Layout */
  .page-layout {
    max-width: 1500px;
    margin: 0 auto;
    padding: 38px 28px 96px;
    display: grid;
    grid-template-columns: 288px minmax(0, 1fr);
    gap: 44px;
    align-items: start;
  }
  .single-page {
    max-width: 1100px;
    margin: 0 auto;
    padding: 38px 28px 84px;
  }
  .page-content { min-width: 0; max-width: 1090px; }

  /* Sticky Left Table of Contents */
  .toc-sidebar {
    position: sticky;
    top: 90px;
    max-height: calc(100vh - 114px);
    overflow-y: auto;
    padding: 18px 16px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 13px;
    box-shadow: var(--paper-sheen), var(--shadow-paper);
    font-size: 16px;
  }
  .toc-drawer { margin: 0; }
  .toc-drawer > summary {
    list-style: none;
    cursor: pointer;
    font-family: var(--font-serif);
    font-size: 16.5px;
    font-weight: 700;
    color: var(--ink);
    padding: 2px 8px 10px;
    margin-bottom: 10px;
    border-bottom: 1px solid var(--border-soft);
  }
  .toc-drawer > summary::-webkit-details-marker { display: none; }
  .toc-filter {
    width: 100%;
    margin: 0 0 12px;
    padding: 8px 12px;
    font-size: 15px;
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 8px;
  }
  .toc-filter::placeholder { color: var(--muted); }
  .toc-list { list-style: none; margin: 0; padding: 0; }
  .toc-group { margin-top: 14px; }
  .toc-link {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 10px;
    border-radius: 7px;
    color: var(--muted);
    line-height: 1.48;
    text-decoration: none;
    transition: background 0.12s ease, color 0.12s ease;
  }
  .toc-link:hover { background: var(--hover); color: var(--ink); text-decoration: none; }
  .toc-link.is-active {
    background: var(--accent-soft);
    color: var(--accent);
    font-weight: 600;
  }
  .toc-domain-link {
    color: var(--ink);
    font-weight: 600;
    font-size: 16px;
    margin-bottom: 4px;
  }
  .toc-sublist {
    list-style: none;
    margin: 4px 0 0 12px;
    padding: 0 0 0 10px;
    border-left: 1px solid var(--border);
  }
  .toc-item-link {
    font-family: var(--font-mono);
    font-size: 15.5px;
    padding: 5px 9px;
  }
  .toc-doc-sub {
    font-family: var(--font-sans);
    font-size: 15px;
    padding: 5px 9px;
  }
  .toc-footer {
    margin-top: 16px;
    padding: 12px 8px 0;
    border-top: 1px solid var(--border-soft);
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
    font-size: 15px;
  }
  .toc-footer a { color: var(--muted); }
  .toc-footer a:hover { color: var(--accent); }

  .accent-dot {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--domain-accent, var(--accent));
    flex-shrink: 0;
  }

  /* Editorial Masthead */
  .doc-header { margin-bottom: 36px; }
  .doc-header h1 {
    margin: 0 0 14px;
    font-family: var(--font-serif);
    font-size: 40px;
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.24;
    color: var(--ink);
  }
  .doc-meta {
    font-family: var(--font-mono);
    font-size: 15.5px;
    color: var(--muted);
    margin: 0 0 18px;
    line-height: 1.65;
  }
  .doc-intro {
    margin: 0;
    max-width: 68ch;
    color: var(--ink-2);
    font-size: 18px;
    line-height: 1.85;
  }
  .doc-caveat {
    margin: 18px 0 0;
    padding: 16px 20px;
    max-width: 68ch;
    background: var(--subtle);
    border: 1px solid var(--border);
    border-left: 3.5px solid var(--accent);
    border-radius: 9px;
    font-size: 16.5px;
    color: var(--ink-2);
    line-height: 1.78;
  }

  /* Highlight Cards */
  .highlights-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 15px;
    margin: 28px 0 38px;
  }
  .highlight-card {
    display: flex;
    flex-direction: column;
    gap: 7px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 13px;
    padding: 20px 22px;
    box-shadow: var(--paper-sheen), var(--shadow-paper);
    color: inherit;
    text-decoration: none;
    transition: border-color 0.14s ease, transform 0.14s ease;
  }
  .highlight-card:hover {
    border-color: var(--domain-accent, var(--accent));
    transform: translateY(-1px);
    text-decoration: none;
  }
  .highlight-top {
    display: flex;
    align-items: center;
    gap: 8px;
    font-family: var(--font-mono);
    font-size: 15.5px;
    font-weight: 600;
    color: var(--muted);
  }
  .highlight-stat {
    font-family: var(--font-serif);
    font-size: 34px;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    line-height: 1.18;
  }
  .highlight-cap { font-size: 15.5px; color: var(--muted); line-height: 1.52; }

  /* Sections & Paper Cards */
  .section-block { margin-bottom: 42px; }
  .domain-block { margin-top: 56px; }
  .domain-head {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 8px;
  }
  .section-block > h2, .domain-head h2 {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 29px;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--ink);
    line-height: 1.3;
  }
  .domain-desc {
    margin: 8px 0 24px;
    max-width: 68ch;
    color: var(--ink-2);
    font-size: 18px;
    line-height: 1.85;
  }

  .bench-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 30px 34px;
    margin-bottom: 26px;
    box-shadow: var(--paper-sheen), var(--shadow-paper);
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    padding-bottom: 16px;
    margin-bottom: 20px;
    border-bottom: 1px solid var(--border-soft);
  }
  .card-head h3 {
    margin: 0 0 6px;
    display: inline-flex;
    align-items: center;
    gap: 10px;
    font-family: var(--font-serif);
    font-size: 23px;
    font-weight: 700;
    letter-spacing: -0.01em;
    color: var(--ink);
    line-height: 1.35;
  }
  .entry-meta {
    font-family: var(--font-mono);
    font-size: 15px;
    color: var(--muted);
  }
  .entry-prose {
    margin: 0 0 24px;
    max-width: 68ch;
    color: var(--ink-2);
    font-size: 18px;
    line-height: 1.85;
  }

  /* Subsections, Charts & Tables */
  .sub-section { margin: 26px 0 30px; }
  .sub-section:last-of-type { margin-bottom: 10px; }
  .sub-section > h4 {
    margin: 0 0 12px;
    font-size: 18px;
    font-weight: 600;
    color: var(--ink);
  }
  figure.chart {
    margin: 10px 0 18px;
    padding: 20px 22px;
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    border-radius: 11px;
  }
  .bar-svg { max-width: 920px; display: block; }
  .chart-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 14px;
  }
  .chart-title {
    font-family: var(--font-mono);
    font-size: 16.5px;
    font-weight: 600;
    color: var(--ink);
  }
  .chart-hint { font-size: 15px; color: var(--muted); }
  .svg-grid { stroke: var(--chart-grid); stroke-width: 1; }
  .svg-grid-strong { stroke: var(--chart-grid-strong); stroke-width: 1; }
  .svg-label { fill: var(--ink-2); font-size: 15px; font-family: var(--font-mono); }
  .svg-track { fill: var(--bar-track); }
  .svg-bar { fill: var(--bar-muted); }
  .svg-bar-best { fill: var(--domain-accent, var(--accent)); }
  .svg-val { fill: var(--ink-2); font-size: 15px; font-family: var(--font-mono); }
  .svg-val-best { fill: var(--ink); font-size: 15px; font-weight: 600; font-family: var(--font-mono); }
  .svg-ratio { fill: var(--muted); font-size: 14px; font-family: var(--font-mono); }
  .svg-ratio-best { fill: var(--domain-accent, var(--accent)); font-size: 14px; font-weight: 600; font-family: var(--font-mono); }
  .svg-trend-line { stroke: var(--accent); stroke-width: 2.3; stroke-linecap: round; stroke-linejoin: round; }
  .svg-trend-area { fill: var(--accent-soft); }
  .svg-trend-dot { fill: var(--accent); stroke: var(--card); stroke-width: 2; }
  .trend-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 18px; margin-top: 14px; }

  .explorer-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    margin: 14px 0;
    font-size: 15.5px;
    color: var(--muted);
  }
  .explorer-controls input, .explorer-controls select, .explorer-controls button {
    font-family: var(--font-sans);
    background: var(--card);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 13px;
    font-size: 15.5px;
  }
  .explorer-controls input { min-width: 230px; }
  .explorer-controls button { cursor: pointer; color: var(--ink-2); }
  .explorer-controls button:hover { background: var(--hover); color: var(--ink); }

  .table-wrap {
    width: 100%;
    overflow-x: auto;
    max-height: 540px;
    border: 1px solid var(--border);
    border-radius: 10px;
    margin-bottom: 16px;
  }
  table { width: 100%; border-collapse: collapse; font-size: 16.5px; background: var(--card); }
  th, td {
    text-align: left;
    padding: 12px 15px;
    border-bottom: 1px solid var(--border-soft);
    white-space: nowrap;
  }
  td.wrap-cell { white-space: normal; min-width: 260px; max-width: 440px; color: var(--ink-2); line-height: 1.7; font-size: 16px; }
  td.case-cell {
    font-family: var(--font-mono);
    font-size: 16px;
    font-weight: 600;
    color: var(--ink);
  }
  td.num {
    font-family: var(--font-mono);
    font-size: 16px;
    font-variant-numeric: tabular-nums;
    text-align: right;
    color: var(--ink-2);
  }
  td.cell-bar {
    background-image: linear-gradient(90deg, var(--cell-bar) var(--bar-pct), transparent var(--bar-pct));
    background-repeat: no-repeat;
  }
  td.cell-bar.is-best {
    color: var(--domain-accent, var(--accent));
    font-weight: 700;
  }
  td.bool-cell { font-family: var(--font-mono); font-size: 15.5px; color: var(--muted); }
  thead th {
    position: sticky;
    top: 0;
    background: var(--table-head);
    backdrop-filter: blur(8px);
    color: var(--muted);
    font-family: var(--font-mono);
    font-size: 15px;
    font-weight: 600;
    z-index: 1;
    border-bottom: 1px solid var(--border);
  }
  thead th.col-primary { color: var(--ink); }
  tbody tr:hover { background: var(--hover); }
  .dir-arrow { color: var(--domain-accent, var(--accent)); font-weight: 700; }

  .cat-tag {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 15.5px;
    color: var(--ink-2);
    font-weight: 500;
  }

  /* Collapsible Secondary Details */
  .more-sections, .quiet-details {
    margin-top: 16px;
    padding: 13px 18px;
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    border-radius: 10px;
    font-size: 16px;
    color: var(--ink-2);
  }
  .more-sections > summary, .quiet-details > summary {
    cursor: pointer;
    color: var(--muted);
    font-weight: 500;
    user-select: none;
  }
  .more-sections > summary { color: var(--domain-accent, var(--accent)); font-weight: 600; }
  .more-sections-body { margin-top: 14px; }
  .quiet-details ul { margin: 10px 0 0; padding-left: 22px; color: var(--muted); font-size: 15.5px; line-height: 1.78; }
  .quiet-details li { margin-bottom: 5px; }

  .badges { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
  .badge {
    background: var(--subtle);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 4px 11px;
    font-size: 15px;
    font-family: var(--font-mono);
    color: var(--ink-2);
  }

  code {
    font-family: var(--font-mono);
    font-size: 0.92em;
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    padding: 1px 6px;
    border-radius: 5px;
    color: var(--ink);
  }

  /* Editorial Long-Form Prose (ROADMAP.html & CHANGELOG.html) */
  .doc-article {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 40px 46px;
    box-shadow: var(--paper-sheen), var(--shadow-paper);
  }
  .doc-article h1 {
    margin: 0 0 18px;
    font-family: var(--font-serif);
    font-size: 38px;
    line-height: 1.25;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .doc-article h2 {
    margin: 44px 0 16px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--border);
    font-family: var(--font-serif);
    font-size: 28px;
    line-height: 1.3;
    color: var(--ink);
  }
  .doc-article h3 {
    margin: 30px 0 12px;
    font-family: var(--font-serif);
    font-size: 22px;
    line-height: 1.35;
    color: var(--ink);
  }
  .doc-article h4 { margin: 22px 0 8px; font-size: 18px; font-weight: 600; color: var(--ink); }
  .doc-article p { margin: 0 0 18px; max-width: 70ch; color: var(--ink-2); }
  .doc-article blockquote {
    margin: 20px 0 24px;
    padding: 15px 20px;
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    border-left: 3.5px solid var(--accent);
    border-radius: 0 9px 9px 0;
    color: var(--ink-2);
    font-size: 16.5px;
    line-height: 1.78;
  }
  .doc-article blockquote p:last-child { margin-bottom: 0; }
  .doc-article ul, .doc-article ol { margin: 0 0 20px; padding-left: 26px; color: var(--ink-2); }
  .doc-article li { margin-bottom: 10px; max-width: 70ch; }
  .doc-article ul.sub-list { margin: 10px 0 4px; padding-left: 22px; }
  .doc-article ul.sub-list > li { margin-bottom: 7px; font-size: 17px; }
  .doc-article li.task-item {
    list-style: none;
    margin-left: -24px;
    display: flex;
    gap: 11px;
    align-items: flex-start;
  }
  .doc-article ul.sub-list > li.task-item { margin-left: -20px; }
  .task-body { flex: 1; min-width: 0; }
  .task-mark, .status-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 24px;
    height: 24px;
    padding: 0 6px;
    border-radius: 6px;
    font-family: var(--font-mono);
    font-size: 14px;
    font-weight: 700;
    line-height: 1;
    flex-shrink: 0;
  }
  .task-mark { margin-top: 5px; }
  .status-pill { vertical-align: middle; margin-right: 4px; }
  .task-done, .status-done { background: rgba(63, 111, 84, 0.14); color: var(--accent-emerald); }
  .task-wip, .status-wip { background: rgba(168, 107, 29, 0.15); color: var(--accent-amber); }
  .task-todo, .status-todo { background: var(--subtle); color: var(--muted); border: 1px solid var(--border); }
  .status-handoff { background: rgba(59, 100, 120, 0.14); color: var(--accent-sky); }
  .doc-ref {
    font-family: var(--font-mono);
    font-size: 0.9em;
    color: var(--ink);
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    padding: 1px 6px;
    border-radius: 5px;
  }
  .doc-article hr { border: none; border-top: 1px solid var(--border); margin: 34px 0; }
  .doc-article pre {
    margin: 18px 0 24px;
    padding: 18px 22px;
    background: var(--subtle);
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow-x: auto;
    line-height: 1.68;
  }
  .doc-article pre code { background: none; border: none; padding: 0; font-size: 15.5px; }
  .doc-article table th { font-family: var(--font-sans); font-size: 15.5px; color: var(--ink); }
  .doc-article table td { white-space: normal; line-height: 1.7; font-size: 16px; }

  .report-footer {
    margin-top: 54px;
    padding-top: 22px;
    border-top: 1px solid var(--border);
    color: var(--muted);
    font-size: 15px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 12px;
  }

  @media (max-width: 1120px) {
    .page-layout { grid-template-columns: minmax(0, 1fr); gap: 24px; padding: 24px 18px 64px; }
    .toc-sidebar { position: static; max-height: none; }
    .highlights-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media (max-width: 720px) {
    .topbar-chip { display: none; }
    .trend-grid, .highlights-grid { grid-template-columns: 1fr; }
    .bench-card, .doc-article { padding: 22px 18px; }
    .card-head { flex-direction: column; gap: 8px; }
    .doc-header h1, .doc-article h1 { font-size: 30px; }
  }
  @media print {
    .topbar, .toc-sidebar, .explorer-controls { display: none !important; }
    body { background: #ffffff; background-image: none; }
    .page-layout { display: block; padding: 0; }
    .bench-card, .doc-article { box-shadow: none; break-inside: avoid; }
    .table-wrap { max-height: none; overflow: visible; }
  }
`;

export const ENHANCE_UI_JS = `(() => {
  'use strict';
  const root = document.documentElement;
  const themeBtn = document.querySelector('[data-theme-toggle]');
  const syncBtn = () => {
    if (!themeBtn) return;
    const isDark = root.dataset.theme === 'dark';
    themeBtn.textContent = isDark ? '☀ 日间纸面' : '☾ 夜间纸面';
    themeBtn.setAttribute('aria-pressed', String(isDark));
  };
  let saved = null;
  try { saved = localStorage.getItem('xlab-dashboard-theme'); } catch {}
  root.dataset.theme = saved === 'dark' ? 'dark' : 'light';
  syncBtn();
  themeBtn?.addEventListener('click', () => {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('xlab-dashboard-theme', root.dataset.theme); } catch {}
    syncBtn();
  });

  const tocFilter = document.querySelector('[data-toc-filter]');
  const tocItems = Array.from(document.querySelectorAll('.toc-sidebar .toc-sublist > li'));
  tocFilter?.addEventListener('input', () => {
    const q = (tocFilter.value || '').trim().toLocaleLowerCase();
    for (const li of tocItems) {
      li.hidden = q.length > 0 && !(li.textContent || '').toLocaleLowerCase().includes(q);
    }
  });

  const links = Array.from(document.querySelectorAll('.toc-sidebar a.toc-link[href^="#"]'));
  if (!links.length) return;
  const byId = new Map();
  for (const link of links) {
    const id = link.getAttribute('href').slice(1);
    if (id) byId.set(id, link);
  }
  const setActive = (id) => {
    const target = byId.get(id);
    if (!target) return;
    for (const link of links) link.classList.toggle('is-active', link === target);
    target.scrollIntoView({ block: 'nearest' });
  };
  for (const link of links) {
    link.addEventListener('click', () => setActive(link.getAttribute('href').slice(1)));
  }
  if ('IntersectionObserver' in window) {
    const targets = Array.from(byId.keys())
      .map((id) => document.getElementById(id))
      .filter(Boolean);
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible.length > 0 && visible[0].target.id) {
          setActive(visible[0].target.id);
        }
      },
      { rootMargin: '-12% 0px -70% 0px', threshold: 0 },
    );
    for (const el of targets) observer.observe(el);
  }
  if (location.hash.length > 1) setActive(decodeURIComponent(location.hash.slice(1)));
  else if (links[0]) setActive(links[0].getAttribute('href').slice(1));
})();`;
