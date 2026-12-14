"""Runtime configuration (environment-driven)."""
from __future__ import annotations

import os
from datetime import timedelta

# EDGAR requires a descriptive User-Agent with a contact email.
# Set DEALKIT_USER_AGENT to use your own, e.g. "myapp/1.0 (you@example.com)".
DEFAULT_USER_AGENT = "dealkit/0.1 (smartel@morotech.co)"


def user_agent() -> str:
    return os.environ.get("DEALKIT_USER_AGENT", DEFAULT_USER_AGENT)


TICKERS_TTL = timedelta(days=7)
COMPANYFACTS_TTL = timedelta(hours=24)
MARKET_TTL = timedelta(hours=1)
