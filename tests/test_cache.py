import json
from datetime import datetime, timedelta, timezone

from dealkit.cache import Cache


def test_roundtrip(tmp_path):
    c = Cache(tmp_path)
    c.set("k", {"a": 1})
    assert c.get("k", timedelta(hours=1)) == {"a": 1}


def test_expired_entry_is_none(tmp_path):
    c = Cache(tmp_path)
    c.set("k", 42)
    path = c._path("k")
    env = json.loads(path.read_text())
    env["stored_at"] = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    path.write_text(json.dumps(env))
    assert c.get("k", timedelta(days=1)) is None


def test_disabled_cache_never_returns(tmp_path):
    c = Cache(tmp_path, enabled=False)
    c.set("k", 1)
    assert c.get("k", timedelta(days=1)) is None


def test_corrupt_file_is_treated_as_miss(tmp_path):
    c = Cache(tmp_path)
    c._path("k").write_text("not json")
    assert c.get("k", timedelta(days=1)) is None
