"""toft.core.catalog: a module's private SQLite file, migrated in numbered steps."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from toft.core import catalog as catalog_module
from toft.core.catalog import Catalog, read_only_uri
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ReadOnlyPath

MARKER = "s3cr3t-marker-7f9c"


class Probe(Catalog):
    NAME = "probe"
    MIGRATIONS = (
        "CREATE TABLE a (id INTEGER PRIMARY KEY, v TEXT)",
        "CREATE TABLE b (id INTEGER PRIMARY KEY, a_id INTEGER NOT NULL REFERENCES a (id))",
    )


def with_migrations(*migrations: str) -> type[Catalog]:
    """A catalog class whose migrations are `migrations`."""
    return type("Probe", (Catalog,), {"NAME": "probe", "MIGRATIONS": migrations})


def home() -> Path:
    return Path(os.environ["TOFT_HOME"])


def user_version(path: Path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def tables(path: Path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        con.close()


def assert_chained_to_nothing(error: BaseException) -> None:
    """A catalog error carries no SQLite error with it: SQLite's text can hold a value."""
    assert error.__cause__ is None and error.__context__ is None


@pytest.fixture
def path() -> Path:
    return home() / "tenants" / "acme" / "catalogs" / "probe.sqlite"


@pytest.fixture
def quick_busy(monkeypatch):
    """Wait 50 ms, not 5 s, for a lock another connection holds."""
    monkeypatch.setattr(catalog_module, "BUSY_TIMEOUT_MS", 50)


@contextmanager
def holding_the_write_lock(path: Path) -> Iterator[None]:
    """Another connection holding the catalog's write lock."""
    other = sqlite3.connect(path, autocommit=True)
    try:
        other.execute("BEGIN IMMEDIATE")
        yield
    finally:
        other.close()


# -- opening ---------------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX modes")
def test_a_new_catalog_makes_its_folder_0700_and_its_files_0600(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")
        modes = {p.name: stat.S_IMODE(p.stat().st_mode) for p in path.parent.iterdir()}

    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert modes["probe.sqlite"] == 0o600
    assert set(modes.values()) == {0o600}  # its -wal and -shm files too


def test_a_catalog_opens_with_wal_a_busy_timeout_and_foreign_keys_on(path):
    with Probe(path) as cat:
        assert cat.one("PRAGMA journal_mode") == {"journal_mode": "wal"}
        assert cat.one("PRAGMA busy_timeout") == {"timeout": 5000}
        assert cat.one("PRAGMA foreign_keys") == {"foreign_keys": 1}
        with pytest.raises(HandlerError) as caught:
            cat.execute("INSERT INTO b (a_id) VALUES (42)")

    assert caught.value.code == "CATALOG_CONSTRAINT"
    assert "SQLITE_CONSTRAINT_FOREIGNKEY" in caught.value.message


def test_a_file_system_without_wal_is_refused(path, monkeypatch):
    class NoWal(sqlite3.Connection):
        """A connection on a file system without shared memory: SQLite keeps the old mode."""

        def execute(self, sql, *args):
            if sql == "PRAGMA journal_mode = WAL":
                sql = "PRAGMA journal_mode"
            return super().execute(sql, *args)

    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=NoWal, **k))

    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    error = caught.value
    assert error.code == "CATALOG_WAL_UNAVAILABLE"
    assert error.category is ErrorCategory.UNSUPPORTED
    assert "probe.sqlite" in error.message and "delete" in error.message
    assert "local disk" in error.hint
    path.unlink()  # the refused open left no handle behind


def test_each_migration_is_recorded_in_user_version_and_runs_once(path):
    first = "CREATE TABLE applied (step INTEGER); INSERT INTO applied VALUES (1)"
    with with_migrations(first)(path) as cat:
        assert cat.one("PRAGMA user_version") == {"user_version": 1}

    more = with_migrations(
        first, "INSERT INTO applied VALUES (2)", "INSERT INTO applied VALUES (3)"
    )
    for _ in range(2):  # the second open finds nothing left to do
        with more(path) as cat:
            assert cat.one("PRAGMA user_version") == {"user_version": 3}
            assert cat.query("SELECT step FROM applied ORDER BY rowid") == [
                {"step": 1},
                {"step": 2},
                {"step": 3},
            ]


def test_opening_an_up_to_date_catalog_never_waits_for_a_writer(path, quick_busy):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")

    with holding_the_write_lock(path), Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "x"}]


def test_an_open_that_must_migrate_waits_for_the_write_lock(path, quick_busy):
    with with_migrations(*Probe.MIGRATIONS[:1])(path):
        pass

    with holding_the_write_lock(path), pytest.raises(HandlerError) as caught:
        Probe(path).open()

    assert caught.value.code == "CATALOG_BUSY"
    assert user_version(path) == 1 and tables(path) == {"a"}


def test_a_new_file_another_connection_holds_is_busy_and_gets_nothing(path, quick_busy):
    path.parent.mkdir(parents=True)
    with holding_the_write_lock(path), pytest.raises(HandlerError) as caught:
        Probe(path).open()

    assert caught.value.code == "CATALOG_BUSY"
    assert user_version(path) == 0 and tables(path) == set()


OPENER = """
import json, sys, time
from pathlib import Path
from toft.core.catalog import Catalog

path, folder, migrations = Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3])
Logged = type("Logged", (Catalog,), {"MIGRATIONS": tuple(migrations)})
(folder / f"ready-{sys.argv[4]}").touch()
while not (folder / "go").exists():
    time.sleep(0.001)
with Logged(path) as cat:
    print(cat.one("PRAGMA user_version")["user_version"])
"""
# Each migration logs its step. The second one is slow (a 50,000-row insert), so the openers'
# migrations overlap and any that ran without the write lock would show twice, or fail.
LOGGED = (
    "CREATE TABLE applied (step INTEGER); INSERT INTO applied VALUES (1)",
    "CREATE TABLE filler (n INTEGER); "
    "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < 50000) "
    "INSERT INTO filler SELECT n FROM c; INSERT INTO applied VALUES (2)",
    "INSERT INTO applied VALUES (3)",
)


def test_processes_opening_a_new_catalog_at_once_apply_each_migration_exactly_once(path, tmp_path):
    count = 6
    openers = [
        subprocess.Popen(
            [sys.executable, "-c", OPENER, str(path), str(tmp_path), json.dumps(LOGGED), str(n)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for n in range(count)
    ]
    deadline = time.monotonic() + 60
    while len(list(tmp_path.glob("ready-*"))) < count and time.monotonic() < deadline:
        time.sleep(0.01)
    (tmp_path / "go").touch()  # every opener is waiting for it: they start at once

    for opener in openers:
        out, err = opener.communicate(timeout=60)
        assert opener.returncode == 0, err
        assert out.strip() == "3"
    with with_migrations(*LOGGED)(path) as cat:
        steps = cat.query("SELECT step FROM applied ORDER BY rowid")
    assert steps == [{"step": 1}, {"step": 2}, {"step": 3}]


def test_open_is_lazy_and_idempotent_and_a_closed_catalog_reopens(path):
    cat = Probe(path)
    assert not path.exists()

    assert cat.query("SELECT * FROM a") == []  # opens on first use
    cat.open()
    cat.open()
    cat.close()
    cat.close()
    assert cat.query("SELECT * FROM a") == []
    cat.close()


def test_a_closed_catalog_holds_no_file_open(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")

    shutil.rmtree(path.parent)  # Windows refuses to delete a file still open

    assert not path.parent.exists()


def test_the_base_catalog_holds_no_domain_tables(path):
    with Catalog(path) as cat:
        assert cat.query("SELECT name FROM sqlite_master") == []
        assert cat.one("PRAGMA user_version") == {"user_version": 0}


@dataclass(frozen=True)
class Tenant:
    """What `for_tenant` reads of a tenant: where its catalogs are."""

    root: Path

    def catalog_path(self, module: str) -> Path:
        return self.root / "catalogs" / f"{module}.sqlite"


def test_a_subclass_adds_its_tables_as_migrations_at_the_tenants_catalogs_folder():
    class RunsCatalog(Catalog):
        NAME = "runs"
        MIGRATIONS = ("CREATE TABLE runs (id TEXT PRIMARY KEY)",)

    with RunsCatalog.for_tenant(Tenant(home() / "tenants" / "acme")) as cat:
        cat.execute("INSERT INTO runs (id) VALUES ('r1')")
        assert cat.query("SELECT id FROM runs") == [{"id": "r1"}]

    assert tables(home() / "tenants" / "acme" / "catalogs" / "runs.sqlite") == {"runs"}


def test_an_existing_catalog_is_none_until_its_file_is_made_and_is_never_opened():
    acme = Tenant(home() / "tenants" / "acme")
    assert Probe.existing(acme) is None
    assert not acme.catalog_path("probe").parent.exists()  # a read makes nothing
    with Probe.for_tenant(acme):
        pass
    found = Probe.existing(acme)
    assert isinstance(found, Probe) and found.path == acme.catalog_path("probe")
    assert found._con is None  # the caller opens it


def test_a_subclass_without_a_name_has_no_tenant_path():
    class Nameless(Catalog):
        MIGRATIONS = ("CREATE TABLE t (id INTEGER)",)

    with pytest.raises(HandlerError) as caught:
        Nameless.for_tenant(Tenant(home()))

    assert caught.value.code == "CATALOG_NAME_MISSING"
    assert caught.value.category is ErrorCategory.INTERNAL
    assert "NAME" in caught.value.hint


def test_the_synchronous_setting_is_applied_when_a_catalog_opens(path, monkeypatch):
    for setting, pragma in (("FULL", 2), ("OFF", 0)):
        monkeypatch.setattr(catalog_module, "SYNCHRONOUS", setting)
        with Probe(path.with_name(f"{setting}.sqlite")) as cat:
            assert cat.one("PRAGMA synchronous") == {"synchronous": pragma}


def test_a_new_catalog_applies_the_synchronous_setting_before_it_writes(path, monkeypatch):
    """Turning WAL on writes the file. With the setting applied after it, that write was
    flushed to disk whatever SYNCHRONOUS said: most of what a new catalog cost the tests."""
    ran: list[str] = []

    class Recorded(sqlite3.Connection):
        def execute(self, sql, *args):
            ran.append(sql)
            return super().execute(sql, *args)

    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Recorded, **k))

    with Probe(path):
        pass

    assert ran.index("PRAGMA synchronous = OFF") < ran.index("PRAGMA journal_mode = WAL")


def test_outside_the_tests_a_catalog_flushes_every_commit(path):
    """The root conftest.py turns fsync off for the tests; toft itself keeps FULL."""
    script = (
        "import sys; from pathlib import Path; from toft.core.catalog import Catalog\n"
        "with Catalog(Path(sys.argv[1])) as cat:\n"
        "    print(cat.one('PRAGMA synchronous')['synchronous'])\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", script, str(path)], capture_output=True, text=True, check=True
    )

    assert out.stdout.strip() == "2"  # FULL


# -- refusals --------------------------------------------------------------------------------


def test_a_file_migrated_by_a_newer_toft_is_refused(path):
    path.parent.mkdir(parents=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 9")
    con.close()

    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    error = caught.value
    assert error.code == "CATALOG_TOO_NEW"
    assert error.category is ErrorCategory.UNSUPPORTED
    assert "probe.sqlite" in error.message and "9" in error.message
    assert "upgrade toft" in error.hint.lower()
    assert user_version(path) == 9
    path.unlink()  # the refused open left no handle behind


def test_a_failed_migration_rolls_back_and_leaves_the_file_at_its_earlier_version(path):
    broken = with_migrations("CREATE TABLE a (id INTEGER)", "CREATE TABLE b (id INTEGER); NOT SQL")

    with pytest.raises(HandlerError) as caught:
        broken(path).open()

    error = caught.value
    assert error.code == "CATALOG_MIGRATION_FAILED"
    assert error.category is ErrorCategory.INTERNAL
    assert error.message == "probe.sqlite migration 2 failed (SQLITE_ERROR)"
    assert "sqlite3 shell" in error.hint
    assert_chained_to_nothing(error)
    assert user_version(path) == 1 and tables(path) == {"a"}
    path.unlink()


def test_a_failed_data_migration_quotes_none_of_its_data(path):
    leaky = with_migrations(
        f"CREATE TABLE j (x TEXT); INSERT INTO j VALUES ('{MARKER}'); "
        "SELECT json_extract('{}', (SELECT x FROM j))"
    )

    with pytest.raises(HandlerError) as caught:
        leaky(path).open()

    assert caught.value.code == "CATALOG_MIGRATION_FAILED"
    assert MARKER not in f"{caught.value.message} {caught.value.hint}"
    assert_chained_to_nothing(caught.value)


def test_a_catalog_still_locked_after_the_busy_timeout_is_catalog_busy(path, quick_busy):
    with Probe(path) as cat:

        def begin() -> None:
            with cat.transaction():
                pass

        attempts = {
            "a write": lambda: cat.execute("INSERT INTO a (v) VALUES ('x')"),
            "a transaction": begin,
        }
        with holding_the_write_lock(path):
            for what, attempt in attempts.items():
                with pytest.raises(HandlerError) as caught:
                    attempt()
                error = caught.value
                assert error.code == "CATALOG_BUSY", what
                assert error.category is ErrorCategory.RESOURCE
                assert "probe.sqlite" in error.message and error.hint
                assert_chained_to_nothing(error)
            assert cat.query("SELECT * FROM a") == []  # WAL: a read never waits for a writer

        cat.execute("INSERT INTO a (v) VALUES ('x')")  # the lock is gone, so the write goes in
        assert cat.query("SELECT v FROM a") == [{"v": "x"}]


def test_a_file_that_is_not_a_catalog_is_catalog_corrupt(path):
    path.parent.mkdir(parents=True)
    path.write_bytes(b"this is not a sqlite database at all" * 100)

    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    error = caught.value
    assert error.code == "CATALOG_CORRUPT"
    assert error.category is ErrorCategory.RESOURCE
    assert "probe.sqlite" in error.message
    assert str(path) in error.hint and "toft backup restore" in error.hint
    path.unlink()


def damage_first_table(path: Path) -> None:
    """Overwrite page 2, where the first table's rows live, with bytes SQLite cannot read."""
    raw = bytearray(path.read_bytes())
    size = int.from_bytes(raw[16:18], "big")  # the page size, from the file's header
    raw[size : 2 * size] = b"\xff" * size
    path.write_bytes(bytes(raw))


def test_a_damaged_page_found_by_a_query_is_catalog_corrupt(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")
    damage_first_table(path)

    with Probe(path) as cat, pytest.raises(HandlerError) as caught:
        cat.query("SELECT * FROM a")

    assert caught.value.code == "CATALOG_CORRUPT" and caught.value.hint
    assert_chained_to_nothing(caught.value)
    path.unlink()


def test_a_resource_error_while_opening_is_catalog_unavailable(path):
    read_only = with_migrations("PRAGMA query_only = 1; CREATE TABLE a (id INTEGER)")

    with pytest.raises(HandlerError) as caught:
        read_only(path).open()

    error = caught.value
    assert error.code == "CATALOG_UNAVAILABLE"
    assert error.category is ErrorCategory.RESOURCE
    assert "probe.sqlite" in error.message and "SQLITE_READONLY" in error.message and error.hint
    path.unlink()


@pytest.mark.parametrize("blocker", ["a file where its folder goes", "a folder where it goes"])
def test_a_catalog_that_cannot_be_made_is_catalog_unavailable(tmp_path, blocker):
    if blocker == "a file where its folder goes":
        (tmp_path / "catalogs").write_text("", encoding="utf-8")
    else:
        (tmp_path / "catalogs" / "probe.sqlite").mkdir(parents=True)

    with pytest.raises(HandlerError) as caught:
        Probe(tmp_path / "catalogs" / "probe.sqlite").open()

    error = caught.value
    assert error.code == "CATALOG_UNAVAILABLE"
    assert error.category is ErrorCategory.RESOURCE
    assert "probe.sqlite" in error.message and error.hint
    assert_chained_to_nothing(error)


# -- transactions, queries and writes ---------------------------------------------------------


def test_a_transaction_commits_all_its_writes(path):
    with Probe(path) as cat:
        with cat.transaction():
            cat.execute("INSERT INTO a (id, v) VALUES (1, 'x')")
            cat.execute("INSERT INTO b (a_id) VALUES (1)")

        assert cat.query("SELECT v FROM a") == [{"v": "x"}]
        assert cat.query("SELECT a_id FROM b") == [{"a_id": 1}]


def test_a_transaction_that_raises_writes_nothing(path):
    with Probe(path) as cat:
        with pytest.raises(ValueError, match="stop"), cat.transaction():
            cat.execute("INSERT INTO a (id, v) VALUES (1, 'x')")
            cat.execute("INSERT INTO b (a_id) VALUES (1)")
            raise ValueError("stop")

        assert cat.query("SELECT * FROM a") == []
        assert cat.query("SELECT * FROM b") == []
        with cat.transaction():  # the next one starts clean
            cat.execute("INSERT INTO a (v) VALUES ('y')")
        assert cat.query("SELECT v FROM a") == [{"v": "y"}]


def test_a_nested_transaction_is_refused_and_the_outer_one_writes_nothing(path):
    with Probe(path) as cat:
        with pytest.raises(HandlerError) as caught, cat.transaction():
            cat.execute("INSERT INTO a (v) VALUES ('x')")
            with cat.transaction():
                pass

        assert caught.value.code == "NESTED_TRANSACTION"
        assert caught.value.category is ErrorCategory.INTERNAL and caught.value.hint
        assert cat.query("SELECT * FROM a") == []


@dataclass(frozen=True)
class ARow:
    id: int
    v: str | None


def test_query_and_one_give_dicts_or_the_row_type_asked_for(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (id, v) VALUES (?, ?)", (1, "x"))
        cat.execute("INSERT INTO a (id, v) VALUES (?, ?)", (2, None))

        assert cat.query("SELECT id, v FROM a ORDER BY id") == [
            {"id": 1, "v": "x"},
            {"id": 2, "v": None},
        ]
        assert cat.query("SELECT id, v FROM a ORDER BY id", row=ARow) == [
            ARow(1, "x"),
            ARow(2, None),
        ]
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (1,)) == {"id": 1, "v": "x"}
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (2,), row=ARow) == ARow(2, None)
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (3,)) is None
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (3,), row=ARow) is None


def test_execute_gives_the_rows_a_write_returns(path):
    with Probe(path) as cat:
        assert cat.execute("INSERT INTO a (v) VALUES ('x')") == []
        assert cat.execute("INSERT INTO a (v) VALUES (?) RETURNING id, v", ("y",)) == [
            {"id": 2, "v": "y"}
        ]
        changed = cat.execute("UPDATE a SET v = upper(v) RETURNING id, v", row=ARow)

    assert sorted(changed, key=lambda r: r.id) == [ARow(1, "X"), ARow(2, "Y")]


# -- no bound value in any error -------------------------------------------------------------


class Holder:
    """A value SQLite cannot bind, whose text holds the marker."""

    def __repr__(self) -> str:
        return f"Holder({MARKER})"

    __str__ = __repr__


class Strict(Catalog):
    NAME = "probe"
    MIGRATIONS = (
        *Probe.MIGRATIONS,
        "CREATE TABLE s (n INTEGER NOT NULL CHECK (n > 0), name TEXT UNIQUE) STRICT",
        "CREATE VIRTUAL TABLE f USING fts5(body)",
        "CREATE TABLE guarded (v TEXT); CREATE TRIGGER guard BEFORE INSERT ON guarded "
        "BEGIN SELECT RAISE(ABORT, 'refused: ' || NEW.v); END",
    )


# What each failing statement binding the marker raises. SQLite's own text quotes the marker in
# the last four (an FTS5 query, a JSON path, a trigger's RAISE, a value it cannot encode).
FAILING = {
    "a duplicate key": ("INSERT INTO a (id, v) VALUES (1, ?)", (MARKER,), "CATALOG_DUPLICATE"),
    "a unique column": ("INSERT INTO s (n, name) VALUES (1, ?)", (MARKER,), "CATALOG_DUPLICATE"),
    "a strict type": ("INSERT INTO s (n) VALUES (?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "a check": ("INSERT INTO s (n, name) VALUES (-1, ?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "a foreign key": ("INSERT INTO b (a_id) VALUES (?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "too many values": (
        "SELECT * FROM a WHERE v = ?",
        (MARKER, MARKER),
        "CATALOG_STATEMENT_FAILED",
    ),
    "no such table": ("SELECT * FROM nowhere WHERE v = ?", (MARKER,), "CATALOG_STATEMENT_FAILED"),
    "a value it cannot bind": (
        "INSERT INTO a (v) VALUES (?)",
        (Holder(),),
        "CATALOG_STATEMENT_FAILED",
    ),
    "an fts5 query": (
        "SELECT * FROM f WHERE f MATCH ?",
        (f"pw-{MARKER}",),
        "CATALOG_STATEMENT_FAILED",
    ),
    "a json path": ("SELECT json_extract('{}', ?)", (MARKER,), "CATALOG_STATEMENT_FAILED"),
    "a trigger's raise": ("INSERT INTO guarded (v) VALUES (?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "a lone surrogate": (
        "INSERT INTO a (v) VALUES (?)",
        (f"{MARKER}\ud800",),
        "CATALOG_STATEMENT_FAILED",
    ),
}


def assert_no_marker(error: BaseException) -> None:
    """Neither the error nor anything chained to it quotes the marker."""
    seen: BaseException | None = error
    while seen is not None:
        text = "".join(traceback.format_exception_only(seen)) + repr(seen) + repr(seen.args)
        if isinstance(seen, HandlerError):
            text += f"{seen.message} {seen.hint}"
        assert MARKER not in text
        seen = seen.__cause__ or seen.__context__


@pytest.mark.parametrize("what", FAILING)
def test_a_failing_statement_quotes_no_bound_value(path, what):
    sql, args, code = FAILING[what]
    with Strict(path) as cat:
        cat.execute("INSERT INTO a (id, v) VALUES (1, 'x')")
        cat.execute("INSERT INTO s (n, name) VALUES (1, ?)", (MARKER,))
        cat.execute("INSERT INTO f (body) VALUES ('some text')")
        for attempt in (lambda: cat.execute(sql, args), lambda: cat.query(sql, args)):
            with pytest.raises(HandlerError) as caught:
                attempt()
            assert caught.value.code == code
            assert "probe.sqlite" in caught.value.message and caught.value.hint
            assert_no_marker(caught.value)
            assert_chained_to_nothing(caught.value)
        with pytest.raises(HandlerError) as caught, cat.transaction():
            cat.execute(sql, args)
        assert caught.value.code == code
        assert_no_marker(caught.value)


def test_a_busy_or_damaged_catalog_quotes_no_bound_value(path, quick_busy):
    with (
        Probe(path) as cat,
        holding_the_write_lock(path),
        pytest.raises(HandlerError) as caught,
    ):
        cat.execute("INSERT INTO a (v) VALUES (?)", (MARKER,))
    assert caught.value.code == "CATALOG_BUSY"
    assert_no_marker(caught.value)

    damage_first_table(path)
    with Probe(path) as cat, pytest.raises(HandlerError) as caught:
        cat.query("SELECT * FROM a WHERE v = ?", (MARKER,))
    assert caught.value.code == "CATALOG_CORRUPT"
    assert_no_marker(caught.value)


# -- read-only: personal as a tenant session reads it ------------------------------------------


def personal(read_only: bool = True) -> Tenant:
    root = home() / "tenants" / "personal"
    return Tenant(ReadOnlyPath(root) if read_only else root)


def test_a_read_only_catalog_reads_and_never_changes_the_file():
    with Probe.for_tenant(personal(read_only=False)) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('kept')")
    path = personal().catalog_path("probe")
    before = path.read_bytes()

    # read-only comes with the path, however the catalog is made
    for made in (Probe.for_tenant(personal()), Probe(path), Probe(path.parent / path.name)):
        with made as cat:
            assert cat.query("SELECT v FROM a") == [{"v": "kept"}]
            with pytest.raises(HandlerError) as caught:
                cat.execute("INSERT INTO a (v) VALUES ('changed')")
        assert caught.value.code == "CATALOG_READ_ONLY"
        assert caught.value.category is ErrorCategory.PERMISSION and caught.value.hint
    assert path.read_bytes() == before


def test_a_read_only_catalog_is_never_made_nor_migrated():
    with pytest.raises(HandlerError) as missing:
        Probe.for_tenant(personal()).open()
    assert missing.value.code == "CATALOG_MISSING" and missing.value.hint
    assert not (personal().root / "catalogs").exists()

    class Older(Catalog):
        NAME = "probe"
        MIGRATIONS = Probe.MIGRATIONS[:1]

    with Older.for_tenant(personal(read_only=False)):
        pass
    path = personal().catalog_path("probe")
    before = path.read_bytes()
    with pytest.raises(HandlerError) as outdated:
        Probe.for_tenant(personal()).open()
    assert outdated.value.code == "CATALOG_OUTDATED"
    assert outdated.value.category is ErrorCategory.UNSUPPORTED
    assert "personal session" in outdated.value.hint
    assert path.read_bytes() == before
    assert user_version(path) == 1


def test_a_read_that_sqlite_cannot_recover_read_only_is_not_called_a_refused_write(monkeypatch):
    """SQLITE_READONLY_RECOVERY and its kin come from a read, not a write: they are
    CATALOG_UNAVAILABLE, never CATALOG_READ_ONLY."""
    with Probe.for_tenant(personal(read_only=False)):
        pass

    class Recovering(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith("SELECT"):
                error = sqlite3.OperationalError("cannot recover")
                error.sqlite_errorcode = sqlite3.SQLITE_READONLY_RECOVERY
                error.sqlite_errorname = "SQLITE_READONLY_RECOVERY"
                raise error
            return super().execute(sql, *args)

    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Recovering, **k))
    with Probe.for_tenant(personal()) as cat, pytest.raises(HandlerError) as caught:
        cat.query("SELECT v FROM a")
    assert caught.value.code == "CATALOG_UNAVAILABLE"
    assert "SQLITE_READONLY_RECOVERY" in caught.value.message


@pytest.mark.parametrize(
    ("path", "uri"),
    [
        (PureWindowsPath(r"\\host\share\toft\c.sqlite"), "file:////host/share/toft/c.sqlite"),
        (PureWindowsPath(r"C:\Users\a b\#1\c.sqlite"), "file:///C:/Users/a%20b/%231/c.sqlite"),
        (PurePosixPath("/home/ü/50%?/c.sqlite"), "file:///home/%C3%BC/50%25%3F/c.sqlite"),
    ],
    ids=["unc", "drive", "posix"],
)
def test_the_read_only_uri_reaches_every_kind_of_path(path, uri):
    assert read_only_uri(path) == f"{uri}?mode=ro"
    assert read_only_uri(path, immutable=True) == f"{uri}?mode=ro&immutable=1"


def test_a_read_only_catalog_opens_under_a_folder_with_odd_names():
    odd = home() / "a b" / "#1 50%" / "ü"
    with Probe(odd / "probe.sqlite") as cat:
        cat.execute("INSERT INTO a (v) VALUES ('kept')")
    with Probe(ReadOnlyPath(odd / "probe.sqlite")) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "kept"}]
