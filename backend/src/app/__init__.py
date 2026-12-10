"""Solana Launchpad Survival Study — Python backend pipeline.

Tracks every Solana token from launch and reports the % still holding real
liquidity after 7 and 30 days, grouped by launchpad.

Coingecko Pro is the core onchain data source; Solana (via Helius) is the
fallback/verification layer.
"""

__version__ = "0.1.0"
