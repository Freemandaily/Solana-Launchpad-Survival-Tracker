# Frontend — Tombstone (Solana Launchpad Survival Study)

Vanilla HTML + CSS + JS single-page app (zero build, zero dependencies) for the
CoinGecko API x Superteam "Long Tail" hackathon, Analytics track. Rebuilt to
match the Moby Screener "State of the Trenches" layout — market statistics
header row, league table with rank badges, color-coded period changes — while
keeping Tombstone's survival metrics (D1 / D7 / D30) per tombstone.md.

## Layout (matches Moby Screener visual)

1. **Header:** product name (Tombstone — Launchpad Survival Study), period
   selector (7d / 30d / 60d), SAMPLE / SYNCING / LIVE chip, Connect Wallet.
2. **Left sidebar navigation:** Search, Moby Screener, Whale Watch, Portfolio,
   CDAs, Predictions, Trenches > KLOS, Refer & Earn; Connect Wallet button at
   the bottom.
3. **Market statistics row (4 stat cards):**
   - Volume — $714.96M (+1010%)
   - Coins Launched — 27.50K (−4.7K)
   - Traders — 547.11K (−2.11%)
   - Coins Graduated Last 30 Days — 213 (−4)
4. **League table (main panel):** Rank | Launchpad (logo + bold name) | Market
   Share | Volume | Active Traders | Launched | Graduated | Bonded % | D1
   Survival | D7 Survival | D30 Survival | Status.
   - Rank badges (#1 amber, #2/#3 white)
   - Market share / volume / traders / launched / graduated with signed,
     color-coded period changes (green up / red down, real − sign, explicit +)
   - Tombstone additions: D1 / D7 / D30 survival % columns colored by level
   - Status dot: green alive / red rugged
   - Pending cohorts shown as "pending", never scored
5. **Footer:** CoinGecko attribution on every data view.

## File structure

```
frontend/
├── index.html        # SPA shell — header, sidebar, market stats row, league table
├── css/
│   └── style.css     # Moby-style dark terminal tokens + layout
├── js/
│   ├── fmt.js        # Number formatting (mono, tabular-nums, K/M/B/T, real −)
│   ├── data.js       # Deterministic seeded mock data — 5 launchpads
│   └── app.js        # Rendering, sorting, color-coded changes, SYNCING state
├── js/pages/         # Untouched drill-down pages (C7–C9) — not loaded by index.html
├── Dockerfile
└── nginx.conf
```

## How to run

Open `index.html` directly in a browser, or serve it:

```bash
cd /home/freeman/gecko-hackathon/frontend
python3 -m http.server 8000
# http://localhost:8000
```

No backend is required: deterministic mock data is embedded in `js/data.js`,
the `SAMPLE` chip shows on every data view, and all numbers are labeled
sample/estimated. When the Python backend is running on the same origin, the
app consumes `/api/overview` automatically (contract defined in comments in
`js/app.js`); the `SYNCING` chip shows while probing and the `SAMPLE` chip
disconnects once live data arrives.

## Mock data

`js/data.js` is a seeded (deterministic) mock of Solana launchpad activity for
five launchpads: **pump.fun, raydium, orca, meteora-damm-v2, pumpswap** —
3,744 launched tokens, 696 graduated. Because it is seeded, the numbers you see
are reproducible: reload the page and the same values appear.

League table fields per launchpad: market share, volume, active traders,
launched, graduated, bonded %, D1 / D7 / D30 survival %, status, and
deterministic period-over-period changes. pumpswap carries a `pendingD30`
flag so its D30 cell renders "pending" (never scored).

## Design rules (frontend.md / tombstone.md)

- Dark theme: `#0B0D0E` background, `#101315` panels
- Monospace numbers with `tabular-nums`, right-aligned
- Amber accent `#E8B33C`, green `#4FB477`, red `#E0564E` — change only,
  always with a sign (`+12.4%`, `−6.5%`, real minus `−`)
- Border-radius 0, no shadows, no glassmorphism
- Hairline grid lines `#1E2429` / `#2A3238`
- `SAMPLE` chip on mock/unbacked data views; `SYNCING` while probing `/api/`
- CoinGecko attribution on every view showing its data
- Responsive: league table collapses to cards on mobile

## CoinGecko attribution

Present on every data view:

```
Data: CoinGecko API — Solana onchain pools (network: solana)
```

plus the full attribution in the page footer, following the CoinGecko
attribution guide.

## Syntax check

All JavaScript is plain ES modules-free scripts; verify with:

```bash
node --check frontend/js/fmt.js
node --check frontend/js/data.js
node --check frontend/js/app.js
```

## Backend contract (to be wired)

Defined in comments in `frontend/js/app.js`: `GET /api/overview?period=7|30|60`
returns market stats + launchpad league table. Keys (`COINGECKO_API_KEY`) live
in environment variables only — never in the frontend.
