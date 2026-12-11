"""Protocol adapters for the extraction pipeline.

Each adapter knows how to discover creations, read the bonding-curve reserve and
join the graduation pool. The pipeline is protocol-agnostic.

Account indexes come from the Anchor IDLs:
  raydium_launchpad.json (LanMV9...)
  Meteora dynamic-bonding-curve release_0.1.6.json (dbcij3...)
All still require the playbook's Solscan checks before results are published.
"""
from __future__ import annotations

import hashlib

try:                                                   # package import
    from .registry import LAUNCHPADS, PROTOCOLS, WSOL, Launchpad, platform_configs
except ImportError:                                    # `uv run extract.py`
    from registry import LAUNCHPADS, PROTOCOLS, WSOL, Launchpad, platform_configs

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + _B58.index(ch)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return b"\x00" * (len(s) - len(s.lstrip("1"))) + body


def anchor_disc(method: str) -> bytes:
    return hashlib.sha256(f"global:{method}".encode()).digest()[:8]


def tx_keys(tx):
    return [k["pubkey"] if isinstance(k, dict) else k
            for k in tx["transaction"]["message"]["accountKeys"]]


def signer_keys(tx):
    return {k["pubkey"] for k in tx["transaction"]["message"]["accountKeys"]
            if isinstance(k, dict) and k.get("signer")}


def all_instructions(tx):
    out = list(tx["transaction"]["message"].get("instructions") or [])
    for inner in (tx.get("meta") or {}).get("innerInstructions") or []:
        out += inner.get("instructions") or []
    return out


def find_anchor(tx, program_id: str, methods: tuple[str, ...]):
    """Return (method, accounts) for an Anchor instruction of `program_id`."""
    wanted = {anchor_disc(m): m for m in methods}
    for ix in all_instructions(tx):
        if ix.get("programId") != program_id or not ix.get("data"):
            continue
        raw = ix["data"]
        if not isinstance(raw, str):
            continue
        try:
            method = wanted.get(b58decode(raw)[:8])
        except ValueError:
            continue
        if method:
            return method, ix.get("accounts") or []
    return None


def account_index(tx, account: str):
    keys = tx_keys(tx)
    try:
        return keys.index(account)
    except ValueError:
        return None


def account_token_balance(tx, field: str, account: str):
    """Token balance of a specific token account (vault), from pre/post balances."""
    i = account_index(tx, account)
    if i is None:
        return None
    total = None
    for b in tx["meta"].get(field) or []:
        if b.get("accountIndex") == i:
            u = b["uiTokenAmount"]
            total = (total or 0) + int(u["amount"]) / 10 ** u["decimals"]
    return total


def account_mint(tx, account: str):
    i = account_index(tx, account)
    if i is None:
        return None
    for field in ("postTokenBalances", "preTokenBalances"):
        for b in tx["meta"].get(field) or []:
            if b.get("accountIndex") == i and b.get("mint"):
                return b["mint"]
    return None


def owner_token_balance(tx, field: str, owner: str, mint: str):
    total = None
    for b in tx["meta"].get(field) or []:
        if b.get("owner") == owner and b.get("mint") == mint:
            u = b["uiTokenAmount"]
            total = (total or 0) + int(u["amount"]) / 10 ** u["decimals"]
    return total


def vault_state(tx, vault: str, mint: str | None,
                token_account: str | None = None):
    """State of a token-account vault. Returns None when the vault is absent.

    ``token_account`` is the base-token vault paired with the quote vault
    (bonding curve or graduated pool); when given, its balance is returned as
    ``tokens``.
    """
    pre = account_token_balance(tx, "preTokenBalances", vault)
    post = account_token_balance(tx, "postTokenBalances", vault)
    if pre is None and post is None:
        return None
    if post is None and pre is not None:
        post = 0.0                       # closed / drained vault
    tokens = None
    if token_account:
        tokens = account_token_balance(tx, "postTokenBalances", token_account)
        if tokens is None:
            tokens = account_token_balance(tx, "preTokenBalances", token_account)
    # Initial funding is not a trade: require an existing, non-zero pre balance.
    traded = pre is not None and pre > 0 and abs(post - pre) > 1e-12
    return {"ts": tx["blockTime"], "sol": post, "tokens": tokens,
            "traded": traded}


def pool_token_vault(tx, quote_vault: str, base_mint: str | None) -> str | None:
    """Find a pool's base-token vault, identified by sharing the quote vault's
    owner. Works for Raydium LaunchLab and Meteora DBC migrations."""
    if not base_mint:
        return None
    owner = None
    qi = account_index(tx, quote_vault)
    if qi is not None:
        for b in tx["meta"].get("postTokenBalances") or []:
            if b.get("accountIndex") == qi and b.get("owner"):
                owner = b["owner"]
                break
    if owner is None:
        return None
    keys = tx_keys(tx)
    for field in ("postTokenBalances", "preTokenBalances"):
        for b in tx["meta"].get(field) or []:
            if b.get("mint") == base_mint and b.get("owner") == owner:
                i = b.get("accountIndex")
                if i is not None and 0 <= i < len(keys):
                    return keys[i]
    return None


class PumpAdapter:
    key = "pump"
    program = PROTOCOLS["pump"].program_id
    mint_authority = "TSLvdd1pWpHVjahSpsvCXUbgwsL3JAcvokwaKt1eokM"
    # BondingCurve account layout: 8-byte discriminator, 5*u64, then `complete`.
    can_batch_graduation = True

    def graduated_from_account(self, data: bytes) -> bool:
        return len(data) > 48 and data[48] != 0

    def discover_address(self, lp: Launchpad) -> str:
        return self.mint_authority

    def accept(self, tx, lp: Launchpad) -> bool:
        return self.parse_creation(tx) is not None

    def parse_creation(self, tx):
        """pump.fun create: accounts = [mint, mint_authority, bonding_curve, ...]"""
        for ix in all_instructions(tx):
            a = ix.get("accounts") or []
            if ix.get("programId") == self.program and len(a) > 3 and a[1] == self.mint_authority:
                return {"mint": a[0], "curve": a[2], "curve_kind": "native",
                        "quote_mint": WSOL, "pool_account": a[2],
                        "created_ts": tx["blockTime"]}
        return None

    def find_graduation(self, tx, tok):
        """PumpSwap create_pool for this mint, paired with wrapped SOL."""
        mint = tok["mint"]
        owners = {b.get("owner") for b in tx["meta"].get("postTokenBalances") or []}
        for ix in all_instructions(tx):
            a = ix.get("accounts") or []
            if ix.get("programId") == "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA" and len(a) > 5 and WSOL in a:
                i = a.index(WSOL)
                if i >= 1 and a[i - 1] == mint and a[0] in owners:
                    return {"pool": a[0], "vault": a[0], "vault_kind": "owner",
                            "quote_mint": WSOL, "venue": "PumpSwap"}
        return None

    def curve_state(self, tx, tok, rent_sol):
        keys = tx_keys(tx)
        curve = tok["curve"]
        if curve not in keys:
            return None
        i = keys.index(curve)
        pre = tx["meta"]["preBalances"][i] / 1e9
        post = tx["meta"]["postBalances"][i] / 1e9
        tokens = owner_token_balance(tx, "postTokenBalances", curve, tok["mint"])
        if tokens is None and owner_token_balance(tx, "preTokenBalances", curve, tok["mint"]) is not None:
            tokens = 0.0
        return {"ts": tx["blockTime"], "sol": max(post - rent_sol, 0.0), "tokens": tokens,
                "traded": abs(post - pre) > 1e-9 and pre > 0}

    def pool_state(self, tx, pool):
        out = {"ts": tx["blockTime"]}
        addr, mint = pool["vault"], pool["quote_mint"]
        for name, m in (("sol", WSOL), ("tokens", pool.get("token_mint"))):
            pre = owner_token_balance(tx, "preTokenBalances", addr, m)
            post = owner_token_balance(tx, "postTokenBalances", addr, m)
            if post is None and pre is not None:
                post = 0.0
            out[name] = post
            if name == "sol":
                out["traded"] = pre is not None and post is not None and abs(post - pre) > 1e-9
        return out if out["sol"] is not None else None

    def pool_query_address(self, pool):
        return pool["pool"]


class LaunchLabAdapter:
    key = "launchlab"
    program = PROTOCOLS["launchlab"].program_id
    create_methods = PROTOCOLS["launchlab"].creation_methods
    migrate_methods = PROTOCOLS["launchlab"].graduation_methods
    # `curve` is an SPL vault (165 bytes); the PoolState at `state_account`
    # stores the graduation status. Layout (Raydium launchpad IDL):
    # 8-byte discriminator, epoch u64, auth_bump u8, status u8.
    # status: 0 = funding, 1 = waiting for migration, 2 = migrated.
    can_batch_graduation = True

    def graduated_from_account(self, data: bytes) -> bool:
        return len(data) > 17 and data[17] == 2

    def discover_address(self, lp: Launchpad) -> str:
        return lp.id_values[0] if lp.id_kind == "platform_config" and lp.id_values else self.program

    def accept(self, tx, lp: Launchpad) -> bool:
        tok = self.parse_creation(tx)
        if not tok:
            return False
        cfg = tok.get("platform_config")
        if lp.id_kind == "platform_config":
            return cfg in lp.id_values
        # Native Raydium LaunchLab: exclude platform configs owned by other launchpads.
        return cfg not in platform_configs("launchlab") - set(lp.id_values)

    def parse_creation(self, tx):
        hit = find_anchor(tx, self.program, self.create_methods)
        if not hit:
            return None
        _, a = hit
        if len(a) < 10:
            return None
        return {"mint": a[6], "curve": a[9], "curve_kind": "token",
                "quote_mint": a[7], "base_vault": a[8], "pool_account": a[5],
                "platform_config": a[3], "global_config": a[2],
                "created_ts": tx["blockTime"]}

    def find_graduation(self, tx, tok):
        hit = find_anchor(tx, self.program, self.migrate_methods)
        if not hit:
            return None
        method, a = hit
        try:
            if method == "migrate_to_amm":
                pool, vault = a[13], a[18]          # amm_pool, amm_quote_vault
            else:
                pool, vault = a[5], a[9]            # cpswap_pool, cpswap_quote_vault
        except IndexError:
            return None
        return {"pool": pool, "vault": vault, "vault_kind": "token",
                "token_vault": pool_token_vault(tx, vault, tok.get("mint")),
                "quote_mint": tok["quote_mint"], "venue": f"Raydium {method}"}

    def curve_state(self, tx, tok, rent_sol):
        return vault_state(tx, tok["curve"], tok["quote_mint"],
                           tok.get("base_vault"))

    def pool_state(self, tx, pool):
        return vault_state(tx, pool["vault"], pool["quote_mint"],
                           pool.get("token_vault"))

    def pool_query_address(self, pool):
        return pool["vault"]


class DbcAdapter:
    key = "dbc"
    program = PROTOCOLS["dbc"].program_id
    create_methods = PROTOCOLS["dbc"].creation_methods
    migrate_methods = PROTOCOLS["dbc"].graduation_methods
    # `curve` is the quote vault; the VirtualPool at `state_account` holds the
    # flags. Layout (DBC release_0.1.6 IDL, bytemuck/C repr):
    # 8-byte discriminator, VolatilityTracker (64), 5 pubkeys (160),
    # 6 u64 (48) -> sqrt_price u128 at 272, activation_point u64 at 288,
    # pool_type u8 at 296, is_migrated u8 at 297 => account byte 8+297 = 305.
    can_batch_graduation = True

    def graduated_from_account(self, data: bytes) -> bool:
        return len(data) > 305 and data[305] != 0

    def discover_address(self, lp: Launchpad) -> str:
        if lp.id_kind == "authority" and lp.id_values:
            return lp.id_values[0]
        return self.program

    def accept(self, tx, lp: Launchpad) -> bool:
        if not self.parse_creation(tx):
            return False
        authority = lp.id_values[0] if lp.id_values else None
        if lp.id_kind == "authority":
            return authority in tx_keys(tx)
        # meteora-dbc = all DBC; exclude wrappers that get their own label.
        return not any(a in tx_keys(tx) for a in _dbc_label_authorities())

    def parse_creation(self, tx):
        hit = find_anchor(tx, self.program, self.create_methods)
        if not hit:
            return None
        _, a = hit
        if len(a) < 8:
            return None
        return {"mint": a[3], "curve": a[7], "curve_kind": "token",
                "quote_mint": a[4], "base_vault": a[6], "pool_account": a[5],
                "config": a[0], "creator": a[2], "created_ts": tx["blockTime"]}

    def find_graduation(self, tx, tok):
        hit = find_anchor(tx, self.program, self.migrate_methods)
        if not hit:
            return None
        method, a = hit
        try:
            if method == "migration_damm_v2":
                pool, vaults = a[4], (a[15], a[16])   # pool, token_a/b_vault
            else:
                # migrate_meteora_damm: a[11]/a[12] are the DBC migration
                # accounts (a[12] is the shared global WSOL treasury), not the
                # DAMM pool vaults. The pool's own vaults are a[20]/a[21].
                pool, vaults = a[4], (a[20], a[21])
        except IndexError:
            return None
        vault = next((v for v in vaults if account_mint(tx, v) == tok["quote_mint"]), None)
        return {"pool": pool, "vault": vault, "vault_kind": "token",
                "token_vault": pool_token_vault(tx, vault, tok.get("mint")) if vault else None,
                "quote_mint": tok["quote_mint"], "venue": f"Meteora {method}"}

    def curve_state(self, tx, tok, rent_sol):
        return vault_state(tx, tok["curve"], tok["quote_mint"],
                           tok.get("base_vault"))

    def pool_state(self, tx, pool):
        if not pool.get("vault"):
            return None
        return vault_state(tx, pool["vault"], pool["quote_mint"],
                           pool.get("token_vault"))

    def pool_query_address(self, pool):
        return pool["vault"]


class MoonitAdapter:
    """Moonit native-SOL bonding curve.

    Verified layout from ``token_mint`` (disc 032ca4b87b0df5b3):
      a[0] creator/payer, a[1] platform config, a[2] curve/pool,
      a[3] mint, a[4] fee/config account, a[5] base-token vault,
      a[6] mint authority.
    The curve account holds the quote reserve as native lamports (like pump),
    and the base vault is an SPL token account owned by the curve.
    """
    key = "moonit"
    program = PROTOCOLS["moonit"].program_id
    create_methods = PROTOCOLS["moonit"].creation_methods
    created_at_from_chain = True       # CoinGecko pool dates are re-indexed

    def discover_address(self, lp: Launchpad) -> str:
        return self.program

    def accept(self, tx, lp: Launchpad) -> bool:
        return self.parse_creation(tx) is not None

    def parse_creation(self, tx):
        hit = find_anchor(tx, self.program, self.create_methods)
        if not hit:
            return None
        _, a = hit
        if len(a) < 6:
            return None
        return {"mint": a[3], "curve": a[2], "curve_kind": "native",
                "quote_mint": WSOL, "base_vault": a[5], "pool_account": a[2],
                "platform_config": a[1], "creator": a[0],
                "created_ts": tx["blockTime"]}

    def find_graduation(self, tx, tok):
        # No verified migration instruction yet; curve trading continues.
        return None

    def curve_state(self, tx, tok, rent_sol):
        keys = tx_keys(tx)
        curve = tok["curve"]
        if curve not in keys:
            return None
        i = keys.index(curve)
        pre = tx["meta"]["preBalances"][i] / 1e9
        post = tx["meta"]["postBalances"][i] / 1e9
        tokens = owner_token_balance(tx, "postTokenBalances", curve, tok["mint"])
        if tokens is None and owner_token_balance(tx, "preTokenBalances", curve,
                                                  tok["mint"]) is not None:
            tokens = 0.0
        return {"ts": tx["blockTime"], "sol": max(post - rent_sol, 0.0),
                "tokens": tokens,
                "traded": abs(post - pre) > 1e-9 and pre > rent_sol}

    def pool_state(self, tx, pool):
        return None

    def pool_query_address(self, pool):
        return pool["vault"]


def _dbc_label_authorities() -> set[str]:
    return {v for lp in LAUNCHPADS if lp.protocol == "dbc" and lp.id_kind == "authority"
            for v in lp.id_values}


ADAPTERS = {a.key: a for a in (PumpAdapter(), LaunchLabAdapter(), DbcAdapter(),
                               MoonitAdapter())}


def adapter_for(lp: Launchpad):
    return ADAPTERS[lp.protocol]
