"""Runtime configuration (environment-driven)."""
from __future__ import annotations

import os
from datetime import timedelta
from typing import Optional

USER_AGENT_ENV = "DEALKIT_USER_AGENT"
USER_AGENT_EXAMPLE = "dealkit/0.1 (you@example.com)"

USER_AGENT_HELP = f"""SEC EDGAR requires every client to identify itself with a User-Agent header
that includes a contact email (https://www.sec.gov/os/accessing-edgar-data).
dealkit does not ship a default. Set yours once in your shell:

    export {USER_AGENT_ENV}="{USER_AGENT_EXAMPLE}"

(add that line to ~/.zshrc or ~/.bashrc to keep it), or pass it per run:

    dealkit comps MSFT --peers GOOGL AAPL --user-agent "{USER_AGENT_EXAMPLE}"
"""


class MissingUserAgent(RuntimeError):
    """Raised when no usable EDGAR User-Agent is configured."""


def user_agent(explicit: Optional[str] = None) -> str:
    """Resolve the EDGAR User-Agent: the explicit value if given, else the
    environment variable. Must contain an email address."""
    ua = (explicit or os.environ.get(USER_AGENT_ENV) or "").strip()
    if not ua or "@" not in ua:
        raise MissingUserAgent(USER_AGENT_HELP)
    return ua


TICKERS_TTL = timedelta(days=7)
COMPANYFACTS_TTL = timedelta(hours=24)
MARKET_TTL = timedelta(hours=1)
