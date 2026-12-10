/* pages/why.js — Why tokens die (Tier 2 insight).
 * Early signals, time-to-death distribution, graduation funnel.
 * URL: #/why-tokens-die
 */

"use strict";

(function(){
  const { EARLY_SIGNALS, TIME_TO_DEATH, LAUNCHPADS } = window.TOMBSTONE_DATA;

  function mount(el, ctx){
    let signalsHtml = "";
    EARLY_SIGNALS.forEach(s => {
      signalsHtml += `
        <div class="signal-row">
          <div class="signal-trait">${esc(s.trait)}</div>
          <div class="signal-d30 num up" title="n = ${s.n}">${s.d30.toFixed(1)}% D30 survival</div>
          <div class="signal-vs size-10">${esc(s.vs)}</div>
          <div class="signal-n size-10">${esc(s.sample)}</div>
          <div class="signal-take size-10">${esc(s.takeaway)}</div>
        </div>`;
    });

    // overall time-to-death (aggregate across launchpads, weighted by launched)
    const agg = [
      { label: "< 1h", pct: 0, n: 0 },
      { label: "< 6h", pct: 0, n: 0 },
      { label: "< 24h", pct: 0, n: 0 },
      { label: "< 7d", pct: 0, n: 0 },
      { label: "≥ 7d (alive)", pct: 0, n: 0 },
    ];
    LAUNCHPADS.forEach(lp => {
      const bins = TIME_TO_DEATH[lp.id] || [];
      bins.forEach((b, i) => { agg[i].pct += b.pct * lp.launched; agg[i].n += b.n; });
    });
    const launchedTotal = LAUNCHPADS.reduce((s, l) => s + l.launched, 0);
    agg.forEach(a => { a.pct = (a.pct / launchedTotal) * 100; });

    // overall graduation funnel
    const totalGraduated = LAUNCHPADS.reduce((s, l) => s + l.graduated, 0);
    const aliveD7 = LAUNCHPADS.reduce((s, l) => s + Math.round(l.launched * l.d7 / 100), 0);
    const aliveD30 = LAUNCHPADS.reduce((s, l) => s + (l.d30 != null ? Math.round(l.launched * l.d30 / 100) : Math.round(l.launched * l.d7 / 100) * 0.6), 0);
    const funnel = [
      { label: "launched", value: launchedTotal, pct: 100 },
      { label: "graduated", value: totalGraduated, pct: (totalGraduated / launchedTotal) * 100 },
      { label: "alive at D7", value: aliveD7, pct: (aliveD7 / launchedTotal) * 100 },
      { label: "alive at D30", value: aliveD30, pct: (aliveD30 / launchedTotal) * 100 },
    ];

    el.innerHTML = `
      <div class="page-head">
        <div>
          <button class="back size-11" id="w-back">← back to overview</button>
          <div class="page-title size-11">WHY TOKENS DIE</div>
          <div class="breadcrumbs size-10">Overview › Why tokens die · early signals &amp; causes</div>
        </div>
        <div class="page-meta size-10">
          Data: <b>CoinGecko API</b> · Solana onchain pools ${ctx.TOMBSTONE.sample ? "· <span class='chip s'>SAMPLE</span>" : ""}
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">EARLY SIGNALS · FIRST-HOUR / FIRST-DAY TRAITS VS D30 SURVIVAL</div></div>
        <div class="signal-table">${signalsHtml}</div>
      </div>

      <div class="panel two-chart">
        <div style="min-height:220px">${timeToDeathChart({ bins: agg, title: "Time-to-death distribution — all launchpads (weighted)" })}</div>
        <div style="min-height:220px">${funnelChart({ steps: funnel, title: "Graduation funnel — all launchpads" })}</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">PER-LAUNCHPAD TIME TO DEATH</div></div>
        <div class="ttd-grid">
          ${LAUNCHPADS.map(lp => {
            const bins = TIME_TO_DEATH[lp.id] || [];
            const deadFast = bins.slice(0, 4).reduce((s, b) => s + b.pct, 0);
            return `<div class="ttd-card">
              <div class="ttd-name">${esc(lp.name)}</div>
              <div class="ttd-bar"><div class="ttd-fill" style="width:${Math.min(deadFast, 100)}%"></div></div>
              <div class="ttd-num num">${deadFast.toFixed(1)}% dead within 7d</div>
              <div class="ttd-num size-10">${bins[4] ? bins[4].n.toLocaleString() : "—"} alive ≥ 7d</div>
            </div>`;
          }).join("")}
        </div>
      </div>
    `;

    el.querySelector("#w-back").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/"); });
  }

  window.TOMBSTONE_PAGES = window.TOMBSTONE_PAGES || {};
  window.TOMBSTONE_PAGES.why = { mount, unmount(){ } };

  function timeToDeathChart(o){ return window.timeToDeathChart ? window.timeToDeathChart(o) : ""; }
  function funnelChart(o){ return window.funnelChart ? window.funnelChart(o) : ""; }
  function esc(t){ return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
})();
