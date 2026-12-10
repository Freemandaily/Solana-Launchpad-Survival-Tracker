/* pages/token-list.js — Token list (C8).
 * Sortable, searchable, filterable table with pagination, per launchpad.
 * URL: #/tokens/<id>?alive=1&died24h=0&graduated=0&never=0&search=&sort=peak&dir=desc&page=1&per=25
 */

"use strict";

(function(){
  const { TOKENS, LAUNCHPADS } = window.TOMBSTONE_DATA;

  const COLS = [
    { key: "token", label: "token", width: "200px" },
    { key: "launchpad", label: "launchpad", width: "110px" },
    { key: "launch", label: "launch date", width: "110px" },
    { key: "peak", label: "peak liquidity", width: "120px" },
    { key: "current", label: "current liquidity", width: "130px" },
    { key: "drawdown", label: "drawdown from peak", width: "120px" },
    { key: "days", label: "days alive", width: "90px" },
    { key: "status", label: "status", width: "80px" },
    { key: "graduated", label: "graduated", width: "80px" },
  ];

  const DEFAULTS = { alive: "", died24h: "", graduated: "", never: "", search: "", sort: "launch", dir: "desc", page: "1", per: "25" };

  function parseParams(p){
    const d = { ...DEFAULTS };
    Object.keys(d).forEach(k => { if (p[k] !== undefined) d[k] = p[k]; });
    return d;
  }

  function filterTokens(toks, p){
    return toks.filter(t => {
      if (p.alive === "1" && t.status !== "alive") return false;
      if (p.died24h === "1" && !(t.status === "dead" && t.days_alive < 1)) return false;
      if (p.graduated === "1" && !t.graduated) return false;
      if (p.never !== "1" && t.never_traded) return false;
      if (p.search){
        const s = p.search.toLowerCase();
        const hay = [(t.symbol || ""), (t.address || ""), (t.launchpad || "")].join(" ").toLowerCase();
        if (!hay.includes(s)) return false;
      }
      return true;
    });
  }

  function sortTokens(toks, p){
    const dir = p.dir === "asc" ? 1 : -1;
    return [...toks].sort((a, b) => {
      let av, bv;
      switch (p.sort) {
        case "launch": av = new Date(a.launched_at); bv = new Date(b.launched_at); break;
        case "peak": av = a.peak_liquidity_usd; bv = b.peak_liquidity_usd; break;
        case "current": av = a.current_liquidity_usd; bv = b.current_liquidity_usd; break;
        case "drawdown": av = a.drawdown_pct; bv = b.drawdown_pct; break;
        case "days": av = a.days_alive; bv = b.days_alive; break;
        case "status": av = a.status === "alive" ? 1 : 0; bv = b.status === "alive" ? 1 : 0; break;
        default: av = (a.symbol || ""); bv = (b.symbol || "");
      }
      if (av == null) av = -Infinity; if (bv == null) bv = -Infinity;
      return (av < bv ? -1 : av > bv ? 1 : 0) * dir;
    });
  }

  function mount(el, ctx){
    const lpId = ctx.param.id;
    const lp = LAUNCHPADS.find(l => l.id === lpId) || LAUNCHPADS[0];
    const toksAll = TOKENS[lpId] || [];
    const p = parseParams(ctx.params);

    const filtered = filterTokens(toksAll, p);
    const total = filtered.length;
    const per = Math.max(1, Math.min(100, parseInt(p.per, 10) || 25));
    let page = Math.max(1, parseInt(p.page, 10) || 1);
    const pages = Math.ceil(total / per) || 1;
    if (page > pages) page = pages;

    const pageItems = sortTokens(filtered, p).slice((page - 1) * per, page * per);

    const { path } = ctx.parseHash();
    const push = (updates) => {
      const np = { ...p, ...updates, page: "1" };
      ctx.navigate(ctx.buildHash(path, np), { replace: true });
      // hashchange (dispatched synchronously by navigate) re-mounts this page
    };

    const statusHtml = (t) => {
      const alive = t.status === "alive";
      const grad = t.graduated ? " <span class='chip xs up'>graduated</span>" : "";
      return `<span class="${alive ? "up" : "down"}" title="${alive ? "above $500 liquidity threshold" : "below $500 — dead"}">${alive ? "alive" : "dead"}</span>${grad}`;
    };

    const ddHtml = (t) => {
      const cls = t.drawdown_pct <= -70 ? "down" : t.drawdown_pct <= -30 ? "acc" : "up";
      const sign = t.drawdown_pct < 0 ? "−" : "+";
      return `<span class="num ${cls}" title="n = ${t.sample_size}">${sign}${Math.abs(t.drawdown_pct).toFixed(1)}%</span>`;
    };

    const liqHtml = (t, key) => {
      const tag = t.measured.liquidity ? "<span class='tag meas' title='measured'>measured</span>" : "<span class='tag est' title='estimated'>estimated</span>";
      return `<div><div class="num" title="n = ${t.sample_size}">${window.fmtUSD(t[key])}</div><div class="size-9 tag-line">${tag}</div></div>`;
    };

    const headCells = COLS.map(c => {
      const active = p.sort === c.key;
      return `<div class="col-${c.key} ${c.key === "token" ? "" : "num"} sortable${active ? " is-active" : ""}" data-sort="${c.key}" style="min-width:${c.width}">
        ${esc(c.label)} ${active ? (p.dir === "desc" ? "▼" : "▲") : ""}
      </div>`;
    }).join("");

    let rowsHtml = "";
    pageItems.forEach(t => {
      const launchedDate = new Date(t.launched_at).toISOString().slice(0, 10);
      rowsHtml += `
        <div class="lp-row token-row" role="button" tabindex="0">
          <div class="col-token">
            <div class="token-sym">${t.logo ? `<img src="${esc(t.logo)}" alt="" loading="lazy" style="width:22px;height:22px;border-radius:50%;object-fit:cover;vertical-align:middle;margin-right:6px" onerror="this.style.display='none'">` : ""}${esc(t.symbol)}</div>
            <div class="token-addr size-9">${truncAddr(t.address)}</div>
            <div class="size-9 dim">pool: ${truncAddr(t.first_pool)}</div>
          </div>
          <div class="col-launchpad">${esc(t.launchpad)}</div>
          <div class="col-launch num" title="${new Date(t.launched_at).toISOString()}">${esc(launchedDate)}</div>
          <div class="col-peak">${liqHtml(t, "peak_liquidity_usd")}</div>
          <div class="col-current">${liqHtml(t, "current_liquidity_usd")}</div>
          <div class="col-drawdown">${ddHtml(t)}</div>
          <div class="col-days num">${t.days_alive < 1 ? "< 1" : Math.trunc(t.days_alive)}</div>
          <div class="col-status">${statusHtml(t)}</div>
          <div class="col-graduated">${t.graduated ? "<span class='chip xs up'>yes</span>" : "no"}</div>
        </div>`;
    });

    const f = (name, label, checked) => `<label class="filter-chip"><input type="checkbox" name="${name}" ${checked ? "checked" : ""}><span>${label}</span></label>`;

    el.innerHTML = `
      <div class="page-head">
        <div>
          <button class="back size-11" id="tl-back">← back to ${esc(lp.name)}</button>
          <div class="page-title size-11">TOKEN LIST · ${esc(lp.name)}</div>
          <div class="breadcrumbs size-10">Overview › ${esc(lp.name)} › Token list (C8)</div>
        </div>
        <div class="page-meta size-10">
          Data: <b>CoinGecko API</b> · Solana onchain pools ${ctx.TOMBSTONE.sample ? "· <span class='chip s'>SAMPLE</span>" : ""}
        </div>
      </div>

      <div class="panel">
        <div class="phead">
          <div class="p-title size-11">FILTERS · ${total.toLocaleString()} of ${toksAll.length.toLocaleString()} tokens</div>
          <div class="filter-bar">
            ${f("alive", "alive only", p.alive === "1")}
            ${f("died24h", "died within 24h", p.died24h === "1")}
            ${f("graduated", "graduated", p.graduated === "1")}
            ${f("never", "show never-traded", p.never === "1")}
            <input type="search" id="tl-search" class="search-input size-10" placeholder="search token, address…" value="${esc(p.search)}">
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="phead"><div class="p-title size-11">TOKENS · sortable · ${page} / ${pages}</div></div>
        <div class="table-wrap token-table-wrap">
          <div class="lp-head token-head">${headCells}</div>
          <div class="token-rows">${rowsHtml || `<div class="lp-row"><div style="grid-column:1/-1;color:var(--dim2);padding:var(--sp-14) var(--sp-16)">No tokens match the current filters.</div></div>`}</div>
        </div>
        <div class="pagination">
          <button class="pg-btn" ${page === 1 ? "disabled" : ""} data-dir="prev">‹ prev</button>
          <span class="pg-page size-10">page ${page} of ${pages}</span>
          <button class="pg-btn" ${page === pages ? "disabled" : ""} data-dir="next">next ›</button>
          <span class="pg-sep size-10">·</span>
          <span class="size-10">per page</span>
          <select class="pg-select size-10">${[10, 25, 50].map(v => `<option value="${v}" ${v === per ? "selected" : ""}>${v}</option>`).join("")}</select>
        </div>
      </div>
    `;

    el.querySelectorAll(".token-row").forEach((row, i) => {
      const t = pageItems[i];
      row.addEventListener("click", () => ctx.navigate("#/token/" + t.address));
      row.addEventListener("keydown", ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); row.click(); } });
    });

    el.querySelectorAll(".token-head .sortable").forEach(h => {
      h.addEventListener("click", () => {
        const key = h.dataset.sort;
        const ndir = (p.sort === key && p.dir === "desc") ? "asc" : "desc";
        push({ sort: key, dir: ndir });
      });
    });

    el.querySelectorAll('input[name="alive"],input[name="died24h"],input[name="graduated"],input[name="never"]').forEach(inp => {
      inp.addEventListener("change", () => push({ [inp.name]: inp.checked ? "1" : "" }));
    });

    const searchInp = el.querySelector("#tl-search");
    let searchTimer;
    searchInp.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => push({ search: searchInp.value }), 250);
    });

    el.querySelectorAll(".pg-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        const np = { ...p, page: String(btn.dataset.dir === "prev" ? page - 1 : page + 1) };
        ctx.navigate(ctx.buildHash(path, np), { replace: true });
      });
    });

    el.querySelector(".pg-select").addEventListener("change", ev => {
      push({ per: ev.target.value });
    });

    el.querySelector("#tl-back").addEventListener("click", ev => { ev.preventDefault(); ctx.navigate("#/launchpad/" + lpId); });
  }

  window.TOMBSTONE_PAGES = window.TOMBSTONE_PAGES || {};
  window.TOMBSTONE_PAGES["token-list"] = { mount, unmount(){ } };

  function truncAddr(a){ return window.truncAddr ? window.truncAddr(a) : String(a); }
})();
