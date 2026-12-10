-- ========================================================================
-- Tombstone — Solana Launchpad Survival Tracker — Database Schema
-- PostgreSQL / Supabase. Run: psql "$DATABASE_URL" -f migrations/001_initial_schema.sql
-- For SQLite local dev, SQLAlchemy create_all() (backend/src/app/database.py)
-- creates these tables automatically on first run.
-- ========================================================================

-- ------------------------------------------------------------------------
-- Table: tokens
-- Tracking unit = token, mapped to all of its pools. A graduated token is
-- not counted as dead.
-- ------------------------------------------------------------------------
create table if not exists tokens (
  id serial primary key,

  token_address text not null unique,
  name text,
  symbol text,

  launchpad text not null,                 -- origin launchpad / dex id
  launch_time timestamptz not null,
  first_pool_address text,
  all_pool_addresses jsonb not null default '[]'::jsonb,  -- list[str]

  graduated boolean not null default false,

  survived_1d boolean,
  survived_7d boolean,
  survived_30d boolean,
  survival_1d_source text,                 -- measured | estimated
  survival_7d_source text,
  survival_30d_source text,

  current_liquidity_usd double precision,
  peak_liquidity_usd double precision,
  drawdown_pct double precision,

  days_alive integer,
  status text,                             -- alive | dead | pending | graduated

  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_tokens_token_address on tokens(token_address);
create index if not exists idx_tokens_launchpad on tokens(launchpad);
create index if not exists idx_tokens_launch_time on tokens(launch_time);
create index if not exists idx_tokens_status on tokens(status);
create index if not exists idx_tokens_graduated on tokens(graduated);


-- ------------------------------------------------------------------------
-- Table: pools
-- One row per Solana liquidity pool discovered from CoinGecko megafilter.
-- ------------------------------------------------------------------------
create table if not exists pools (
  id serial primary key,

  pool_address text not null unique,
  token_address text not null,             -- base token (mint), links to tokens.token_address
  launchpad text not null,                 -- dex id: pump-fun, pumpswap, raydium, orca, meteora-damm-v2, ...

  pool_created_at timestamptz not null,

  initial_reserve_usd double precision,    -- reserve_in_usd at discovery (approx. launch reserve)
  base_token_price_usd double precision,
  quote_token_price_usd double precision,
  sol_price_usd double precision,          -- SOL/USD at tracking time (Helius fallback)

  reserve_usd_1d double precision,         -- reconstructed reserve at pool_created_at + 1 day
  reserve_usd_7d double precision,         -- reconstructed reserve at pool_created_at + 7 days
  reserve_usd_30d double precision,        -- reconstructed reserve at pool_created_at + 30 days

  h24_volume_usd_1d double precision,
  h24_volume_usd_7d double precision,
  h24_volume_usd_30d double precision,
  h24_tx_count_1d integer,
  h24_tx_count_7d integer,
  h24_tx_count_30d integer,

  survived_1d boolean,
  survived_7d boolean,
  survived_30d boolean,
  survival_1d_source text,                 -- measured | estimated
  survival_7d_source text,
  survival_30d_source text,

  liquidity_threshold_usd double precision not null default 500,
  volume_threshold_usd double precision not null default 100,
  tx_count_threshold integer not null default 5,

  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_pools_pool_address on pools(pool_address);
create index if not exists idx_pools_token_address on pools(token_address);
create index if not exists idx_pools_launchpad on pools(launchpad);
create index if not exists idx_pools_pool_created_at on pools(pool_created_at);
create index if not exists idx_pools_survived_1d on pools(survived_1d);
create index if not exists idx_pools_survived_7d on pools(survived_7d);
create index if not exists idx_pools_survived_30d on pools(survived_30d);


-- ------------------------------------------------------------------------
-- Table: liquidity_snapshots
-- Time-series reserve samples per pool (used by the dashboard for charts).
-- source is 'coingecko' (liquidity_events) or 'helius' (transactions).
-- label is 'measured' or 'estimated'.
-- ------------------------------------------------------------------------
create table if not exists liquidity_snapshots (
  id serial primary key,

  pool_address text not null,
  timestamp timestamptz not null,
  reserve_usd double precision not null,
  source text not null check (source in ('coingecko', 'helius')),
  label text not null default 'measured' check (label in ('measured', 'estimated')),

  created_at timestamptz not null default now(),

  constraint fk_snapshots_pool
    foreign key (pool_address)
    references pools(pool_address)
    on delete cascade
);

create index if not exists idx_snapshots_pool_time on liquidity_snapshots(pool_address, timestamp);
create index if not exists idx_snapshots_source on liquidity_snapshots(source);
create index if not exists idx_snapshots_label on liquidity_snapshots(label);


-- ------------------------------------------------------------------------
-- Table: cohorts
-- Aggregated cohort: launchpad + launch week, with survival counts.
-- ------------------------------------------------------------------------
create table if not exists cohorts (
  id serial primary key,

  launchpad text not null,
  launch_week text not null,               -- ISO week "YYYY-Www"
  cohort_size integer not null default 0,

  survived_1d integer not null default 0,
  survived_7d integer not null default 0,
  survived_30d integer not null default 0,

  mature_1d boolean not null default false,
  mature_7d boolean not null default false,
  mature_30d boolean not null default false,

  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_cohorts_launchpad_week on cohorts(launchpad, launch_week);


-- ------------------------------------------------------------------------
-- Table: findings
-- Auto-written, rule-based findings (I1 - I3).
-- ------------------------------------------------------------------------
create table if not exists findings (
  id serial primary key,

  rule_name text not null,
  title text not null,
  description text not null,
  number double precision not null,
  comparison text not null,
  sample_size integer not null,
  severity text not null default 'info',   -- info | warning | critical

  created_at timestamptz not null default now()
);

create index if not exists idx_findings_rule_name on findings(rule_name);
create index if not exists idx_findings_created_at on findings(created_at desc);


-- ------------------------------------------------------------------------
-- Keep updated_at fresh on every update.
-- ------------------------------------------------------------------------
create or replace function update_updated_at_column()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

do $$
begin
  if not exists (select 1 from pg_trigger where tgname = 'update_tokens_updated_at') then
    create trigger update_tokens_updated_at
    before update on tokens for each row execute function update_updated_at_column();
  end if;
  if not exists (select 1 from pg_trigger where tgname = 'update_pools_updated_at') then
    create trigger update_pools_updated_at
    before update on pools for each row execute function update_updated_at_column();
  end if;
  if not exists (select 1 from pg_trigger where tgname = 'update_cohorts_updated_at') then
    create trigger update_cohorts_updated_at
    before update on cohorts for each row execute function update_updated_at_column();
  end if;
end
$$;


-- ------------------------------------------------------------------------
-- Convenience view: survival matrix by launchpad (dashboard-friendly, C1).
-- Only mature cohorts are scored; pending counts are exposed separately.
-- ------------------------------------------------------------------------
create or replace view launchpad_survival_stats as
with token_days as (
  select
    launchpad,
    token_address,
    launch_time,
    survived_1d,
    survived_7d,
    survived_30d,
    (launch_time + interval '1 day') <= now() as reached_1d,
    (launch_time + interval '7 days') <= now() as reached_7d,
    (launch_time + interval '30 days') <= now() as reached_30d
  from tokens
)
select
  launchpad,
  count(*) as token_count,
  count(*) filter (where reached_1d) as reached_1d,
  count(*) filter (where reached_1d and survived_1d) as survived_1d,
  round(100.0 * count(*) filter (where reached_1d and survived_1d)
        / nullif(count(*) filter (where reached_1d), 0), 2) as survival_1d_pct,
  count(*) filter (where reached_7d) as reached_7d,
  count(*) filter (where reached_7d and survived_7d) as survived_7d,
  round(100.0 * count(*) filter (where reached_7d and survived_7d)
        / nullif(count(*) filter (where reached_7d), 0), 2) as survival_7d_pct,
  count(*) filter (where reached_30d) as reached_30d,
  count(*) filter (where reached_30d and survived_30d) as survived_30d,
  round(100.0 * count(*) filter (where reached_30d and survived_30d)
        / nullif(count(*) filter (where reached_30d), 0), 2) as survival_30d_pct,
  count(*) filter (where not reached_1d) as pending_1d,
  count(*) filter (where not reached_7d) as pending_7d,
  count(*) filter (where not reached_30d) as pending_30d,
  min(launch_time) as earliest_launch,
  max(launch_time) as latest_launch
from token_days
group by launchpad
order by token_count desc;

comment on table tokens is 'Tracked tokens (mapped to all pools; graduated token is not dead).';
comment on table pools is 'Discovered Solana launchpad pools with 1d/7d/30d survival flags.';
comment on table liquidity_snapshots is 'Reserve snapshots per pool used to reconstruct T+1d/T+7d/T+30d liquidity.';
comment on table cohorts is 'Aggregated survival cohorts by launchpad and launch week.';
comment on table findings is 'Auto-written rule-based findings (I1-I3).';
comment on view launchpad_survival_stats is 'Aggregated survival matrix by launchpad (C1).';
