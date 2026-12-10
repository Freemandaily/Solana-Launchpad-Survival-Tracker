/* router.js — hash routing for Tombstone.
 *
 * Routes (shareable URLs, every page linkable):
 *   #/                              overview
 *   #/launchpad/:id                 launchpad detail (C7)
 *   #/tokens/:id                    token list inside a launchpad (C8)
 *   #/token/:address                token drill-down (C9)
 *   #/why-tokens-die                early signals / time to death / funnel
 *   #/cohorts                       retention by launch week
 *   #/methodology                   definitions, thresholds, data quality
 *
 * Query params survive in the hash, e.g. #/tokens/pump-fun?alive=1&sort=peak&dir=desc&page=2
 * so any filtered/sorted view can be copied and pasted.
 */

"use strict";

function parseHash(hash){
  hash = hash || location.hash || "#/";
  const [path, q = ""] = hash.split("?");
  const params = {};
  q.split("&").forEach(p => {
    const [k, v] = p.split("=");
    if (k) params[decodeURIComponent(k)] = v !== undefined ? decodeURIComponent(v) : "";
  });
  return { path, params };
}

function buildHash(path, params){
  let h = "#" + path;
  const qs = Object.entries(params)
    .filter(([, v]) => v !== "" && v != null)
    .map(([k, v]) => encodeURIComponent(k) + "=" + encodeURIComponent(v))
    .join("&");
  if (qs) h += "?" + qs;
  return h;
}

function navigate(hash, { replace = false } = {}){
  const target = hash.charAt(0) === "#" ? hash : "#" + hash;
  if (replace) history.replaceState(null, "", target);
  else history.pushState(null, "", target);
  window.dispatchEvent(new HashChangeEvent("hashchange", { newURL: target, oldURL: location.href.split("#")[0] + (location.hash || "#/") }));
}

/* route registry: path pattern (":id" segments) → handler(ctx) */
const routes = [];
function route(pattern, handler){
  routes.push({ pattern, re: new RegExp("^" + pattern.replace(/:([^/]+)/g, "([^/]+)") + "$"), handler });
}

function match(path){
  for (const r of routes) {
    const m = path.match(r.re);
    if (m) return { handler: r.handler, params: m.slice(1) };
  }
  return null;
}

window.TOMBSTONE_ROUTER = { routes, route, match, parseHash, buildHash, navigate };
