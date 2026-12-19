"""Self-contained offline HTML / Markdown / JSON observability report engine.

Follows a calm deep-navy / teal visual baseline (no external CDN, fonts, or JS frameworks),
providing reusable KPI cards, inline SVG trend/bar charts, filterable trace explorers, and
layered drill-down details for boundary ladders, deep-reasoning suites, and repo-patch runs.
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Palette for multi-series SVG charts (high contrast on white background, colorblind-aware).
SERIES_COLORS: tuple[str, ...] = (
    "#11666b",  # teal
    "#1e4f8a",  # navy blue
    "#c2621d",  # burnt amber
    "#7c3a7d",  # plum
    "#2e7d4f",  # forest green
    "#ab3a2e",  # crimson
)

OBSERVABILITY_CSS = """\
:root {
  color-scheme: light;
  --ink: #172c40;
  --muted: #5e7081;
  --line: #dce5ed;
  --accent: #11666b;
  --paper: #f3f6fa;
  --header: #112f41;
  --ok-bg: #e4f4ec;
  --ok-ink: #14694a;
  --warn-bg: #fff5e3;
  --warn-ink: #8f5b14;
  --bad-bg: #fdebe9;
  --bad-ink: #a33227;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font: 14px/1.65 system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
header {
  padding: 32px max(24px, calc((100vw - 1480px) / 2));
  background: var(--header);
  color: #f3fafc;
}
header .muted { color: #b8cbd4; }
.eyebrow { letter-spacing: .12em; font-size: 11px; color: #8ddad1; text-transform: uppercase; }
h1 { font-size: 28px; line-height: 1.25; margin: 10px 0 8px; }
h2 { font-size: 20px; margin: 0 0 14px; }
h3 { font-size: 16px; margin: 20px 0 10px; }
h4 { margin: 14px 0 8px; font-size: 14px; }
p { margin: 8px 0; }
p, li, h1, h2, h3, .card strong { overflow-wrap: anywhere; }
main { max-width: 1540px; padding: 0 24px 40px; margin: auto; }
nav { display: flex; gap: 20px; padding: 14px 4px; flex-wrap: wrap; }
a { color: #076673; text-underline-offset: 3px; overflow-wrap: anywhere; }
a:hover { color: #073b46; }
section {
  background: #ffffff;
  padding: 22px 24px;
  border: 1px solid var(--line);
  border-radius: 10px;
  margin: 0 0 20px;
  scroll-margin-top: 12px;
}
section h2 small { display: block; font-size: 12px; font-weight: 400; margin-top: 3px; }
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr));
  gap: 14px;
  margin-bottom: 18px;
}
.card {
  border: 1px solid var(--line);
  border-top: 3px solid var(--accent);
  padding: 14px 16px;
  border-radius: 6px;
  min-width: 0;
  background: #ffffff;
}
.card.card-warn { border-top-color: #b67b29; }
.card.card-bad { border-top-color: #ab3a2e; }
.card.card-ok { border-top-color: #147151; }
.card strong { display: block; font-size: 28px; line-height: 1.2; font-variant-numeric: tabular-nums; }
.card span { display: block; margin-top: 5px; font-size: 13px; }
small, .muted, .card small { color: var(--muted); }
.notice {
  border-left: 4px solid #b67b29;
  background: #fff7e9;
  padding: 12px 16px;
  margin: 12px 0;
  border-radius: 3px;
}
.notice.notice-info { border-left-color: var(--accent); background: #edf7f7; }
.pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}
.pill-ok { background: var(--ok-bg); color: var(--ok-ink); }
.pill-warn { background: var(--warn-bg); color: var(--warn-ink); }
.pill-bad { background: var(--bad-bg); color: var(--bad-ink); }
.pill-neutral { background: #e8eff4; color: #3d5263; }
.controls {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  align-items: end;
  background: #f3f7f9;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 6px;
  margin-bottom: 10px;
}
.controls label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
input, select, button {
  font: inherit;
  padding: 7px 9px;
  border: 1px solid #bdcbd5;
  border-radius: 4px;
  background: #ffffff;
  color: var(--ink);
  max-width: 100%;
}
input { width: 240px; }
button { cursor: pointer; }
button:hover { background: #e8f2f2; }
:is(input, select, button, a, summary):focus-visible { outline: 2px solid #278f91; outline-offset: 2px; }
[data-report-count] { font-size: 12px; color: var(--muted); margin: 4px 0 8px; }
.table-scroll {
  overflow: auto;
  max-width: 100%;
  border: 1px solid var(--line);
  border-radius: 5px;
  margin: 12px 0;
}
.table-scroll > table { border: 0; margin: 0; width: 100%; }
table {
  border-collapse: collapse;
  font-size: 12.5px;
  width: 100%;
  margin: 12px 0;
  font-variant-numeric: tabular-nums;
}
th, td { border: 1px solid var(--line); padding: 8px 10px; text-align: left; vertical-align: top; }
th { background: #edf3f7; font-weight: 600; white-space: nowrap; }
tbody tr:nth-child(even) { background: #fafcfd; }
tbody tr:hover { background: #eef7f8; }
.index { max-height: 620px; }
.index thead th { position: sticky; top: 0; z-index: 1; }
.numeric { text-align: right; white-space: nowrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.up { color: #ab3a2e; }
.down { color: #147151; }
.chart-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 460px), 1fr));
  gap: 16px;
  margin: 14px 0;
}
.chart-box {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 14px 16px;
  background: #fbfdfe;
  min-width: 0;
}
.chart-box h3 { margin: 0 0 8px; font-size: 15px; }
.chart-box svg { display: block; width: 100%; height: auto; }
.chart-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--muted);
  margin-top: 8px;
}
.legend-dot {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  margin-right: 5px;
  vertical-align: middle;
}
details {
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 10px 12px;
  margin: 10px 0;
  background: #ffffff;
}
summary { cursor: pointer; overflow-wrap: anywhere; }
summary:hover { color: var(--accent); }
.report-item { scroll-margin-top: 16px; }
.report-item:target > details { border-color: var(--accent); box-shadow: 0 0 0 2px #d6eeed; }
.detail-body { padding: 8px 4px 2px; }
.sides { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; }
.sides > div { min-width: 0; border: 1px solid var(--line); border-radius: 6px; padding: 12px; }
pre {
  white-space: pre;
  overflow: auto;
  max-height: 480px;
  background: #f5f8fb;
  padding: 12px 14px;
  font: 12px/1.6 ui-monospace, SFMono-Regular, Menlo, monospace;
  border: 1px solid var(--line);
  border-radius: 4px;
}
code { font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; overflow-wrap: anywhere; }
.diff-add { color: #126537; background: #e3f3e7; display: block; }
.diff-del { color: #a43129; background: #fbeae7; display: block; }
.bar-track {
  display: inline-block;
  width: 90px;
  height: 8px;
  background: #e4ecf2;
  border-radius: 4px;
  overflow: hidden;
  vertical-align: middle;
  margin-right: 6px;
}
.bar-fill { display: block; height: 100%; background: var(--accent); }
.bar-fill.bad { background: #ab3a2e; }
.bar-fill.warn { background: #c27c1d; }
footer { font-size: 11px; color: var(--muted); padding: 10px 4px; }
[hidden] { display: none !important; }
@media (max-width: 850px) {
  main { padding: 0 10px 24px; }
  header { padding: 24px 16px; }
  h1 { font-size: 22px; }
  section { padding: 15px; }
  .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .sides { grid-template-columns: minmax(0, 1fr); }
  .controls { display: grid; grid-template-columns: minmax(0, 1fr); }
  .controls label, input, select { width: 100%; }
}
@media (max-width: 380px) {
  .cards { grid-template-columns: minmax(0, 1fr); }
}
@media print {
  body, header { background: #ffffff; color: var(--ink); }
  nav, .controls { display: none; }
  .table-scroll, .index { max-height: none; overflow: visible; }
  a { color: inherit; }
}
"""

OBSERVABILITY_JS = """\
(() => {
  'use strict';
  for (const root of document.querySelectorAll('[data-report-explorer]')) {
    const table = root.querySelector('table[data-report-table]');
    const body = table?.tBodies[0];
    if (!body) continue;
    const rows = Array.from(body.rows);
    const originalOrder = new Map(rows.map((row, idx) => [row, idx]));
    const search = root.querySelector('[data-report-search]');
    const filters = Array.from(root.querySelectorAll('[data-report-filter]'));
    const sort = root.querySelector('[data-report-sort]');
    const controls = [search, ...filters, sort].filter(Boolean);
    const defaults = new Map(controls.map(c => [c, c.value]));
    const count = root.querySelector('[data-report-count]');
    function num(row, key) {
      const raw = row.dataset[key];
      if (raw == null || raw.trim() === '') return null;
      const v = Number(raw);
      return Number.isFinite(v) ? v : null;
    }
    function update() {
      const text = (search?.value || '').trim().toLocaleLowerCase();
      const [key, dir] = (sort?.value || '').split(':');
      const ordered = [...rows].sort((a, b) => {
        if (!key) return originalOrder.get(a) - originalOrder.get(b);
        const av = num(a, key), bv = num(b, key);
        if (av === null && bv !== null) return 1;
        if (bv === null && av !== null) return -1;
        if (av !== null && bv !== null && av !== bv) {
          return (av - bv) * (dir === 'desc' ? -1 : 1);
        }
        return originalOrder.get(a) - originalOrder.get(b);
      });
      let visible = 0;
      const frag = document.createDocumentFragment();
      for (const row of ordered) {
        const hay = (row.dataset.search ?? row.textContent).toLocaleLowerCase();
        row.hidden = !hay.includes(text) || filters.some(c => {
          const sel = c.value;
          return sel !== 'all' && !(row.dataset[c.dataset.reportFilter] || '').split(/\\s+/).includes(sel);
        });
        if (!row.hidden) visible++;
        frag.appendChild(row);
      }
      body.appendChild(frag);
      if (count) count.textContent = `显示 ${visible} / ${rows.length} 条；筛选仅改变可见行，不改变全局合计。`;
    }
    for (const c of controls) c.addEventListener(c === search ? 'input' : 'change', update);
    root.querySelector('[data-report-reset]')?.addEventListener('click', () => {
      for (const c of controls) c.value = defaults.get(c);
      update();
    });
    update();
  }
  function reveal() {
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
    const node = document.getElementById(id);
    if (!node) return;
    for (let p = node; p; p = p.parentElement) if (p.tagName === 'DETAILS') p.open = true;
    const detail = node.querySelector(':scope > details');
    if (detail) detail.open = true;
    requestAnimationFrame(() => node.scrollIntoView({ block: 'start' }));
  }
  document.addEventListener('click', ev => {
    const link = ev.target.closest?.('a[href^="#"]');
    if (link && link.hash === location.hash) reveal();
  });
  addEventListener('hashchange', reveal);
  reveal();
})();
"""


def esc(value: Any) -> str:
    """Safely HTML-escape any dynamic text or attribute value."""
    return html.escape("" if value is None else str(value), quote=True)


def percentile(values: Sequence[float], q: float) -> float:
    """Compute nearest-rank percentile (q in [0, 1]) rounded to 1 decimal."""
    clean = [float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(float(v))]
    if not clean:
        return 0.0
    ordered = sorted(clean)
    idx = max(0, math.ceil(q * len(ordered)) - 1)
    return round(ordered[idx], 1)


@dataclass(frozen=True)
class KPICard:
    """Single top-level observability summary card."""

    value: str
    label: str
    subtext: str = ""
    tone: str = "neutral"  # neutral | ok | warn | bad


def render_kpi_cards(cards: Sequence[KPICard]) -> str:
    parts = ['<div class="cards">']
    for card in cards:
        cls = "card"
        if card.tone in {"ok", "warn", "bad"}:
            cls += f" card-{card.tone}"
        sub = f"<small>{esc(card.subtext)}</small>" if card.subtext else ""
        parts.append(
            f'<div class="{cls}"><strong>{esc(card.value)}</strong>'
            f"<span>{esc(card.label)}</span>{sub}</div>"
        )
    parts.append("</div>")
    return "\n".join(parts)


def render_pill(label: str, tone: str = "neutral") -> str:
    cls = tone if tone in {"ok", "warn", "bad", "neutral"} else "neutral"
    return f'<span class="pill pill-{cls}">{esc(label)}</span>'


def render_pct_bar(pct: float, *, warn_below: float = 80.0, bad_below: float = 50.0) -> str:
    clamped = max(0.0, min(100.0, float(pct)))
    cls = "bar-fill"
    if clamped < bad_below:
        cls += " bad"
    elif clamped < warn_below:
        cls += " warn"
    return (
        f'<span class="bar-track" aria-hidden="true">'
        f'<span class="{cls}" style="width:{clamped:.1f}%"></span></span>'
        f"<span>{clamped:.1f}%</span>"
    )


def render_svg_line_chart(
    *,
    title: str,
    x_labels: Sequence[str],
    series: Sequence[Mapping[str, Any]],
    y_unit: str = "",
    y_min: float | None = 0.0,
    y_max: float | None = None,
    width: int = 560,
    height: int = 230,
) -> str:
    """Render an offline inline SVG multi-series line chart inside a chart-box."""
    if not x_labels or not series:
        return f'<div class="chart-box"><h3>{esc(title)}</h3><p class="muted">无数据</p></div>'

    pad_l, pad_r, pad_t, pad_b = 54, 22, 18, 36
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    all_vals: list[float] = []
    for s in series:
        for v in s.get("values") or []:
            if v is not None and math.isfinite(float(v)):
                all_vals.append(float(v))
    if not all_vals:
        return f'<div class="chart-box"><h3>{esc(title)}</h3><p class="muted">无有效数值</p></div>'

    lo = float(y_min) if y_min is not None else min(all_vals)
    hi = float(y_max) if y_max is not None else max(all_vals)
    if hi <= lo:
        hi = lo + 1.0
    if y_max is None:
        hi = hi * 1.12

    n_x = len(x_labels)

    def _x(idx: int) -> float:
        if n_x <= 1:
            return pad_l + plot_w / 2.0
        return pad_l + (idx / (n_x - 1)) * plot_w

    def _y(val: float) -> float:
        ratio = (val - lo) / (hi - lo)
        return pad_t + plot_h - max(0.0, min(1.0, ratio)) * plot_h

    svg_parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">',
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" '
        f'fill="#ffffff" stroke="#dce5ed" stroke-width="1"/>',
    ]

    # Horizontal grid lines (4 intervals)
    for step in range(5):
        val = lo + (hi - lo) * (step / 4.0)
        yy = _y(val)
        label_str = f"{val:.0f}{y_unit}" if abs(val) >= 10 or val == int(val) else f"{val:.1f}{y_unit}"
        svg_parts.append(
            f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{pad_l + plot_w}" y2="{yy:.1f}" '
            f'stroke="#edf2f7" stroke-width="1"/>'
        )
        svg_parts.append(
            f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" '
            f'font-size="10.5" fill="#5e7081" font-family="ui-monospace, monospace">'
            f"{esc(label_str)}</text>"
        )

    # X-axis labels
    for idx, x_lbl in enumerate(x_labels):
        xx = _x(idx)
        svg_parts.append(
            f'<line x1="{xx:.1f}" y1="{pad_t + plot_h}" x2="{xx:.1f}" y2="{pad_t + plot_h + 4}" '
            f'stroke="#9eb0be" stroke-width="1"/>'
        )
        svg_parts.append(
            f'<text x="{xx:.1f}" y="{height - 10}" text-anchor="middle" '
            f'font-size="10.5" fill="#445869" font-family="ui-monospace, monospace">'
            f"{esc(x_lbl)}</text>"
        )

    legend_items: list[str] = []
    for s_idx, s in enumerate(series):
        color = str(s.get("color") or SERIES_COLORS[s_idx % len(SERIES_COLORS)])
        name = str(s.get("label") or f"series-{s_idx + 1}")
        vals = list(s.get("values") or [])
        pts: list[tuple[float, float, float]] = []
        for idx, raw_v in enumerate(vals[:n_x]):
            if raw_v is None or not math.isfinite(float(raw_v)):
                continue
            v = float(raw_v)
            pts.append((_x(idx), _y(v), v))
        if len(pts) >= 2:
            d = " ".join(
                f"{'M' if i == 0 else 'L'}{px:.1f},{py:.1f}" for i, (px, py, _) in enumerate(pts)
            )
            svg_parts.append(
                f'<path d="{d}" fill="none" stroke="{esc(color)}" stroke-width="2.2" '
                f'stroke-linejoin="round" stroke-linecap="round"/>'
            )
        for px, py, val in pts:
            val_txt = f"{val:.1f}{y_unit}" if val != int(val) else f"{int(val)}{y_unit}"
            svg_parts.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.8" fill="{esc(color)}" '
                f'stroke="#ffffff" stroke-width="1.3">'
                f"<title>{esc(name)}: {esc(val_txt)}</title></circle>"
            )
        legend_items.append(
            f'<span><i class="legend-dot" style="background:{esc(color)}"></i>{esc(name)}</span>'
        )

    svg_parts.append("</svg>")
    return (
        f'<div class="chart-box"><h3>{esc(title)}</h3>'
        + "".join(svg_parts)
        + f'<div class="chart-legend">{"".join(legend_items)}</div></div>'
    )


def render_svg_grouped_bars(
    *,
    title: str,
    categories: Sequence[str],
    series: Sequence[Mapping[str, Any]],
    y_unit: str = "%",
    y_max: float | None = 100.0,
    width: int = 560,
    height: int = 230,
) -> str:
    """Render an offline inline SVG grouped bar chart inside a chart-box."""
    if not categories or not series:
        return f'<div class="chart-box"><h3>{esc(title)}</h3><p class="muted">无数据</p></div>'

    pad_l, pad_r, pad_t, pad_b = 52, 18, 18, 44
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    all_vals = [
        float(v)
        for s in series
        for v in (s.get("values") or [])
        if v is not None and math.isfinite(float(v))
    ]
    hi = float(y_max) if y_max is not None else (max(all_vals) * 1.15 if all_vals else 1.0)
    if hi <= 0:
        hi = 1.0

    n_cat = len(categories)
    n_ser = len(series)
    group_w = plot_w / max(1, n_cat)
    bar_gap = 4.0
    usable_w = max(12.0, group_w * 0.74)
    bar_w = max(6.0, (usable_w - bar_gap * max(0, n_ser - 1)) / max(1, n_ser))

    svg_parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">',
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" '
        f'fill="#ffffff" stroke="#dce5ed" stroke-width="1"/>',
    ]
    for step in range(5):
        val = hi * (step / 4.0)
        yy = pad_t + plot_h - (val / hi) * plot_h
        lbl = f"{val:.0f}{y_unit}"
        svg_parts.append(
            f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{pad_l + plot_w}" y2="{yy:.1f}" '
            f'stroke="#edf2f7" stroke-width="1"/>'
        )
        svg_parts.append(
            f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" '
            f'font-size="10.5" fill="#5e7081" font-family="ui-monospace, monospace">{esc(lbl)}</text>'
        )

    for c_idx, cat in enumerate(categories):
        gx = pad_l + c_idx * group_w + (group_w - (bar_w * n_ser + bar_gap * (n_ser - 1))) / 2.0
        cx = pad_l + (c_idx + 0.5) * group_w
        short_cat = cat if len(cat) <= 18 else cat[:16] + ".."
        svg_parts.append(
            f'<text x="{cx:.1f}" y="{height - 14}" text-anchor="middle" '
            f'font-size="10" fill="#445869" font-family="ui-monospace, monospace">'
            f"{esc(short_cat)}</text>"
        )
        for s_idx, s in enumerate(series):
            color = str(s.get("color") or SERIES_COLORS[s_idx % len(SERIES_COLORS)])
            vals = list(s.get("values") or [])
            if c_idx >= len(vals) or vals[c_idx] is None:
                continue
            val = max(0.0, float(vals[c_idx]))
            bh = min(plot_h, (val / hi) * plot_h)
            bx = gx + s_idx * (bar_w + bar_gap)
            by = pad_t + plot_h - bh
            svg_parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
                f'rx="2" fill="{esc(color)}">'
                f"<title>{esc(s.get('label', ''))} / {esc(cat)}: {val:.1f}{esc(y_unit)}</title></rect>"
            )

    legend_items = [
        f'<span><i class="legend-dot" style="background:{esc(str(s.get("color") or SERIES_COLORS[i % len(SERIES_COLORS)]))}"></i>{esc(s.get("label", ""))}</span>'
        for i, s in enumerate(series)
    ]
    svg_parts.append("</svg>")
    return (
        f'<div class="chart-box"><h3>{esc(title)}</h3>'
        + "".join(svg_parts)
        + f'<div class="chart-legend">{"".join(legend_items)}</div></div>'
    )


def build_observability_html(
    *,
    title: str,
    subtitle: str,
    eyebrow: str,
    nav_links: Sequence[tuple[str, str]],
    body_html: str,
    footer_note: str = "",
) -> str:
    """Wrap authored section HTML into a standalone offline-safe observability document."""
    nav_html = "".join(
        f'<a href="#{esc(anchor)}">{esc(label)}</a>' for anchor, label in nav_links
    )
    ts = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    footer = footer_note or f"Generated by llm-benchmark observability reporter at {ts}. Offline single-file HTML (no external assets)."
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>
{OBSERVABILITY_CSS}
</style>
</head>
<body>
<header>
  <div class="eyebrow">{esc(eyebrow)}</div>
  <h1>{esc(title)}</h1>
  <div class="muted">{esc(subtitle)}</div>
</header>
<main>
  <nav aria-label="报告目录">{nav_html}</nav>
  {body_html}
  <footer>{esc(footer)}</footer>
</main>
<script>
{OBSERVABILITY_JS}
</script>
</body>
</html>
"""


def write_observability_bundle(
    output_dir: Path,
    stem: str,
    *,
    payload: Mapping[str, Any],
    markdown_text: str,
    html_text: str,
) -> tuple[Path, Path, Path]:
    """Write `<stem>.json`, `<stem>.md`, and `<stem>.html` into `output_dir`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{stem}.json"
    md_path = output_dir / f"{stem}.md"
    html_path = output_dir / f"{stem}.html"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(markdown_text, encoding="utf-8")
    html_path.write_text(html_text, encoding="utf-8")
    return json_path, md_path, html_path


def render_suite_observability_html(
    report: Mapping[str, Any],
    *,
    title: str,
    subtitle: str,
    eyebrow: str = "LLM BENCHMARK OBSERVABILITY",
    notices: Sequence[str] = (),
) -> str:
    """Render a full interactive observability HTML report for any standard suite report JSON."""
    runs: list[dict[str, Any]] = list(report.get("runs") or [])
    models_seen: list[str] = []
    suites_seen: list[str] = []
    total_cases = 0
    total_passed = 0
    total_errors = 0
    total_truncated = 0
    all_latencies: list[float] = []
    total_tokens = 0

    for run in runs:
        mkey = f"{run.get('model', '?')}@{run.get('profile', 'default')}"
        if mkey not in models_seen:
            models_seen.append(mkey)
        sname = str(run.get("suite", "?"))
        if sname not in suites_seen:
            suites_seen.append(sname)
        items = run.get("items") or (
            run.get("cases") if isinstance(run.get("cases"), list) else []
        )
        for c in items:
            total_cases += 1
            if float(c.get("score", 0.0)) >= 1.0:
                total_passed += 1
            if c.get("error"):
                total_errors += 1
            if c.get("truncated"):
                total_truncated += 1
            if c.get("latency_ms"):
                all_latencies.append(float(c["latency_ms"]))
            total_tokens += int(c.get("total_tokens", 0) or 0)

    overall_pct = round(100.0 * total_passed / total_cases, 1) if total_cases else 0.0
    cards = [
        KPICard(
            f"{overall_pct:.1f}%",
            "全局精确通过率",
            f"{total_passed} / {total_cases} cases",
            "ok" if overall_pct >= 80 else ("warn" if overall_pct >= 50 else "bad"),
        ),
        KPICard(f"{len(models_seen)}", "Model × Profile 组合", f"{len(suites_seen)} suites"),
        KPICard(
            f"{percentile(all_latencies, 0.5):.0f} / {percentile(all_latencies, 0.95):.0f} ms",
            "P50 / P95 延迟",
            f"Max {max(all_latencies):.0f} ms" if all_latencies else "n/a",
        ),
        KPICard(
            f"{total_truncated} / {total_errors}",
            "截断 / 报错数",
            f"总消耗 {total_tokens:,} tokens",
            "ok" if (total_truncated == 0 and total_errors == 0) else "warn",
        ),
    ]

    # Grouped bar chart: suite accuracy by Model@Profile
    score_lookup: dict[tuple[str, str], float] = {}
    for run in runs:
        mkey = f"{run.get('model', '?')}@{run.get('profile', 'default')}"
        score_lookup[(mkey, str(run.get("suite", "?")))] = round(
            float(run.get("score", 0.0)) * 100.0, 1
        )
    bar_series = [
        {
            "label": mkey,
            "values": [score_lookup.get((mkey, sname)) for sname in suites_seen],
        }
        for mkey in models_seen
    ]
    chart_html = render_svg_grouped_bars(
        title="各 Suite 得分对比 (%)",
        categories=suites_seen,
        series=bar_series,
        y_unit="%",
        y_max=100.0,
    )

    # Summary matrix table
    matrix_rows: list[str] = []
    for run in runs:
        items = run.get("items") or (
            run.get("cases") if isinstance(run.get("cases"), list) else []
        )
        total_cnt = (
            int(run["cases"])
            if isinstance(run.get("cases"), int)
            else int(run.get("total", len(items)))
        )
        score_pct = float(run.get("score", 0.0)) * 100.0
        trunc_cnt = sum(1 for c in items if c.get("truncated"))
        err_cnt = sum(1 for c in items if c.get("error"))
        prompt_sum = sum(int(c.get("prompt_tokens", 0) or 0) for c in items)
        comp_sum = sum(int(c.get("completion_tokens", 0) or 0) for c in items)
        reas_sum = sum(int(c.get("reasoning_tokens", 0) or 0) for c in items)
        img_sum = sum(int(c.get("image_tokens", 0) or 0) for c in items)
        reas_ratio = f"{100.0 * reas_sum / comp_sum:.0f}%" if comp_sum else "n/a"
        p50 = float(run.get("latency_p50_ms", run.get("p50_latency_ms", 0)) or 0)
        p95 = float(run.get("latency_p95_ms", run.get("p95_latency_ms", 0)) or 0)
        matrix_rows.append(
            "<tr>"
            f"<td><code>{esc(run.get('suite'))}</code></td>"
            f"<td><strong>{esc(run.get('model'))}</strong></td>"
            f"<td><code>{esc(run.get('profile', 'default'))}</code></td>"
            f"<td>{render_pct_bar(score_pct)}</td>"
            f'<td class="numeric">{run.get("passed", 0)}/{total_cnt}</td>'
            f'<td class="numeric">{p50:.0f} / {p95:.0f}</td>'
            f'<td class="numeric">{prompt_sum:,} / {comp_sum:,}</td>'
            f'<td class="numeric">{reas_ratio}</td>'
            f'<td class="numeric">{img_sum:,}</td>'
            f'<td class="numeric">{trunc_cnt} / {err_cnt}</td>'
            "</tr>"
        )

    # Filterable per-case trace explorer
    case_rows: list[str] = []
    detail_blocks: list[str] = []
    idx_counter = 0
    for run in runs:
        sname = str(run.get("suite", "?"))
        mname = str(run.get("model", "?"))
        pname = str(run.get("profile", "default"))
        mkey = f"{mname}@{pname}"
        items = run.get("items") or (
            run.get("cases") if isinstance(run.get("cases"), list) else []
        )
        for c in items:
            idx_counter += 1
            cid = str(c.get("case_id", f"case-{idx_counter}"))
            anchor = f"case-{idx_counter}"
            sc = float(c.get("score", 0.0))
            status_tag = "error" if c.get("error") else ("pass" if sc >= 1.0 else ("partial" if sc > 0 else "fail"))
            pill_tone = "ok" if status_tag == "pass" else ("warn" if status_tag == "partial" else "bad")
            lat = float(c.get("latency_ms", 0.0) or 0.0)
            tok = int(c.get("total_tokens", 0) or 0)
            detail_str = str(c.get("error") or c.get("detail") or "")
            short_detail = detail_str if len(detail_str) <= 130 else detail_str[:127] + "..."
            case_rows.append(
                f'<tr data-suite="{esc(sname)}" data-model="{esc(mkey)}" '
                f'data-status="{esc(status_tag)}" data-score="{sc:.3f}" '
                f'data-latency="{lat:.1f}" data-tokens="{tok}" '
                f'data-search="{esc(f"{sname} {mkey} {cid} {detail_str}")}">'
                f'<td><a href="#{anchor}"><code>{esc(cid)}</code></a></td>'
                f"<td><code>{esc(sname)}</code></td>"
                f"<td>{esc(mkey)}</td>"
                f"<td>{render_pill(status_tag.upper(), pill_tone)}</td>"
                f'<td class="numeric">{sc:.2f}</td>'
                f'<td class="numeric">{lat:.0f}</td>'
                f'<td class="numeric">{int(c.get("prompt_tokens", 0) or 0):,} / '
                f'{int(c.get("completion_tokens", 0) or 0):,}</td>'
                f'<td class="numeric">{int(c.get("reasoning_tokens", 0) or 0):,}</td>'
                f"<td>{esc(c.get('finish_reason', ''))}</td>"
                f"<td>{esc(short_detail)}</td>"
                "</tr>"
            )
            detail_blocks.append(
                f'<div class="report-item" id="{anchor}"><details>'
                f"<summary><strong>{esc(cid)}</strong> · {esc(sname)} · {esc(mkey)} "
                f"{render_pill(f'{sc:.2f}', pill_tone)} "
                f"<small>({lat:.0f} ms, {tok:,} tok, finish={esc(c.get('finish_reason', ''))})</small></summary>"
                f'<div class="detail-body">'
                f"<p><strong>描述：</strong>{esc(c.get('description', ''))}</p>"
                f"<pre>{esc(json.dumps(c, indent=2, ensure_ascii=False))}</pre>"
                "</div></details></div>"
            )

    suite_opts = "".join(f'<option value="{esc(s)}">{esc(s)}</option>' for s in suites_seen)
    model_opts = "".join(f'<option value="{esc(m)}">{esc(m)}</option>' for m in models_seen)
    notices_html = "".join(f'<div class="notice">{esc(n)}</div>' for n in notices)

    body = f"""
    <section id="overview">
      <h2>总览与关键结论<small>聚合自所有 Model × Profile × Suite 实测明细；空缺/报错不计为 0 延迟收益</small></h2>
      {render_kpi_cards(cards)}
      {notices_html}
      <div class="chart-grid">{chart_html}</div>
    </section>

    <section id="matrix">
      <h2>Suite × Model × Profile 汇总矩阵</h2>
      <div class="table-scroll">
        <table>
          <thead><tr>
            <th>Suite</th><th>Model</th><th>Profile</th><th>得分</th><th>Pass</th>
            <th class="numeric">P50 / P95 (ms)</th><th class="numeric">Prompt / Comp tok</th>
            <th class="numeric">Reasoning 占比</th><th class="numeric">Image tok</th>
            <th class="numeric">Trunc / Err</th>
          </tr></thead>
          <tbody>{"".join(matrix_rows)}</tbody>
        </table>
      </div>
    </section>

    <section id="explorer" data-report-explorer>
      <h2>逐 Case 可观测性明细索引<small>支持按 Suite / Model / 状态筛选、关键词搜索与按分数/延迟/Token 排序</small></h2>
      <div class="controls">
        <label>搜索<input type="search" data-report-search placeholder="case_id / 错误 / 细节..."></label>
        <label>Suite<select data-report-filter="suite"><option value="all">全部 Suite</option>{suite_opts}</select></label>
        <label>Model@Profile<select data-report-filter="model"><option value="all">全部组合</option>{model_opts}</select></label>
        <label>状态<select data-report-filter="status">
          <option value="all">全部状态</option>
          <option value="fail">FAIL</option>
          <option value="error">ERROR</option>
          <option value="partial">PARTIAL</option>
          <option value="pass">PASS</option>
        </select></label>
        <label>排序<select data-report-sort>
          <option value="">原始顺序</option>
          <option value="score:asc">得分从低到高</option>
          <option value="latency:desc">延迟从高到低</option>
          <option value="tokens:desc">Token 从高到低</option>
        </select></label>
        <button type="button" data-report-reset>重置</button>
      </div>
      <div data-report-count></div>
      <div class="table-scroll index">
        <table data-report-table>
          <thead><tr>
            <th>Case</th><th>Suite</th><th>Model@Profile</th><th>状态</th>
            <th class="numeric">Score</th><th class="numeric">Latency (ms)</th>
            <th class="numeric">In / Out tok</th><th class="numeric">Reasoning</th>
            <th>Finish</th><th>诊断细节</th>
          </tr></thead>
          <tbody>{"".join(case_rows)}</tbody>
        </table>
      </div>
    </section>

    <section id="traces">
      <h2>原始 Case 诊断证据（折叠）<small>点击索引中的 Case 链接可直接定位并展开对应条目</small></h2>
      {"".join(detail_blocks)}
    </section>
    """
    return build_observability_html(
        title=title,
        subtitle=subtitle,
        eyebrow=eyebrow,
        nav_links=[
            ("overview", "总览"),
            ("matrix", "汇总矩阵"),
            ("explorer", "明细筛选"),
            ("traces", "原始证据"),
        ],
        body_html=body,
    )
