import pytest

from dealkit import config
from dealkit.edgar import EdgarClient, normalize_ticker
from dealkit.cache import Cache


def test_client_refuses_to_start_without_user_agent(monkeypatch, tmp_path):
    monkeypatch.delenv("DEALKIT_USER_AGENT", raising=False)
    with pytest.raises(config.MissingUserAgent) as exc:
        EdgarClient(cache=Cache(tmp_path))
    assert "DEALKIT_USER_AGENT" in str(exc.value)


def test_client_uses_env_or_explicit_user_agent(monkeypatch, tmp_path):
    monkeypatch.setenv("DEALKIT_USER_AGENT", "env-app/1 (env@example.com)")
    assert EdgarClient(cache=Cache(tmp_path)).session.headers["User-Agent"] == "env-app/1 (env@example.com)"
    explicit = EdgarClient(cache=Cache(tmp_path), user_agent="cli-app/1 (cli@example.com)")
    assert explicit.session.headers["User-Agent"] == "cli-app/1 (cli@example.com)"


def test_user_agent_must_contain_an_email(monkeypatch):
    monkeypatch.delenv("DEALKIT_USER_AGENT", raising=False)
    with pytest.raises(config.MissingUserAgent):
        config.user_agent("no-email-here")
    assert config.user_agent("  app/1 (a@b.co)  ") == "app/1 (a@b.co)"


def test_normalize_ticker_uses_edgar_dash_convention():
    assert normalize_ticker(" brk.b ") == "BRK-B"
