"""httpapi.download: the file an API answers with, read in pieces into the call's temp scope and
moved into place by storage; its name, and what is refused while planning, before the file is
read, and by storage."""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path

import pytest

from toft.core.tenant import toft_home
from toft.testing import FakeAnswer, failed, fill_disk, ok, plan_of
from toft.testing import http_answer as answer
from toft.testing import http_broken as broken

from .conftest import SECRET, add_http

DATA = bytes(range(256)) * 40


@pytest.fixture
def out(s) -> str:
    ok(s.dispatch("storage.create", scope="exports", classification="internal"))
    return "exports"


def exports() -> Path:
    return toft_home() / "tenants" / "t" / "files" / "exports"


def temp_files() -> list[Path]:
    return [p for p in toft_home().rglob("temp/scopes/*/*") if p.is_file()]


def download(s, crm: str, path: str = "/files/report.xlsx", **params):
    return s.dispatch(
        "httpapi.download", profile=crm, path=path, **{"to_scope": "exports", **params}
    )


def test_a_file_is_written_through_storage_with_its_size_and_sha256(s, server, crm, out):
    server.on(
        "/base/files/report.xlsx",
        FakeAnswer(200, {"Content-Length": str(len(DATA))}, [DATA[:7000], DATA[7000:]]),
    )
    res = ok(download(s, crm, params={"y": 2026}, to_dir="in/{date}"))
    (row,) = res.report["files"]
    written = exports() / row["to_dir"] / "report.xlsx"
    assert written.read_bytes() == DATA
    assert row == {
        "source": "report.xlsx", "to_scope": "exports", "to_dir": row["to_dir"],
        "to_name": "report.xlsx", "size": len(DATA), "sha256": hashlib.sha256(DATA).hexdigest(),
        "action": "written",
    }  # fmt: skip
    assert (res.report["profile"], res.report["bytes"]) == (crm, len(DATA))
    assert res.classification == "internal" and temp_files() == []
    assert server.targets == ["/base/files/report.xlsx?y=2026"]
    assert server.headers()["accept"] == "*/*"


def test_a_post_can_ask_for_a_file(s, server, crm, out):
    server.on("/base/export", answer(b"a,b\n1,2\n", content_disposition='filename="x.csv"'))
    ok(download(s, crm, "/export", method="POST", body={"ids": ["{{id}}"]}, binds={"id": 7}))
    assert server.sent[0].body == b'{"ids": [7]}'
    server.on("/base/export", answer(b"a,b\n", content_disposition='attachment; filename="x.csv"'))
    ok(download(s, crm, "/export", method="POST", if_exists="overwrite"))


# -- the name ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ('attachment; filename="orders 2026.csv"', "orders 2026.csv"),
        ("attachment; filename=orders.csv", "orders.csv"),
        ("inline; FileName=orders.csv", "orders.csv"),
        ("attachment; filename=x.csv; filename*=UTF-8''%C4%91%C6%A1n%20a.csv", "đơn a.csv"),
        ('attachment; filename="../../etc/passwd"', "passwd"),
        ('attachment; filename="..\\\\..\\\\win.ini"', "win.ini"),
        ('attachment; filename="C:\\\\Users\\\\x.csv"', "x.csv"),
        ("attachment; filename*=UTF-8''..%2F..%2Fup.csv", "up.csv"),
        ('attachment; filename="a:b*c?.csv"', "a_b_c_.csv"),
        ('attachment; filename="100%25.csv"', "100%25.csv"),
        ("đơn.csv".encode().decode("latin-1").join(('attachment; filename="', '"')), "đơn.csv"),
        ("attachment", "report"),  # no name in it: the path's last part
        ("attachment; filename=", "report"),
        ('attachment; filename="' + "a" * 5000 + '"', "report"),
        ("attachment; filename*=NOPE'x'%ff%fe.csv", None),
        (None, "report"),
    ],
)  # fmt: skip
def test_the_name_is_the_server_s_made_safe_else_the_path_s_last_part(
    s, server, crm, out, header, name
):
    more = {} if header is None else {"content_disposition": header}
    server.on("/base/v1/report", answer(b"x", **more))
    (row,) = ok(download(s, crm, "/v1/report")).report["files"]
    assert name is None or row["to_name"] == name
    assert [p.name for p in exports().rglob("*") if p.is_file()] == [row["to_name"]]


@pytest.mark.parametrize("name", ["..", "NUL.csv", "x" * 300 + ".csv", "a/..", "   "])
def test_a_name_that_can_be_no_file_s_is_refused_before_the_file_is_read(s, server, crm, out, name):
    header = f'attachment; filename="{name}"'
    server.on("/base/v1/report", FakeAnswer(200, {"Content-Disposition": header}, [DATA] * 50))
    error = failed(download(s, crm, "/v1/report"), "INVALID_NAME")
    assert "to_name" in error.hint
    assert server.answers[0].read_bytes == 0 and server.answers[0].closed
    # the caller's own name needs none of the server's
    (row,) = ok(download(s, crm, "/v1/report", to_name="mine.csv")).report["files"]
    assert row["to_name"] == "mine.csv"


def test_a_pattern_that_makes_a_name_too_long_is_refused_before_the_file_is_read(
    s, server, crm, out
):
    header = f'attachment; filename="{"x" * 240}.csv"'  # a good name by itself
    server.on("/base/r", FakeAnswer(200, {"Content-Disposition": header}, [DATA]))
    failed(download(s, crm, "/r", to_name="{stem}_{date}_{time}.csv"), "INVALID_NAME")
    assert server.answers[0].read_bytes == 0


def test_a_path_with_no_last_part_and_no_name_asks_for_one(s, server, crm, out):
    server.on("/base", answer(b"x"))
    failed(download(s, crm, "/"), "INVALID_NAME")
    ok(download(s, crm, "/", to_name="root.bin"))


def test_a_bind_in_the_last_part_names_no_folder(s, server, crm, out):
    server.on("/base/f/..%2F..%2Fevil.csv", answer(b"x"))
    (row,) = ok(download(s, crm, "/f/{{n}}", binds={"n": "../../evil.csv"})).report["files"]
    assert (row["to_dir"], row["to_name"]) == ("", "evil.csv")


@pytest.mark.parametrize("header", [{}, {"content_disposition": 'filename="invoice-4711.pdf"'}])
def test_a_bind_in_the_name_the_server_gives_asks_for_one_of_your_own(s, server, crm, out, header):
    """Which file it is only the job knows, and the name goes to main without the value."""
    server.on("/base/invoices/4711", answer(b"x", **header))
    call = {"path": "/invoices/{{n}}", "binds": {"n": 4711}}
    (error,) = download(s, crm, **call).errors
    assert error.code == "VALUE_IN_FILE_NAME"
    assert "4711" not in error.message and "--to-name" in error.hint
    assert list(exports().rglob("*.pdf")) == []
    # the name you give it is yours, whatever stands in it
    (row,) = ok(download(s, crm, **call, to_name="invoice-4711.pdf")).report["files"]
    assert row["to_name"] == "invoice-4711.pdf"
    assert (exports() / "invoice-4711.pdf").read_bytes() == b"x"


def test_to_name_can_build_on_the_server_s_name(s, server, crm, out):
    server.on("/base/r", answer(b"x", content_disposition='attachment; filename="day.tar.gz"'))
    (row,) = ok(download(s, crm, "/r", to_name="{stem}_{date}{ext}")).report["files"]
    assert row["to_name"].startswith("day.tar_2") and row["to_name"].endswith(".gz")


# -- what is refused, and when -------------------------------------------------------------------


def test_a_file_already_there_is_refused_while_planning_when_the_call_names_it(s, server, crm, out):
    server.on("/base/r", answer(b"new", content_disposition='attachment; filename="r.csv"'))
    ok(download(s, crm, "/r", to_name="r.csv"))
    server.sent.clear()
    failed(download(s, crm, "/r", to_name="r.csv"), "FILE_EXISTS")
    assert server.sent == []
    # the server's name is known once it answers: refused then, before the file is read
    failed(download(s, crm, "/r"), "FILE_EXISTS")
    assert len(server.sent) == 1 and temp_files() == []
    assert (exports() / "r.csv").read_bytes() == b"new"
    res = ok(download(s, crm, "/r", if_exists="skip"))
    (row,) = res.report["files"]
    assert row["action"] == "skipped" and (row["size"], row["sha256"]) == (3, None)
    assert res.report["bytes"] == 0 and [a.read_bytes for a in server.answers[-2:]] == [0, 0]


def test_a_full_disk_is_told_and_nothing_is_kept(s, server, crm, out, monkeypatch):
    server.on("/base/r", answer(b"new"))
    fill_disk(monkeypatch)
    error = failed(download(s, crm, "/r"), "DISK_FULL")
    assert "TOFT_HOME" in error.hint and list(exports().iterdir()) == []


def test_a_scope_below_the_profile_s_level_is_refused_while_planning(s, server, out):
    add_http(s, "hr", secret=SECRET, login="bearer")
    s.dispatch("vault.edit", name="hr", classification="restricted").raise_for_error()
    error = failed(download(s, "hr", "/r"), "CLASSIFICATION_BLOCKED")
    assert "profile hr" in error.hint and server.sent == []
    server.on("/base/r", answer(b"x"))
    res = ok(download(s, "hr", "/r", allow_classification="restricted"))
    assert res.classification == "restricted"


def test_a_scope_that_is_not_there_is_refused_while_planning(s, server, crm):
    failed(download(s, crm, to_scope="nowhere"), "SCOPE_NOT_FOUND")
    failed(download(s, crm, to_dir="../up"), "INVALID_PARAMS")
    assert server.sent == []


def test_a_dry_run_sends_nothing_and_fetches_no_secret(s, server, crm, out):
    plan = plan_of(s, "httpapi.download", profile=crm, path="/r", to_scope=out, dry_run=True)
    assert not any(a.secret or a.call.operation == "vault.secret" for a in plan.answers)
    for given, name in (("a.csv", "a.csv"), (None, None), ("{stem}.x", None)):
        res = ok(download(s, crm, "/r", dry_run=True, to_dir="d", to_name=given))
        assert res.report["would_write"] == [
            {"source": None, "to_scope": "exports", "to_dir": "d", "to_name": name}
        ]
    assert server.sent == [] and not list(exports().rglob("*.csv"))
    failed(download(s, crm, "/../r", dry_run=True), "INVALID_PATH")


# -- the file ------------------------------------------------------------------------------------


def test_a_download_that_breaks_off_starts_again_from_nothing(s, server, crm, out):
    server.on("/base/r", FakeAnswer(200, {}, [b"half", broken()]), answer(b"whole"))
    ok(download(s, crm, "/r"))
    assert (exports() / "r").read_bytes() == b"whole"


def test_a_download_that_keeps_breaking_off_leaves_no_file(s, server, crm, out):
    server.on("/base/r", FakeAnswer(200, {"Content-Length": "99"}, [b"half"]))
    failed(download(s, crm, "/r"), "RESPONSE_INCOMPLETE")
    assert list(exports().iterdir()) == [] and temp_files() == []


def test_a_compressed_file_is_kept_as_it_is_and_a_packed_answer_unpacked(s, server, crm, out):
    packed = gzip.compress(b"a,b\n", mtime=0)
    server.on("/base/r.csv.gz", answer(packed, content_type="application/gzip"))
    ok(download(s, crm, "/r.csv.gz"))
    assert (exports() / "r.csv.gz").read_bytes() == packed
    server.on("/base/r.csv", answer(packed, content_encoding="gzip"))
    ok(download(s, crm, "/r.csv"))
    assert (exports() / "r.csv").read_bytes() == b"a,b\n"


def test_an_empty_file_is_a_file(s, server, crm, out):
    server.on("/base/r", answer(b""))
    (row,) = ok(download(s, crm, "/r")).report["files"]
    assert row["size"] == 0
