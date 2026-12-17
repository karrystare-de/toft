"""Inputs that make the data reader block (template/blocks/data_reader.py) stop, shared by the
utilities that carry it: convert, dataprofile, dedupe, fileql and others.

Each utility's tests name the codes they try, so the kit contract sees them:

    @pytest.mark.parametrize("code", ["FILE_NOT_FOUND", "UNREADABLE", "NO_SHEET"])
    def test_unreadable_inputs(code, tmp_path, capsys):
        path, flags = bad_source(code, tmp_path)
        got, data, _ = run_util(module, [path, *flags], {}, capsys)
        assert (got, data["error"]["code"]) == (2, code)
"""

from __future__ import annotations

from pathlib import Path

import openpyxl


def bad_source(code: str, folder: Path) -> tuple[str, list[str]]:
    """A source under ``folder`` and the reader flags with it that stop the reader with
    ``code``: FILE_NOT_FOUND, UNSUPPORTED_FORMAT, UNREADABLE, NO_SHEET or BAD_SETTING."""
    if code == "FILE_NOT_FOUND":
        return str(folder / "missing.csv"), []
    if code == "UNSUPPORTED_FORMAT":
        old = folder / "old.xls"
        old.write_bytes(b"\xd0\xcf\x11\xe0")
        return str(old), []
    if code == "UNREADABLE":
        broken = folder / "broken.parquet"
        broken.write_bytes(b"not a parquet file")
        return str(broken), []
    if code == "NO_SHEET":
        book = openpyxl.Workbook()
        book.active.title = "Sales"
        book.active.append(["id", "name"])
        book.active.append([1, "An"])
        path = folder / "book.xlsx"
        book.save(path)
        return str(path), ["--sheet", "Missing"]
    if code == "BAD_SETTING":
        plain = folder / "plain.csv"
        plain.write_text("id,name\n1,An\n", encoding="utf-8")
        return str(plain), ["--encoding", "no-such-codec"]
    raise ValueError(f"no bad source for {code}")
