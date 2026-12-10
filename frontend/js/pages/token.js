/* pages/token.js — Token detail (C9).
 * Price / volume / liquidity charts, launch-to-death timeline, cohort comparison.
 * URL: #/token/<address>
 */

"use strict";

(function(){
  const { TOKENS, LAUNCHPADS, COHORTS, SERIES } = window.TOMBSTONE_DATA;

  function findToken(address){
    for (const lpId of Object.keys(TOKENS)) {
      const t = TOKENS[lpId].find(t => t.address === address);
      if (t) return { token: t, launchpad: lpId };
    }
    return null;
  }

  function mount(el, ctx){
    const address = ctx.param.id;
    const found = findToken(address);
    if (!found) {
      el.innerHTML = `
        <div class="page-head">
          <div>
            <button class="back size-11" id="t-back">← back to overview</button>
            <div class="page-title size-11">TOKEN NOT FOUND</div>
          </div>
        </div>
        <div class="panel"><div class="pad-14 size-11">Token <b>${esc(address)}</b> is not in the tracked sample.</div></div>`;
      el.querySelector("#t-back").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/"); });
      return;
    }
    const { token, launchpad: lpId } = found;
    const lp = LAUNCHPADS.find(l => l.id === lpId);
    const series = SERIES[lpId] && SERIES[lpId][token.id];
    const weeks = COHORTS[lpId] || [];
    const mature = weeks.filter(w => w.mature && w.d30 != null);
    const cohortMedian = mature.length ? mature.map(w => w.d30).sort((a, b) => a - b)[Math.floor(mature.length / 2)] : null;

    const alive = token.status === "alive";
    const ddSign = token.drawdown_pct < 0 ? "−" : "+";

    // headline chips
    const chips = [];
    chips.push(`<span class="chip xs ${alive ? "up" : "down"}" title="${alive ? "above $500 liquidity threshold" : "dead — below threshold"}">${token.status}</span>`);
    if (token.graduated) chips.push("<span class='chip xs up'>graduated</span>");
    chips.push(token.measured.liquidity ? "<span class='tag meas' title='measured liquidity'>measured liq</span>" : "<span class='tag est' title='estimated liquidity'>estimated liq</span>");
    chips.push(token.measured.price ? "<span class='tag meas' title='measured price'>measured price</span>" : "<span class='tag est' title='estimated price'>estimated price</span>");

    const panels = series ? [
      { title: "Price (USD)", points: series.price_series, unit: "price", color: "var(--acc)" },
      { title: "24h Volume (USD)", points: series.volume_series, unit: "vol", color: "var(--up)" },
      { title: "Liquidity (USD)", points: series.liq_series, unit: "liq", color: "var(--dim2)", threshold: 500 },
    ] : null;

    el.innerHTML = `
      <div class="page-head">
        <div>
          <button class="back size-11" id="t-back">← back to ${esc(lp.name)} tokens</button>
          <div class="page-title size-11">${token.logo ? `<img src="${esc(token.logo)}" alt="" style="width:26px;height:26px;border-radius:50%;object-fit:cover;vertical-align:middle;margin-right:8px" onerror="this.style.display='none'">` : ""}${esc(token.symbol)} · ${esc(token.name || token.symbol)}</div>
          <div class="breadcrumbs size-10">Overview › ${esc(lp.name)} › Token list › ${esc(token.symbol)} (C9)</div>
        </div>
        <div class="page-meta size-10">
          Data: <b>CoinGecko API</b> · Solana onchain pools ${ctx.TOMBSTONE.sample ? "· <span class='chip s'>SAMPLE</span>" : ""}  ${chips.join(" ")}
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">TOKEN HEADLINE</div></div>
        <div class="token-meta-grid">
          <div><div class="size-10">address</div><div class="token-address size-9">${esc(token.address)}</div></div>
          <div><div class="size-10">launchpad</div><div>${esc(lp.name)}</div></div>
          <div><div class="size-10">launched at (UTC)</div><div class="num">${new Date(token.launched_at).toISOString().slice(0, 16)}</div></div>
          <div><div class="size-10">days alive</div><div class="num">${token.days_alive < 1 ? "< 1" : Math.trunc(token.days_alive)}</div></div>
          <div><div class="size-10">peak liquidity</div><div class="num" title="n = ${token.sample_size}">${window.fmtUSD(token.peak_liquidity_usd)}</div></div>
          <div><div class="size-10">current liquidity</div><div class="num" title="n = ${token.sample_size}">${window.fmtUSD(token.current_liquidity_usd)}</div></div>
          <div><div class="size-10">drawdown from peak</div><div class="num ${token.drawdown_pct <= -70 ? "down" : token.drawdown_pct <= -30 ? "acc" : "up"}" title="n = ${token.sample_size}">${ddSign}${Math.abs(token.drawdown_pct).toFixed(1)}%</div></div>
          <div><div class="size-10">pools mapped</div><div class="num">${token.pools}</div></div>
        </div>
      </div>

      <div class="panel chart-panel">
        <div class="phead"><div class="p-title size-11">PRICE · VOLUME · LIQUIDITY</div><div class="p-meta size-10">hours since launch · liquidity threshold $500 dashed</div></div>
        <div class="chart-wrap" style="min-height:360px">${panels ? tokenMultiples({ panels, title: "Price · volume · liquidity for " + esc(token.symbol) }) : `<div class="empty">no series data</div>`}</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">LAUNCH-TO-DEATH TIMELINE</div></div>
        <div class="chart-wrap" style="min-height:180px">${series ? timelineChart({ events: series.events, title: "Launch-to-death timeline — " + esc(token.symbol) }) : `<div class="empty">no timeline</div>`}</div>
        <div class="size-10 meta" style="padding:var(--sp-7) var(--sp-16);color:var(--dim2)">Amber = launch · green = peak · red = death below $500 threshold · grey = other events. Token ${alive ? "is still above threshold" : "fell below threshold at T+" + Math.trunc(token.days_alive) + " days"}.</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">COHORT COMPARISON · TOKEN VS ITS LAUNCH-WEEK COHORT</div></div>
        <div class="cohort-compare">
          <div class="cc-card">
            <div class="cc-label size-10">token D30 survival</div>
            <div class="cc-value num size-22 ${token.survived_d30 ? "up" : "down"}" title="n = 1">${token.survived_d30 ? "alive" : "dead"}</div>
          </div>
          <div class="cc-card">
            <div class="cc-label size-10">cohort median D30</div>
            <div class="cc-value num size-22">${cohortMedian != null ? fmtPct0(cohortMedian) : "n/a"}</div>
            <div class="cc-note size-10">${mature.length} mature cohorts</div>
          </div>
          <div class="cc-card">
            <div class="cc-label size-10">graduated</div>
            <div class="cc-value num size-22">${token.graduated ? "yes" : "no"}</div>
          </div>
          <div class="cc-card">
            <div class="cc-label size-10">sample</div>
            <div class="cc-value num size-22">${token.sample_size} tokens</div>
          </div>
        </div>
      </div>
    `;

    el.querySelector("#t-back").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/launchpad/" + lpId); });
  }

  window.TOMBSTONE_PAGES = window.TOMBSTONE_PAGES || {};
  window.TOMBSTONE_PAGES.token = { mount, unmount(){ } };

  function fmtPct0(v){ return window.fmtPct ? window.fmtPct(v) : v.toFixed(1) + "%"; }
  function tokenMultiples(o){ return window.tokenMultiples ? window.tokenMultiples(o) : ""; }
  function timelineChart(o){ return window.timelineChart ? window.timelineChart(o) : ""; }
  function esc(t){ return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
})();
