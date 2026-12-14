"""Fill in cached formula values with a headless LibreOffice recalculation.

openpyxl writes formulas without results, so anything that reads cached
values (pandas, GitHub's file preview, macOS Quick Look, ``load_workbook(
data_only=True)``) sees empty cells until Excel has opened and saved the
file. LibreOffice recalculates a *copy*; only the values it computed are
spliced into the original workbook's XML, so the styling dealkit wrote is
untouched and the formulas stay live.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

SOFFICE_ENV = "DEALKIT_SOFFICE"
_CANDIDATES = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/opt/homebrew/bin/soffice",
    "/usr/bin/soffice",
    "/usr/bin/libreoffice",
    "/usr/lib/libreoffice/program/soffice",
    "/snap/bin/libreoffice",
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
)
INSTALL_HINT = (
    "LibreOffice not found, so the workbook has formulas but no cached values until Excel opens it. "
    "Install it (macOS: brew install --cask libreoffice; Debian/Ubuntu: apt install libreoffice-calc; "
    f"Windows: libreoffice.org) or point {SOFFICE_ENV} at the soffice binary."
)
_ERROR_VALUES = {"#DIV/0!", "#N/A", "#NAME?", "#NULL!", "#NUM!", "#REF!", "#VALUE!", "#GETTING_DATA"}
_FORMULA_CELL = re.compile(
    r'<c r="(?P<ref>[A-Z]{1,3}\d+)"(?P<attrs>[^>]*)>(?P<f><f\b[^>]*>.*?</f>|<f\b[^>]*/>)(?:<v>.*?</v>|<v/>)?</c>',
    re.S,
)


class RecalcError(RuntimeError):
    """LibreOffice is missing or did not produce a recalculated workbook."""


@dataclass
class RecalcResult:
    soffice: str
    formulas: int                       # formula cells found in the workbook
    filled: int                         # cells that received a cached value
    errors: dict[str, str] = field(default_factory=dict)   # "Sheet!A1" -> "#DIV/0!"

    @property
    def ok(self) -> bool:
        return not self.errors and self.filled == self.formulas

    def summary(self) -> str:
        s = f"Recalculated {self.filled}/{self.formulas} formulas with LibreOffice"
        if self.errors:
            cells = ", ".join(f"{k} {v}" for k, v in list(self.errors.items())[:5])
            s += f"; {len(self.errors)} error cell(s): {cells}"
        return s


def find_soffice(explicit: Optional[str] = None) -> Optional[str]:
    """The LibreOffice binary: explicit path, then $DEALKIT_SOFFICE, PATH, then the usual install spots."""
    for cand in (explicit, os.environ.get(SOFFICE_ENV)):
        if cand and Path(cand).is_file():
            return cand
    for name in ("soffice", "libreoffice"):
        hit = shutil.which(name)
        if hit:
            return hit
    for cand in _CANDIDATES:
        if Path(cand).is_file():
            return cand
    return None


def recalc_workbook(path, soffice: Optional[str] = None, timeout: float = 120) -> RecalcResult:
    """Recalculate ``path`` in place: LibreOffice computes on a copy, values are spliced back."""
    exe = find_soffice(soffice)
    if exe is None:
        raise RecalcError(INSTALL_HINT)
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix="dealkit-recalc-") as tmp:
        work = Path(tmp)
        src = work / "src" / path.name
        src.parent.mkdir()
        shutil.copy2(path, src)
        computed = _computed_values(_recalculated_copy(exe, src, work, timeout))
        formulas, filled, errors = splice_values(path, computed)
    return RecalcResult(exe, formulas, filled, errors)


# --- LibreOffice ----------------------------------------------------------------------

def _recalculated_copy(soffice: str, src: Path, work: Path, timeout: float) -> Path:
    outdir = work / "out"
    outdir.mkdir()
    profile = work / "profile"       # private profile: works alongside a running LibreOffice
    cmd = [soffice, "--headless", "--norestore", "--nologo", "--nolockcheck",
           f"-env:UserInstallation={profile.as_uri()}",
           "--convert-to", "xlsx", "--outdir", str(outdir), str(src)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise RecalcError(f"LibreOffice timed out after {timeout:.0f}s") from e
    out = outdir / src.name
    if not out.is_file():
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RecalcError(f"LibreOffice did not produce a workbook (exit {proc.returncode}): {tail}")
    return out


def _computed_values(path: Path) -> dict[str, dict[str, object]]:
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    return {ws.title: {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None}
            for ws in wb.worksheets}


# --- splicing values into the original ----------------------------------------------

def _sheet_parts(z: zipfile.ZipFile) -> dict[str, str]:
    """sheet name -> zip member path, from workbook.xml and its rels."""
    wb = z.read("xl/workbook.xml").decode("utf-8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    targets = {}
    for rel in re.finditer(r"<Relationship\b[^>]*>", rels):
        rid = re.search(r'\bId="([^"]+)"', rel.group(0))
        tgt = re.search(r'\bTarget="([^"]+)"', rel.group(0))
        if rid and tgt:
            t = tgt.group(1)
            targets[rid.group(1)] = t.lstrip("/") if t.startswith("/") else "xl/" + t
    out = {}
    for sh in re.finditer(r"<sheet\b[^>]*>", wb):
        name = re.search(r'\bname="([^"]*)"', sh.group(0))
        rid = re.search(r'\br:id="([^"]+)"', sh.group(0))
        if name and rid and rid.group(1) in targets:
            out[_unescape(name.group(1))] = targets[rid.group(1)]
    return out


def _unescape(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
             .replace("&apos;", "'").replace("&amp;", "&"))


def _cell_xml(ref: str, attrs: str, formula: str, value) -> tuple[str, Optional[str]]:
    """Rebuild one formula cell with a cached value. Returns (xml, error_or_None)."""
    attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
    err = None
    if isinstance(value, bool):
        t, v = ' t="b"', "1" if value else "0"
    elif isinstance(value, (int, float)):
        t, v = "", repr(float(value)) if isinstance(value, float) else str(value)
    elif isinstance(value, (datetime, date)):
        from openpyxl.utils.datetime import to_excel
        t, v = "", repr(float(to_excel(value)))
    else:
        text = str(value)
        if text in _ERROR_VALUES:
            t, v, err = ' t="e"', text, text
        else:
            t, v = ' t="str"', escape(text)
    return f'<c r="{ref}"{attrs}{t}>{formula}<v>{v}</v></c>', err


def splice_values(path, computed: dict[str, dict[str, object]]) -> tuple[int, int, dict[str, str]]:
    """Write ``computed[sheet][coord]`` into the formula cells of ``path`` as cached values.

    Only formula cells change; everything else in the package is copied byte
    for byte. Returns (formula_cells, filled, errors).
    """
    path = Path(path)
    formulas = filled = 0
    errors: dict[str, str] = {}
    replaced: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as z:
        for sheet, part in _sheet_parts(z).items():
            values = computed.get(sheet, {})
            xml = z.read(part).decode("utf-8")

            def fill(m: re.Match) -> str:
                nonlocal formulas, filled
                formulas += 1
                value = values.get(m.group("ref"))
                if value is None:
                    return m.group(0)
                filled += 1
                cell, err = _cell_xml(m.group("ref"), m.group("attrs"), m.group("f"), value)
                if err:
                    errors[f"{sheet}!{m.group('ref')}"] = err
                return cell

            new = _FORMULA_CELL.sub(fill, xml)
            if new != xml:
                replaced[part] = new.encode("utf-8")
        if replaced:
            tmp = path.with_suffix(path.suffix + ".tmp")
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
                for item in z.infolist():
                    data = replaced.get(item.filename) or z.read(item.filename)
                    out.writestr(item, data)
    if replaced:
        os.replace(tmp, path)
    return formulas, filled, errors
