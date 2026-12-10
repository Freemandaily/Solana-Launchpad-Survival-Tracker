/* pages/cohorts.js — Cohorts (Tier 2 insight).
 * Retention by launch week: cohort curves and heatmap.
 * URL: #/cohorts?lp=<id>
 */

"use strict";

(function(){
  const { LAUNCHPADS, COHORTS } = window.TOMBSTONE_DATA;

  function mount(el, ctx){
    const { path, params } = ctx.parseHash();
    let lpId = params.lp || LAUNCHPADS[0].id;
    if (!LAUNCHPADS.find(l => l.id === lpId)) lpId = LAUNCHPADS[0].id;
    const lp = LAUNCHPADS.find(l => l.id === lpId);
    const weeks = COHORTS[lpId] || [];

    const colors = ["var(--acc)", "var(--up)", "#4FB477", "var(--acc-dim)", "#77818B"];
    const cseries = weeks.map((wk, i) => {
      const pts = [];
      if (wk.d1 != null) pts.push({ d: 1, pct: wk.d1 });
      if (wk.d7 != null) pts.push({ d: 7, pct: wk.d7 });
      if (wk.d30 != null) pts.push({ d: 30, pct: wk.d30 });
      return { label: wk.label + " (" + wk.launched + ")", color: colors[i % colors.length], points: pts };
    });

    const selector = LAUNCHPADS.map(l => `<option value="${l.id}" ${l.id === lpId ? "selected" : ""}>${esc(l.name)}</option>`).join("");

    el.innerHTML = `
      <div class="page-head">
        <div>
          <button class="back size-11" id="c-back">← back to overview</button>
          <div class="page-title size-11">COHORTS · ${esc(lp.name)}</div>
          <div class="breadcrumbs size-10">Overview › Cohorts · retention by launch week</div>
        </div>
        <div class="page-meta size-10">
          Data: <b>CoinGecko API</b> · Solana onchain pools ${ctx.TOMBSTONE.sample ? "· <span class='chip s'>SAMPLE</span>" : ""}
          <select id="cohort-lp" class="size-10">${selector.replace(/<\/div>$/, "</option>")}</select>
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">COHORT CURVES · ALIVE % OVER DAYS SINCE LAUNCH</div><div class="p-meta size-10">one line per launch week · log scale (1d, 2d, 3d, 7d, 14d, 30d)</div></div>
        <div class="chart-wrap" style="min-height:300px">${retentionCurves({ series: cseries, title: "Cohort curves — " + esc(lp.name) })}</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">COHORT HEATMAP · RETENTION BY LAUNCH WEEK × CHECKPOINT</div><div class="p-meta size-10">cells show alive % at each checkpoint; "pending" = cohort not yet mature, never scored</div></div>
        <div class="chart-wrap" style="min-height:340px">${cohortHeatmap({ weeks, cols: [
          { key: "d1", label: "D1" },
          { key: "d7", label: "D7" },
          { key: "d30", label: "D30" },
        ], title: "Cohort heatmap — " + esc(lp.name) })}</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">COHORT TABLE</div></div>
        <div class="table-wrap">
          <div class="lp-head cohort-head">
            <div class="col-week">cohort</div>
            <div class="col-num">launched</div>
            <div class="col-num">D1</div>
            <div class="col-num">D7</div>
            <div class="col-num">D30</div>
            <div class="col-num">graduated</div>
            <div class="col-status">maturity</div>
          </div>
          <div class="cohort-rows">
            ${weeks.map(wk => `
              <div class="lp-row cohort-row">
                <div class="col-week">${esc(wk.label)}</div>
                <div class="col-num num">${wk.launched}</div>
                <div class="col-num num ${wk.d1 != null ? survivalCls(wk.d1) : "pending-cell"}" title="n = ${wk.launched}">${wk.d1 != null ? fmtPct0(wk.d1) : "pending"}</div>
                <div class="col-num num ${wk.d7 != null ? survivalCls(wk.d7) : "pending-cell"}" title="n = ${wk.launched}">${wk.d7 != null ? fmtPct0(wk.d7) : "pending"}</div>
                <div class="col-num num ${wk.d30 != null ? survivalCls(wk.d30) : "pending-cell"}" title="n = ${wk.launched}">${wk.d30 != null ? fmtPct0(wk.d30) : "pending"}</div>
                <div class="col-num num">${wk.graduated}</div>
                <div class="col-status">${wk.mature ? "<span class='chip xs up'>mature</span>" : "<span class='chip xs'>immature</span>"}</div>
              </div>`).join("")}
          </div>
        </div>
      </div>
    `;

    el.querySelector("#cohort-lp").addEventListener("change", ev => {
      ctx.navigate(ctx.buildHash(path, { lp: ev.target.value }), { replace: true });
    });
    el.querySelector("#c-back").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/"); });
  }

  window.TOMBSTONE_PAGES = window.TOMBSTONE_PAGES || {};
  window.TOMBSTONE_PAGES.cohorts = { mount, unmount(){ } };

  function survivalCls(pct){ return pct >= 50 ? "up" : pct >= 30 ? "acc" : "down"; }
  function fmtPct0(v){ return window.fmtPct ? window.fmtPct(v) : v.toFixed(1) + "%"; }
  function retentionCurves(o){ return window.retentionCurves ? window.retentionCurves(o) : ""; }
  function cohortHeatmap(o){ return window.cohortHeatmap ? window.cohortHeatmap(o) : ""; }
  function esc(t){ return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
})();
