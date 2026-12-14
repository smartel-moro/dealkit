from pathlib import Path

from typer.testing import CliRunner

from dealkit import cli
from dealkit.comps import CompsResult
from tests.test_excel import company

runner = CliRunner()


def test_parse_peers_accepts_space_comma_and_repeated_forms():
    assert cli.parse_peers(["GOOGL"], ["AAPL", "AMZN", "META"]) == ["GOOGL", "AAPL", "AMZN", "META"]
    assert cli.parse_peers(["googl,aapl"], []) == ["GOOGL", "AAPL"]
    assert cli.parse_peers(["GOOGL", "AAPL"], []) == ["GOOGL", "AAPL"]
    assert cli.parse_peers(["GOOGL", "googl"], []) == ["GOOGL"]
    assert cli.parse_peers(None, []) == []


def test_comps_command_passes_space_separated_peers_and_writes_file(monkeypatch, tmp_path):
    captured = {}

    def fake_run(target, peers, cache=None, user_agent=None, on_progress=None):
        captured["target"], captured["peers"] = target, peers
        return CompsResult(target=company("MSFT", "Microsoft"),
                           peers=[company(p, p) for p in peers], market_as_of="2026-12-13T20:00+00:00")

    def fake_write(target, peers, path, source_rows=None, market_as_of=None, generated=None):
        captured["path"] = Path(path)
        Path(path).write_bytes(b"xlsx")
        return Path(path)

    monkeypatch.setattr(cli, "run_comps", fake_run)
    monkeypatch.setattr(cli, "write_comps_workbook", fake_write)
    out = tmp_path / "comps.xlsx"
    res = runner.invoke(cli.app, ["comps", "MSFT", "--peers", "GOOGL", "AAPL", "AMZN", "META", "--out", str(out)])
    assert res.exit_code == 0, res.output
    assert captured["target"] == "MSFT"
    assert captured["peers"] == ["GOOGL", "AAPL", "AMZN", "META"]
    assert captured["path"] == out
    assert "Wrote" in res.output


def test_comps_requires_peers():
    res = runner.invoke(cli.app, ["comps", "MSFT"])
    assert res.exit_code == 2


def test_tags_command_lists_revenue_tags():
    res = runner.invoke(cli.app, ["tags"], env={"COLUMNS": "250"})
    assert res.exit_code == 0
    assert "RevenueFromContractWithCustomerExcludingAssessedTax" in res.output
