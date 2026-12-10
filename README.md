# Solana Launchpad Survival Tracker

Survival analytics for Solana launchpads. It follows tokens from their first pool and measures whether they still hold real liquidity at **Day 1, 7, 14 and 30**, by launchpad, with token-level drill-down and auto-generated findings.

Built for the **CoinGecko × Superteam “Long Tail” hackathon**, Analytics track.

- **Live demo:** _add URL before submission_
- **Demo video (3 min max):** _add URL before submission_
- **Repository:** https://github.com/Freemandaily/Solana-Launchpad-Survival-Tracker

---

## The problem

Launch counts and graduation rates show how much a launchpad produces. They do not show what happens to the tokens afterward.

A token can graduate, trend, and still be untradeable a week later. This dashboard tracks what remains: liquidity at day 1, 7, 14 and 30, per launchpad, down to the individual token.

It is for analysts and writers comparing launchpads, launchpad teams checking whether their graduates stay liquid, and traders checking whether a pool is still worth touching.

The core question: after launch, how many tokens still have real liquidity, and which launchpads produce them?

## The insight

**Graduation is not survival.**

Snapshot from the live database (10 Dec 2026, $500 liquidity threshold, graduated tokens with a D30 measurement):

| Launchpad | Graduated | Still liquid at D30 |
|---|---:|---:|
| Pump Fun | 2,679 | **36.4%** (976 / 2,679) |
| Stonkfun | 2,614 | 19.5% (16 / 82) |
| Bags | 882 | 9.1% (4 / 44) |
| Letsbonk | 2,592 | 4.1% (54 / 1,322) |
| Moonshot | 170 | 4.7% (2 / 43) |
| Raydium Launchlab | 3,813 | **3.8%** (98 / 2,566) |
| Meteora DBC | 2,313 | 1.3% (18 / 1,362) |

Raydium Launchlab graduates the largest share of its launches, yet has one of the lowest D30 survival rates. Pump Fun graduates very few tokens, but its graduates are roughly **10× more likely** to still hold $500 at D30. The metric that matters is not graduation. It is liquidity that persists.

Default token ordering prioritises the **30-60 day cohort with real liquidity first**, then older survivors, then younger cohorts. Tokens with no live liquidity are excluded from the default list. Every column can be sorted; every filter and page is reflected in the URL.

## Screenshots

| Overview | Token drill-down |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Token](docs/screenshots/token.png) |

| Launchpad | Insight |
|---|---|
| ![Launchpad](docs/screenshots/launchpad.png) | ![Insight](docs/screenshots/insight.png) |

## Quickstart

### Prerequisites

- Docker + Docker Compose
- [uv](https://docs.astral.sh/uv/) (Python 3.11+ managed automatically)
- CoinGecko API key and Helius API key

### 1. Clone

```bash
git clone https://github.com/Freemandaily/Solana-Launchpad-Survival-Tracker.git
cd Solana-Launchpad-Survival-Tracker
```

### 2. Configure

```bash
cp .env.example .env
# edit .env: COINGECKO_API_KEY, HELIUS_API_KEY
```

`.env.example` contains every supported variable.

### 3. Start the stack

```bash
docker compose up -d --build
```

| Service | URL |
|---|---|
| Dashboard | http://localhost:3000 |
| API | http://localhost:8000 |
| Health | http://localhost:8000/api/health |

The database starts empty; the next step fills it.

### 4. Run the extraction

Run everything from the repo root with `uv`:

```bash
uv sync

# smoke test
uv run python extract.py gecko --list
uv run python extract.py gecko --launchpad pump.fun --days 2

# fuller run
uv run python extract.py gecko --all --days 30
```

The extractor creates the `extract` schema and tables, writes checkpoints, and the running API serves them immediately. 


**Without `uv`**, use Python 3.11+ and pip:

```bash
cd backend/src
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd ../..
python extract.py gecko --list
```

### 5. Open the dashboard

http://localhost:3000. The **SAMPLE** chip disappears once the API has data.

### Using a hosted backend

The repo does not store a backend URL. It is read from `BACKEND_URL`, which defaults to `http://localhost:8000` (the local backend port) in `.env.example`.

For a static-hosted frontend, set `BACKEND_URL` in the host's dashboard and generate the runtime config during the build:

```bash
BACKEND_URL=https://your-backend.onrender.com ./frontend/build-config.sh
```

On Render, use this as the static site's build command. The script writes `frontend/js/config.js`:

```js
window.SURVIVAL_API_BASE = "https://your-backend.onrender.com";
```

Rules:

- Use the origin only: no trailing slash and no `/api` suffix.
- Keep `BACKEND_URL` empty if nginx serves the frontend; `/api/` is proxied.
- The API has CORS enabled, so the frontend can call it from another domain.
- Cloned copies keep the empty default, so they never call your backend.

Every API request, including export downloads, uses this value.


## How CoinGecko API is used

CoinGecko is the **core data source**.

| CoinGecko endpoint | Used for |
|---|---|
| `/onchain/pools/megafilter` | Discover Solana pools by DEX and pool-creation time |
| `/onchain/networks/solana/pools/multi/{addresses}` | Pool state, reserves and token mappings |
| `/onchain/networks/solana/tokens/multi/{addresses}` | Token metadata, symbols and logos |
| `/coins/{id}/market_chart/range` | Historical USD prices for quote assets (SOL, USDC, JUP) |
| `/simple/price` | Current quote-asset USD prices |
| `/onchain/networks/solana/pools/{pool}/ohlcv/{timeframe}` | On-demand price/volume candles for the token chart |

How it is applied:

- **Discovery** walks the Solana megafilter and maps pools to launchpads.
- **Pricing** converts native quote reserves to USD using the quote asset price at that timestamp.
- **Checkpoints** store measured liquidity at D1/D7/D14/D30; nothing is interpolated into a measured field.
- **Charts** fetch pool OHLCV on demand instead of storing candles.
- **Caching** keeps API usage bounded: frontend list caching plus a small OHLCV cache.

Attribution is shown on every data view:

```text
Data: CoinGecko API, Solana onchain pools (network: solana)
```

## How Solana is used

The tracker is built on Solana onchain data:

- **Launchpad programs and pools.** Tokens are tracked by their first Solana pool and mapped to launchpad/program IDs (Pump.fun, PumpSwap, Raydium Launchlab, Letsbonk, Meteora DBC, Stonkfun, Bags, Moonshot).
- **Native reserves.** Liquidity is read from pool vaults in the quote asset (WSOL, USDC, JUP). Reserves are never silently converted into SOL.
- **Helius checkpoint sampling.** Helius RPC `getTokenAccountsByOwner` is used only to read onchain vault balances at the D1/D7/D14/D30 checkpoints. Market discovery and pricing remain CoinGecko-driven.
- **Solana network ID.** All CoinGecko onchain calls use `network: solana`.

No wallet connection is required to use the dashboard.

## Methodology

- **Launch:** creation time of the token's first pool.
- **Survival at day N:** the token's best pool holds at least **$500** of liquidity at that checkpoint.
- **Mature cohort:** every token in the cohort has reached day N. Pending checkpoints are shown as *pending*, never scored.
- **Measured vs estimated:** measured values come from API responses at that point in time; estimated values are explicitly labelled as derived. Missing data is shown as missing, not zero.
- **Liquidity invariant:** `liquidity_usd = quote_reserve × quote_price`, doubled for the pool stage. The quote asset is preserved.
- **Default list:** requires a matching checkpoint above the threshold **and** live liquidity above zero.

## Architecture

```text
CoinGecko API ──► gecko_works extraction ──┐
                                           ├──► Postgres (extract schema) ──► FastAPI /api ──► nginx ──► browser
Helius RPC ─────► checkpoint sampler ──────┘
```


## API

| Endpoint | Description |
|---|---|
| `GET /api/health` | service status, row counts, as-of timestamp |
| `GET /api/overview` | market totals, launchpad survival table, history |
| `GET /api/launchpads` | launchpad list |
| `GET /api/tokens` | token list (filter, sort, paginate) |
| `GET /api/token/{address}` | token detail and checkpoints |
| `GET /api/token/{address}/ohlcv` | on-demand pool candles |
| `GET /api/cohorts` | retention by launch week |
| `GET /api/insight` | liquidity-survival comparison |
| `GET /api/methodology` | definitions and thresholds |
| `GET /api/export/manifest` | export catalogue |



## Data quality

- Current snapshot: **170,964 tokens discovered**, **51,565 series points**, **7 launchpads**, as of **2026-12-10**.
- Every checkpoint reports `survived / measured`, plus `pending` and `missing`.
- Tokens without a measured checkpoint stay pending; they are never counted as dead or alive.
- Non-SOL quote reserves keep their native label (JUP reserve, USDC reserve, SOL reserve).
- Launchpad attribution is best-effort from pool program IDs.

## Limitations

- Extraction is rate-limited by upstream APIs; a fresh database takes time to populate.
- Historical checkpoints depend on vault balances that are still readable; missing points are labelled.
- Launchpad attribution is inferred from pool program IDs and may improve over time.

## Hackathon submission

**Track:** Long Tail, Analytics, Data & Media with CoinGecko Data.

Built during the hackathon window: the repository starts on 3 Dec 2026 and all features described here were implemented for this submission.

- CoinGecko API data is core to discovery, pricing and market state.
- Solana onchain pools and vault reserves drive every checkpoint.
- The README includes setup, `.env.example`, CoinGecko/Solana sections and screenshots.
- CoinGecko attribution appears on every data view.
- No API keys are committed.

## Attribution

Data: **CoinGecko API**, Solana onchain pools (network: `solana`). See the [CoinGecko attribution guide](https://brand.coingecko.com/resources/attribution-guide).
