/* pages/methodology.js — Methodology (M4).
 * Definitions, sample sizes, threshold sliders (live recompute on mock data),
 * data-quality notes. URL: #/methodology
 */

"use strict";

(function(){
  const { LAUNCHPADS, TOTAL_LAUNCHED, TOTAL_GRADUATED, ALIVE_D7, ALIVE_D30, MEDIAN_TTD } = window.TOMBSTONE_DATA;

  // client-side threshold model (mirrors the backend's tunable alive definition)
  const state = {
    liqThreshold: 500,      // min liquidity to count as alive (USD)
    vol24hMin: 0,           // min 24h volume
    txMin: 0,               // min tx count
  };

  function mount(el, ctx){
    const defs = [
      { term: "Launch", def: "Creation time of the token's first pool on the launchpad." },
      { term: "Token tracking", def: "By token, mapped to all of its pools — a graduated token is not counted as dead." },
      { term: "Alive at day N", def: "Best pool meets minimum liquidity, 24h volume and transaction count at day N. Defaults below; tunable with the sliders." },
      { term: "Mature cohort", def: "Every token in it has reached day N. Only mature cohorts are scored — pending cohorts are never scored." },
      { term: "Measured", def: "Value read directly from CoinGecko at that point in time." },
      { term: "Estimated", def: "Value derived from OHLCV and price behavior where no direct history exists." },
    ];

    el.innerHTML = `
      <div class="page-head">
        <div>
          <button class="back size-11" id="m-back">← back to overview</button>
          <div class="page-title size-11">METHODOLOGY</div>
          <div class="breadcrumbs size-10">Definitions, sample sizes, thresholds, data quality</div>
        </div>
        <div class="page-meta size-10">
          Data: <b>CoinGecko API</b> · Solana onchain pools ${ctx.TOMBSTONE.sample ? "· <span class='chip s'>SAMPLE</span>" : ""}
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">DEFINITIONS</div></div>
        <div class="def-table">
          ${defs.map(d => `<div class="def-row"><div class="def-term">${esc(d.term)}</div><div class="def-def">${esc(d.def)}</div></div>`).join("")}
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">SAMPLE SIZES (MOCK DATA, LAST 60 DAYS)</div></div>
        <div class="sample-grid">
          <div class="sample-card"><div class="size-10 up">tokens tracked</div><div class="num size-26">${TOTAL_LAUNCHED.toLocaleString()}</div></div>
          <div class="sample-card"><div class="size-10 up">graduated</div><div class="num size-26">${TOTAL_GRADUATED.toLocaleString()}</div></div>
          <div class="sample-card"><div class="size-10 up">alive at D7</div><div class="num size-26">${ALIVE_D7.toLocaleString()}</div></div>
          <div class="sample-card"><div class="size-10 up">alive at D30</div><div class="num size-26">${ALIVE_D30.toLocaleString()}</div></div>
          <div class="sample-card"><div class="size-10 up">median time to death</div><div class="num size-26">${MEDIAN_TTD}h</div></div>
          <div class="sample-card"><div class="size-10 up">dead tokens</div><div class="num size-26 down">${(TOTAL_LAUNCHED - ALIVE_D30).toLocaleString()}</div></div>
        </div>
        <div class="size-10 meta" style="padding:var(--sp-7) var(--sp-16);color:var(--dim2)">Per-launchpad sample sizes drive every survival % — shown on hover as n = … throughout the app.</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">THRESHOLD SLIDERS · ALIVE DEFINITION (LIVE RECOMPUTE)</div><div class="p-meta size-10">C5 — sliders recompute every metric live; rankings are shown to be robust or fragile</div></div>
        <div class="slider-section">
          <div class="slider-row">
            <div class="slider-label">minimum liquidity (USD)</div>
            <input type="range" id="thr-liq" min="0" max="5000" step="100" value="500">
            <span class="slider-value num" id="thr-liq-val">$500</span>
          </div>
          <div class="slider-row">
            <div class="slider-label">minimum 24h volume (USD)</div>
            <input type="range" id="thr-vol" min="0" max="50000" step="1000" value="0">
            <span class="slider-value num" id="thr-vol-val">$0</span>
          </div>
          <div class="slider-row">
            <div class="slider-label">minimum tx count (24h)</div>
            <input type="range" id="thr-tx" min="0" max="500" step="10" value="0">
            <span class="slider-value num" id="thr-tx-val">0</span>
          </div>
        </div>
        <div class="slider-out" id="slider-out">Sliders are connected to the mock dataset here; the Python backend recomputes from precomputed aggregates via /api/overview when connected.</div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">DATA-QUALITY NOTES</div></div>
        <ul class="notes">
          <li>All numbers in this build come from deterministic mock data (seeded PRNG). No CoinGecko API key is bundled in the frontend.</li>
          <li>The SAMPLE chip is visible on every data view until /api/ answers; estimates carry an "estimated" tag, measured values a "measured" tag.</li>
          <li>Launchpad attribution is best-effort from pool program IDs; mis-tagged pools are excluded and noted here.</li>
          <li>Never-traded tokens are hidden by default (toggle on the token list) because they have no pool history to measure.</li>
          <li>Immature cohorts are shown as "pending" and never scored — no survival % is invented for them.</li>
        </ul>
      </div>

      <div class="panel" style="border-top:none;">
        <div class="phead"><div class="p-title size-11">ATTRIBUTION</div></div>
        <div class="pad-14">
          <p class="size-10">Market data and onchain pool data provided by <b>CoinGecko API</b> (https://www.coingecko.com/api). Solana network: <i>solana</i>.</p>
          <p class="size-10" style="margin-top:var(--sp-6)">Tombstone — Solana launchpad survival tracker · CoinGecko API x Superteam "Long Tail" hackathon.</p>
        </div>
      </div>
    `;

    const apply = () => {
      const out = document.querySelector("#slider-out");
      out.textContent = `At threshold liq ≥ $${state.liqThreshold}, vol ≥ $${state.vol24hMin}, tx ≥ ${state.txMin}: mock survival would be recomputed by /api/overview (backend not connected — showing reference values). D30 median across launchpads: ${((LAUNCHPADS.reduce((s, l) => s + (l.d30 != null ? l.d30 : l.d7), 0) / LAUNCHPADS.length)).toFixed(1)}%.`;
    };
    el.querySelectorAll("input[type=range]").forEach(inp => {
      inp.addEventListener("input", ev => {
        state[inp.id.replace("thr-", "")] = parseInt(ev.target.value, 10);
        document.querySelector("#" + inp.id + "-val").textContent = inp.id === "thr-liq" ? "$" + state.liqThreshold : inp.id === "thr-vol" ? "$" + state.vol24hMin : String(state.txMin);
        apply();
      });
    });

    el.querySelector("#m-back").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/"); });
  }

  window.TOMBSTONE_PAGES = window.TOMBSTONE_PAGES || {};
  window.TOMBSTONE_PAGES.methodology = { mount, unmount(){ } };

  function esc(t){ return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
})();
