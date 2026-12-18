from __future__ import annotations

import pytest

from tool_harness import load_util, run_util

pypdf = pytest.importorskip("pypdf")
pt = load_util("pdftools")


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(pt, "DEFAULT_ENV", tmp_path / "none")


def text_pdf(path, pages, password=None):
    """A real PDF with one line of text per page, written by hand so no PDF writer is needed."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None,
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]  # fmt: skip
    kids = []
    for text in pages:
        stream = text if text.startswith("RAW ") else f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET"
        stream = stream.removeprefix("RAW ")
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents "
                       f"{content} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")  # fmt: skip
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    body, offsets = b"%PDF-1.4\n", []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    body += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    path.write_bytes(body)
    if password:
        reader = pypdf.PdfReader(path)
        writer = pypdf.PdfWriter(clone_from=reader)
        writer.encrypt(password)
        with path.open("wb") as handle:
            writer.write(handle)
    return path


def texts(path):
    return [p.extract_text().strip() for p in pypdf.PdfReader(path).pages]


def go(args, capsys, env=None):
    return run_util(pt, args, env or {}, capsys)


def test_page_list():
    assert pt.page_list("3,1-2,9-", 10) == [2, 0, 1, 8, 9]
    for bad in ("0", "4-2", "11", "x", "1-20"):
        with pytest.raises(pt.UtilError):
            pt.page_list(bad, 10)


def test_merge_and_pages(tmp_path, capsys):
    a = text_pdf(tmp_path / "a.pdf", ["One", "Two"])
    b = text_pdf(tmp_path / "b.pdf", ["Three"])
    out = tmp_path / "all.pdf"
    code, data, _ = go(["merge", str(a), str(b), "-o", str(out)], capsys)
    assert code == 0 and texts(out) == ["One", "Two", "Three"]
    code, _, _ = go(["pages", str(out), "--pages", "3,1", "-o", str(tmp_path / "p.pdf")], capsys)
    assert code == 0 and texts(tmp_path / "p.pdf") == ["Three", "One"]


def test_split_every_and_ranges(tmp_path, capsys):
    src = text_pdf(tmp_path / "r.pdf", ["A", "B", "C"])
    code, data, _ = go(["split", str(src), "-o", str(tmp_path / "e")], capsys)
    assert code == 0 and sorted(p.name for p in (tmp_path / "e").iterdir()) == [
        "r_p1.pdf",
        "r_p2.pdf",
        "r_p3.pdf",
    ]
    code, data, _ = go(["split", str(src), "--ranges", "1-2,3-", "-o", str(tmp_path / "g")], capsys)
    assert [f["pages"] for f in data["result"]["files"]] == [[1, 2], [3]]
    assert texts(tmp_path / "g" / "r_p1-2.pdf") == ["A", "B"]


def test_rotate(tmp_path, capsys):
    src = text_pdf(tmp_path / "s.pdf", ["A", "B"])
    out = tmp_path / "o.pdf"
    code, _, _ = go(["rotate", str(src), "--angle", "-90", "--pages", "2", "-o", str(out)], capsys)
    pages = pypdf.PdfReader(out).pages
    assert code == 0 and pages[0].rotation == 0 and pages[1].rotation == 270


def test_text_to_stdout_and_file(tmp_path, capsys):
    src = text_pdf(tmp_path / "t.pdf", ["Hello", "World"])
    code, data, _ = go(["text", str(src)], capsys)
    assert code == 0 and "Hello" in data["result"]["text"] and "World" in data["result"]["text"]
    code, _, _ = go(["text", str(src), "--pages", "2", "-o", str(tmp_path / "t.txt")], capsys)
    assert (tmp_path / "t.txt").read_text(encoding="utf-8").strip() == "World"


def test_password(tmp_path, capsys):
    password = "pw-" + "pdf1"
    src = text_pdf(tmp_path / "x.pdf", ["Secret"], password=password)
    code, data, raw = go(["text", str(src)], capsys)
    assert code == 3 and data["error"]["code"] == "PASSWORD"
    code, data, raw = go(["text", str(src)], capsys, {"PDFTOOLS_PASSWORD": password})
    assert code == 0 and "Secret" in data["result"]["text"] and "pdf1" not in raw


GRID = "RAW " + " ".join(
    [f"72 {y} m 272 {y} l S" for y in (700, 670, 640)]
    + [f"{x} 700 m {x} 640 l S" for x in (72, 172, 272)]
    + [
        "BT /F1 12 Tf 80 680 Td (Name) Tj ET",
        "BT /F1 12 Tf 180 680 Td (Qty) Tj ET",
        "BT /F1 12 Tf 80 650 Td (Pen) Tj ET",
        "BT /F1 12 Tf 180 650 Td (3) Tj ET",
    ]
)


def test_tables_to_csv_and_excel(tmp_path, capsys):
    pytest.importorskip("pdfplumber")
    openpyxl = pytest.importorskip("openpyxl")
    src = text_pdf(tmp_path / "inv.pdf", [GRID])
    code, data, _ = go(["tables", str(src), "-o", str(tmp_path / "csv")], capsys)
    assert code == 0 and data["result"]["tables"] == [{"name": "p1_t1", "rows": 2}]
    text = (tmp_path / "csv" / "inv_p1_t1.csv").read_text(encoding="utf-8-sig")
    assert text.splitlines() == ["Name,Qty", "Pen,3"]
    code, _, _ = go(["tables", str(src), "-o", str(tmp_path / "t.xlsx")], capsys)
    rows = list(openpyxl.load_workbook(tmp_path / "t.xlsx")["p1_t1"].iter_rows(values_only=True))
    assert rows == [("Name", "Qty"), ("Pen", "3")]


def test_tables_find_none_and_warn(tmp_path, capsys):
    pytest.importorskip("pdfplumber")
    src = text_pdf(tmp_path / "t.pdf", ["No table here"])
    code, data, _ = go(["tables", str(src), "-o", str(tmp_path / "t.xlsx")], capsys)
    assert code == 0 and data["result"]["tables"] == [] and data["warnings"]


def test_info(tmp_path, capsys):
    src = text_pdf(tmp_path / "i.pdf", ["A", "B"])
    code, data, _ = go(["info", str(src)], capsys)
    assert (
        code == 0 and data["result"]["pages"] == 2 and data["result"]["page_size_pt"] == [612, 792]
    )


def test_bad_input(tmp_path, capsys):
    a = text_pdf(tmp_path / "a.pdf", ["A"])
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"nope")
    taken = tmp_path / "taken.pdf"
    taken.write_bytes(b"keep")
    cases = [
        ([], "BAD_INPUT"),
        (["glue", str(a)], "BAD_INPUT"),
        (["merge"], "BAD_INPUT"),
        (["merge", str(a), "-o", str(tmp_path / "o.pdf")], "BAD_INPUT"),
        (["merge", str(a), str(a), "-o", str(taken)], "BAD_INPUT"),
        (["pages", str(a), "-o", str(tmp_path / "o.pdf")], "BAD_INPUT"),
        (["pages", str(a), "--pages", "5", "-o", str(tmp_path / "o.pdf")], "BAD_INPUT"),
        (["rotate", str(a), "--angle", "45", "-o", str(tmp_path / "o.pdf")], "BAD_INPUT"),
        (["text", str(junk)], "BAD_PDF"),
        (["text", str(tmp_path / "none.pdf")], "BAD_INPUT"),
    ]
    for args, err in cases:
        code, data, _ = go(args, capsys)
        assert code == 2 and data["error"]["code"] == err, args
    assert taken.read_bytes() == b"keep"


def test_process_called_directly(tmp_path, capsys):
    """The importable interface: the password comes in Config and the caller names the
    output; text without an output comes back in the result. Nothing is printed."""
    a = text_pdf(tmp_path / "a.pdf", ["One"])
    b = text_pdf(tmp_path / "b.pdf", ["Two"])
    out = tmp_path / "ab.pdf"
    found = pt.process(pt.Config(), pt.Params(action="merge", inputs=(a, b), output=out))
    assert found["pages"] == 2 and texts(out) == ["One", "Two"]
    assert "One" in pt.process(pt.Config(), pt.Params(action="text", inputs=(out,)))["text"]
    password = "pw-" + "pdf2"
    locked = text_pdf(tmp_path / "s.pdf", ["Hidden"], password=password)
    with pytest.raises(pt.UtilError) as failed:
        pt.process(pt.Config(), pt.Params(action="info", inputs=(locked,)))
    assert failed.value.code == "PASSWORD"
    found = pt.process(pt.Config(password=password), pt.Params(action="info", inputs=(locked,)))
    assert found["encrypted"] is True and found["pages"] == 1
    assert capsys.readouterr() == ("", "")


# What main printed for the same runs (the review's comparison cases): the kit interface keeps it.
def test_a_placeholder_password_counts_as_unset(tmp_path, capsys):
    a = text_pdf(tmp_path / "a.pdf", ["One", "Two"])
    assert pt.main(["info", str(a)], {"PDFTOOLS_PASSWORD": "<password>"}) == 0
    assert capsys.readouterr().out.startswith(f"{a.name}: 2 page(s), ")


def test_a_merge_says_each_file_as_it_reads_it_and_its_json_lists_none(tmp_path, capsys):
    a = text_pdf(tmp_path / "a.pdf", ["One", "Two"])
    b = text_pdf(tmp_path / "b.pdf", ["Bee"])
    out = tmp_path / "all.pdf"
    code, data, _ = go(["merge", str(a), str(b), "-o", str(out)], capsys)
    assert (code, data["result"]) == (0, {"output": str(out), "pages": 3})
    assert pt.main(["merge", str(a), str(tmp_path / "nope.pdf"), "-o", str(out), "--force"], {})
    assert capsys.readouterr().out == "  a.pdf: 2 page(s)\n"


def test_table_lines_say_rows_and_columns(tmp_path, capsys):
    pytest.importorskip("pdfplumber")
    src = text_pdf(tmp_path / "grid.pdf", [GRID])
    assert pt.main(["tables", str(src), "-o", str(tmp_path / "tables")], {}) == 0
    assert capsys.readouterr().out == (
        f"  p1_t1: 2 row(s) x 2 column(s)\nwrote {tmp_path / 'tables'}\n"
    )


def test_each_file_field_says_what_is_written(tmp_path, capsys):
    """-o names a file for merge, pages, rotate, text and tables to .xlsx (``output``), and a
    folder for split and tables as CSV (``folder``, which has no argument of its own)."""
    markers = {f.name: f.metadata.get("file") for f in pt.dataclasses.fields(pt.Params)}
    assert (markers["output"], markers["folder"]) == ("output", "output_dir")
    a = text_pdf(tmp_path / "a.pdf", ["One", "Two"])
    found = pt.process(pt.Config(), pt.Params(action="split", inputs=(a,), folder=tmp_path / "p"))
    assert [f["file"] for f in found["files"]] == [
        str(tmp_path / "p" / "a_p1.pdf"),
        str(tmp_path / "p" / "a_p2.pdf"),
    ]
    with pytest.raises(pt.UtilError) as failed:
        pt.process(pt.Config(), pt.Params(action="split", inputs=(a,), output=tmp_path / "p"))
    assert failed.value.hint == "Give `folder` (-o on the command line)."
