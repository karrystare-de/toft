"""A level backed up, changed and restored: it is as it was, its secrets too."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pyarrow as pa

from toft.testing import act_before, add_profile
from toft_docs.catalog import DocsCatalog

from .conftest import (
    PASSPHRASE,
    SECRET,
    back_up,
    failed,
    level,
    ok,
    place,
    restore,
    session,
    tree,
    write,
)


def test_the_level_is_as_it_was_its_secrets_back(filled, secrets):
    before, kept = tree(level() / "files"), dict(secrets.entries)
    profile = ok(filled.dispatch("vault.show", name="erp"))
    name = back_up(filled)
    # a catalog changed, a secret deleted, files made, changed and gone
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    ok(filled.dispatch("vault.archive", name="erp"))
    write("files/raw/one.txt", b"changed")
    write("files/raw/new.txt", b"new")
    (level() / "files/raw/deep/two.txt").unlink()
    assert secrets.entries == {}
    report = ok(restore(filled, name))
    assert (report["name"], report["secrets"], report["catalogs"] > 3) == (name, 1, True)
    assert tree(level() / "files") == before
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    assert ok(filled.dispatch("vault.show", name="erp")) == profile  # its ids too
    assert secrets.entries == kept and SECRET in kept.values()


def test_the_level_as_it_was_before_is_kept_and_restores_too(filled, secrets):
    name = back_up(filled)
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    write("files/raw/new.txt", b"made since")
    aside = ok(restore(filled, name))["replaced_level"]
    listed = {b["name"]: b for b in ok(filled.dispatch("backup.list"))["backups"]}
    assert set(listed) == {name, aside}
    assert (listed[aside]["replaced"], listed[name]["replaced"]) == (True, False)
    secrets.entries.clear()
    ok(restore(filled, aside, PASSPHRASE))  # the secrets of that level have this passphrase
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "USD"
    assert (level() / "files/raw/new.txt").read_bytes() == b"made since"
    assert SECRET in secrets.entries.values()


def test_the_names_of_a_profile_s_tables_come_back_with_their_date(filled, secrets, tmp_path,
                                                                   monkeypatch):  # fmt: skip
    """They are the tenant's, in its catalog `db`: a level made anew elsewhere gets them too."""
    database = tmp_path / "app.db"
    with closing(sqlite3.connect(database)) as con:
        con.execute("CREATE TABLE orders (id INTEGER, amount REAL)")
    add_profile(filled, "app", "sqlite", settings={"path": str(database)})
    ok(filled.dispatch("db.load_names", profile="app"))
    (table,) = ok(filled.dispatch("db.names", profile="app"))["tables"]
    ok(filled.dispatch("db.load_columns", profile="app", table=table["number"]))
    before = ok(filled.dispatch("db.names", profile="app"))
    assert len(before["tables"][0]["columns"]) == 2
    name = back_up(filled)
    ok(filled.dispatch("db.forget_names", profile="app"))
    ok(restore(filled, name))
    assert ok(filled.dispatch("db.names", profile="app")) == before
    filled.close()
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "elsewhere"))
    with session(secrets=secrets) as made_anew:
        assert "db" not in {p.stem for p in (level() / "catalogs").glob("*.sqlite")}
        ok(restore(made_anew, name))
        assert ok(made_anew.dispatch("db.names", profile="app")) == before


def test_a_restore_is_in_the_history_it_brings_back(filled):
    name = back_up(filled)
    done = restore(filled, name)
    ok(done)
    runs = ok(filled.dispatch("runs.list", limit=50))["runs"]
    by_id = {r["run_id"]: r for r in runs}
    assert by_id[done.run_id]["status"] == "success"
    made = [r for r in runs if r["operation"] == "backup.create"]
    assert [r["status"] for r in made] == ["interrupted"]  # the backup caught itself running


def test_tasks_come_back_as_they_were_and_no_later_change_can_be_undone(filled):
    """One that repeats, its subtask, and the next one that is made when it is done."""

    def make(title: str, **more) -> str:
        return filled.dispatch("work.create", title=title, **more).raise_for_error().artifacts[0]

    def tasks() -> dict[str, dict]:
        """Each task, whole, by its id."""
        listed = ok(filled.dispatch("work.list", status="all"))["tasks"]
        return {t["id"]: ok(filled.dispatch("work.show", task=t["id"])) for t in listed}

    task = make("Load raw", due="2027-01-04", repeat="weekly", description="from the mail")
    subtask = make("Ask for it", parent=task)
    noted = filled.dispatch("work.update", task=subtask, description="by phone").raise_for_error()
    before = tasks()
    name = back_up(filled)
    done = filled.dispatch("work.set_status", status="done", tasks=[task]).raise_for_error()
    ok(filled.dispatch("work.update", task=subtask, title="Asked"))
    later = make("Made later")
    assert len(tasks()) == 3  # the next one, and the one made later
    ok(restore(filled, name))
    assert tasks() == before and task in before and later not in before
    for run in (noted, done):  # one the backup knew, and one of the level as it was
        failed(filled.dispatch("work.undo", run_id=run.run_id), "CHANGE_NOT_FOUND")
    assert filled.dispatch("work.doctor").warnings == ()
    # and it goes on from there: done once more, it makes its next one
    ok(filled.dispatch("work.set_status", status="done", tasks=[task]))
    assert len(tasks()) == 2


def test_a_week_that_was_finished_comes_back_with_its_document_and_no_undo(filled):
    def finish(week: str) -> tuple[str, str]:
        said = ok(filled.dispatch("day.week_finish", week=week))
        return said["id"], said["undo"]

    def finished(week: str) -> dict | None:
        return ok(filled.dispatch("day.week", week=week))["finished"]

    then, undo = finish("last")
    name = back_up(filled)
    ok(filled.dispatch("day.undo", run_id=undo))
    since, _ = finish("this")
    ok(restore(filled, name))
    assert finished("this") is None  # finished after the backup, and its document is gone too
    failed(filled.dispatch("docs.show", doc=since), "DOCUMENT_NOT_FOUND")
    assert (finished("last")["id"], finished("last")["state"]) == (then, "there")
    failed(filled.dispatch("day.undo", run_id=undo), "CHANGE_NOT_FOUND")
    failed(filled.dispatch("day.week_finish", week="last"), "WEEK_FINISHED")
    ok(filled.dispatch("day.week_finish"))


def new(s, title: str, text: str = "") -> str:
    """A document; its id."""
    (id_,) = s.dispatch("docs.new", title=title, text=text).raise_for_error().artifacts
    return id_


def about(s, id_: str) -> tuple[str, str, list[str]]:
    """A document's title, its text and what its links lead to."""
    shown = ok(s.dispatch("docs.show", doc=id_))
    links = ok(s.dispatch("artifacts.related", id=id_, direction="out"))["links"]
    return shown["title"], shown["text"], [link["id"] for link in links]


def found(s, word: str) -> set[str]:
    return {one["id"] for one in ok(s.dispatch("docs.search", text=word))["documents"]}


def wrong(s) -> list[str]:
    """What the doctors of the documents and the artifacts find."""
    ops = ("docs.doctor", "artifacts.doctor")
    return [one["code"] for op in ops for one in s.dispatch(op).report["findings"]]


def test_documents_come_back_with_their_links_former_names_and_search_index(filled):
    orders = new(filled, "Orders")
    a = new(filled, "A", "alpha, see [[Orders]]")
    ok(filled.dispatch("docs.rename", doc="Orders", to="Sales"))
    b = new(filled, "B", "beta, by the title it had: [[Orders]]")
    before = {id_: about(filled, id_) for id_ in (orders, a, b)}
    assert before[a] == ("A", "alpha, see [[Sales]]", [orders]) and before[b][2] == [orders]
    name = back_up(filled)
    ok(filled.dispatch("docs.save", doc=a, text="omega"))
    ok(filled.dispatch("docs.rename", doc="Sales", to="Income"))
    late = new(filled, "Orders", "gamma")  # the former title is another's now
    ok(restore(filled, name))
    assert {id_: about(filled, id_) for id_ in before} == before
    assert (found(filled, "alpha"), found(filled, "omega"), found(filled, "gamma")) == (
        {a}, set(), set(),
    )  # fmt: skip
    failed(filled.dispatch("docs.show", doc=late), "DOCUMENT_NOT_FOUND")
    assert wrong(filled) == []
    # and they go on from there: by the title it had, and in the index
    c = new(filled, "C", "delta, [[Orders]]")
    assert about(filled, c)[2] == [orders] and found(filled, "delta") == {c}
    ok(filled.dispatch("docs.rename", doc="Sales", to="Income"))
    assert about(filled, a) == ("A", "alpha, see [[Income]]", [orders])
    assert wrong(filled) == []


def test_documents_whose_search_index_is_broken_are_backed_up_and_restored(filled):
    """The index holds nothing of its own: the doctor makes it again, before or after."""
    a = new(filled, "A", "alpha")
    with closing(sqlite3.connect(level() / "catalogs/docs.sqlite")) as con, con:
        con.execute("DELETE FROM documents_words_data")
    assert wrong(filled) == ["SEARCH_INDEX_STALE"]
    assert ok(filled.dispatch("backup.create", dry_run=True))["whole"]
    name = back_up(filled)
    ok(filled.dispatch("docs.doctor", repair=True))
    ok(filled.dispatch("docs.save", doc=a, text="omega"))
    ok(restore(filled, name))
    assert about(filled, a)[1] == "alpha" and wrong(filled) == ["SEARCH_INDEX_STALE"]
    ok(filled.dispatch("docs.doctor", repair=True))
    assert found(filled, "alpha") == {a} and wrong(filled) == []


def rename_halfway(s, monkeypatch) -> None:
    """Rename Orders to Sales, but for the texts that say it."""

    def stop() -> None:
        raise RuntimeError("stopped here")

    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "add_version", stop)
        s.dispatch("docs.rename", doc="Orders", to="Sales")


def test_a_rename_that_was_half_done_in_the_backup_is_finished_by_the_doctor(filled, monkeypatch):
    """The process that was at it was killed, so it never said that it stopped."""
    orders, a = new(filled, "Orders"), new(filled, "A", "see [[Orders]]")
    rename_halfway(filled, monkeypatch)
    with closing(sqlite3.connect(level() / "catalogs/docs.sqlite")) as con, con:
        assert con.execute("UPDATE renamings SET stopped = 0 WHERE edit IS NULL").rowcount == 1
    name = back_up(filled)
    ok(filled.dispatch("docs.save", doc=a, text="omega"))
    ok(restore(filled, name))
    assert about(filled, orders)[0] == "Sales"
    assert about(filled, a) == ("A", "see [[Orders]]", [orders])  # by the title it had
    assert wrong(filled) == ["DOCUMENT_RENAME_UNFINISHED"]
    ok(filled.dispatch("docs.doctor", repair=True))
    assert about(filled, a) == ("A", "see [[Sales]]", [orders]) and wrong(filled) == []


def test_a_rename_that_was_half_done_since_the_backup_is_never_finished(filled, monkeypatch):
    """Not by a doctor, by the document's next rename, or by another that takes its title: each
    finishes what a rename left."""
    orders, a = new(filled, "Orders"), new(filled, "A", "see [[Orders]]")
    before = {id_: about(filled, id_) for id_ in (orders, a)}
    name = back_up(filled)
    rename_halfway(filled, monkeypatch)
    assert about(filled, orders)[0] == "Sales"
    assert wrong(filled) == ["DOCUMENT_RENAME_UNFINISHED"]
    ok(restore(filled, name))
    assert wrong(filled) == []
    ok(filled.dispatch("docs.doctor", repair=True))
    assert {id_: about(filled, id_) for id_ in before} == before
    new(filled, "Sales")  # nothing here had that title: it is free
    assert about(filled, a) == ("A", "see [[Orders]]", [orders])
    ok(filled.dispatch("docs.rename", doc=orders, to="Income"))
    assert about(filled, a) == ("A", "see [[Income]]", [orders]) and wrong(filled) == []


def test_the_library_comes_back_with_its_files(filled, tmp_path):
    """The rows are in a catalog and the files in a scope: both are of one moment."""
    data = b"%PDF-1.4 one"
    (tmp_path / "paper.pdf").write_bytes(data)
    paper = ok(filled.dispatch("docs.library_add", file=str(tmp_path / "paper.pdf")))
    note = new(filled, "Reading", "see ![[paper.pdf]]")
    name = back_up(filled)
    (level() / "files/library/files" / Path(paper["path"]).parent.name / "paper.pdf").unlink()
    ok(filled.dispatch("docs.library_rename", file=paper["id"], to="Old"))
    ok(filled.dispatch("docs.library_delete", file=paper["id"]))
    ok(restore(filled, name))
    back = ok(filled.dispatch("docs.library_show", file="paper.pdf"))
    assert (back["id"], back["missing"], back["changed"]) == (paper["id"], False, False)
    assert Path(back["path"]).read_bytes() == data
    assert about(filled, note)[1:] == ("see ![[paper.pdf]]", [paper["id"]])
    assert wrong(filled) == []


def test_what_was_typed_for_a_query_comes_back_and_no_page_of_today_goes_over_it(filled):
    made = ok(filled.dispatch("query.save", name="orders", sql="SELECT 1", engine="sqlite"))["id"]
    page = {"writer": "a page", "after": 1}
    ok(filled.dispatch("query.draft", of=made, sql="SELECT 1 -- then", number=1, **page))
    ok(filled.dispatch("query.draft", of="new", sql="SELECT 'half", name="next"))
    given = {"profile": "sales", "size": 50, "kinds": {"day": "date"}}
    ok(filled.dispatch("query.remember", of=made, **given))
    name = back_up(filled)
    now = ok(filled.dispatch("query.draft", of=made, sql="SELECT 1 -- now", number=2, **page))
    ok(filled.dispatch("query.draft", of="new", discard=True, base=1))
    ok(restore(filled, name))
    typed = ok(filled.dispatch("query.typed", of=made))
    assert (typed["sql"], typed["after"], typed["run"]) == ("SELECT 1 -- then", 1, given)
    assert ok(filled.dispatch("query.typed", of="new"))["sql"] == "SELECT 'half"
    # the page still has today's text: it neither follows the restored one, nor was made from it
    late = {"sql": "SELECT 1 -- now, more", "number": 3, "base": now["edit"], **page}
    failed(filled.dispatch("query.draft", of=made, **late), "DRAFT_STALE")


def test_a_value_that_was_forgotten_is_still_in_the_backup_of_before(filled, secrets):
    sql = "SELECT * FROM orders WHERE region = :region"
    made = ok(filled.dispatch("query.save", name="orders", sql=sql, engine="sqlite"))["id"]
    with session(secrets=secrets, opened_by="console") as page:
        ok(page.dispatch("query.remember", of=made, values={"region": "EU-north"}))
    name = back_up(filled)
    ok(filled.dispatch("query.forget", name="orders"))
    assert ok(filled.dispatch("query.show", name="orders"))["kept_binds"] == []
    ok(restore(filled, name))
    assert ok(filled.dispatch("query.show", name="orders"))["kept_binds"] == ["region"]
    with session(secrets=secrets, opened_by="console") as page:
        assert ok(page.read("query.values", of=made))["values"] == {"region": "EU-north"}


def test_a_backup_of_an_older_toft_is_brought_up_as_it_is_restored(filled):
    """Its run history has no index by operation, and its queries' revisions say nothing of what
    each changed: both came with the console's Queries screen. Nor do its runs name their preset,
    which came later, with the Tools screen. Its documents have no search index and no links by
    name, and its artifacts no former names: those came with ticket 52. Nor has it daily logs,
    which came with ticket 55, nor what is kept of a design beside its text (ticket 62), nor a
    library, which came with ticket 53, nor projects started from a design (ticket 63), nor
    the place of the cursor in a document (ticket 58), nor weeks that were finished (ticket 66), nor
    drafts of queries (ticket 120) or of what is typed for an artifact (ticket 119). Nor do its
    links say which revision they mean (ticket 98), and one that the owner made is there afterwards
    all the same. Nor does it say how the console's screens were left (ticket 135). And its search
    indexes have the words as they were written (ticket 117). It has no templates of its own
    either (ticket 61). Its pins are among its saved views, as no page of the console was kept yet
    (ticket 155). And its runs don't say whether a person typed them (ticket 99), nor its artifacts
    which change was their last (ticket 191)."""
    orders = new(filled, "Orders")
    a = new(filled, "A", "alpha, see [[Orders]]")
    query = {"name": "orders", "engine": "sqlite"}
    saved = ok(filled.dispatch("query.save", sql="SELECT 1", **query))
    ok(filled.dispatch("artifacts.link", source=saved["id"], type="supports", target=orders))
    ok(filled.dispatch("day.visit", at="2026-12-01T09:00:00+00:00"))
    name = back_up(filled)
    ok(filled.dispatch("query.save", sql="SELECT 2", **query))
    older = {
        "runs": [
            "ALTER TABLE runs DROP COLUMN typed",
            "DROP TRIGGER runs_touched_new",
            "DROP TRIGGER runs_touched_ended",
            "DROP TABLE touched",
            "DROP INDEX runs_of",
            "DROP INDEX runs_of_preset",
            "ALTER TABLE runs DROP COLUMN preset",
            "DROP INDEX runs_by_operation",
        ],
        "query": [
            "DROP TABLE binds",
            "ALTER TABLE queries DROP COLUMN bound",
            "DROP TABLE drafts",
            "DROP TABLE remembered",
            *(f"ALTER TABLE revisions DROP COLUMN {c}" for c in ("added", "removed", "changed")),
            "CREATE TEMP TABLE texts AS SELECT rowid AS num, text FROM query_words",
            "DROP TABLE query_words",
            "CREATE VIRTUAL TABLE query_search USING fts5(sql, tokenize = "
            "'unicode61 remove_diacritics 2')",
            "INSERT INTO query_search (rowid, sql) SELECT num, text FROM texts",
        ],
        "lookups": ["UPDATE lookups_words SET description = 'as it was written'"],
        "day": ["DROP TABLE weeks"],
        "docs": [
            "DROP TABLE places",
            "DROP TABLE template_versions",
            "DROP TABLE own_fields",
            "DROP TABLE still_right",
            "DROP TABLE question_ticks",
            "DROP TABLE kept_changes",
            "DROP TABLE starts",
            "DROP TABLE documents_words",
            "DROP TABLE documents_marks",
            "DROP VIEW last_words",
            "DROP VIEW last_texts",
            "DROP TABLE mentions",
            "DROP TABLE renamings",
            "DROP TABLE daily_logs",
            "DROP TABLE carried",
            "DROP TABLE library_files",
            "DROP TABLE design_changes",
            "DROP TABLE design_numbers",
            "DROP TABLE design_lines",
            "DROP TABLE designs",
        ],
        "artifacts": [
            "DROP TABLE former_names",
            "DELETE FROM links WHERE type = 'mentions'",
            "ALTER TABLE links DROP COLUMN revision",
            "DROP TABLE drafts",
            "DROP TABLE screens",
            "DROP TABLE pages",
            "DROP TABLE views",
            "CREATE TABLE views (id TEXT PRIMARY KEY, kind TEXT, name TEXT, artifact TEXT, "
            "filter TEXT NOT NULL DEFAULT '{}', columns TEXT NOT NULL DEFAULT '[]', sort TEXT, "
            "created_at TEXT, updated_at TEXT, pinned INTEGER NOT NULL DEFAULT 0)",
            "INSERT INTO views (id, kind, artifact, created_at, updated_at) "
            f"VALUES ('P', 'pin', '{orders}', '2026-12-01', '2026-12-01')",
            "DROP INDEX artifacts_newest",
            "ALTER TABLE artifacts DROP COLUMN last_change",
            "CREATE INDEX artifacts_newest ON artifacts (updated_at, id)",
        ],
    }
    # how many the steps take back, where it is not one
    migrations = {"runs": 5, "docs": 9, "artifacts": 7, "query": 4}
    manifest = json.loads((place() / name / "backup.json").read_bytes())
    versions = {}
    for catalog in manifest["catalogs"]:
        if (steps := older.get(catalog["name"])) is not None:
            versions[catalog["name"]] = catalog["version"]
            before = catalog["version"] - migrations.get(catalog["name"], 1)
            path = place() / name / "catalogs" / f"{catalog['name']}.sqlite"
            with closing(sqlite3.connect(path)) as con, con:
                for step in steps:
                    con.execute(step)
                con.execute(f"PRAGMA user_version = {before}")
            catalog |= {
                "version": before,
                "sha256": sha256(path.read_bytes()).hexdigest(),
            }
    (place() / name / "backup.json").write_text(json.dumps(manifest), "utf-8")
    ok(restore(filled, name))
    assert ok(filled.dispatch("query.show", name="orders"))["sql"] == "SELECT 1"
    assert ok(filled.dispatch("query.search", text="select"))["queries"][0]["name"] == "orders"
    assert ok(filled.dispatch("lookups.search", text="vnd"))["lookups"][0]["name"] == "currency"
    saved = ok(filled.dispatch("query.save", sql="SELECT 1\nFROM t", **query))
    assert saved["rev"] == 2
    (link,) = ok(filled.dispatch("artifacts.related", id=saved["id"], direction="out"))["links"]
    assert (link["type"], link["id"], link["revision"]) == ("supports", orders, None)
    assert [one["id"] for one in ok(filled.dispatch("artifacts.pages"))["pins"]] == [orders]
    assert set(versions) == set(older)
    assert found(filled, "alpha") == {a}
    assert wrong(filled) == ["DOCUMENT_MENTIONS_STALE"]  # as in any home that toft is updated in
    ok(filled.dispatch("docs.doctor", repair=True))
    assert about(filled, a)[2] == [orders] and wrong(filled) == []
    for catalog, version in versions.items():
        with closing(sqlite3.connect(level() / "catalogs" / f"{catalog}.sqlite")) as con:
            assert con.execute("PRAGMA user_version").fetchone() == (version,)
            if catalog == "runs":
                indexes = con.execute("SELECT name FROM sqlite_schema WHERE type = 'index'")
                assert {("runs_by_operation",), ("runs_of_preset",)} <= set(indexes)


def test_a_table_dropped_since_comes_out_of_the_trash_with_its_note_and_contract(s):
    """The trash is no part of a restore, so what other catalogs know of it isn't either."""
    rows = pa.table({"id": pa.array([1, 2], pa.int64())})
    none = pa.table({"id": pa.array([None], pa.int64())})
    ok(s.dispatch("storage.create", scope="sales", kind="lake"))
    name = back_up(s)
    ok(s.dispatch("dataset.write", rows, table="sales.late"))
    ok(s.dispatch("dataset.annotate", table="sales.late", note="made late"))
    rules = [{"type": "not_null", "column": "id"}]
    ok(s.dispatch("dataset.contract", table="sales.late", rules=rules))
    trashed = ok(s.dispatch("dataset.drop", table="sales.late"))["trash_id"]
    ok(restore(s, name))
    ok(s.dispatch("dataset.restore", trash_id=trashed))
    shown = ok(s.dispatch("dataset.show", table="sales.late"))
    assert shown["note"] == "made late" and shown["contract"]
    refused = s.dispatch("dataset.write", none, table="sales.late", mode="append")
    assert not refused.ok, refused.report
