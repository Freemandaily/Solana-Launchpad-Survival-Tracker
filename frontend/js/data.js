/* data.js — Tombstone mock / reference data.
 *
 * Deterministic, seeded, zero network. Used for visual verification until the
 * Python backend connects via /api/ routes (contract defined in app.js).
 *
 * Data model:
 *   launchpads — one row per launchpad: survival checkpoints D1/D7/D30,
 *                market share, volume, active traders, bonded %, status,
 *                and deterministic period-over-period changes.
 *   tokens / cohorts / series — kept for the drill-down pages (C7–C9) and
 *                generated with the same seeded PRNG so the demo is stable.
 *
 * Every number is labeled measured vs estimated where it matters, and the
 * whole dataset carries the SAMPLE chip until /api/ returns live data.
 */

"use strict";

const SEED = 0x544f4d42; // "TOMB"
const now = Date.now();
const DAY = 86400000;
const LIQ_THRESHOLD = 500; // alive definition: best pool >= $500 liquidity

/* ---- seeded PRNG (mulberry32) — reproducible across reloads ---- */
function mulberry32(a){
  return function(){
    a |= 0;
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ a;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rand = mulberry32(SEED);
function r(){ return rand(); }                       // [0, 1)
function pick(a){ return a[Math.floor(r() * a.length)]; }
function between(a, b){ return a + r() * (b - a); }
function intBetween(a, b){ return a + Math.floor(r() * (b - a + 1)); }
function logn(mean, sigma){ return Math.exp(mean + sigma * (r() - 0.5) * 2); }
function r1(n){ return Math.round(n * 10) / 10; }    // 1 decimal

const CHARS = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
function address(){
  let s = "";
  for (let k = 0; k < 44; k++) s += CHARS[Math.floor(r() * CHARS.length)];
  return s;
}
function trunc(a){ return a.slice(0, 5) + "…" + a.slice(-4); }

const SYLLABLES = ["moon","wen","doge","pepe","bonk","sol","oxy","chai","pump","swap","nova","lex","vibe","flux","nyan","mew","kitty","ape","drip","zag","vex","jup","ray","orca","meta","hub","zap","node","dex","dot","link","v2","x","ai","btc","eth"];
function symbol(){ return (pick(SYLLABLES) + pick(SYLLABLES) + intBetween(1, 99)).toUpperCase(); }

/* ---- launchpad configs (headline story) ---------------------------- */
const LAUNCHPAD_CONF = [
  { id: "pump-fun",         name: "pump.fun",         short: "PUMP", launched: 2840, graduated: 312,  d1: 68.0, d7: 22.0, d30: 9.0,  pendingD30: false, status: "alive",  gradRate: 0.11, deadFast: 0.60, nTokens: 52,  peakLvl: 9.6, marketShare: 76.2, volume: 714.96e6, traders: 547.11e3, bonded: 89.0 },
  { id: "raydium",          name: "raydium",          short: "RAY",  launched: 412,  graduated: 198,  d1: 89.0, d7: 61.0, d30: 42.0, pendingD30: false, status: "alive",  gradRate: 0.48, deadFast: 0.18, nTokens: 26,  peakLvl: 10.6, marketShare: 11.0, volume: 98.4e6,  traders: 89.2e3,  bonded: 94.0 },
  { id: "orca",             name: "orca",             short: "ORCA", launched: 230,  graduated: 98,   d1: 83.0, d7: 54.0, d30: 35.0, pendingD30: false, status: "alive",  gradRate: 0.42, deadFast: 0.22, nTokens: 20,  peakLvl: 10.4, marketShare: 6.2,  volume: 44.1e6,  traders: 33.5e3,  bonded: 91.0 },
  { id: "meteora-damm-v2",  name: "meteora-damm-v2",  short: "MET",  launched: 168,  graduated: 61,   d1: 77.0, d7: 46.0, d30: 28.0, pendingD30: false, status: "alive",  gradRate: 0.36, deadFast: 0.28, nTokens: 16,  peakLvl: 10.2, marketShare: 4.5,  volume: 22.8e6,  traders: 18.7e3,  bonded: 87.0 },
  { id: "pumpswap",         name: "pumpswap",         short: "PS",   launched: 94,   graduated: 27,   d1: 71.0, d7: 38.0, d30: null, pendingD30: true,  status: "rugged", gradRate: 0.29, deadFast: 0.40, nTokens: 12,  peakLvl: 9.3, marketShare: 2.1,  volume: 12.3e6,  traders: 9.4e3,   bonded: 82.0 },
];

// deterministic period-over-period changes (seeded, stable across reloads)
const LAUNCHPADS = LAUNCHPAD_CONF.map((c, i) => ({
  id: c.id, name: c.name, short: c.short, rank: i + 1,
  launched: c.launched, graduated: c.graduated,
  d1: c.d1, d7: c.d7, d30: c.d30, pendingD30: !!c.pendingD30, status: c.status,
  marketShare: c.marketShare, volume: c.volume, traders: c.traders, bonded: c.bonded,
  shareChange: r1(between(-12, 12)),
  volumeChange: r1(between(-30, 200)),
  tradersChange: r1(between(-15, 15)),
  launchedChange: r1(between(-25, 60)),
  graduatedChange: r1(between(-20, 40)),
}));

const TOTAL_LAUNCHED = LAUNCHPADS.reduce((s, l) => s + l.launched, 0);
const TOTAL_GRADUATED = LAUNCHPADS.reduce((s, l) => s + l.graduated, 0);

/* ---- per-launchpad token generation (kept for drill-down pages) ---- */
function genTokens(lpId, conf){
  const toks = [];
  const spreadDays = 56;
  for (let i = 0; i < conf.nTokens; i++) {
    let graduated = r() < conf.gradRate;
    const deadFast = r() < conf.deadFast;
    let daysAlive, status;
    if (graduated) { daysAlive = between(18, 58); status = "alive"; }
    else if (deadFast) { daysAlive = between(0.05, 0.95); status = "dead"; }
    else { daysAlive = between(1, 40); status = r() < 0.5 ? "dead" : "alive"; }
    if (!graduated && status === "alive" && daysAlive > 30 && r() < 0.30) graduated = true;

    const peak = logn(conf.peakLvl, 1.0);
    const current = graduated
      ? peak * between(0.15, 0.90)
      : status === "dead"
        ? peak * between(0, 0.06)
        : peak * between(0.25, 0.95);
    const drawdown = ((current - peak) / peak) * 100;

    const launchedAt = new Date(now - between(0.5, spreadDays) * DAY).toISOString();
    const survivedD1 = daysAlive >= 1;
    const survivedD7 = daysAlive >= 7;
    const survivedD30 = daysAlive >= 30 || graduated;

    const neverTraded = r() < 0.06;
    const poolCount = neverTraded ? 0 : intBetween(1, 3);

    const measuredLiq = !neverTraded;
    const estimatedPrice = status === "dead" || r() < 0.4;

    toks.push({
      id: `tok-${lpId}-${i}`,
      address: address(),
      symbol: symbol(),
      launchpad: lpId,
      launched_at: launchedAt,
      first_pool: address(),
      pools: poolCount,
      peak_liquidity_usd: peak,
      current_liquidity_usd: current,
      drawdown_pct: drawdown,
      days_alive: daysAlive,
      status,            // "alive" | "dead"
      graduated,
      survived_d1: survivedD1,
      survived_d7: survivedD7,
      survived_d30: survivedD30,
      never_traded: neverTraded,
      measured: { liquidity: measuredLiq, price: !estimatedPrice, volume: !estimatedPrice },
      estimated: { liquidity: !measuredLiq, price: estimatedPrice, volume: estimatedPrice },
      sample_size: conf.nTokens,
    });
  }
  return toks;
}

const TOKENS = {};
LAUNCHPAD_CONF.forEach(c => { TOKENS[c.id] = genTokens(c.id, c); });

/* ---- cohorts by launch week ---------------------------------------- */
function genCohorts(conf){
  const weeks = [];
  const base = Math.floor((now - 56 * DAY) / (7 * DAY));
  for (let w = 0; w < 8; w++) {
    const weekStart = new Date((base + w) * 7 * DAY).toISOString();
    const label = `w${8 - w}`;
    const launched = Math.round(conf.launched / 8 * between(0.6, 1.5));
    const mature = w <= 5;
    const d30 = mature ? between(conf.d30 != null ? conf.d30 * 0.6 : conf.d7 * 0.6, conf.d30 != null ? conf.d30 * 1.4 : conf.d7 * 1.4) : null;
    weeks.push({
      week: label, week_start: weekStart, launched,
      d1: between(conf.d1 * 0.6, conf.d1 * 1.4),
      d7: between(conf.d7 * 0.6, conf.d7 * 1.4),
      d30, mature,
      graduated: Math.round(launched * conf.gradRate * between(0.7, 1.3)),
    });
  }
  return weeks;
}

const COHORTS = {};
LAUNCHPAD_CONF.forEach(c => { COHORTS[c.id] = genCohorts(c); });

/* ---- time-to-death distribution per launchpad ---------------------- */
function genTTD(conf){
  const deadFast = conf.deadFast;
  return [
    { label: "< 1h", pct: deadFast * between(0.25, 0.45), n: Math.round(conf.launched * deadFast * between(0.25, 0.45)) },
    { label: "< 6h", pct: deadFast * between(0.30, 0.50), n: Math.round(conf.launched * deadFast * between(0.30, 0.50)) },
    { label: "< 24h", pct: deadFast * between(0.15, 0.30), n: Math.round(conf.launched * deadFast * between(0.15, 0.30)) },
    { label: "< 7d", pct: deadFast * between(0.05, 0.15), n: Math.round(conf.launched * deadFast * between(0.05, 0.15)) },
    { label: "≥ 7d (alive)", pct: 100 - deadFast, n: Math.round(conf.launched * (1 - deadFast)) },
  ];
}

const TIME_TO_DEATH = {};
LAUNCHPAD_CONF.forEach(c => { TIME_TO_DEATH[c.id] = genTTD(c); });

/* ---- token series (price / volume / liquidity) --------------------- */
function genSeries(tok){
  const days = tok.graduated ? 42 : (tok.status === "dead" ? Math.ceil(tok.days_alive) : 30);
  const points = [];
  let liq = tok.peak_liquidity_usd;
  const decay = Math.pow(tok.current_liquidity_usd / Math.max(tok.peak_liquidity_usd, 1), 1 / days);
  let price = 0.0004 * between(0.5, 2);
  const peakHour = between(2, 48);

  for (let d = 0; d <= days; d++) {
    liq = tok.peak_liquidity_usd * Math.pow(decay, d) * between(0.85, 1.15);
    const vol = liq * between(0.02, 3.0) * (d === Math.round(peakHour / 24) ? 4 : 1);
    price = price * between(0.7, 1.4) * (d * 24 < peakHour ? 1.15 : 1);
    points.push({ t: d * 24, v: Math.max(liq, 0), price: Math.max(price, 0.000001), volume: vol });
  }
  points[points.length - 1].v = tok.current_liquidity_usd;
  points[points.length - 1].price = tok.current_liquidity_usd > 0 ? price : 0.000001;

  const events = [
    { t: 0, kind: "launch", label: "Pool created — launch" },
    { t: between(0.5, 3), kind: "trade", label: "First onchain trade" },
    { t: peakHour, kind: "peak", label: "Peak liquidity" },
  ];
  if (tok.graduated) events.push({ t: between(24, 120), kind: "graduate", label: "Graduated to open market" });
  if (tok.status === "dead") events.push({ t: tok.days_alive * 24, kind: "death", label: "Liquidity below $500 — dead" });
  else events.push({ t: days * 24, kind: "check", label: "Last check — still above $500" });
  events.sort((a, b) => a.t - b.t);

  return { price_series: points.map(p => ({ t: p.t, v: p.price })), volume_series: points.map(p => ({ t: p.t, v: p.volume })), liq_series: points, events };
}

const SERIES = {};
Object.keys(TOKENS).forEach(lpId => {
  SERIES[lpId] = {};
  TOKENS[lpId].forEach(tok => { SERIES[lpId][tok.id] = genSeries(tok); });
});

/* ---- early signals (trait → D30 survival) -------------------------- */
const EARLY_SIGNALS = [
  { trait: "Graduated within 24h", d30: 64.0, n: 412, vs: "non-graduates 8.0%", takeaway: "Graduation is the strongest D30 signal — graduated tokens hold liquidity ~8× longer." },
  { trait: "First-hour volume ≥ $10K", d30: 52.0, n: 890, vs: "low first-hour volume 11.0%", takeaway: "Strong first-hour volume predicts D30 survival across every launchpad." },
  { trait: "≥ 50 trades in first hour", d30: 47.0, n: 1120, vs: "fewer than 50 trades 16.0%", takeaway: "Early trade count separates speculators from round-trippers." },
  { trait: "Liquidity still ≥ peak × 0.5 at T+24h", d30: 71.0, n: 630, vs: "below half peak at T+24h 14.0%", takeaway: "Liquidity decay in the first day is the clearest death signal." },
];

/* ---- findings feed ------------------------------------------------- */
const TOTAL_TRACKED = TOTAL_LAUNCHED;
const ALIVE_D7 = Math.round(TOTAL_TRACKED * 0.30);
const ALIVE_D30 = Math.round(TOTAL_TRACKED * 0.16);
const MEDIAN_TTD = 42;

const FINDINGS = [
  {
    tag: "LAUNCHPAD OUTLIER", type: "compare",
    title: "pump.fun launches the most, retains the least",
    body: "pump.fun launched <b>2,840</b> tokens — 6.9× raydium — but only <b>9.0%</b> are alive at D30 versus <b>42.0%</b> on raydium.",
    number: "9.0%", comparison: "raydium 42.0% · 3.2× lower", sample: "n = 3,744 launched · 696 graduated",
  },
  {
    tag: "RECORD COHORT", type: "record",
    title: "raydium week-34 cohort is the strongest on record",
    body: "17 tokens launched in the week of 12 Aug; <b>73.0%</b> still alive at D30 — the highest D30 retention of any cohort in the sample.",
    number: "73.0%", comparison: "sample median D30 16.0%", sample: "n = 17 tokens",
  },
  {
    tag: "EARLY DEATH", type: "distribution",
    title: "Half of all deaths happen in the first 6 hours",
    body: "<b>54%</b> of dead tokens fall below the $500 liquidity threshold before T+6h; only 12% survive past day 7.",
    number: "54%", comparison: "< 6h share of all deaths", sample: "n = 2,112 dead tokens",
  },
  {
    tag: "GRADUATION SIGNAL", type: "signal",
    title: "Graduation within 24h is the strongest D30 predictor",
    body: "Tokens graduating within 24h survive to D30 at <b>64%</b> vs <b>8%</b> for non-graduates — a 56 point gap across all five launchpads.",
    number: "64%", comparison: "+56 pts vs non-graduates", sample: "n = 608 graduated tokens",
  },
  {
    tag: "MEDIAN TIME TO DEATH", type: "metric",
    title: "Median time to death is 42 hours",
    body: "Half of all dead tokens are below the liquidity threshold within 1.75 days of launch; pump.fun tokens die fastest (median 29h), raydium slowest (median 98h).",
    number: "42h", comparison: "pump.fun 29h · raydium 98h", sample: "n = 2,112 dead tokens",
  },
];

/* ---- aggregate market stats (Moby reference headline values) ------- */
const MARKET_STATS = [
  { label: "Volume", value: 714.96e6, unit: "30d volume", change: "+1010%", changeClass: "up", sample: "n = 3,744 tokens · estimated" },
  { label: "Coins Launched", value: 27.50e3, unit: "coins launched", change: "−4.7K", changeClass: "down", sample: "n = 3,744 tokens · estimated" },
  { label: "Traders", value: 547.11e3, unit: "active traders", change: "−2.11%", changeClass: "down", sample: "n = 3,744 tokens · estimated" },
  { label: "Coins Graduated Last 30 Days", value: 213, unit: "graduated", change: "−4", changeClass: "down", sample: "n = 696 graduated · estimated" },
];

/* ---- export surface ------------------------------------------------ */
window.TOMBSTONE_DATA = {
  SEED, now, DAY, LIQ_THRESHOLD,
  LAUNCHPADS, TOTAL_LAUNCHED, TOTAL_GRADUATED,
  TOKENS, COHORTS, TIME_TO_DEATH, SERIES,
  EARLY_SIGNALS, FINDINGS, MARKET_STATS, ALIVE_D7, ALIVE_D30, MEDIAN_TTD,
  LAUNCHPAD_CONF,
};
