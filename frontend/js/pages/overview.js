/* pages/overview.js — Overview (landing page).
 * Market stats row, launchpad league table, retention chart, findings feed.
 */

"use strict";

(function(){
  const { LAUNCHPADS, TOTAL_LAUNCHED, TOTAL_GRADUATED, MARKET_STATS, ALIVE_D7, ALIVE_D30, MEDIAN_TTD, FINDINGS } = window.TOMBSTONE_DATA;

  function survivalColor(pct){
    if (pct == null) return "var(--dim)";
    return pct >= 50 ? "var(--up)" : pct >= 30 ? "var(--acc)" : "var(--down)";
  }

  function curvePoints(d1, d7, d30){
    const days = [1, 2, 3, 7, 14, 30];
    return days.map(d => {
      let pct;
      if (d <= 7) pct = d1 * Math.pow(d7 / d1, (d - 1) / 6);
      else pct = d7 * Math.pow(d30 / d7, (d - 7) / 23);
      return { d, pct: Math.max(0, Math.min(100, pct)) };
    });
  }

  function mount(el, ctx){
    const lpFilter = ctx.TOMBSTONE.lpFilter;
    const data = lpFilter === "all" ? LAUNCHPADS : LAUNCHPADS.filter(l => l.id === lpFilter);

    // market stats row
    let statsHtml = "";
    MARKET_STATS.forEach(s => {
      const num = parseFloat(s.change.replace(/[^0-9.\-−]/g, "").replace("−", "-"));
      const updown = !Number.isFinite(num) || num === 0 ? "" : (num < 0 ? "down" : "up");
      statsHtml += `
        <div class="stat-card">
          <div class="stat-label size-10">${esc(s.label)}</div>
          <div class="stat-value num size-26 ${updown}">${fmtValue(s.value, s.unit)}</div>
          <div class="stat-change size-10 ${updown}" title="${s.sample}">${esc(s.change)} ${esc(s.changeNote)}</div>
          <div class="stat-unit size-10">${esc(s.unit)}</div>
        </div>`;
    });

    // league table
    const sorted = [...data].sort((a, b) => b.launched - a.launched);
    const LABELS = { rank: "#", name: "launchpad", share: "market share", launched: "launched", graduated: "graduated", d1: "D1 survival", d7: "D7 survival", d30: "D30 survival", grade: "grade", trend: "trend vs prev" };

    let head = `<div class="lp-head league-head">`;
    head += `<div class="col-rank" data-label="${LABELS.rank}">#</div>`;
    head += `<div class="col-name sortable is-active" data-sort="launched" data-label="${LABELS.name}">launchpad</div>`;
    head += `<div class="col-num sortable" data-sort="share" data-label="${LABELS.share}">market share</div>`;
    head += `<div class="col-num sortable" data-sort="launched" data-label="${LABELS.launched}">launched</div>`;
    head += `<div class="col-num sortable" data-sort="graduated" data-label="${LABELS.graduated}">graduated</div>`;
    head += `<div class="col-num sortable" data-sort="d1" data-label="${LABELS.d1}">D1 survival</div>`;
    head += `<div class="col-num sortable" data-sort="d7" data-label="${LABELS.d7}">D7 survival</div>`;
    head += `<div class="col-num sortable" data-sort="d30" data-label="${LABELS.d30}">D30 survival</div>`;
    head += `<div class="col-status" data-label="${LABELS.grade}">grade</div>`;
    head += `<div class="col-num sortable" data-sort="trendSign" data-label="${LABELS.trend}">trend vs prev</div>`;
    head += `</div>`;

    const renderRow = (lp, i) => {
      const c30 = lp.d30 == null ? "pending" : fmtPct(lp.d30);
      const c30class = lp.d30 == null ? "pending-cell" : (lp.d30 >= 50 ? "up" : lp.d30 >= 30 ? "acc" : "down");
      return `
        <div class="lp-row league-row" role="button" tabindex="0">
          <div class="col-rank num" data-label="${LABELS.rank}">${i + 1}</div>
          <div class="col-name" data-label="${LABELS.name}">${esc(lp.name)}</div>
          <div class="col-num num" data-label="${LABELS.share}">${fmtPct(lp.marketShare)}%</div>
          <div class="col-num num" data-label="${LABELS.launched}">${lp.launched.toLocaleString()}</div>
          <div class="col-num num" data-label="${LABELS.graduated}">${lp.graduated.toLocaleString()}</div>
          <div class="col-num num ${lp.d1 >= 50 ? "up" : lp.d1 >= 30 ? "acc" : "down"}" data-label="${LABELS.d1}" title="n = ${lp.launched}">${fmtPct(lp.d1)}%</div>
          <div class="col-num num ${lp.d7 >= 50 ? "up" : lp.d7 >= 30 ? "acc" : "down"}" data-label="${LABELS.d7}" title="n = ${lp.launched}">${fmtPct(lp.d7)}%</div>
          <div class="col-num num ${c30class}" data-label="${LABELS.d30}" title="n = ${lp.d30 == null ? "cohort not mature — never scored" : lp.launched}">${esc(c30)}</div>
          <div class="col-status" data-label="${LABELS.grade}"><span class="grade-chip">${lp.grade}</span></div>
          <div class="col-num num ${lp.trendSign > 0 ? "up" : lp.trendSign < 0 ? "down" : ""}" data-label="${LABELS.trend}" title="change vs previous period">${lp.trend}</div>
        </div>`;
    };

    let rows = "";
    sorted.forEach((lp, i) => { rows += renderRow(lp, i); });

    // retention chart — one line per launchpad, log x scale
    const colors = { "pump-fun": "var(--acc)", raydium: "var(--up)", orca: "#4FB477", "meteora-damm-v2": "var(--acc-dim)", pumpswap: "var(--dim2)" };
    const series = LAUNCHPADS.map(lp => {
      const pts = lp.d30 == null ? curvePoints(lp.d1, lp.d7, lp.d7).slice(0, -1) : curvePoints(lp.d1, lp.d7, lp.d30);
      return { label: lp.name, color: colors[lp.id] || "var(--dim)", points: pts };
    });
    const retentionHtml = retentionCurves({ series, title: "Alive % by days since launch — one line per launchpad (log scale)" });

    // findings feed
    let feedHtml = "";
    FINDINGS.forEach(f => {
      feedHtml += `
        <div class="finding">
          <div class="finding-head">
            <span class="chip s">${esc(f.tag)}</span>
            <button class="share-btn size-9" title="Share finding">SHARE CARD</button>
          </div>
          <div class="finding-title size-11">${esc(f.title)}</div>
          <div class="finding-body size-11">${esc(f.body)}</div>
          <div class="finding-meta size-10">
            <span class="num" title="${esc(f.sample)}">${esc(f.number)}</span>
            <span>${esc(f.comparison)}</span>
            <span class="dim">${esc(f.sample)}</span>
          </div>
        </div>`;
    });

    el.innerHTML = `
      <div class="page-head">
        <div>
          <div class="page-title size-11">OVERVIEW</div>
          <div class="breadcrumbs size-10">Solana launchpad survival · ${TOTAL_LAUNCHED.toLocaleString()} tokens tracked</div>
        </div>
        <div class="page-meta size-10">Data: <b>CoinGecko API</b> · Solana onchain pools ${ctx.TOMBSTONE.sample ? "· <span class='chip s'>SAMPLE</span>" : ""}</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">MARKET STATS · ${ctx.TOMBSTONE.period === 30 ? "LAST 30 DAYS" : ctx.TOMBSTONE.period === 7 ? "LAST 7 DAYS" : "LAST 60 DAYS"}</div></div>
        <div class="stat-grid">${statsHtml}</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">SURVIVAL LEAGUE TABLE · LAUNCHPAD BY LAUNCHPAD</div></div>
        <div class="table-wrap">${head}<div class="league-rows">${rows}</div></div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">RETENTION CURVES · ALIVE % BY DAYS SINCE LAUNCH</div></div>
        <div class="chart-wrap" style="min-height:300px">${retentionHtml}</div>
        <div class="size-10 meta" style="padding:var(--sp-7) var(--sp-16);color:var(--dim2)">Pending cohorts are never scored. Mature cohort = every token has reached the checkpoint. n shown on hover.</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">FINDINGS FEED · AUTO-WRITTEN DETECTORS</div><div class="p-meta size-10">each finding states the number, the comparison and the sample size</div></div>
        <div class="feed-list">${feedHtml}</div>
      </div>
    `;

    // row clicks → launchpad page
    el.querySelectorAll(".league-row").forEach((row, i) => {
      const lp = sorted[i];
      row.addEventListener("click", () => ctx.navigate("#/launchpad/" + lp.id));
      row.addEventListener("keydown", ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); row.click(); } });
    });
    // sortable headers
    el.querySelectorAll(".league-head .sortable").forEach(h => {
      h.addEventListener("click", () => {
        const key = h.dataset.sort;
        // toggle sort (rudimentary: re-sort by key desc/asc)
        const dir = h.classList.toggle("dir-desc");
        const s = [...data].sort((a, b) => {
          let av = a[key], bv = b[key];
          if (typeof av === "string") av = av.toLowerCase();
          if (typeof bv === "string") bv = bv.toLowerCase();
          let c = av < bv ? -1 : av > bv ? 1 : 0;
          return dir ? -c : c;
        });
        // re-render rows only
        const wrap = el.querySelector(".table-wrap");
        const rowsWrap = wrap.querySelector(".league-rows");
        let r = "";
        s.forEach((lp, i) => { r += renderRow(lp, i); });
        rowsWrap.innerHTML = r;
        wrap.querySelectorAll(".league-row").forEach((row, i) => {
          const lp = s[i];
          row.addEventListener("click", () => ctx.navigate("#/launchpad/" + lp.id));
        });
      });
    });

    // share-card buttons
    el.querySelectorAll(".share-btn").forEach((btn, i) => {
      btn.addEventListener("click", () => {
        const text = navigator.clipboard ? navigator.clipboard.writeText(window.location.href + " · " + FINDINGS[i].title) : Promise.resolve();
        text.then(() => { btn.textContent = "COPIED"; setTimeout(() => btn.textContent = "SHARE CARD", 1200); });
      });
    });
  }

  window.TOMBSTONE_PAGES = window.TOMBSTONE_PAGES || {};
  window.TOMBSTONE_PAGES.overview = { mount, unmount(){ } };

  /* ---- small local helpers ---- */
  function fmtValue(v, unit){
    if (unit === "hours") return v + "h";
    if (window.fmtUSD && unit.includes("liquidity")) return window.fmtUSD(v);
    return v.toLocaleString();
  }
  function retentionCurves(o){ return window.retentionCurves ? window.retentionCurves(o) : ""; }
})();
