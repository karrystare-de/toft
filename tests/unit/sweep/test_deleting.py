"""A command that deletes for good asks the person who types it at a terminal, having shown what
would go, and asks nobody else. The operations say which commands those are (`deletes_for_good`): a
new one is taken in by itself, and has a line in `LEFT` when nothing in the level is old enough."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from operator import attrgetter
from pathlib import Path
from typing import Any

import pytest

from toft.cli.deleting import what_goes
from toft.core import terminal
from toft.core.ages import stamp
from toft.core.params import describe
from toft.core.tenant import toft_home
from toft.dispatch import may_delete

from ..test_reads_only import contents
from .calls import PASSPHRASE, shown
from .level import PLANTED, WORD, Place, Typed
from .test_dry_runs import OWN

DELETES = [o for o in shown() if may_delete(o)]
COUNTED = [o for o in DELETES if o.deletes_for_good]  # those that may find nothing to delete
LOOKS = [o for o in COUNTED if not any(f.required for f in describe(o.params_cls))]
NAMES = attrgetter("name")
QUESTION = "Delete for good? [y/N] "
NOT_YES = ["n\n", "\n", "", "N\n", "yess\n", "ja\n", "y n\n", "1\n"]  # "": the end of the input
# the params that make its own call one that deletes
GIVEN: dict[str, dict[str, Any]] = {
    "artifacts.views": {"action": "delete", "name": "mine"},
    "storage.gc": {"older_than": "0s"},
}


def _old_documents(at: Place) -> None:
    later = stamp(datetime.now(UTC) + timedelta(days=1))
    at.patch.setattr("toft_docs.trash.past_restoring", lambda: later)


def _two_backups(at: Place) -> None:
    from toft_backup.configs import BackupConfig

    kept = {**BackupConfig.__init__.__kwdefaults__, "keep_last": 1}
    at.patch.setattr(BackupConfig.__init__, "__kwdefaults__", kept)
    at.call("backup.create", passphrase=PASSPHRASE).raise_for_error()


def _old_runtime(at: Place, name: str = "old") -> None:
    at.call("runtimes.create", name=name, expires_after=1).raise_for_error()
    catalog = toft_home() / "tenants" / "acme" / "catalogs" / "runtimes.sqlite"
    with closing(sqlite3.connect(catalog)) as db, db:
        old = "2020-01-01T00:00:00+00:00"
        db.execute("UPDATE runtimes SET expires_at = ? WHERE name = ?", (old, name))


def _old_runs(at: Place) -> None:
    for _ in range(2):  # the last one of an operation stays
        at.call("storage.list").raise_for_error()
    with closing(sqlite3.connect(toft_home() / "tenants/acme/catalogs/runs.sqlite")) as db, db:
        old = "2020-01-01T00:00:00.000+00:00"
        db.execute("UPDATE runs SET started_at = ?, finished_at = ?", (old, old))
    at.call("runs.doctor", repair=True).raise_for_error()  # what changed what, by those days


# the lists of a dry run's report that say what does not go
STAYS = {"kept", "spared", "stays"}
# what is done first, so that there is something to delete
LEFT: dict[str, Callable[[Place], None]] = {
    "backup.prune": _two_backups,
    "docs.gc": _old_documents,
    "runs.gc": _old_runs,
    "runtimes.gc": _old_runtime,
}


# -- what a person reads above the question --------------------------------------------------------

# of the call of each: what tells the person what they lose
READS: dict[str, tuple[str, ...]] = {
    "artifacts.views": ("name: mine", '"type":"document"'),
    "backup.delete": ("name: acme-", "made_at: 2"),
    "backup.prune": ("backups:\n", "  acme-"),
    "backup.take_secret": ("name: acme-", "profile: crm", "replaced: crm"),
    "docs.gc": (f"{WORD} deleted", "  deleted.txt "),  # a document's title, and a library file's
    "lookups.remove": ("name: sizes", "values: 2", "description: Sizes."),
    "runs.gc": ("  storage.list ",),
    "runtimes.gc": ("  runtime  old   expired",),
    "runtimes.remove": ("name: dev", "features: echo"),
    "storage.gc": ("  sales  gone ",),
    "vault.archive": ("name: bank", "platform: sftp", "has_secret: yes", "used_by: none"),
}


# -- somebody else, while the question stands there ------------------------------------------------


def _another_in_the_trash(at: Place) -> None:
    at.call("dataset.drop", table="sales.old").raise_for_error()


def _another_document(at: Place) -> None:
    at.call("docs.delete", doc=at.ids["ticked"]).raise_for_error()


def _older_runs(at: Place) -> None:
    for at_once in ("1", "2"):  # the last one stays
        _done(at, "lookups.set", name="sizes", data=at_once)
    with closing(sqlite3.connect(toft_home() / "tenants/acme/catalogs/runs.sqlite")) as db, db:
        old = "2020-01-01T00:00:00.000+00:00"
        given = "SET started_at = ?, finished_at = ? WHERE operation = 'lookups.set'"
        db.execute(f"UPDATE runs {given}", (old, old))
    _done(at, "runs.doctor", repair=True)


def _another_old_runtime(at: Place) -> None:
    _old_runtime(at, "older")


# what makes other things go than the person was shown, and what it brings into the list
MEANWHILE: dict[str, tuple[Callable[[Place], None], str]] = {
    "artifacts.views": (
        lambda at: _done(at, "artifacts.views", action="save", name="mine", filter={"type": "log"}),
        '"type":"log"',
    ),
    "backup.prune": (lambda at: _done(at, "backup.create", passphrase=PASSPHRASE), "deleted: 3"),
    "docs.gc": (_another_document, f"{WORD} plan"),
    "lookups.remove": (lambda at: _done(at, "lookups.set", name="sizes", data=["L"]), "values: 1"),
    "runs.gc": (_older_runs, "  lookups.set "),
    "runtimes.gc": (_another_old_runtime, "  older "),
    "runtimes.remove": (
        lambda at: _done(at, "runtimes.install", name="dev", package=["requests"]),
        "packages: requests",
    ),
    "storage.gc": (_another_in_the_trash, "  sales  old "),
    "vault.archive": (
        lambda at: _done(at, "vault.edit", name="bank", settings={"host": "db2.test"}),
        "db2.test",
    ),
}
# nobody can change what these delete: a backup is as it was made, and of a secret nothing is told
AS_IT_WAS = {"backup.delete", "backup.take_secret"}


def _done(at: Place, operation: str, **params: Any) -> None:
    at.call(operation, **params).raise_for_error()


class Person:
    """Somebody at a terminal: what they answer the question (`says`), and how often one came."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
        self.says: str | Callable[[], str] = ""
        self.asked = 0
        self._patch, self._capsys = monkeypatch, capsys
        monkeypatch.setattr(terminal, "is_terminal", lambda stream: stream.isatty())
        monkeypatch.setattr(sys.stdin, "readline", self._answer)

    def _answer(self) -> str:
        self.asked += 1
        return self.says if isinstance(self.says, str) else self.says()

    def on(self, tty: bool) -> None:
        """For the next command: pytest swaps in a stderr of its own after the fixtures."""
        self._patch.setattr(sys.stderr, "isatty", lambda: tty)

    def types(
        self, at: Place, *words: str, says: str | Callable[[], str] = "n\n", tty: bool = True
    ) -> Typed:
        self.says, self.asked = says, 0
        self.on(tty)
        return at.typed(*words, capsys=self._capsys, tty=tty)


@pytest.fixture
def person(monkeypatch, capsys) -> Person:
    return Person(monkeypatch, capsys)


def ready(place: Callable[[str], Place], info: Any) -> tuple[Place, list[str]]:
    """The level with something for `info` to delete, and the words that delete it."""
    at = place(info.name)
    LEFT.get(info.name, lambda _: None)(at)
    return at, at.words(**GIVEN.get(info.name, {}))


def runs_of(operation: str, before: int = 0) -> list[bool]:
    """The runs that history has of `operation` but for the first ones, those `before`: for each,
    whether it was a dry run."""
    with closing(sqlite3.connect(toft_home() / "tenants/acme/catalogs/runs.sqlite")) as db:
        told = "SELECT params_json FROM runs WHERE operation = ? ORDER BY started_at"
        kept = [json.loads(params or "{}") for (params,) in db.execute(told, (operation,))]
    return [params.get("dry_run") is True for params in kept[before:]]


def old_runs() -> set[str]:
    """The runs of long ago (`_old_runs`): the history's file changes with each call, so `changed`
    says nothing of it."""
    with closing(sqlite3.connect(toft_home() / "tenants/acme/catalogs/runs.sqlite")) as db:
        return {id_ for (id_,) in db.execute("SELECT id FROM runs WHERE started_at < '2021'")}


def changed(before: dict[str, Any]) -> set[str]:
    """What a command changed, but for the note of the level that its owner last worked in."""
    after = contents()
    files = {*before, *after} - {"worked.json"}
    return {f for f in files if before.get(f) != after.get(f) and not OWN.search(f)}


@pytest.mark.parametrize("info", DELETES, ids=NAMES)
def test_only_a_yes_deletes(info, place, person):
    at, words = ready(place, info)
    before, kept = contents(), dict(at.secrets.entries)
    had, old = len(runs_of(info.name)), old_runs()
    for says in NOT_YES:
        typed = person.types(at, *words, says=says)
        assert (typed.code, person.asked) == (4, 1), typed.err
        assert typed.result.errors[0].code == "NOT_CONFIRMED" and typed.out == ""
        assert typed.err.count(QUESTION) == 1
        assert "--confirm" in typed.result.errors[0].hint
    assert not changed(before) and at.secrets.entries == kept and old_runs() == old
    assert runs_of(info.name, had) == [True] * len(NOT_YES)  # nothing but the dry runs
    sentence = info.asks_first or dict(_field(info).asks_first)["delete"]
    shown, _, _ = typed.err.partition(QUESTION)
    assert shown.rstrip().endswith(sentence)
    lacks = [text for text in READS[info.name] if text not in shown]
    assert not lacks, shown
    assert PLANTED not in typed.err and PASSPHRASE not in typed.err and "<redacted>" not in shown
    typed = person.types(at, *words, says=" YES \n")
    assert (typed.code, person.asked) == (0, 1), typed.err
    assert changed(before) or at.secrets.entries != kept or old_runs() < old
    assert runs_of(info.name, had)[-1] is False


@pytest.mark.parametrize("info", [o for o in DELETES if o.name not in AS_IT_WAS], ids=NAMES)
def test_what_goes_is_what_was_shown(info, place, person):
    """Another goes than the person was shown: they are shown it, and asked again."""
    at, words = ready(place, info)
    change, brings = MEANWHILE[info.name]
    had, left = len(runs_of(info.name)), [change]

    def meanwhile() -> str:
        if left:
            left.pop()(at)
            person.on(True)
        return "y\n" if person.asked < 3 else "n\n"

    typed = person.types(at, *words, says=meanwhile)
    assert (typed.code, person.asked) == (0, 2), typed.err
    first, again, _ = typed.err.split(QUESTION, 2)
    assert brings not in first and brings in again and "while the question stood" in again
    mine = runs_of(info.name, had)
    assert mine.count(True) == 3 and mine[-1] is False


@pytest.mark.parametrize("info", DELETES, ids=NAMES)
def test_a_dry_run_says_twice_what_would_go(info, place):
    """Nothing in it ticks: else each answer would be one to a list that changed."""
    at, _ = ready(place, info)
    given = {**at.params, **GIVEN.get(info.name, {}), "dry_run": True}
    said = [what_goes(info, at.call(info.name, **given).raise_for_error()) for _ in range(2)]
    assert said[0] == said[1] and any(said[0].values())


@pytest.mark.parametrize("info", COUNTED, ids=NAMES)
def test_each_list_of_what_would_go_is_asked_about(info, place):
    """Also when it alone has something: a library file goes as a document does."""
    at, _ = ready(place, info)
    given = {**at.params, **GIVEN.get(info.name, {}), "dry_run": True}
    report = at.call(info.name, **given).raise_for_error().report
    lists = {key for key, value in report.items() if isinstance(value, list | tuple)}
    assert lists - STAYS == set(info.deletes_for_good)


def _field(info: Any) -> Any:
    return next(f for f in describe(info.params_cls) if f.deletes_for_good)


@pytest.mark.parametrize("info", DELETES, ids=NAMES)
def test_confirm_says_it_beforehand_and_a_pipe_is_asked_nothing(info, place, person):
    at, words = ready(place, info)
    had = len(runs_of(info.name))
    typed = person.types(at, *words, "--confirm")
    assert (typed.code, person.asked) == (0, 0), typed.err
    assert runs_of(info.name, had) == [False]  # not even a dry run
    at.level.as_it_was()
    at, words = ready(place, info)
    typed = person.types(at, *words, tty=False)
    assert (typed.code, person.asked) == (0, 0), typed.err
    assert runs_of(info.name, had)[-1] is False and QUESTION not in typed.err


@pytest.mark.parametrize("info", DELETES, ids=NAMES)
def test_a_dry_run_is_asked_nothing(info, place, person):
    at, words = ready(place, info)
    before, had = contents(), len(runs_of(info.name))
    typed = person.types(at, *words, "--dry-run")
    assert (typed.code, person.asked) == (0, 0), typed.err
    assert not changed(before) and runs_of(info.name, had) == [True]


def test_what_may_find_nothing_to_delete_says_which_counts_tell_it():
    """One that is given no name looks for what may go. Without its counts it would ask about
    nothing, and drop out of the test below."""
    found = {o.name for o in DELETES if not any(f.required for f in describe(o.params_cls))}
    assert found - {"artifacts.views"} == {o.name for o in LOOKS}  # it deletes what it is told


@pytest.mark.parametrize("info", LOOKS, ids=NAMES)
def test_with_nothing_to_delete_nobody_is_asked(info, empty_place, person):
    at = empty_place(info.name)
    words = [*info.name.replace("_", "-").split(".")]
    seen = at.call(info.name, dry_run=True).raise_for_error().report
    assert set(info.deletes_for_good) <= seen.keys() and not any(
        map(seen.get, info.deletes_for_good)
    )
    typed = person.types(at, *words)
    assert (typed.code, person.asked) == (0, 0), typed.err
    assert runs_of(info.name) == [True, True, False]


# -- one command, storage.gc, for what holds of them all in one place ------------------------------

GC = ("--tenant", "acme", "storage", "gc", "--older-than", "0s")


def test_with_json_the_question_stays_out_of_the_answer(place, person):
    at = place("storage.gc")
    typed = person.types(at, "--json", *GC)
    assert typed.code == 4 and json.loads(typed.out)["errors"][0]["code"] == "NOT_CONFIRMED"
    assert QUESTION in typed.err and "trash_id" in typed.err  # what would go, for the person
    typed = person.types(at, "--json", *GC, says="y\n")
    assert typed.code == 0 and json.loads(typed.out)["report"]["dry_run"] is False


@pytest.mark.parametrize("as_json", [False, True])
def test_ctrl_c_at_the_question_stops_the_command_and_nothing_ran(place, person, capsys, as_json):
    def stop() -> str:
        raise KeyboardInterrupt

    at = place("storage.gc")
    person.says, before = stop, contents()
    person.on(True)
    code, out, err = at.toft(*["--json"] * as_json, *GC, capsys=capsys, tty=True)
    assert code == 130 and not changed(before) and runs_of("storage.gc") == [True]
    if as_json:
        assert "Nothing ran" in json.loads(out)["errors"][0]["hint"]
    else:
        assert out == "" and err.endswith(f"{QUESTION}interrupted\n")


@pytest.fixture
def unseen(monkeypatch) -> None:
    """The console of a task that runs hidden: a question there would wait for ever."""
    monkeypatch.setattr("toft.core.terminal.is_seen", lambda: False)
    monkeypatch.setattr("toft.cli.prompts.is_seen", lambda: False)


def test_where_nobody_sees_the_console_nobody_is_asked(place, person, unseen):
    assert person.types(place("storage.gc"), *GC).code == 0 and person.asked == 0


class OnWindows:
    platform = "win32"

    def __getattr__(self, name: str) -> Any:
        return getattr(sys, name)


def test_a_window_that_task_scheduler_opened_is_asked_as_any_other(place, person, monkeypatch):
    """A person may have their shell from it, and nobody to ask is no yes. A script of a task that
    shows its window waits there, and nothing is lost."""
    monkeypatch.setattr(terminal, "sys", OnWindows())
    monkeypatch.setattr(terminal, "_console_window", lambda: ("ConsoleWindowClass", True))
    monkeypatch.setattr(terminal, "_is_on_a_screen", lambda: True)
    monkeypatch.setattr(terminal, "_opened_by_a_task", lambda: True)
    monkeypatch.setattr(terminal, "_pipe_of", lambda _: None)  # what it writes to is the window
    archive = next(o for o in DELETES if o.name == "vault.archive")
    at, words = ready(place, archive)
    before, kept = contents(), dict(at.secrets.entries)
    typed = person.types(at, *words, says="\n")
    assert (typed.code, person.asked) == (4, 1), typed.err
    assert typed.result.errors[0].code == "NOT_CONFIRMED"
    assert not changed(before) and at.secrets.entries == kept
    assert not terminal.is_read()  # nobody typed it, for all that toft can tell


def test_a_question_that_a_pipe_is_refused_is_refused_there_too(place, person, unseen):
    at = place("storage.gc")
    first = person.types(at, *GC).result.run_id
    for words, code in (
        (("runs", "rerun", first), "CONFIRM_REQUIRED"),
        (("vault", "archive"), "INVALID_PARAMS"),  # what is missing is not asked for
    ):
        typed = person.types(at, "--tenant", "acme", *words)
        assert (typed.result.errors[0].code, person.asked) == (code, 0), typed.err


def test_a_secret_is_replaced_after_a_question_and_a_missing_one_taken_without(place, person):
    """`backup take-secret NAME` alone replaces none, and a question about nothing teaches a person
    to say yes unread."""
    at = place("backup.take_secret")
    at.secrets.entries.clear()
    words = at.words(profile=None)
    typed = person.types(at, *words)
    assert (typed.code, person.asked) == (0, 0) and at.secrets.entries, typed.err


def test_a_run_made_again_asks_once(place, person):
    """`runs.rerun` and a preset ask themselves, whoever makes the call."""
    at = place("storage.gc")
    first = person.types(at, *GC, "--confirm").result.run_id
    again = ("--tenant", "acme", "runs", "rerun", first)
    typed = person.types(at, *again)
    assert (typed.code, person.asked) == (4, 1) and "Run it? [y/N] " in typed.err
    typed = person.types(at, *again, says="y\n")
    assert (typed.code, person.asked) == (0, 1) and QUESTION not in typed.err


# a call of each that is refused whatever is answered. What takes no name can only be given wrong
REFUSED: dict[str, list[tuple[tuple[str, ...], str]]] = {
    "artifacts.views": [
        (("delete", "nosuch"), "VIEW_NOT_FOUND"),
        (("delete",), "INVALID_PARAMS"),
        (("delete", "min"), "VIEW_NOT_FOUND"),
    ],
    "backup.delete": [(("nope",), "BACKUP_NOT_FOUND")],
    "backup.prune": [],
    "backup.take_secret": [
        (("nope", "crm"), "BACKUP_NOT_FOUND"),
        (("{backup}", "crm99"), "SECRET_NOT_IN_BACKUP"),
        (("{backup}", "crm", "--passphrase", "another-one"), "EXPORT_NOT_DECRYPTED"),
    ],
    "docs.gc": [],
    "lookups.remove": [
        (("look99",), "LOOKUP_NOT_FOUND"),
        (("personal:regions",), "PERSONAL_READ_ONLY"),
        (("Not a name",), "INVALID_NAME"),
    ],
    "runs.gc": [(("--older-than", "1m"), "INVALID_PARAMS")],
    "runtimes.gc": [],
    "runtimes.remove": [
        (("nope",), "RUNTIME_NOT_FOUND"),
        (("default",), "DEFAULT_RESET_ONLY"),
    ],
    "storage.gc": [(("--older-than", "soon"), "INVALID_PARAMS")],
    "vault.archive": [
        (("crm99",), "PROFILE_NOT_FOUND"),
        (("old_profile",), "PROFILE_ARCHIVED"),
        (("bank", "--id", "01MAZ3VW4J9DXMJQVH2W56WEVQ"), "PROFILE_CHANGED"),
        (("@last-run",), "NOT_AVAILABLE"),
    ],
}


@pytest.mark.parametrize("info", DELETES, ids=NAMES)
def test_what_is_refused_is_refused_without_a_question(info, place, person):
    """A question about what isn't there, or won't be, teaches a person to say yes unread."""
    at = place(info.name)
    group, _, name = info.name.partition(".")
    before, kept = contents(), dict(at.secrets.entries)
    opens = ("--passphrase", PASSPHRASE) if info.name == "backup.take_secret" else ()
    own = [(("acme", group, name, *words), code) for words, code in REFUSED[info.name]]
    away = [w for w in at.words(**GIVEN.get(info.name, {})) if w not in ("--tenant", "acme")]
    for (level, *words), code in [*own, (("put_away", *away), "TENANT_ARCHIVED")]:
        words = [word.format(**at.ids) for word in words]
        words += () if "--passphrase" in words else opens
        typed = person.types(at, "--tenant", level, *words)
        assert (typed.result.errors[0].code, person.asked) == (code, 0), typed.err
        assert typed.code != 0 and QUESTION not in typed.err
    assert not changed(before) and at.secrets.entries == kept


def test_what_was_asked_about_is_what_goes(place, person):
    """`@last` is another profile once one is added, while the question stands there."""
    at = place("vault.archive")

    def meanwhile() -> str:
        at.call("vault.add", name="newer", platform="sqlite", settings={"path": "x.db"})
        return "y\n"

    typed = person.types(at, "--tenant", "acme", "vault", "archive", "@last", says=meanwhile)
    asked = re.findall(r"^name: (\w+)$", typed.err, re.MULTILINE)
    assert set(asked) == {typed.result.report["name"]} != {"newer"} and person.asked == 1
    assert "newer" in [p["name"] for p in at.call("vault.list").report["profiles"]]


# -- the flag --------------------------------------------------------------------------------------


def test_the_flag_stands_in_the_help_and_on_tab_of_these_commands_alone(empty_place, capsys):
    at = empty_place("storage.gc")
    wrong = []
    for o in shown():
        group, _, name = o.name.partition(".")
        own = any(f.name == "confirm" for f in describe(o.params_cls))
        code, out, _ = at.toft("_complete", group, name.replace("_", "-"), "--", capsys=capsys)
        offered = "--confirm" in out.split()
        assert code == 0 and not (own and may_delete(o))  # one flag, one meaning
        if offered != (own or may_delete(o)):
            wrong.append(o.name)
    assert not wrong
    for words, there in ((("storage", "gc"), True), (("storage", "trash"), False)):
        with pytest.raises(SystemExit):
            at.toft(*words, "--help", capsys=capsys)
        assert ("--confirm" in capsys.readouterr().out) == there


@pytest.mark.parametrize(
    "words",
    [("storage", "trash", "raw"), ("runtimes", "explain", "storage.gc"), ("storage", "list")],
)
def test_another_command_refuses_it_as_any_flag_it_does_not_know(place, person, words):
    typed = person.types(place("storage.gc"), "--tenant", "acme", *words, "--confirm")
    assert typed.code == 2 and typed.result.errors[0].message.startswith("unknown flag")


def test_the_readme_names_them_all():
    readme = (Path(__file__).parents[3] / "src/toft/cli/README.md").read_text("utf-8")
    listed = re.search(r"^These ask: (.*?)\. The operation", readme, re.MULTILINE | re.DOTALL)
    assert listed is not None
    named = {" ".join(word.split()) for word in re.findall(r"`([^`]+)`", listed[1])}
    given = {o.name: GIVEN.get(o.name, {}).get("action") for o in DELETES}
    assert named == {
        " ".join(filter(None, [o.name.replace(".", " ").replace("_", "-"), given.get(o.name)]))
        for o in DELETES
    }


def test_no_text_of_toft_tells_a_person_to_leave_the_question_out():
    """A hint, a README and the console's copy have the command as it asks."""
    names = [o.name.partition(".")[::2] for o in DELETES]
    typed = "|".join(f"{group} {name.replace('_', '[-_]')}" for group, name in names)
    skips = re.compile(rf"toft (?:--tenant \S+ )?(?:{typed})\b[^\n`\"]*--confirm")
    root = Path(__file__).parents[3]
    files = [
        p for top in ("src", "plugins", "docs/superpowers/specs") for p in (root / top).rglob("*")
    ]
    read = [p for p in files if p.suffix in (".py", ".md") and "tests" not in p.parts]
    assert len(read) > 300
    assert [p.name for p in read if skips.search(p.read_text("utf-8"))] == []
