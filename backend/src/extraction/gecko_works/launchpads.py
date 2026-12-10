"""Customisable launchpad registry.

Each launchpad maps a CoinGecko DEX id to the Helius protocol adapter used for
checkpoint sampling. Add or override entries without touching code:

  * edit ``launchpads.json`` next to this file, or
  * point ``GECKO_LAUNCHPADS_FILE`` at a JSON file.

JSON shape (list; entries merge over the built-ins by ``name``):

  [
    {"name": "pump.fun", "dex": "pump-fun", "protocol": "pump", "enabled": true},
    {"name": "bags", "dex": "bags-fm", "protocol": "dbc", "enabled": false,
     "note": "needs a DBC config check"}
  ]

``protocol`` must be one of the adapters in ``helius_backfill.adapters``:
``pump``, ``launchlab`` or ``dbc``. Entries without a matching adapter stay
disabled (discovery still works, checkpoint sampling is skipped).


running comand  python -m extraction.gecko_works --launchpad pump.fun --days 60 --total-pools 1000 --pools-per-day 300 --series-per-day 100
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Optional

from .config import LAUNCHPADS_FILE

PROTOCOL_CHOICES = ("pump", "launchlab", "dbc")


@dataclass(frozen=True)
class LaunchpadConfig:
    name: str
    dex: str                       # CoinGecko dex id used by megafilter
    protocol: str = ""             # Helius adapter key ("" = discovery only)
    enabled: bool = True
    pool_usd_supported: bool = True
    note: str = ""


# DEX ids come from CoinGecko's /onchain/networks/solana/dexes.
BUILTIN: list[LaunchpadConfig] = [
    LaunchpadConfig("pump.fun", "pump-fun", "pump",
                    note="Native pump.fun bonding curve."),
    LaunchpadConfig("pumpswap", "pumpswap", "pump",
                    note="Graduated pump.fun pools; sampled via the pump curve."),
    LaunchpadConfig("raydium-launchlab", "raydium-launchlab", "launchlab"),
    LaunchpadConfig("letsbonk", "letsbonk-fun", "launchlab"),
    LaunchpadConfig("meteora-dbc", "meteora-dbc", "dbc"),
    LaunchpadConfig("stonkfun", "stonkfun", "launchlab",
                    note="Raydium LaunchLab platform; Token-2022 mints, often "
                         "non-SOL quotes."),
    # DBC wrappers; sampled through the shared Meteora DBC adapter.
    LaunchpadConfig("bags", "bags-fm", "dbc",
                    note="Bags.fm launches on Meteora DBC."),
    LaunchpadConfig("moonshot", "moonshot", "dbc",
                    note="Moonshot launches on Meteora DBC (often USDC quote)."),
    # Discovery-only by default; enable once the matching adapter is verified.
    LaunchpadConfig("moonit", "moonit", "", enabled=False,
                    note="No verified Helius adapter yet."),
]


def _load_overrides(path: Optional[str]) -> list[dict]:
    targets = []
    if path:
        targets.append(Path(path))
    if LAUNCHPADS_FILE:
        targets.append(Path(LAUNCHPADS_FILE))
    targets.append(Path(__file__).with_name("launchpads.json"))
    for p in targets:
        try:
            if p.is_file():
                data = json.loads(p.read_text())
                if isinstance(data, dict):
                    data = data.get("launchpads", [])
                return data if isinstance(data, list) else []
        except (OSError, ValueError):
            continue
    return []


def load(path: Optional[str] = None) -> list[LaunchpadConfig]:
    """Return built-ins merged with JSON overrides (override by name)."""
    by_name = {lp.name: lp for lp in BUILTIN}
    for raw in _load_overrides(path):
        if not isinstance(raw, dict) or not raw.get("name"):
            continue
        base = by_name.get(raw["name"], LaunchpadConfig(raw["name"], raw.get("dex", "")))
        protocol = raw.get("protocol", base.protocol)
        if protocol and protocol not in PROTOCOL_CHOICES:
            protocol = ""          # unknown adapter -> discovery only
        merged = replace(
            base,
            dex=raw.get("dex", base.dex),
            protocol=protocol,
            enabled=bool(raw.get("enabled", base.enabled)),
            pool_usd_supported=bool(raw.get("pool_usd_supported", base.pool_usd_supported)),
            note=raw.get("note", base.note),
        )
        by_name[merged.name] = merged
    return list(by_name.values())


def select(names: Iterable[str], all_enabled: bool = False,
           path: Optional[str] = None) -> list[LaunchpadConfig]:
    """Filter the registry by CLI names (empty + all_enabled -> every enabled)."""
    registry = {lp.name: lp for lp in load(path)}
    wanted = [n for n in names if n]
    if not wanted:
        return [lp for lp in registry.values() if lp.enabled] if all_enabled else []
    chosen = []
    for name in wanted:
        lp = registry.get(name)
        if lp is None:
            raise SystemExit(f"Unknown launchpad '{name}'. Try --list.")
        chosen.append(lp)
    return chosen


def describe(lp: LaunchpadConfig) -> str:
    state = "enabled" if lp.enabled else "disabled"
    proto = lp.protocol or "discovery-only"
    return f"{lp.name:20} dex={lp.dex:18} protocol={proto:12} {state}"


def ensure_samplable(lp: LaunchpadConfig) -> tuple[bool, str]:
    if not lp.protocol:
        return False, "no Helius adapter for this launchpad (discovery only)"
    return True, "ok"
