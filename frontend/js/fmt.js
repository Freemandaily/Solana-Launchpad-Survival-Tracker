/* fmt.js — data formatting helpers per frontend.md §7
   Central place for every number rendered by the dashboard.
   Tabular numerals, real minus sign, K/M/B/T above K.
*/

"use strict";

const MINUS = "\u2212"; // real minus sign (U+2212), used consistently
const K = 1e3, M = 1e6, B = 1e9, T = 1e12;

/* Money: K/M/B/T, 1 decimal above K, plain integer below.
   {sign: true} adds explicit + / − for deltas. */
function fmtUSD(v, { sign = false } = {}){
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const abs = Math.abs(n);
  let unit = "", div = 1;
  if (abs >= T){ unit = "T"; div = T; }
  else if (abs >= B){ unit = "B"; div = B; }
  else if (abs >= M){ unit = "M"; div = M; }
  else if (abs >= K){ unit = "K"; div = K; }
  const scaled = abs / div;
  const text = abs >= K ? scaled.toFixed(1) : Math.trunc(scaled).toString();
  const prefix = n < 0 ? MINUS : (sign && n > 0 ? "+" : "");
  return `${prefix}${text}${unit}`;
}

/* Signed money with explicit sign for deltas. */
function sgn(v){
  return fmtUSD(v, { sign: true });
}

/* Share / percent: 1 decimal + %, colored by caller via --up / --down. */
function fmtPct(v, { sign = false } = {}){
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const text = Math.abs(n).toFixed(1);
  const prefix = n < 0 ? MINUS : (sign && n > 0 ? "+" : "");
  return `${prefix}${text}%`;
}

/* Basis points deviation, 1 decimal, signed. */
function bps(v){
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const text = Math.abs(n).toFixed(1);
  const prefix = n < 0 ? MINUS : (n > 0 ? "+" : "");
  return `${prefix}${text}`;
}

/* Price: 4 decimals (6 for sub-$0.99 outliers handled by caller). */
function fmtPrice(v){
  if (v == null || !Number.isFinite(Number(v))) return "—";
  return Number(v).toFixed(4);
}

/* Time: YYYY-MM-DD (UTC), HH:MM for feeds, UTC stamps. */
function fmtDate(iso){
  if (!iso) return "—";
  return new Date(iso).toISOString().slice(0, 10);
}
function fmtHM(iso){
  if (!iso) return "—";
  return new Date(iso).toISOString().slice(11, 16);
}
function fmtUTC(iso){
  if (!iso) return "—";
  return new Date(iso).toISOString().replace("T", " ").replace("Z", " UTC");
}

/* Human-readable age, e.g. "3h ago", "2d ago". Used for freshness. */
function fmtAge(iso){
  if (!iso) return "—";
  const ms = Date.now() - new Date(iso).getTime();
  if (ms < 0) return "just now";
  const sec = Math.floor(ms / 1000);
  if (sec < 60) return "just now";
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ago`;
  return `${Math.floor(hr / 24)}d ago`;
}

/* Address truncation for onchain display. */
function truncAddr(a, { head = 6, tail = 4 } = {}){
  if (!a) return "—";
  return `${a.slice(0, head)}…${a.slice(-tail)}`;
}
