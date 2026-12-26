"""What the owner writes stays in the two catalogs that keep it: no title, text, tag, name or file
name is in a run, a log, an error, or anything else under TOFT_HOME, whether the call succeeds or
is refused. And a document deleted for good is in no byte of a catalog."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing

from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home
from toft.testing import inline_session

from .conftest import MODULES, catalog_file, new, ok, rows

TITLE, TEXT, DRAFT, NAME, TAG, ABOUT, FILE, SHORT, LINK = (
    "Marker-title-9f1", "marker-text-9f2", "marker-draft-9f3", "marker-name-9f4", "marker-tag-9f5",
    "marker-about-9f6", "marker-file-9f7", "Qu7", "marker-link-9f8",
)  # fmt: skip
# (a short one is told from a run's id by its u, which no id has)
WORDS = (TITLE, TEXT, DRAFT, NAME, TAG, ABOUT, FILE, SHORT, LINK)


def holding(word: str) -> set[str]:
    """The files under TOFT_HOME that hold `word`, in any case."""
    found = (p for p in toft_home().rglob("*") if p.is_file())
    low = word.lower().encode()
    return {p.name.partition(".")[0] for p in found if low in p.read_bytes().lower()}


def test_no_run_log_or_error_holds_what_the_owner_wrote(tmp_path, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    outside = tmp_path / f"{FILE}.md"
    outside.write_text(TEXT, encoding="utf-8")
    bad = tmp_path / f"{FILE}-bad.md"
    bad.write_bytes(TEXT.encode("utf-16"))
    results: list[ExecutionResult] = []
    with inline_session(modules=MODULES) as s:

        def call(operation: str, **params) -> ExecutionResult:
            results.append(s.dispatch(operation, **params))
            return results[-1]

        made = {"text": f"{TEXT} one", "tags": [TAG], "description": ABOUT}
        id_ = ok(call("docs.new", title=TITLE, kind="decision", **made))["id"]
        ok(call("docs.new", title=SHORT, text=TEXT))
        ok(call("docs.new", title="Linking", text=f"[[{TITLE}#{LINK}]] [[{LINK}]] [[{SHORT}|x]]"))
        call("docs.new", title=TITLE.upper(), text=TEXT)
        call("docs.new", title=f"{TITLE}\n", kind=TEXT, text=TEXT)
        call("docs.new", title=f"@{TITLE}", text=TEXT)
        call("docs.new", title=f"{TITLE}x", tags=[f"{TAG}//{TAG}"])
        for doc in (TITLE, id_, SHORT, f"{TITLE}-no", f"personal:{TITLE}"):
            for operation, params in (
                ("docs.show", {}),
                ("docs.show", {"from_version": 9}),
                ("docs.versions", {}),
                ("docs.save", {"text": f"{TEXT} two", "name": NAME}),
                ("docs.save", {"text": f"{TEXT} three", "base": 1}),
                ("docs.name_version", {"of_version": 1, "name": NAME}),
                ("docs.name_version", {"of_version": 1, "name": f"{NAME}\n{NAME}"}),
                ("docs.name_version", {"of_version": 99, "name": NAME}),
                ("docs.save", {"file": str(outside), "name": f"{NAME}\n{NAME}"}),
                ("docs.save", {"file": str(bad)}),
                ("docs.save", {"file": str(outside)}),
                ("docs.diff", {}),
                ("docs.rename", {"to": TITLE}),
                ("docs.rename", {"to": f"{TITLE}\t{TITLE}"}),
                ("docs.set_kind", {"kind": TITLE}),
                ("docs.set_kind", {"kind": "decision"}),
                ("docs.set_fields", {"fields": {"status": TEXT}}),
                ("docs.set_fields", {"fields": {TITLE: TEXT}}),
                ("docs.archive", {}),
                ("docs.unarchive", {}),
                ("docs.delete", {}),
                ("docs.show", {}),
                ("docs.restore", {"as_": f"@{TITLE}"}),
                ("docs.restore", {}),
            ):
                call(operation, doc=doc, **params)
        for to, dry_run in ((f"{TITLE} two", True), (f"{TITLE} two", False), (TITLE, False)):
            assert ok(call("docs.rename", doc=id_, to=to, dry_run=dry_run))["changed"] == 1
        call("docs.draft", id=id_, text=DRAFT, base=999)
        ok(call("docs.draft", id=id_, text=DRAFT, base=call("docs.show", doc=id_).report["edit"]))
        call("docs.add", file=str(outside), tags=[TAG], description=ABOUT)
        call("docs.add", file=str(outside))
        call("docs.add", file=str(bad))
        call("docs.add", file=str(tmp_path / f"{FILE}-none.md"))
        call("docs.list", title=TITLE, tags=[TAG])
        assert ok(call("docs.search", text=LINK))["documents"]
        call("docs.search", text=TEXT[:-1], part=True, tags=[TAG], kind="decision")
        for wrong in ({"kind": TITLE}, {"tags": [f"{TAG}//{TAG}"]}, {"limit": 0}, {"since": "x"}):
            assert not call("docs.search", text=f"'{TEXT}'", **wrong).ok, wrong
        with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con:
            con.execute("DELETE FROM links WHERE type = 'mentions'")
            con.commit()
        assert call("docs.doctor").report["findings"]
        call("docs.doctor", repair=True)
        call("docs.gc")
        runs = json.dumps(
            [rows(f"SELECT * FROM {table}", module="runs") for table in ("runs", "logs")],
            default=str,
        ).lower()
    kept = {word: holding(word) for word in WORDS}  # the session's locks are gone now
    assert {r.errors[0].code for r in results if not r.ok} >= {
        "DOCUMENT_EXISTS", "DOCUMENT_NOT_FOUND", "DRAFT_STALE", "VERSION_NOT_FOUND",
        "KIND_UNKNOWN", "INVALID_PARAMS", "FILE_NOT_UTF8", "FILE_NOT_FOUND", "PERSONAL_READ_ONLY",
        "DOCUMENT_TRASHED",
    }  # fmt: skip
    said = [f"{i.message} {i.hint}" for r in results for i in r.errors if "Did you mean" not in
            f"{i.hint}"]  # fmt: skip
    out, err = capfd.readouterr()
    for word in WORDS:
        assert word.lower() not in runs, word
        assert word.lower() not in f"{caplog.text}{out}{err}".lower(), word
        assert not [text for text in said if word.lower() in text.lower()], word
        assert kept[word] <= {"docs", "artifacts"}, (word, kept[word])
    assert kept[TEXT] == kept[DRAFT] == kept[LINK] == {"docs"}  # the text is in the one catalog


def test_no_run_log_or_error_holds_what_the_library_was_told(tmp_path, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    results: list[ExecutionResult] = []
    outside = tmp_path / f"{FILE}.txt"
    outside.write_text(TEXT, encoding="utf-8")
    with inline_session(modules=MODULES) as s:

        def call(operation: str, **params) -> ExecutionResult:
            results.append(s.dispatch(f"docs.library_{operation}", **params))
            return results[-1]

        told = {"tags": [TAG], "description": ABOUT, "source": LINK}
        ok(s.dispatch("docs.new", title="Plan", text=f"![[{TITLE}]] ![[{SHORT}]] ![[{NAME}]]"))
        ok(call("add", file=str(outside), title=TITLE, **told))
        ok(call("put", value=DRAFT.encode(), name=f"{FILE}.pdf", title=SHORT, **told))
        ok(call("put", value=b"other", name=f"{FILE}2.pdf"))
        call("add", file=str(outside), title=f"{TITLE}-2", **told)  # it is there
        call("add", file=str(tmp_path / f"{FILE}-none"), title=f"{TITLE}-2", **told)
        (tmp_path / f"{FILE}-folder").mkdir()
        call("add", file=str(tmp_path / f"{FILE}-folder"), title=TITLE, **told)
        call("add", file=str(outside), title=f"@{TITLE}", **told)
        call("put", value=b"a", name=f"{FILE}.pdf", title=TITLE)  # its title is taken
        call("put", value=b"b", name=FILE, title=f"{TITLE}\n", tags=[f"{TAG}//{TAG}"])
        call("put", value=b"c", name=f"{FILE}\udcff")
        call("put", value=b"d", name=FILE, file=f"{TITLE}-no")
        for file in (TITLE, SHORT, f"{TITLE}-no", f"personal:{TITLE}"):
            for operation, params in (
                ("show", {}),
                ("text", {}),
                ("open", {}),
                ("put_back", {"path": str(outside)}),
                ("set_source", {"source": f"{LINK} two"}),
                ("set_source", {"source": f"{LINK}\n{LINK}"}),
                ("rename", {"to": f"{SHORT}\t{SHORT}"}),
                ("rename", {"to": NAME, "dry_run": True}),
                ("rename", {"to": file}),
                ("delete", {}),
                ("delete", {}),
                ("rename", {"to": NAME}),
                ("restore", {"as_": f"@{TITLE}"}),
                ("restore", {"as_": file}),
                ("restore", {}),
            ):
                call(operation, file=file, **params)
        ok(call("rename", file=TITLE, to=f"{NAME} two"))
        call("list", title=TITLE, tags=[TAG])
        call("plan", files=[{"name": f"{FILE}.pdf", "bytes": 1, "title": TITLE}])
        call("look", path=str(outside))
        stored = next((catalog_file().parents[1] / "files/library").rglob(f"{FILE}2*"))
        stored.write_bytes(b"changed")
        assert s.dispatch("docs.doctor").report["findings"]
        s.dispatch("docs.doctor", repair=True)
        results.append(s.dispatch("docs.gc"))
        runs = json.dumps(
            [rows(f"SELECT * FROM {table}", module="runs") for table in ("runs", "logs")],
            default=str,
        ).lower()
    kept = {word: holding(word) for word in WORDS}
    assert {r.errors[0].code for r in results if not r.ok} >= {
        "FILE_NOT_FOUND", "NOT_A_FILE", "LIBRARY_FILE_EXISTS", "INVALID_PARAMS", "INVALID_NAME",
        "LIBRARY_FILE_NOT_FOUND", "LIBRARY_FILE_NOT_MISSING", "LIBRARY_FILE_TRASHED",
        "PERSONAL_READ_ONLY",
    }, {r.errors[0].code for r in results if not r.ok}  # fmt: skip
    out, err = capfd.readouterr()
    for word in WORDS:
        assert word.lower() not in runs, word
        assert word.lower() not in f"{caplog.text}{out}{err}".lower(), word
        # a file is stored as it is, under its own name; storage has the name while it copies it
        there = {"docs", "artifacts", FILE, f"{FILE}2"} | ({"storage"} if word == FILE else set())
        assert kept[word] <= there, (word, kept[word])


def test_a_document_deleted_for_good_leaves_no_text_behind(s):
    id_ = new(s, "Going", TEXT * 5000)
    new(s, "Staying", "other text")
    ok(s.dispatch("docs.draft", id=id_, text=DRAFT * 5000, base=1))
    ok(s.dispatch("docs.delete", doc=id_))
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("UPDATE documents SET trashed_at = '2020-01-01T00:00:00.000+00:00' "
                    "WHERE trashed_at IS NOT NULL")  # fmt: skip
        con.commit()
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1
    s.close()
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # what the next session's close does too
    assert holding(TEXT) == holding(DRAFT) == set()
