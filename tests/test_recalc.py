import os

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from dealkit import recalc


def _book(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Comps Sheet"
    ws["A1"] = 2
    ws["A2"] = "=A1*2"
    ws["A3"] = '=IFERROR(IF(A1<=0,"NM",A1/A1),"n/a")'
    ws["A4"] = "=1/0"
    ws["A2"].font = Font(name="Arial", color="FF0000FF")
    ws["A2"].number_format = '0.0"x"'
    wb.create_sheet("Other")["B2"] = "=1+1"
    wb.save(path)


def test_find_soffice_prefers_explicit_then_env(tmp_path, monkeypatch):
    fake = tmp_path / "soffice"
    fake.write_text("")
    monkeypatch.setenv(recalc.SOFFICE_ENV, str(fake))
    assert recalc.find_soffice() == str(fake)
    other = tmp_path / "other"
    other.write_text("")
    assert recalc.find_soffice(str(other)) == str(other)
    assert recalc.find_soffice(str(tmp_path / "missing")) == str(fake)   # bad explicit path falls through


def test_splice_fills_cached_values_and_keeps_formulas_and_styles(tmp_path):
    p = tmp_path / "b.xlsx"
    _book(p)
    assert load_workbook(p, data_only=True)["Comps Sheet"]["A2"].value is None   # openpyxl: no cached values
    formulas, filled, errors = recalc.splice_values(
        p, {"Comps Sheet": {"A1": 2, "A2": 4, "A3": 1.0, "A4": "#DIV/0!"}, "Other": {"B2": 2}})
    assert (formulas, filled) == (4, 4)
    assert errors == {"Comps Sheet!A4": "#DIV/0!"}
    vals = load_workbook(p, data_only=True)
    assert vals["Comps Sheet"]["A2"].value == 4 and vals["Other"]["B2"].value == 2
    assert vals["Comps Sheet"]["A4"].value == "#DIV/0!"
    live = load_workbook(p)
    assert live["Comps Sheet"]["A2"].value == "=A1*2"
    assert live["Comps Sheet"]["A2"].font.name == "Arial" and live["Comps Sheet"]["A2"].font.color.rgb == "FF0000FF"
    assert live["Comps Sheet"]["A2"].number_format == '0.0"x"'


def test_splice_strings_and_partial_results(tmp_path):
    p = tmp_path / "b.xlsx"
    _book(p)
    formulas, filled, errors = recalc.splice_values(p, {"Comps Sheet": {"A3": "n/a"}})
    assert (formulas, filled, errors) == (4, 1, {})
    assert load_workbook(p, data_only=True)["Comps Sheet"]["A3"].value == "n/a"
    assert load_workbook(p, data_only=True)["Comps Sheet"]["A2"].value is None


def test_recalc_workbook_without_soffice_raises(tmp_path, monkeypatch):
    p = tmp_path / "b.xlsx"
    _book(p)
    monkeypatch.setattr(recalc, "find_soffice", lambda explicit=None: None)
    with pytest.raises(recalc.RecalcError, match="LibreOffice not found"):
        recalc.recalc_workbook(p)


@pytest.mark.skipif(recalc.find_soffice() is None, reason="LibreOffice not installed")
def test_recalc_workbook_end_to_end(tmp_path):
    p = tmp_path / "b.xlsx"
    _book(p)
    res = recalc.recalc_workbook(p)
    assert res.formulas == 4 and res.filled == 4
    assert res.errors == {"Comps Sheet!A4": "#DIV/0!"}
    vals = load_workbook(p, data_only=True)["Comps Sheet"]
    assert vals["A2"].value == 4 and vals["A3"].value == 1.0
    assert "4/4" in res.summary() and "#DIV/0!" in res.summary()
