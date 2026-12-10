/* charts.js — hand-rolled SVG charts, frontend.md §6
   Zero chart libraries. Each generator returns an SVG string (~60 lines).
   Horizontal gridlines only, semantic colors, provenance via captions.
*/

"use strict";

const CHART_W = 1000;
const CHART_H = 210;
const PL = 54, PR = 14, PT = 11, PB = 26; // frame margins
const THRESHOLD_USD = 500;

// Read semantic colors from :root tokens (frontend.md §2/E4); fallbacks are the
// spec values, used when the sheet isn't loaded yet.
function token(name, fallback){
  if (typeof document === "undefined") return fallback;
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}
const C_UP = token("--up", "#4FB477");
const C_DOWN = token("--down", "#E0564E");
const C_ACC = token("--acc", "#E8B33C");
const C_ACC_DIM = token("--acc-dim", "#8A6A24");
const C_TRACK = token("--track", "#1A2024");
const C_DIM2 = token("--dim2", "#525C65");
const C_TXT = token("--txt", "#DBD8D2");
const C_LINE2 = token("--line2", "#2A3238");
const GRID = C_TRACK;

function esc(t){ return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

// Tiny linear scale: domain [d0, d1] → range [r0, r1]
function scale(d0, d1, r0, r1){
  return function(v){ return r0 + (v - d0) * (r1 - r0) / (d1 - d0); };
}

/* ── 1. Survival rate bar chart by launchpad ─────────────────
   data: [{label, pct, color}]  pct in 0..100
   Gridlines at 0 / 33 / 66 / 100 (4 max), x ticks = text only.
   Bar color: --up when pct >= 50 else --down.
*/
function survivalBars(data){
  if (!data || !data.length) return "";
  const n = data.length;
  const innerW = CHART_W - PL - PR;
  const innerH = CHART_H - PT - PB;
  const bw = (innerW / n) * 0.58;
  const gap = innerW / n - bw;
  const levels = [0, 33, 66, 100];
  const gy = lv => PB + innerH * (1 - lv / 100);

  let svg = `<svg viewBox="0 0 ${CHART_W} ${CHART_H}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="Survival rate by launchpad">`;
  levels.forEach(lv => {
    const y = gy(lv);
    svg += `<line x1="${PL}" x2="${CHART_W - PR}" y1="${y}" y2="${y}" stroke="${GRID}" stroke-width="1"/>`;
    svg += `<text x="${PL - 7}" y="${y + 3.5}" fill="${C_DIM2}" font-size="10" font-family="${mono(10)}" text-anchor="end">${lv}%</text>`;
  });
  data.forEach((d, i) => {
    const cx = PL + gap / 2 + i * (innerW / n);
    const h = innerH * (d.pct / 100);
    const y = PB + innerH - h;
    svg += `<rect x="${cx - bw / 2}" y="${y}" width="${bw}" height="${h}" fill="${d.color}"/>`;
    svg += `<text x="${cx}" y="${y - 6}" fill="${d.color}" font-size="9" font-family="${mono(10)}" text-anchor="middle">${d.pct}%</text>`;
    svg += `<text x="${cx}" y="${CHART_H - 5}" fill="${C_DIM2}" font-size="9" font-family="${mono(10)}" text-anchor="middle">${esc(d.label)}</text>`;
  });
  svg += `</svg>`;
  return svg;
}

/* ── 2. Liquidity curve per pool ─────────────────────────────
   points: [{t: hours since launch, v: reserve_usd}] sorted asc
   threshold: dashed $500 line + caption; area fill semantic 0.14→0;
   last point circled + mono label; optional hover crosshair.
*/
function liquidityCurve({ points = [], threshold = THRESHOLD_USD, title }){
  if (!points.length) return "";
  const pts = points.slice().sort((a, b) => a.t - b.t);
  const last = pts[pts.length - 1];
  const vMax = Math.max(Math.max(...pts.map(p => p.v)), threshold * 1.4, 1);
  const tMax = Math.max(pts[pts.length - 1].t, 1);
  const x = scale(0, tMax, PL, CHART_W - PR);
  const y = scale(0, vMax, PB + CHART_H - PT, PT); // y grows downward

  let up = last.v >= threshold;
  let color = up ? C_UP : C_DOWN;
  let gradId = "g" + Math.random().toString(36).slice(2);

  let svg = `<svg viewBox="0 0 ${CHART_W} ${CHART_H}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="${esc(title || 'liquidity curve')}">`;
  svg += `<defs><linearGradient id="${gradId}" x1="0" x2="0" y1="1" y2="0"><stop offset="0%" stop-color="${color}" stop-opacity="0.14"/><stop offset="100%" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>`;

  // horizontal gridlines: 25 / 50 / 75 / 100 % of yMax (4 max)
  [0.25, 0.5, 0.75, 1].forEach(frac => {
    const v = vMax * frac;
    const yy = y(v);
    svg += `<line x1="${PL}" x2="${CHART_W - PR}" y1="${yy}" y2="${yy}" stroke="${GRID}" stroke-width="1"/>`;
    svg += `<text x="${PL - 7}" y="${yy + 3.5}" fill="${C_DIM2}" font-size="10" font-family="${mono(10)}" text-anchor="end">${fmtUSD(v)}</text>`;
  });

  // threshold line at $500 (if inside range), dashed accent-dim
  if (threshold < vMax){
    const ty = y(threshold);
    svg += `<line x1="${PL}" x2="${CHART_W - PR}" y1="${ty}" y2="${ty}" stroke="${C_ACC_DIM}" stroke-width="1" stroke-dasharray="4,3"/>`;
    svg += `<text x="${CHART_W - PR + 8}" y="${ty - 5}" fill="${C_ACC}" font-size="9.5" font-family="${mono(10)}">LIQUIDITY THRESHOLD $500</text>`;
  }

  // area fill (single semantic color, 0.14 → 0, the only permitted gradient)
  const bottom = PB + CHART_H - PT;
  const line = pts.map((p, i) => (i === 0 ? "M" : "L") + x(p.t) + "," + y(p.v)).join(" ");
  const area = `M${PL},${bottom} ${line} L${x(last.t)},${bottom} Z`;
  svg += `<path d="${area}" fill="url(#${gradId})"/>`;
  // line
  svg += `<path d="${line}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round"/>`;

  // x ticks: hours since launch, text only (max 6)
  const ticks = [0, 24, 72, 168, 336, 504].filter(h => h <= tMax);
  if (!ticks.includes(tMax)) ticks.push(tMax);
  ticks.forEach(h => {
    const sx = x(h);
    svg += `<text x="${sx}" y="${CHART_H - 5}" fill="${C_DIM2}" font-size="9" font-family="${mono(10)}" text-anchor="middle">${h === 0 ? "0h" : h + "h"}</text>`;
  });

  // last point: circle + mono value label
  const lx = x(last.t), ly = y(last.v);
  svg += `<circle cx="${lx}" cy="${ly}" r="3.5" fill="${color}"/>`;
  svg += `<text x="${lx + 8}" y="${ly + 3.5}" fill="${color}" font-size="10" font-family="${mono(10)}">${fmtUSD(last.v)}</text>`;

  svg += `</svg>`;
  return svg;
}

/* Attach on-demand hover crosshair to an injected curve SVG.
   1px amber vertical line + dot + #000 box border --line2, mono 11px.
*/
function attachCrosshair(root, points, threshold){
  const svg = root.querySelector("svg");
  if (!svg) return;
  const pts = points.slice().sort((a, b) => a.t - b.t);
  const last = pts[pts.length - 1];
  const vMax = Math.max(Math.max(...pts.map(p => p.v)), threshold * 1.4, 1);
  const tMax = Math.max(last.t, 1);
  const x = scale(0, tMax, PL, CHART_W - PR);
  const y = scale(0, vMax, PB + CHART_H - PT, PT);

  let cross = null, dot = null, box = null, txt = null;
  function show(tx, tv){
    if (cross) cross.remove();
    if (dot) dot.remove();
    if (box) box.remove();
    if (txt) txt.remove();
    cross = document.createElementNS("http://www.w3.org/2000/svg", "line");
    cross.setAttribute("x1", tx); cross.setAttribute("x2", tx);
    cross.setAttribute("y1", String(PT)); cross.setAttribute("y2", String(PB + CHART_H - PT));
    cross.setAttribute("stroke", C_ACC); cross.setAttribute("stroke-width", "1");
    svg.appendChild(cross);
    dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    dot.setAttribute("cx", tx); dot.setAttribute("cy", y(tv));
    dot.setAttribute("r", "3.5"); dot.setAttribute("fill", C_ACC);
    svg.appendChild(dot);
    const label = `${fmtUSD(tv)} @ ${Math.round(tx ? (tx - PL) / (CHART_W - PR - PL) * tMax : 0)}h`;
    box = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    txt = document.createElementNS("http://www.w3.org/2000/svg", "text");
    txt.textContent = label;
    txt.setAttribute("fill", C_TXT); txt.setAttribute("font-size", "11");
    txt.setAttribute("font-family", "'IBM Plex Mono', monospace");
    const bb = txt.getBBox();
    const bx = Math.min(Math.max(tx - bb.width / 2 - 6, PL), CHART_W - PR - bb.width - 12);
    const by = y(tv) - bb.height - 8;
    box.setAttribute("x", bx); box.setAttribute("y", by);
    box.setAttribute("width", bb.width + 12); box.setAttribute("height", bb.height + 8);
    box.setAttribute("fill", "#000"); box.setAttribute("stroke", C_LINE2); box.setAttribute("stroke-width", "1");
    txt.setAttribute("x", bx + 6); txt.setAttribute("y", by + bb.height / 2 + 3.5);
    svg.appendChild(box); svg.appendChild(txt);
  }
  function hide(){
    [cross, dot, box, txt].forEach(el => el && el.remove());
    cross = dot = box = txt = null;
  }
  svg.addEventListener("mousemove", (ev) => {
    const rect = svg.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    if (mx < PL || mx > CHART_W - PR) { hide(); return; }
    const nearest = pts.reduce((best, p) => Math.abs(p.t - tMax * (mx - PL) / (CHART_W - PR - PL)) < Math.abs(best.t - tMax * (mx - PL) / (CHART_W - PR - PL)) ? p : best, pts[0]);
    show(x(nearest.t), nearest.v);
  });
  svg.addEventListener("mouseleave", hide);
}

/* ── shared micro-helpers for the new charts ────────────────────────── */
function linePoints(points, xf, yf){
  return points.map((p, i) => (i === 0 ? "M" : "L") + xf(p) + "," + yf(p)).join(" ");
}
function mono(size){ return "'IBM Plex Mono', ui-monospace, 'SF Mono', Menlo, monospace"; }

/* ── 3. Retention curves: alive % by days since launch, log x scale ─────
   series: [{label, color, points:[{d: days since launch, pct: 0..100}]}]
   x ticks: 1, 2, 3, 7, 14, 30 (log-spaced); y: 0 / 25 / 50 / 75 / 100
*/
function retentionCurves({ series = [], w = 900, h = 260, title, logx = true, yLabel = "alive %" }){
  if (!series.length) return `<svg viewBox="0 0 ${w} ${h}"><text fill="${C_DIM2}" font-family="${mono(10)}" font-size="10" x="${w/2}" y="${h/2}" text-anchor="middle">no data</text></svg>`;
  const PLL = 56, PR = 14, PT = 22, PB = 30;
  const innerW = w - PLL - PR, innerH = h - PT - PB;
  const days = [1, 2, 3, 7, 14, 30];
  const dMin = 1, dMax = 30;
  const lx = d => logx ? PLL + innerW * (Math.log(d / dMin) / Math.log(dMax / dMin)) : PLL + innerW * (d - dMin) / (dMax - dMin);
  const ly = pct => PB + innerH * (1 - pct / 100);

  let svg = `<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="${esc(title || 'retention curves')}">`;
  [0, 25, 50, 75, 100].forEach(pct => {
    const y = ly(pct);
    svg += `<line x1="${PLL}" x2="${w - PR}" y1="${y}" y2="${y}" stroke="${GRID}" stroke-width="1"/>`;
    svg += `<text x="${PLL - 8}" y="${y + 3.5}" fill="${C_DIM2}" font-size="9.5" font-family="${mono(9.5)}" text-anchor="end">${pct}%</text>`;
  });
  days.forEach(d => {
    const x = lx(d);
    svg += `<text x="${x}" y="${h - 6}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="middle">${d === 1 ? "1d" : d}d</text>`;
  });
  const colors = [C_ACC, C_UP, C_DOWN, C_ACC_DIM, "#77818B"];
  series.forEach((s, si) => {
    const color = s.color || colors[si % colors.length];
    const pts = s.points.slice().sort((a, b) => a.d - b.d);
    svg += `<path d="${linePoints(pts, p => lx(p.d), p => ly(p.pct))}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round"/>`;
    pts.forEach(p => {
      svg += `<circle cx="${lx(p.d)}" cy="${ly(p.pct)}" r="2.6" fill="${color}"/>`;
    });
    const last = pts[pts.length - 1];
    svg += `<text x="${Math.min(lx(last.d) + 7, w - PR - 40)}" y="${ly(last.pct) + 3.5}" fill="${color}" font-size="10" font-family="${mono(10)}">${last.pct.toFixed(1)}%</text>`;
    svg += `<text x="${PLL + si * 150}" y="${PT - 6}" fill="${color}" font-size="9.5" font-family="${mono(9.5)}">▪ ${esc(s.label)}</text>`;
  });
  svg += `<text x="${PLL}" y="${h - 6}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="start">days since launch</text>`;
  svg += `<text x="${PLL - 8}" y="${PT - 8}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="end">${yLabel}</text>`;
  svg += `</svg>`;
  return svg;
}

/* ── 4. Liquidity decay: median liquidity as % of peak over days ───────
   Same shape as retentionCurves but values are % of peak liquidity.
*/
function liquidityDecay({ series = [], w = 900, h = 260, title }){
  return retentionCurves({ series, w, h, title, logx: true });
}

/* ── 5. Graduation funnel: horizontal bars ─────────────────────────────
   steps: [{label, value, pct}]  pct = share of launched
*/
function funnelChart({ steps = [], w = 700, h = 220, title }){
  if (!steps.length) return "";
  const PLL = 150, PR = 90, PT = 18, PB = 26;
  const innerW = w - PLL - PR, innerH = h - PT - PB;
  const max = steps[0].value;
  const rowH = innerH / steps.length;

  let svg = `<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="${esc(title || 'graduation funnel')}">`;
  // gridlines at 25 / 50 / 75 / 100 % of launched
  [25, 50, 75, 100].forEach(pct => {
    const x = PLL + innerW * pct / 100;
    svg += `<line x1="${x}" x2="${x}" y1="${PT}" y2="${PT + innerH}" stroke="${GRID}" stroke-width="1"/>`;
    svg += `<text x="${x}" y="${h - 6}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="middle">${pct}%</text>`;
  });
  steps.forEach((s, i) => {
    const cy = PT + rowH * (i + 0.5);
    const bx = PLL + innerW * (s.value / max);
    svg += `<rect x="${PLL}" y="${PT + i * rowH + 6}" width="${bx - PLL}" height="${rowH - 12}" fill="${i === 0 ? C_ACC : i === steps.length - 1 ? (s.value / max >= 0.5 ? C_UP : C_DOWN) : C_ACC_DIM}"/>`;
    svg += `<text x="${PLL - 10}" y="${cy + 3.5}" fill="${C_TXT}" font-size="10" font-family="${mono(10)}" text-anchor="end">${esc(s.label)}</text>`;
    svg += `<text x="${bx + 8}" y="${cy + 3.5}" fill="${s.value / max >= 0.5 ? C_UP : C_DOWN}" font-size="10" font-family="${mono(10)}" font-weight="600">${s.value.toLocaleString()} (${s.pct.toFixed(1)}%)</text>`;
    if (i > 0) {
      const conv = ((steps[i].value / steps[i - 1].value) * 100).toFixed(1);
      svg += `<text x="${w - PR}" y="${cy + 3.5}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="end">${conv}% pass-through</text>`;
    }
  });
  svg += `</svg>`;
  return svg;
}

/* ── 6. Time-to-death distribution ─────────────────────────────────────
   bins: [{label, pct, n}] vertical bars, pct of all launched.
*/
function timeToDeathChart({ bins = [], w = 700, h = 220, title }){
  if (!bins.length) return "";
  const n = bins.length;
  const PLL = 44, PR = 14, PT = 16, PB = 30;
  const innerW = w - PLL - PR, innerH = h - PT - PB;
  const bw = (innerW / n) * 0.6;
  const maxP = Math.max(...bins.map(b => b.pct));

  let svg = `<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="${esc(title || 'time to death distribution')}">`;
  [25, 50, 75, 100].forEach(pct => {
    const y = PB + innerH * (1 - pct / 100);
    svg += `<line x1="${PLL}" x2="${w - PR}" y1="${y}" y2="${y}" stroke="${GRID}" stroke-width="1"/>`;
    svg += `<text x="${PLL - 8}" y="${y + 3.5}" fill="${C_DIM2}" font-size="9.5" font-family="${mono(9.5)}" text-anchor="end">${pct}%</text>`;
  });
  bins.forEach((b, i) => {
    const cx = PLL + innerW / n * (i + 0.5);
    const hh = innerH * (b.pct / 100);
    const color = b.label.startsWith("≥") ? C_UP : C_DOWN;
    svg += `<rect x="${cx - bw / 2}" y="${PB + innerH - hh}" width="${bw}" height="${hh}" fill="${color}"/>`;
    svg += `<text x="${cx}" y="${PB + innerH - hh - 6}" fill="${color}" font-size="9" font-family="${mono(9)}" text-anchor="middle">${b.pct.toFixed(1)}%</text>`;
    svg += `<text x="${cx}" y="${h - 5}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="middle">${esc(b.label)}</text>`;
    svg += `<text x="${cx}" y="${PT - 4}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="middle">n = ${b.n}</text>`;
  });
  svg += `</svg>`;
  return svg;
}

/* ── 7. Cohort heatmap: launch week × checkpoint retention ─────────────
   weeks: [{label, launched, d1, d7, d30, mature}]
   cols: [{key, label}]
*/
function cohortHeatmap({ weeks = [], cols = [{ key: "d1", label: "D1" }, { key: "d7", label: "D7" }, { key: "d30", label: "D30" }], w = 700, h = 320, title }){
  if (!weeks.length) return "";
  const PLL = 62, PR = 14, PT = 16, PB = 34;
  const innerW = w - PLL - PR, innerH = h - PT - PB;
  const cw = innerW / cols.length, ch = innerH / weeks.length;

  let svg = `<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="${esc(title || 'cohort retention heatmap')}">`;
  // column headers
  cols.forEach((c, i) => {
    svg += `<text x="${PLL + cw * (i + 0.5)}" y="${PT - 6}" fill="${C_DIM2}" font-size="9.5" font-family="${mono(9.5)}" text-anchor="middle">${esc(c.label)}</text>`;
  });
  // row labels (left)
  weeks.forEach((wk, i) => {
    svg += `<text x="${PLL - 8}" y="${PT + ch * (i + 0.5) + 3.5}" fill="${C_TXT}" font-size="9.5" font-family="${mono(9.5)}" text-anchor="end">${esc(wk.label)}</text>`;
    svg += `<text x="${PLL - 8}" y="${PT + ch * (i + 0.5) + 14}" fill="${C_DIM2}" font-size="8" font-family="${mono(8)}" text-anchor="end">n=${wk.launched}</text>`;
  });
  const cell = (v) => v == null ? "#1A2024" : v >= 50 ? C_UP : v >= 30 ? C_ACC_DIM : C_DOWN;
  weeks.forEach((wk, i) => {
    cols.forEach((c, j) => {
      const v = wk[c.key];
      const fill = cell(v);
      const x = PLL + cw * j, y = PT + ch * i;
      svg += `<rect x="${x}" y="${y}" width="${cw - 1}" height="${ch - 1}" fill="${fill}"/>`;
      const txt = v == null ? "pending" : v.toFixed(0) + "%";
      svg += `<text x="${x + (cw - 1) / 2}" y="${y + (ch - 1) / 2 + 3.5}" fill="${fill === "#1A2024" ? C_DIM2 : C_TXT}" font-size="10" font-family="${mono(10)}" text-anchor="middle">${txt}</text>`;
    });
  });
  svg += `</svg>`;
  return svg;
}

/* ── 8. Token small multiples: price / volume / liquidity ──────────────
   panels: [{title, points:[{t, v}], unit, color, threshold?}]
*/
function tokenMultiples({ panels = [], w = 900, h = 300, title }){
  if (!panels.length) return "";
  const n = panels.length;
  const PLL = 50, PR = 12, PT = 14, PB = 26;
  const innerW = w - PLL - PR;
  const panelH = (h - PT - PB - (n - 1) * 10) / n;

  let svg = `<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="${esc(title || 'token price · volume · liquidity')}">`;
  panels.forEach((panel, pi) => {
    const pts = panel.points.slice().sort((a, b) => a.t - b.t);
    const top = PT + pi * (panelH + 10);
    const vMax = Math.max(Math.max(...pts.map(p => p.v)), panel.threshold || 0, 1);
    const tMax = Math.max(pts[pts.length - 1].t, 1);
    const x = t => PLL + innerW * (t / tMax);
    const y = v => top + panelH - panelH * (v / vMax);
    const last = pts[pts.length - 1];
    const color = panel.color || C_ACC;

    svg += `<text x="${PLL}" y="${top - 6}" fill="${C_DIM2}" font-size="9.5" font-family="${mono(9.5)}">${esc(panel.title)}</text>`;
    svg += `<line x1="${PLL}" x2="${w - PR}" y1="${top + panelH}" y2="${top + panelH}" stroke="${GRID}" stroke-width="1"/>`;
    [0.5, 1].forEach(frac => {
      const yy = y(vMax * frac);
      svg += `<line x1="${PLL}" x2="${w - PR}" y1="${yy}" y2="${yy}" stroke="${GRID}" stroke-width="1"/>`;
      svg += `<text x="${PLL - 8}" y="${yy + 3.5}" fill="${C_DIM2}" font-size="8.5" font-family="${mono(8.5)}" text-anchor="end">${panel.unit === "price" ? (vMax * frac).toFixed(6) : fmtUSD(vMax * frac)}</text>`;
    });
    if (panel.threshold && panel.threshold < vMax) {
      const ty = y(panel.threshold);
      svg += `<line x1="${PLL}" x2="${w - PR}" y1="${ty}" y2="${ty}" stroke="${C_ACC_DIM}" stroke-width="1" stroke-dasharray="4,3"/>`;
      svg += `<text x="${w - PR + 8}" y="${ty - 4}" fill="${C_ACC}" font-size="8.5" font-family="${mono(8.5)}">threshold $500</text>`;
    }
    svg += `<path d="${linePoints(pts, p => x(p.t), p => y(p.v))}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linecap="round"/>`;
    svg += `<circle cx="${x(last.t)}" cy="${y(last.v)}" r="2.6" fill="${color}"/>`;
    const label = panel.unit === "price" ? last.v.toFixed(6) : fmtUSD(last.v);
    svg += `<text x="${x(last.t) + 6}" y="${y(last.v) + 3.5}" fill="${color}" font-size="9" font-family="${mono(9)}">${label}</text>`;
    svg += `<text x="${x(0)}" y="${top + panelH - 4}" fill="${C_DIM2}" font-size="8" font-family="${mono(8)}" text-anchor="start">0h</text>`;
    svg += `<text x="${x(tMax)}" y="${top + panelH - 4}" fill="${C_DIM2}" font-size="8" font-family="${mono(8)}" text-anchor="end">${Math.round(tMax / 24)}d</text>`;
  });
  svg += `</svg>`;
  return svg;
}

/* ── 9. Launch-to-death timeline ───────────────────────────────────────
   events: [{t: hours since launch, label, kind: launch|trade|peak|graduate|death|check}]
*/
function timelineChart({ events = [], w = 900, h = 160, title }){
  if (!events.length) return "";
  const evts = events.slice().sort((a, b) => a.t - b.t);
  const tMax = Math.max(evts[evts.length - 1].t, 1);
  const PLL = 56, PR = 14, PT = 14, PB = 30;
  const innerW = w - PLL - PR, innerH = h - PT - PB;
  const x = t => PLL + innerW * (t / tMax);
  const kindColor = { launch: C_ACC, trade: C_DIM2, peak: C_UP, graduate: C_ACC, death: C_DOWN, check: C_DIM2 };

  let svg = `<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" class="chart-svg" role="img" aria-label="${esc(title || 'launch-to-death timeline')}">`;
  svg += `<line x1="${PLL}" x2="${w - PR}" y1="${PT + innerH / 2}" y2="${PT + innerH / 2}" stroke="${LINE2}" stroke-width="1"/>`;
  [0, 24, 72, 168, 336, 504].filter(hh => hh <= tMax).concat(tMax).forEach(hh => {
    const xx = x(hh);
    svg += `<text x="${xx}" y="${h - 6}" fill="${C_DIM2}" font-size="9" font-family="${mono(9)}" text-anchor="middle">${hh === 0 ? "0h" : hh + "h"}</text>`;
  });
  evts.forEach((e, i) => {
    const xx = x(e.t);
    const col = kindColor[e.kind] || C_DIM2;
    svg += `<circle cx="${xx}" cy="${PT + innerH / 2}" r="3" fill="${col}"/>`;
    const above = i % 2 === 0;
    const ty = above ? PT : PT + innerH - 22;
    svg += `<path d="M${xx},${PT + innerH / 2} L${xx},${above ? PT + 8 : PT + innerH - 8}" stroke="${col}" stroke-width="1" stroke-dasharray="3,2"/>`;
    svg += `<text x="${xx}" y="${ty}" fill="${C_TXT}" font-size="9.5" font-family="${mono(9.5)}" text-anchor="middle">${esc(e.label)}</text>`;
  });
  svg += `<text x="${PLL}" y="${PT - 6}" fill="${C_DIM2}" font-size="9.5" font-family="${mono(9.5)}">hours since launch</text>`;
  svg += `</svg>`;
  return svg;
}
