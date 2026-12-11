# gecko_works

CoinGecko-core extraction pipeline. Discovery and market data come from
CoinGecko; Helius is used only to sample on-chain reserves at D1/D7/D14/D30
(the same checkpoint method as `../helius_backfill/extract.py`).

## What it does

1. **Discover** launchpad pools created in the configured window (default 30
   days, can go beyond via `--days` or `GECKO_WINDOW_DAYS`) via the Megafilter
   (`networks=solana`, per-DEX, `pool_created_hour_max=days*24`).
2. **Store** pool + token rows and a current snapshot (`pools`, `snapshots`).
3. **Checkpoints** via Helius: locate each token's creation tx with the protocol
   adapters, then sample reserves at the survival checkpoints
   (D1/D7/D14/D30) (`tokens`, `series`).

OHLCV is **not** stored here. The dashboard fetches a token's pool OHLCV from
CoinGecko per token, on demand, when the token page is opened.

All data is written to the `extract` Postgres schema by default, so the
dashboard reads it without changes. Set `GECKO_SCHEMA=gecko` (or
`--schema gecko`) to keep results isolated in a dedicated schema instead.

## Run

From the **repository root** (recommended):

```bash
python extract.py gecko --list
python extract.py gecko --all --days 30
python extract.py gecko --launchpad pump.fun --days 30
python extract.py gecko --all --discover-only
python extract.py gecko --all --skip-checkpoints
```

Or from `backend/src`:

```bash
python -m extraction.gecko_works --list
python -m extraction.gecko_works --all --days 30
```

Useful flags: `--days N` (window/tracking length; >30 supported, default max 365),
`--pools N` / `--total-pools N` (overall number of pools to
extract per launchpad, oldest-first; discovery stops when reached, then
checkpoints run), `--pools-per-day N` (cap pools **per day bucket**),
`--series-per-day N` (cap tokens sampled for D1/D7/D14/D30 **per day**),
`--limit N` (total sample cap per launchpad), `--workers N`, `--schema NAME`,
`--rediscover`, `--fresh-run`, `--launchpads-file FILE`. `--pool` is an alias
for `--pools`, `--max-pools` for the same total cap, and `--samples-per-day`
for `--series-per-day`.

Example — extract up to 100 pools overall, 20 max per day, then sample 5/day:

```bash
python -m extraction.gecko_works --launchpad pump.fun --days 30 \
  --pools-per-day 20 --total-pools 100 --series-per-day 5
```

Beyond 30 days: just pass a larger `--days` (default max 365). Older tokens
are discovered and their first 30 days are still sampled at D1/D7/D14/D30:

```bash
# 60-day discovery window; still only D1/D7/D14/D30 per token
python -m extraction.gecko_works --launchpad pump.fun --days 60 --total-pools 60
```

Checkpoints are fixed to D1/D7/D14/D30. `GECKO_CHECKPOINTS` remains available
as an escape hatch, but it is not needed for the dashboard.

## Token metadata

`token_meta` is a separate, idempotent backfill of token name/symbol/image from
CoinGecko (`/onchain/networks/solana/tokens/multi`, 30 mints per call). Mirrors
`../helius_backfill/metadata.py`.

```bash
# no launchpad needed: scans every token mint already in the configured schema
python -m extraction.gecko_works --metadata

# metadata for a specific launchpad
python -m extraction.gecko_works --launchpad pump.fun --metadata

# discovery/checkpoints, then metadata for each launchpad
python -m extraction.gecko_works --launchpad pump.fun --with-metadata

# inspect / retry
python -m extraction.gecko_works --metadata --dry-run
python -m extraction.gecko_works --metadata --list-missing
python -m extraction.gecko_works --metadata --retry-missing
```

Without `--launchpad` / `--all`, `--metadata` does not need the registry: it
takes every distinct `(launchpad, mint)` from `gecko.series`, fetches metadata
per token mint, and skips mints that already have a `token_meta` row. It logs
scope, token totals, already-done counts, each batch, and each token's result.

Metadata flags: `--metadata`, `--with-metadata`, `--retry-missing`,
`--list-missing`, `--dry-run`, `--batch-size N` (max 30), `--metadata-delay S`,
`--metadata-limit N`. The standalone module also works:

```bash
python -m extraction.gecko_works.metadata --limit 60
```

Every attempted mint gets a row (unknown tokens stored with `matched=false`), so
reruns do not refetch them. `--retry-missing` re-attempts rows whose `name` is
still NULL.

## Customising launchpads

Edit `launchpads.json` next to this file (or point `GECKO_LAUNCHPADS_FILE` at
one). Entries merge over the built-ins by `name`:

```json
[
  {"name": "pump.fun", "dex": "pump-fun", "protocol": "pump", "enabled": true},
  {"name": "stonkfun", "dex": "stonkfun", "protocol": "launchlab", "enabled": true},
  {"name": "bags", "dex": "bags-fm", "protocol": "dbc", "enabled": true},
  {"name": "moonshot", "dex": "moonshot", "protocol": "dbc", "enabled": true},
  {"name": "moonit", "dex": "moonit", "protocol": "moonit", "enabled": true}
]
```

`protocol` must match a Helius adapter (`pump`, `launchlab`, `dbc`, `moonit`).
Entries without an adapter are discovery-only.

## Env

`COINGECKO_API_KEY`, `HELIUS_API_KEY`, `DATABASE_URL` (loaded from
`backend/src/.env` or `backend/src/app/.env`). Optional: `GECKO_SCHEMA`,
`GECKO_NETWORK`, `GECKO_LAUNCHPADS_FILE`, `GECKO_WINDOW_DAYS`,
`GECKO_MAX_WINDOW_DAYS` (default 365), `GECKO_TRACK_DAYS`, `GECKO_CHECKPOINTS`
(comma list; default `1d,7d,14d,30d`), `GECKO_PROGRESS_TABLE`.

To use the isolated `gecko` schema instead, set `GECKO_SCHEMA=gecko` or pass
`--schema gecko`. The default `extract` schema uses
`extract.gecko_discovery_progress` for the pipeline's own progress because
`extract.discovery_progress` has a different shape (override the name with
`GECKO_PROGRESS_TABLE`).

## Field semantics

- `sol_reserve` — quote-side reserve in its **native quote asset** (SOL, USDC,
  JUP, ...) at the checkpoint. The UI labels it with the quote symbol, e.g.
  `JUP reserve`. For pump curves it is the curve lamports minus rent.
- `quote_reserve` — same raw quote-asset vault balance (mirror of `sol_reserve`
  kept for clarity).
- `token_reserve` — base-token reserve at the checkpoint. For pump tokens it is
  read from the curve's Token-2022 account (the RPC omits those balances when a
  tx is fetched via the curve address alone).
- `sol_usd` — historical **quote-asset** USD price at the checkpoint
  (CoinGecko), e.g. JUP/USD for a JUP-quoted token.
- `sol_price_usd` — historical SOL/USD at the checkpoint (reference only).
- `liquidity_usd` — always `quote_reserve * sol_usd` (the quote price), `2x` for
  pool stage, matching `helius_backfill/extract.py`.
- `quality` — `measured` when a USD price exists, otherwise `unsupported`.

## Tables (default schema `extract`)

`runs`, `discovery_progress` (or `gecko_discovery_progress` in `extract`),
`pools`, `tokens`, `series`, `snapshots`, `token_meta`. `tokens` and `series`
mirror `extract.py` so the dashboard can read them the same way. `token_meta` is
keyed by `(launchpad, mint)` and holds `name`, `symbol`, `image_url`, `matched`,
`source`, `updated_at`. There is no `ohlcv` table by design.
