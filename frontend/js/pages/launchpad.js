/* pages/launchpad.js — Launchpad detail (C7).
 * D1/D7/D30 survival, cohort curves, graduation funnel, best & worst cohorts.
 * Shareable URL: #/launchpad/<id>
 */

"use strict";

(function(){
  const { LAUNCHPADS, COHORTS, TIME_TO_DEATH } = window.TOMBSTONE_DATA;

  function survivalColorClass(pct){
    if (pct == null) return "pending-cell";
    return pct >= 50 ? "up" : pct >= 30 ? "acc" : "down";
  }

  function mount(el, ctx){
    const lpId = ctx.param.id;
    const lp = LAUNCHPADS.find(l => l.id === lpId) || LAUNCHPADS[0];
    const weeks = COHORTS[lpId] || [];
    const ttd = TIME_TO_DEATH[lpId] || [];

    // funnel: launched → graduated → alive D7 → alive D30
    const d30 = lp.d30 != null ? lp.d30 : lp.d7;
    const funnelSteps = [
      { label: "launched", value: lp.launched, pct: 100 },
      { label: "graduated", value: lp.graduated, pct: (lp.graduated / lp.launched) * 100 },
      { label: "alive at D7", value: Math.round(lp.launched * lp.d7 / 100), pct: lp.d7 },
      { label: d30 == null ? "alive at D30 (pending)" : "alive at D30", value: d30 == null ? null : Math.round(lp.launched * d30 / 100), pct: d30 == null ? null : d30 },
    ];

    // cohort curves: one line per launch week (D1/D7/D30 checkpoints)
    const colors = ["var(--acc)", "var(--up)", "#4FB477", "var(--acc-dim)", "#77818B"];
    const cseries = weeks.map((wk, i) => {
      const pts = [];
      if (wk.d1 != null) pts.push({ d: 1, pct: wk.d1 });
      if (wk.d7 != null) pts.push({ d: 7, pct: wk.d7 });
      if (wk.d30 != null) pts.push({ d: 30, pct: wk.d30 });
      return { label: wk.label + " · n=" + wk.launched, color: colors[i % colors.length], points: pts };
    });

    // best / worst cohorts by D30 (mature only)
    const mature = weeks.filter(w => w.mature && w.d30 != null).slice().sort((a, b) => b.d30 - a.d30);
    const best = mature.slice(0, 3);
    const worst = mature.slice(-3).reverse();

    el.innerHTML = `
      <div class="page-head">
        <div>
          <button class="back size-11" id="lp-back">← back to overview</button>
          <div class="page-title size-11">${esc(lp.name)}</div>
          <div class="breadcrumbs size-10">Overview › ${esc(lp.name)} · launchpad detail (C7)</div>
        </div>
        <div class="page-meta size-10">
          Data: <b>CoinGecko API</b> · Solana onchain pools ${ctx.TOMBSTONE.sample ? "· <span class='chip s'>SAMPLE</span>" : ""}
          ${lp.d30 == null ? " · <span class='chip s'>D30 pending</span>" : ""}
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">SURVIVAL CHECKPOINTS · D1 / D7 / D30</div></div>
        <div class="checkpoint-grid">
          <div class="cp-card">
            <div class="cp-label size-10">ALIVE AT D1</div>
            <div class="cp-value num size-26 ${survivalColorClass(lp.d1)}" title="n = ${lp.launched}">${fmtPct0(lp.d1)}%</div>
            <div class="cp-note size-10">${lp.launched.toLocaleString()} launched</div>
          </div>
          <div class="cp-card">
            <div class="cp-label size-10">ALIVE AT D7</div>
            <div class="cp-value num size-26 ${survivalColorClass(lp.d7)}" title="n = ${lp.launched}">${fmtPct0(lp.d7)}%</div>
            <div class="cp-note size-10">≥ $500 liquidity at T+7d</div>
          </div>
          <div class="cp-card">
            <div class="cp-label size-10">ALIVE AT D30</div>
            <div class="cp-value num size-26 ${survivalColorClass(lp.d30)}" title="n = ${lp.d30 == null ? "not mature" : lp.launched}">
              ${lp.d30 == null ? "pending" : fmtPct0(lp.d30) + "%"}
            </div>
            <div class="cp-note size-10">${lp.d30 == null ? "cohort not mature — never scored" : "≥ $500 liquidity at T+30d"}</div>
          </div>
          <div class="cp-card">
            <div class="cp-label size-10">GRADUATED</div>
            <div class="cp-value num size-26">${lp.graduated.toLocaleString()}</div>
            <div class="cp-note size-10">${((lp.graduated / lp.launched) * 100).toFixed(1)}% of launched</div>
          </div>
        </div>
      </div>

      <div class="panel chart-panel">
        <div class="phead"><div class="p-title size-11">COHORT CURVES · ALIVE % OVER DAYS SINCE LAUNCH</div><div class="p-meta size-10">one line per launch week · log scale</div></div>
        <div class="chart-wrap" style="min-height:300px">${retentionCurves({ series: cseries, title: "Cohort retention curves — " + esc(lp.name) })}</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">GRADUATION FUNNEL · LAUNCHED → GRADUATED → ALIVE D7 → ALIVE D30</div></div>
        <div class="chart-wrap" style="min-height:220px">${funnelChart({ steps: funnelSteps, title: "Graduation funnel — " + esc(lp.name) })}</div>
        <div class="size-10 meta" style="padding:var(--sp-7) var(--sp-16);color:var(--dim2)">Pass-through = share of previous step that reaches the next checkpoint. D30 pending cohorts are never scored.</div>
      </div>

      <div class="panel two-col">
        <div class="phead"><div class="p-title size-11">BEST &amp; WORST COHORTS (BY D30 RETENTION, MATURE COHORTS)</div></div>
        <div class="rank-pair">
          <div class="rank-col">
            <div class="size-10 up">BEST</div>
            <table class="rank-table">
              <thead><tr><th class="num">cohort</th><th class="num">launched</th><th class="num">D30</th></tr></thead>
              <tbody>${best.map(w => `<tr><td class="num">${esc(w.label)}</td><td class="num">${w.launched}</td><td class="num up">${fmtPct0(w.d30)}%</td></tr>`).join("")}</tbody>
            </table>
          </div>
          <div class="rank-col">
            <div class="size-10 down">WORST</div>
            <table class="rank-table">
              <thead><tr><th class="num">cohort</th><th class="num">launched</th><th class="num">D30</th></tr></thead>
              <tbody>${worst.map(w => `<tr><td class="num">${esc(w.label)}</td><td class="num">${w.launched}</td><td class="num down">${fmtPct0(w.d30)}%</td></tr>`).join("")}</tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">TIME TO DEATH · SHARE OF TOKENS DYING WITHIN CHECKPOINTS</div></div>
        <div class="chart-wrap" style="min-height:220px">${timeToDeathChart({ bins: ttd, title: "Time-to-death distribution — " + esc(lp.name) })}</div>
      </div>

      <div class="panel" style="border-top:none;">
        <div class="phead"><div class="p-title size-11">EXPLORE TOKENS</div><div class="p-meta size-10">every tracked token in ${esc(lp.name)}, sortable, searchable, filterable (C8)</div></div>
        <div class="pad-14">
          <a class="btn size-11" id="lp-tokens">View all ${weeks.reduce((s, w) => s + w.launched, 0).toLocaleString()} tokens →</a>
        </div>
      </div>
    `;

    el.querySelector("#lp-back").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/"); });
    el.querySelector("#lp-tokens").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/tokens/" + lpId); });
  }

  window.TOMBSTONE_PAGES = window.TOMBSTONE_PAGES || {};
  window.TOMBSTONE_PAGES.launchpad = { mount, unmount(){ } };

  function fmtPct0(v){ return window.fmtPct ? window.fmtPct(v) : v.toFixed(1) + "%"; }
  function retentionCurves(o){ return window.retentionCurves ? window.retentionCurves(o) : ""; }
  function funnelChart(o){ return window.funnelChart ? window.funnelChart(o) : ""; }
  function timeToDeathChart(o){ return window.timeToDeathChart ? window.timeToDeathChart(o) : ""; }
  function esc(t){ return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
})();
