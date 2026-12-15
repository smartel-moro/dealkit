from pathlib import Path

from typer.testing import CliRunner

from dealkit import cli
from dealkit.comps import CompsResult
from tests.test_excel import company

runner = CliRunner()


class FakeRecalc:
    formulas = filled = 3
    errors: dict = {}
    ok = True

    def summary(self):
        return "Recalculated 3/3 formulas with LibreOffice"


def test_parse_peers_accepts_space_comma_and_repeated_forms():
    assert cli.parse_peers(["GOOGL"], ["AAPL", "AMZN", "META"]) == ["GOOGL", "AAPL", "AMZN", "META"]
    assert cli.parse_peers(["googl,aapl"], []) == ["GOOGL", "AAPL"]
    assert cli.parse_peers(["GOOGL", "AAPL"], []) == ["GOOGL", "AAPL"]
    assert cli.parse_peers(["GOOGL", "googl"], []) == ["GOOGL"]
    assert cli.parse_peers(None, []) == []


def test_comps_command_passes_space_separated_peers_and_writes_file(monkeypatch, tmp_path):
    monkeypatch.setenv("DEALKIT_USER_AGENT", "dealkit-tests/0 (tests@example.com)")
    captured = {}

    def fake_run(target, peers, cache=None, user_agent=None, on_progress=None):
        captured["target"], captured["peers"], captured["user_agent"] = target, peers, user_agent
        return CompsResult(target=company("MSFT", "Microsoft"),
                           peers=[company(p, p) for p in peers], market_as_of="2026-12-13T20:00+00:00")

    def fake_write(target, peers, path, **kwargs):
        captured["warnings"] = kwargs.get("warnings")
        captured["path"] = Path(path)
        Path(path).write_bytes(b"xlsx")
        return Path(path)

    monkeypatch.setattr(cli, "run_comps", fake_run)
    monkeypatch.setattr(cli, "write_comps_workbook", fake_write)
    monkeypatch.setattr(cli, "recalc_workbook", lambda p, **kw: FakeRecalc())
    out = tmp_path / "comps.xlsx"
    res = runner.invoke(cli.app, ["comps", "MSFT", "--peers", "GOOGL", "AAPL", "AMZN", "META", "--out", str(out)])
    assert res.exit_code == 0, res.output
    assert captured["target"] == "MSFT"
    assert captured["peers"] == ["GOOGL", "AAPL", "AMZN", "META"]
    assert captured["user_agent"] == "dealkit-tests/0 (tests@example.com)"
    assert captured["path"] == out
    assert "Wrote" in res.output


def test_comps_requires_peers():
    res = runner.invoke(cli.app, ["comps", "MSFT"])
    assert res.exit_code == 2


def test_tags_command_lists_revenue_tags():
    res = runner.invoke(cli.app, ["tags"], env={"COLUMNS": "250"})
    assert res.exit_code == 0
    assert "RevenueFromContractWithCustomerExcludingAssessedTax" in res.output


def test_comps_without_user_agent_exits_with_setup_help(monkeypatch):
    monkeypatch.delenv("DEALKIT_USER_AGENT", raising=False)
    res = runner.invoke(cli.app, ["comps", "MSFT", "--peers", "GOOGL"])
    assert res.exit_code == 2
    assert "DEALKIT_USER_AGENT" in res.output and "export" in res.output and "--user-agent" in res.output


def test_comps_rejects_user_agent_without_email(monkeypatch):
    monkeypatch.delenv("DEALKIT_USER_AGENT", raising=False)
    res = runner.invoke(cli.app, ["comps", "MSFT", "--peers", "GOOGL", "--user-agent", "dealkit"])
    assert res.exit_code == 2 and "contact email" in res.output


def test_tags_and_clear_cache_need_no_user_agent(monkeypatch, tmp_path):
    monkeypatch.delenv("DEALKIT_USER_AGENT", raising=False)
    monkeypatch.setenv("DEALKIT_CACHE_DIR", str(tmp_path))
    assert runner.invoke(cli.app, ["tags"], env={"COLUMNS": "250"}).exit_code == 0
    assert runner.invoke(cli.app, ["clear-cache"]).exit_code == 0


# --- dcf ------------------------------------------------------------------------------------------

def test_dcf_command_writes_the_workbook_and_prints_the_summary(monkeypatch, tmp_path):
    from tests.test_dcf_excel import result
    monkeypatch.setenv("DEALKIT_USER_AGENT", "dealkit-tests/0 (tests@example.com)")
    res_ = result()
    captured = {}

    def fake_run(ticker, cache=None, user_agent=None, on_progress=None):
        captured["ticker"], captured["user_agent"] = ticker, user_agent
        return res_

    def fake_write(r, path, **kwargs):
        captured["path"] = Path(path)
        Path(path).write_bytes(b"xlsx")
        return Path(path)

    monkeypatch.setattr(cli, "run_dcf", fake_run)
    monkeypatch.setattr(cli, "write_dcf_workbook", fake_write)
    monkeypatch.setattr(cli, "recalc_workbook", lambda p, **kw: FakeRecalc())
    out = tmp_path / "dcf.xlsx"
    res = runner.invoke(cli.app, ["dcf", "tgt", "--out", str(out)], env={"COLUMNS": "200"})
    assert res.exit_code == 0, res.output
    assert captured["ticker"] == "tgt" and captured["path"] == out
    assert captured["user_agent"] == "dealkit-tests/0 (tests@example.com)"
    for text in ("WACC", "Drivers", "Perpetuity growth", "Exit multiple", "Implied", "Upside", "TV/EV", "Wrote",
                 "Recalculated 3/3", "Assumptions, WACC, DCF, Sources, Tag Map"):
        assert text in res.output, text
    quiet = runner.invoke(cli.app, ["dcf", "TGT", "--out", str(out), "--no-recalc"], env={"COLUMNS": "200"})
    assert quiet.exit_code == 0 and "Recalculated" not in quiet.output


def test_dcf_default_output_name_and_missing_ebit_message(monkeypatch, tmp_path):
    from dealkit.dcf import DcfInputError
    monkeypatch.setenv("DEALKIT_USER_AGENT", "dealkit-tests/0 (tests@example.com)")
    monkeypatch.chdir(tmp_path)

    def boom(*args, **kwargs):
        raise DcfInputError("cannot build a DCF without EBIT")

    monkeypatch.setattr(cli, "run_dcf", boom)
    res = runner.invoke(cli.app, ["dcf", "XYZ"])
    assert res.exit_code == 1 and "EBIT" in res.output

    from tests.test_dcf_excel import result
    monkeypatch.setattr(cli, "run_dcf", lambda *a, **k: result())
    monkeypatch.setattr(cli, "write_dcf_workbook", lambda r, p, **k: Path(p).write_bytes(b"x") or Path(p))
    res = runner.invoke(cli.app, ["dcf", "TGT", "--no-recalc"])
    assert res.exit_code == 0, res.output
    assert "dcf_TGT_" in res.output and ".xlsx" in res.output


def test_dcf_without_user_agent_exits_with_setup_help(monkeypatch):
    monkeypatch.delenv("DEALKIT_USER_AGENT", raising=False)
    res = runner.invoke(cli.app, ["dcf", "MSFT"])
    assert res.exit_code == 2 and "DEALKIT_USER_AGENT" in res.output
