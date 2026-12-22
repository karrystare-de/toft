"""Workbooks that would cost far more memory than their size: a part that expands far more
than a spreadsheet does, more bytes unpacked or more shared strings than the config allows,
and a row wider than Excel's last column. Each is refused before openpyxl reads what it
would hold, never naming a cell's value."""

from __future__ import annotations

import zipfile
from pathlib import Path

import openpyxl
import pytest

from toft.core.errors import ErrorCategory
from toft_files.configs import FilesConfig

from .files_helpers import book, capped, error, fetch, never_shown, ok, rewrite, spy_rows

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SHARED = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"


def test_the_limits_default_to_10_gib_unpacked_and_512_mib_of_shared_strings():
    config = FilesConfig()
    assert (config.max_unpack_bytes, config.max_shared_strings_bytes) == (10 * 2**30, 512 * 2**20)


def shared(path: Path, strings: str, part: str = "xl/sharedStrings.xml") -> Path:
    """The workbook at `path` with B2 shared string 0 and `strings` (the <si> items) as its
    shared strings, at `part` as its [Content_Types].xml names it."""
    override = f'<Override PartName="/{part}" ContentType="{SHARED}"/>'
    rewrite(path, "[Content_Types].xml", lambda t: t.replace("</Types>", override + "</Types>"))
    rewrite(
        path,
        "xl/worksheets/sheet1.xml",
        lambda t: t.replace(
            '<c r="B2" t="inlineStr"><is><t>placeholder</t></is></c>',
            '<c r="B2" t="s"><v>0</v></c>',
        ),
    )
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr(part, f'<sst xmlns="{MAIN}">{strings}</sst>')
    return path


def refused_before_loading(monkeypatch) -> None:
    """openpyxl never opens the workbook: the refusal comes first."""

    def load(*args, **kwargs):
        raise AssertionError("the workbook was loaded")

    monkeypatch.setattr(openpyxl, "load_workbook", load)


def test_shared_strings_are_read_at_any_part_the_workbook_names(s):
    """The workbooks the tests below refuse are real ones: with the default limits they read."""
    for name, part in (("a.xlsx", "xl/sharedStrings.xml"), ("b.xlsx", "xl/strings/other.xml")):
        shared(book(s, name, [["id", "name"], [1, "placeholder"]]), "<si><t>abc</t></si>", part)
        assert ok(fetch(s, name)).value.to_pylist() == [{"id": 1, "name": "abc"}], part


def test_a_part_that_expands_far_more_than_a_spreadsheet_is_refused(s, monkeypatch):
    path = book(s, "bomb.xlsx", [["id", "name"], [1, "placeholder"]])
    shared(path, "<si><t>hunter2</t></si>" * 200_000)  # 4.6 MiB of text, a few KiB zipped
    refused_before_loading(monkeypatch)
    res = fetch(s, "bomb.xlsx")
    e = error(res)
    assert (e.code, e.category) == ("WORKBOOK_UNSAFE", ErrorCategory.INVALID_INPUT)
    assert "bomb.xlsx" in e.message and "xl/sharedStrings.xml" in e.message
    assert e.hint == (
        "The workbook expands far more than a spreadsheet does. Open and save it again in "
        "Excel, or export the sheet as CSV."
    )
    never_shown(s, res, "hunter2")


def test_a_bomb_is_refused_from_the_package_s_directory_alone(s):
    """The check reads the package's directory, never a part's bytes: a bomb costs no more
    to refuse than a small file."""
    from toft.core.errors import HandlerError
    from toft_files.configs import FilesConfig as Limits
    from toft_files.types.excel import package

    path = book(s, "bomb.xlsx", [["id", "name"], [1, "placeholder"]])
    shared(path, "<si><t>hunter2</t></si>" * 400_000)  # 9 MiB of text, a few KiB zipped

    def read(name: str) -> bytes:
        pytest.fail(f"{name} was read")

    with zipfile.ZipFile(path) as z, pytest.raises(HandlerError) as refused:
        package.refuse_unsafe(z.infolist(), read, "bomb.xlsx", Limits())
    assert refused.value.code == "WORKBOOK_UNSAFE"


@pytest.mark.parametrize("says", ["how many it holds", "one"])
def test_a_workbook_of_too_many_parts_is_refused_before_they_are_listed(s, monkeypatch, says):
    """A package of 300,000 empty parts cost 9 s and 440 MB to list (zipfile makes an object
    of each): past MAX_PARTS it is WORKBOOK_UNSAFE before zipfile makes one, whatever number
    its end record says (the cap patched: a real one needs 10,000 parts)."""
    from toft_files.types.excel import package

    assert package.MAX_PARTS == 10_000
    path = book(s, "many.xlsx", [["id"], [1]])
    with zipfile.ZipFile(path, "a") as z:
        for i in range(30):
            z.writestr(f"junk/{i}", b"")
        count = len(z.infolist())
    if says == "one":
        data = bytearray(path.read_bytes())
        end = data.rfind(b"PK\x05\x06")
        data[end + 8 : end + 12] = b"\x01\x00\x01\x00"
        path.write_bytes(bytes(data))
    real = zipfile.ZipInfo

    def listed(*args, **kwargs):
        raise AssertionError("zipfile listed the parts")

    monkeypatch.setattr(package, "MAX_PARTS", count - 1)
    monkeypatch.setattr(zipfile, "ZipInfo", listed)
    res = fetch(s, "many.xlsx")
    e = error(res)
    assert (e.code, e.category) == ("WORKBOOK_UNSAFE", ErrorCategory.INVALID_INPUT)
    assert e.message == (
        f"many.xlsx: its package lists more than {count - 1:_} parts, the most a workbook holds"
    )
    monkeypatch.setattr(package, "MAX_PARTS", count)  # as many as it may hold: read
    monkeypatch.setattr(zipfile, "ZipInfo", real)
    assert ok(fetch(s, "many.xlsx")).value.to_pylist() == [{"id": 1}]


def test_content_types_past_16_mib_are_refused_before_they_are_read(s, monkeypatch):
    """[Content_Types].xml is parsed whole to find the shared strings, so a declared size
    past what any workbook needs is WORKBOOK_UNSAFE before a byte of it is read (the cap
    patched: a real one would need a 16 MiB part)."""
    from toft_files.types.excel import package

    assert package.MAX_CONTENT_TYPES == 16 * 2**20
    path = book(s, "types.xlsx", [["id"], [1]])
    with zipfile.ZipFile(path) as z:
        size = z.getinfo("[Content_Types].xml").file_size
    monkeypatch.setattr(package, "MAX_CONTENT_TYPES", size - 1)
    refused_before_loading(monkeypatch)
    read = []
    real_read = zipfile.ZipFile.read
    monkeypatch.setattr(
        zipfile.ZipFile, "read", lambda z, name, *a: read.append(name) or real_read(z, name, *a)
    )
    e = error(fetch(s, "types.xlsx"))
    assert (e.code, e.category) == ("WORKBOOK_UNSAFE", ErrorCategory.INVALID_INPUT)
    assert e.message == (
        f"types.xlsx: its part [Content_Types].xml unpacks to {size} B, more than the "
        f"{size - 1} B a workbook's content types need"
    )
    assert "[Content_Types].xml" not in read
    monkeypatch.setattr(package, "MAX_CONTENT_TYPES", size)
    assert error(fetch(s, "types.xlsx")).code != "WORKBOOK_UNSAFE"  # load_workbook is patched


def test_a_workbook_that_unpacks_past_the_limit_is_too_large(monkeypatch):
    with capped(max_unpack_bytes=2_000) as s:
        book(s, "big.xlsx", [["id", "secret"], [1, "hunter2"]])
        refused_before_loading(monkeypatch)
        res = fetch(s, "big.xlsx")
        e = error(res)
        assert (e.code, e.category) == ("WORKBOOK_TOO_LARGE", ErrorCategory.INVALID_INPUT)
        assert "big.xlsx" in e.message and "max_unpack_bytes" in e.message
        assert "max_unpack_bytes" in e.hint and "CSV" in e.hint
        never_shown(s, res, "hunter2")


@pytest.mark.parametrize("part", ["xl/sharedStrings.xml", "xl/strings/other.xml"])
def test_shared_strings_past_the_limit_are_too_large(monkeypatch, part):
    """Wherever the workbook keeps them: openpyxl holds them in memory whole."""
    with capped(max_shared_strings_bytes=1_000) as s:
        path = book(s, "ss.xlsx", [["id", "name"], [1, "placeholder"]])
        shared(path, "".join(f"<si><t>hunter2 {i}</t></si>" for i in range(100)), part)
        refused_before_loading(monkeypatch)
        res = fetch(s, "ss.xlsx")
        e = error(res)
        assert (e.code, e.category) == ("WORKBOOK_TOO_LARGE", ErrorCategory.INVALID_INPUT)
        assert part in e.message and "max_shared_strings_bytes" in e.message
        assert "max_shared_strings_bytes" in e.hint and "CSV" in e.hint
        never_shown(s, res, "hunter2")


def test_a_row_wider_than_excel_s_last_column_is_refused(s, monkeypatch):
    """Counted as the sheet's XML streams, before openpyxl makes the row a tuple; it holds
    for a part stored without compression, which no ratio catches."""
    path = book(s, "wide.xlsx", [["id", "name"], [1, "a"]])
    cells = "<c/>" * 16_384 + '<c t="inlineStr"><is><t>hunter2</t></is></c>'
    rewrite(
        path,
        "xl/worksheets/sheet1.xml",
        lambda t: t.replace("</sheetData>", f'<row r="3">{cells}</row></sheetData>'),
    )

    def rows(asked):
        raise AssertionError("the sheet's rows were read")

    spy_rows(monkeypatch, rows)
    res = fetch(s, "wide.xlsx")
    e = error(res)
    assert (e.code, e.category) == ("EXCEL_ROW_TOO_WIDE", ErrorCategory.INVALID_INPUT)
    assert "wide.xlsx" in e.message and "sheet Data" in e.message and "row 3" in e.message
    never_shown(s, res, "hunter2")


def test_a_row_as_wide_as_excel_allows_is_read(s):
    path = book(s, "xfd.xlsx", [["id", "name"], [1, "a"]])
    rewrite(
        path,
        "xl/worksheets/sheet1.xml",
        lambda t: t.replace("</sheetData>", '<row r="3">' + "<c/>" * 16_384 + "</row></sheetData>"),
    )
    assert ok(fetch(s, "xfd.xlsx")).value.to_pylist() == [{"id": 1, "name": "a"}]


def test_a_zip64_package_s_parts_are_counted(tmp_path, monkeypatch):
    """Past 65,535 parts the end record says 0xFFFF and zip64's record says where they are."""
    from toft.core.errors import HandlerError
    from toft_files.types.excel import package

    monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 3)  # zipfile writes zip64's records
    path = tmp_path / "z.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        for i in range(5):
            z.writestr(f"part/{i}", b"")
    data = bytearray(path.read_bytes())  # the counts as a package past 65,535 parts has them
    end = data.rfind(b"PK\x05\x06")
    data[end + 8 : end + 12] = b"\xff\xff\xff\xff"
    path.write_bytes(bytes(data))
    monkeypatch.setattr(package, "MAX_PARTS", 4)
    with path.open("rb") as raw, pytest.raises(HandlerError) as refused:
        package.refuse_too_many(raw, "z.xlsx")
    assert refused.value.code == "WORKBOOK_UNSAFE" and "more than 4 parts" in refused.value.message
    monkeypatch.setattr(package, "MAX_PARTS", 5)
    with path.open("rb") as raw:
        package.refuse_too_many(raw, "z.xlsx")
        assert raw.tell() == 0


def test_the_workbook_s_file_is_closed_when_closing_openpyxl_fails(s, monkeypatch):
    """The sheet's rows, their stream, the workbook and the file are each closed, though one
    before fails."""
    book(s, "c.xlsx", [["id"], [1]])
    files: list = []
    load = openpyxl.load_workbook

    def failing_close(source, *args, **kwargs):
        files.append(source)
        wb = load(source, *args, **kwargs)

        def close():
            raise RuntimeError("closing failed")

        wb.close = close
        return wb

    monkeypatch.setattr(openpyxl, "load_workbook", failing_close)
    res = fetch(s, "c.xlsx")
    assert error(res).category is ErrorCategory.INTERNAL
    assert files and all(f.closed for f in files)
