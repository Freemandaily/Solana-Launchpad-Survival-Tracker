# Tombstone Backend — Solana Launchpad Survival Tracker

Tracks every Solana token launched on launchpads (pump.fun, PumpSwap, Raydium,
Orca, Meteora DAMM v2, …) and reports, **by launchpad**, the % of tokens still
holding real liquidity after **1, 7 and 30 days** — plus auto-written findings
that explain what separates survivors from the dead.

Built for the CoinGecko API x Superteam "Long Tail" hackathon (Analytics track).
**CoinGecko Pro is the core onchain data source; Solana (via Helius) is the
fallback/verification layer.**

## Project file structure

```
backend/src/
├── .env.example             # copy to .env and fill in your own keys (never commit real keys)
├── .gitignore
├── requirements.txt         # fastapi, uvicorn, sqlalchemy, psycopg2-binary, requests, python-dotenv
├── README.md
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app + API routes + pipeline CLI
│   ├── server.py            # uvicorn entry point
│   ├── config.py            # env loading + validation + constants
│   ├── database.py          # SQLAlchemy engine / session / Base / create_all
│   ├── models.py            # Token, Pool, LiquiditySnapshot, Cohort, Finding
│   ├── db.py                # query helpers (upsert, snapshots, survival, stats, cohorts, findings)
│   ├── coingecko_client.py  # dexes, megafilter, pool details, liquidity_events, ohlcv, SOL price
│   ├── helius_client.py     # getTransactionsForAddress, lamports→SOL→USD, reserve reconstruction
│   ├── discover.py          # megafilter paging, token→pool map, upsert dedupe
│   ├── track.py             # T+1d/T+7d/T+30d reconstruction
│   ├── survival.py          # survived_1d/7d/30d flags + alive definition + measured vs estimated
│   ├── backfill.py          # pools created 31-60d ago (current reserve as day-30 proxy)
│   └── findings.py          # rule-based detectors (I1-I3)
├── migrations/
│   └── 001_initial_schema.sql   # Token, Pool, LiquiditySnapshot, Cohort, Finding
└── survival.db              # SQLite created automatically for local dev (gitignored)
```

## Setup

```bash
cd backend/src

# 1. Create a virtual environment (recommended)
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. From the REPO ROOT, copy the env template and fill in YOUR keys
#    (never commit real keys). Backend, API and extraction all read this
#    single <repo>/.env file.
cp .env.example .env
# edit .env: COINGECKO_API_KEY, HELIUS_API_KEY, DATABASE_URL
#   (DATABASE_URL can be `sqlite:///./survival.db` for local dev)

# 4. Create the database schema
#    PostgreSQL/Supabase:
#      psql "$DATABASE_URL" -f migrations/001_initial_schema.sql
#    SQLite (default): tables are created automatically by SQLAlchemy on first run.

# 5. Run the pipeline (discover -> track -> survival)
python -m app.main pipeline

# 6. Start the API server
python -m app.server        # → http://localhost:8000
```

### Required environment variables

| Variable | Example | Notes |
|---|---|---|
| `COINGECKO_API_KEY` | `CG-...` | CoinGecko Pro key (core data source) — **required** |
| `HELIUS_API_KEY` | `2b92...` | Helius key (Solana fallback tracking) — **required** |
| `COINGECKO_BASE_URL` | `https://pro-api.coingecko.com/api/v3` | |
| `HELIUS_BASE_URL` | `https://api.helius.xyz/v0` | |
| `DATABASE_URL` | `sqlite:///./survival.db` | Postgres/Supabase connection string, or SQLite for local dev |
| `LIQUIDITY_THRESHOLD_USD` | `500` | Min USD liquidity to count as "survived" |
| `VOLUME_THRESHOLD_USD` | `100` | Min 24h volume to count as "survived" |
| `TX_COUNT_THRESHOLD` | `5` | Min 24h tx count to count as "survived" |
| `DISCOVER_HOURS_BACK` | `48` | Discovery window (pools created in last N hours) |
| `BACKFILL_DAYS_MIN` | `31` | Backfill window start (days ago) |
| `BACKFILL_DAYS_MAX` | `60` | Backfill window end (days ago) |
| `REQUEST_DELAY_SECONDS` | `0.3` | Delay between API calls (rate-limit pacing) |
| `GRADUATION_RESERVE_USD` | `50000` | Reserve above which a token counts as graduated |

See `.env.example` for a complete template with placeholder values. **Do not
commit real API keys.** `.env` is gitignored; `.env.example` holds placeholders
only.

## API routes

| Endpoint | Description |
|---|---|
| `GET /api/health` | status, pool/token/launchpad counts, sources, last synced |
| `GET /api/launchpads` | Survival matrix (C1): D1/D7/D30 alive %, token counts, pending, grade |
| `GET /api/survival-matrix` | Alias for `/api/launchpads` |
| `GET /api/pools/{address}` | Pool detail + liquidity timeline |
| `GET /api/cohorts` | Cohort retention curves (C2): launchpad, launch week, survival curve |
| `GET /api/tokens` | Token explorer (C8): sortable, searchable, filterable, paginated |
| `GET /api/token/{address}` | Token drill-down (C4/C9): all pools, charts data, alive/dead verdict |
| `GET /api/findings` | Auto-written findings feed (I1) |
| `GET /api/methodology` | Definitions, thresholds, sample sizes, measured vs estimated |

## How to run the pipeline

```bash
# Full pipeline: discover new pools -> track liquidity -> compute survival (+ tokens/cohorts)
python -m app.main pipeline

# Individual steps:
python -m app.main discover    # discover pools created in the last 48h
python -m app.main track       # reconstruct T+1d/T+7d/T+30d liquidity
python -m app.main survival    # recompute survival flags (pool + token + cohort)
python -m app.main backfill    # backfill pools created 31-60 days ago (day-30 proxy)
python -m app.main findings    # run rule-based findings detectors (I1-I3)
python -m app.main recompute   # recompute survival/tokens/cohorts from stored data
```

Typical cadence during the hackathon:
1. `python -m app.main discover` — daily, to catch freshly launched pools.
2. `python -m app.main track` — pull liquidity events/txns and reconstruct reserves.
3. `python -m app.main survival` — finalize survival flags and roll up to tokens/cohorts.
4. `python -m app.main backfill` — once, to populate 31–60 day old pools with a day-30 proxy.
5. `python -m app.main findings` — regenerate the auto-written findings feed.

Then `python -m app.server` to serve the API.

## Survival model (key definitions)

- **Launch** = creation time of the token's first pool.
- **Tracking unit = token**, mapped to all of its pools. A graduated token
  (e.g. pump.fun → Raydium migration) is **not** counted as dead.
- **Alive at day N** = the token's best pool meets minimum liquidity, 24h
  volume and 24h transaction count at day N. Thresholds are tunable
  (`LIQUIDITY_THRESHOLD_USD`, `VOLUME_THRESHOLD_USD`, `TX_COUNT_THRESHOLD`).
- **Mature cohort** = every token in the cohort has reached day N. Only mature
  cohorts are scored; younger cohorts show as `pending`, never scored.
- **Checkpoints**: D1, D7 and D30 (all three).
- **Measured** = value read directly from CoinGecko at that point in time.
- **Estimated** = value derived from OHLCV / price behavior where no direct
  history exists (Helius reconstruction or current-reserve proxy). Every
  number in the API carries a `*_source` label (`measured` or `estimated`).

## How the CoinGecko API is used

| Endpoint | Purpose |
|---|---|
| `GET /onchain/networks/solana/dexes` | 50 Solana launchpads/dexes (ids + names). Maps `relationships.dex.id` → human-readable launchpad name. |
| `GET /onchain/pools/megafilter?networks=solana&sort=pool_created_at_desc&include=dex&page=N` | Core discovery. Pages newest pools; extracts pool address, created_at, reserve_in_usd, base/quote token prices, 24h volume/tx, and the dex id. |
| `GET /onchain/networks/solana/pools/{address}/liquidity_events` | Add/remove liquidity events. Used to reconstruct reserve at T+1d/T+7d/T+30d. Confirmed working for PumpSwap + Meteora DAMM v2; pump-fun and others fall back to Helius. |
| `GET /onchain/networks/solana/pools/{address}/ohlcv/hour` | OHLCV candles. Used for 24h trading volume at each checkpoint. |
| `GET /onchain/networks/solana/pools/{address}` | Pool details / current `reserve_in_usd`. Used by backfill as the day-30 proxy. |
| `GET /simple/price?ids=solana&vs_currencies=usd` | SOL/USD price. Converts Helius lamport balance changes into USD. |

All CoinGecko requests include the `x-cg-pro-api-key` header and are paced with
`REQUEST_DELAY_SECONDS` to respect rate limits.

## How Solana is used

- **CoinGecko onchain API** is the primary Solana data source
  (`networks=solana` pools, dexes, liquidity events, OHLCV).
- **Helius** (`GET /v0/addresses/{address}/transactions?api-key=...&limit=100`)
  is the fallback layer for launchpads not covered by CoinGecko
  liquidity_events. It parses each transaction's
  `accountData[*].nativeBalanceChange` (signed lamports) scoped to the pool
  address, converts lamports → SOL → USD using the CoinGecko SOL price, and
  reconstructs the reserve curve. Token transfers are inspected but SOL-native
  flow is the reconstruction basis.

## How to run the server

```bash
python -m app.server     # uvicorn on http://localhost:8000
```

Or with Docker:

```bash
cd backend               # (Dockerfile + docker-compose.yml live here)
docker compose up --build
```

## Assumptions & gaps

- Discovery ≈ initial reserve: `reserve_in_usd` from the megafilter is treated
  as `initial_reserve_usd` for pools discovered within 48h of launch.
- CoinGecko liquidity_events coverage is confirmed for PumpSwap + Meteora DAMM
  v2 only. pump-fun is attempted, then Helius is used.
- Helius reconstruction is SOL-native only; it sums `nativeBalanceChange` on
  the pool account. Results for non-CG-events launchpads are approximate and
  labelled estimated.
- Backfill uses the current reserve as a day-30 proxy (liquidity assumed not
  to have hit zero between day 30 and now).
- Primary target is PostgreSQL (Supabase). SQLite works for local dev via
  SQLAlchemy `create_all()`.
- Rate limits are paced with `REQUEST_DELAY_SECONDS`; add exponential backoff
  for production.
- Real API keys are never committed: `.env` is gitignored, `.env.example`
  contains placeholders only.

## Hackathon reminders

- Claim Analyst key by **Dec 12, 2026**.
- Hackathon deadline: **Dec 22, 2026**.
- No real API keys in the repo; no fabricated results; CoinGecko attribution
  on every view that shows its data.
