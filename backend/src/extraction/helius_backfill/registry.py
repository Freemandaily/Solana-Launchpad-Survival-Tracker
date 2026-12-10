"""Launchpad + protocol registry for the extraction pipeline.

Mirrors /home/freeman/gecko-hackathon/test.py (researched 4 Dec 2026).
Launchpads are labels; the parser/series logic is per protocol.

UNTRUSTED until the playbook's Solscan card is completed for a launchpad.
"""
from __future__ import annotations

from dataclasses import dataclass

WSOL = "So11111111111111111111111111111111111111112"


@dataclass(frozen=True)
class Protocol:
    key: str
    program_id: str
    creation_methods: tuple[str, ...]
    graduation_methods: tuple[str, ...]
    graduation_venues: dict
    liquidity_model: str
    sources: tuple[str, ...]
    notes: str = ""


PROTOCOLS: dict[str, Protocol] = {
    "pump": Protocol(
        "pump", "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P",
        creation_methods=(), graduation_methods=("migrate",),
        graduation_venues={"PumpSwap": "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"},
        liquidity_model="constant_product_wsol",
        sources=("https://docs.solanatracker.io/guides/pumpfun-program.md",
                 "https://docs.solanatracker.io/guides/pumpfun-amm.md"),
        notes="Native pump.fun curve; pump-mayhem uses the same protocol but its "
              "discriminating config/authority is not sourced."),
    "launchlab": Protocol(
        "launchlab", "LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj",
        creation_methods=("initialize_v2", "initialize_with_token_2022"),
        graduation_methods=("migrate_to_amm", "migrate_to_cpswap"),
        graduation_venues={"Raydium AMM v4": "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8",
                           "Raydium CPMM": "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C"},
        liquidity_model="constant_product_quote",
        sources=("https://docs.raydium.io/raydium/build/resources/idls",
                 "https://docs.bitquery.io/docs/blockchain/Solana/letsbonk-api/",
                 "https://docs.bitquery.io/docs/blockchain/Solana/stonkfun-api/"),
        notes="Launchpad is the platform-config account in the creation instruction. "
              "Quote can be SOL or another asset; store quote_mint per token."),
    "dbc": Protocol(
        "dbc", "dbcij3LWUppWqq96dh6gJWwBifmcGfLSB5D4DuSMaqN",
        creation_methods=("initialize_virtual_pool_with_spl_token",
                          "initialize_virtual_pool_with_token2022"),
        graduation_methods=("migration_damm_v2", "migrate_meteora_damm"),
        graduation_venues={"Meteora DAMM v2": "cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG",
                           "Meteora DAMM v1": "Eo7WjKq67rjJQSZxS6z3YkapzY3eMj6Xy8X5EQVn5UaB"},
        liquidity_model="virtual_pool_quote_vault",
        sources=("https://github.com/MeteoraAg/dynamic-bonding-curve",
                 "https://docs.meteora.ag/core-products/dbc",
                 "https://docs.bitquery.io/docs/blockchain/Solana/meteora-dynamic-bonding-curve-api/"),
        notes="Launchpad = DBC config account; unknown wrappers stay inside meteora-dbc. "
              "Quote asset is set per config (SOL/USDC/JUP)."),
    "boop": Protocol(
        "boop", "boop8hVGQGqehUK2iVEMEnMrL5RbjywRzHKBmBE7ry4",
        creation_methods=(), graduation_methods=("graduate",),
        graduation_venues={"Raydium": None}, liquidity_model="unknown",
        sources=("https://solanacompass.com/projects/boop",
                 "https://docs.bitquery.io/docs/blockchain/Solana/letsbonk-api/"),
        notes="Creation method and account layout not sourced."),
    "moonit": Protocol(
        "moonit", "MoonCVVNZFSYkqNXP6bxHLPL6QQJiMagDL3qcqUQTrG",
        creation_methods=(), graduation_methods=("migrateFunds",),
        graduation_venues={"Raydium or Meteora (creator's choice)": None},
        liquidity_model="unknown",
        sources=("https://docs.bitquery.io/docs/blockchain/Solana/letsbonk-api/",
                 "https://madeonsol.com/compare-launchpads"),
        notes="Method name is camelCase; discriminator matching is unproven."),
    "heaven": Protocol(
        "heaven", "HEAVENoP2qxoeuF8Dj2oT1GHEnu49U5mJYkdeC8BAX2o",
        creation_methods=(), graduation_methods=(), graduation_venues={},
        liquidity_model="virtual_liquidity_amm",
        sources=("https://bitquery.io/datastore/datasets/heaven",
                 "https://www.theblock.co/post/368668/new-solana-launchpad-heaven-grabs-15-market-share-outpaces-rivals-with-god-flywheel-model"),
        notes="Virtual liquidity AMM; 2x quote is NOT valid. Store raw only."),
}


@dataclass(frozen=True)
class Launchpad:
    name: str
    protocol: str
    id_kind: str                       # program | platform_config | authority | config_unknown
    id_values: tuple[str, ...] = ()
    pool_usd_supported: bool = True
    solscan_checked: str | None = None
    note: str = ""
    source: str = ""


LAUNCHPADS: list[Launchpad] = [
    Launchpad("pump.fun", "pump", "program",
              ("6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P",),
              note="Creation found via mint authority TSLvdd1p..."),
    Launchpad("pump-mayhem", "pump", "config_unknown",
              note="Pump protocol; discriminating flag not sourced.",
              source="https://docs.codex.io/launchpads/index"),
    Launchpad("letsbonk", "launchlab", "platform_config",
              ("FfYek5vEz23cMkWsdJwG2oa6EphsvXSHrGpdALN4g6W1",),
              source="https://docs.bitquery.io/docs/blockchain/Solana/letsbonk-api/"),
    Launchpad("raydium-launchlab", "launchlab", "program",
              ("LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj",),
              note="Exclude other launchpads' platform configs when counting.",
              source="https://docs.raydium.io/raydium/build/resources/idls"),
    Launchpad("stonkfun", "launchlab", "platform_config",
              ("6BwHHDg3u1854jC8PDLXvR4spTcLNaoBxLJNGC4nTESt",
               "4E876qZTE9FJMrBzgVtBrSrzz2TLivB5Y5QXPjB4gZL7"),
              note="Token-2022 mints; most pairs are non-SOL.",
              source="https://docs.bitquery.io/docs/blockchain/Solana/stonkfun-api/"),
    Launchpad("boop.fun", "boop", "program",
              ("boop8hVGQGqehUK2iVEMEnMrL5RbjywRzHKBmBE7ry4",),
              source="https://solanacompass.com/projects/boop"),
    Launchpad("moonit", "moonit", "program",
              ("MoonCVVNZFSYkqNXP6bxHLPL6QQJiMagDL3qcqUQTrG",),
              note="Formerly Moonshot.", source="https://madeonsol.com/compare-launchpads"),
    Launchpad("meteora-dbc", "dbc", "program",
              ("dbcij3LWUppWqq96dh6gJWwBifmcGfLSB5D4DuSMaqN",),
              note="All DBC pools; wrappers are subsets, do not double count.",
              source="https://github.com/MeteoraAg/dynamic-bonding-curve"),
    Launchpad("believe", "dbc", "authority",
              ("5qWya6UjwWnGVhdSBL3hyZ7B45jbk6Byt1hwd7ohEGXE",),
              note="Believe Token Authority; confirm it is the signer.",
              source="https://docs.bitquery.io/docs/examples/Solana/Believe-API"),
    Launchpad("bags", "dbc", "config_unknown",
              note="Several DBC configs; enumerate via Bags API or leave inside meteora-dbc.",
              source="https://docs.bags.fm/api-reference/get-token-launch-bulk.md"),
    Launchpad("jupiter-studio", "dbc", "config_unknown",
              note="Migrates to DAMM v2; config not sourced.",
              source="https://solanacompass.com/solana/tokens/launchpads-explained"),
    Launchpad("trends.fun", "dbc", "config_unknown",
              note="Per-launchpad config not published.",
              source="https://docs.bitquery.io/docs/blockchain/Solana/trends-fun-API/"),
    Launchpad("heaven", "heaven", "program",
              ("HEAVENoP2qxoeuF8Dj2oT1GHEnu49U5mJYkdeC8BAX2o",),
              pool_usd_supported=False,
              note="Virtual liquidity AMM: USD unsupported.",
              source="https://bitquery.io/datastore/datasets/heaven"),
]

BY_NAME = {lp.name: lp for lp in LAUNCHPADS}


def runnable(lp: Launchpad, allow_unverified: bool = True) -> tuple[bool, str]:
    proto = PROTOCOLS[lp.protocol]
    if lp.id_kind == "config_unknown":
        return False, "no discriminating config/authority sourced"
    if not proto.creation_methods and lp.protocol != "pump":
        return False, "creation instruction name not sourced"
    if not lp.solscan_checked and not allow_unverified:
        return False, "Solscan card not completed (pass --allow-unverified for a pilot only)"
    return True, "ok"


def ready_launchpads(allow_unverified: bool = True) -> list[Launchpad]:
    return [lp for lp in LAUNCHPADS if runnable(lp, allow_unverified)[0]]


def platform_configs(protocol: str) -> set[str]:
    """All known platform-config values for a protocol (used to avoid double counting)."""
    return {v for lp in LAUNCHPADS if lp.protocol == protocol
            for v in lp.id_values if lp.id_kind == "platform_config"}
