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
from pathlib import Path
from typing import Any

import pytest

from toft.core import terminal
from toft.core.ages import stamp
from toft.core.params import describe
from toft.core.tenant import toft_home
from toft.dispatch import may_delete

from ..test_reads_only import contents
from .calls import PASSPHRASE, shown
from .level import PLANTED, Place, Typed
from .test_dry_runs import OWN

DELETES = [o for o in shown() if may_delete(o)]
DRY = [o for o in DELETES if any(f.name == "dry_run" for f in describe(o.params_cls))]
COUNTED = [o for o in DRY if o.deletes_for_good]  # those that may find nothing to delete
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


def _old_runtime(at: Place) -> None:
    at.call("runtimes.create", name="old", expires_after=1).raise_for_error()
    catalog = toft_home() / "tenants" / "acme" / "catalogs" / "runtimes.sqlite"
    with closing(sqlite3.connect(catalog)) as db, db:
        old = "2020-01-01T00:00:00+00:00"
        db.execute("UPDATE runtimes SET expires_at = ? WHERE name = 'old'", (old,))


def _old_runs(at: Place) -> None:
    for _ in range(2):  # the last one of an operation stays
        at.call("storage.list").raise_for_error()
    with closing(sqlite3.connect(toft_home() / "tenants/acme/catalogs/runs.sqlite")) as db, db:
        old = "2020-01-01T00:00:00.000+00:00"
        db.execute("UPDATE runs SET started_at = ?, finished_at = ?", (old, old))
    at.call("runs.doctor", repair=True).raise_for_error()  # what changed what, by those days


def _another_secret(at: Place) -> None:
    at.call("vault.edit", name="crm", secret=f"{PLANTED}-since").raise_for_error()


# what is done first, so that there is something to delete
LEFT: dict[str, Callable[[Place], None]] = {
    "backup.prune": _two_backups,
    "backup.take_secret": _another_secret,
    "docs.gc": _old_documents,
    "runs.gc": _old_runs,
    "runtimes.gc": _old_runtime,
}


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


@pytest.mark.parametrize("info", DELETES, ids=lambda o: o.name)
def test_only_a_yes_deletes(info, place, person):
    at, words = ready(place, info)
    before, kept, dry = contents(), dict(at.secrets.entries), info in DRY
    had, old = len(runs_of(info.name)), old_runs()
    for says in NOT_YES:
        typed = person.types(at, *words, says=says)
        assert (typed.code, person.asked) == (4, 1), typed.err
        assert typed.result.errors[0].code == "NOT_CONFIRMED" and typed.out == ""
        assert typed.err.count(QUESTION) == 1
        assert "--confirm" in typed.result.errors[0].hint
    assert not changed(before) and at.secrets.entries == kept and old_runs() == old
    assert runs_of(info.name, had) == [True] * len(NOT_YES) * dry  # nothing but the dry runs
    sentence = info.asks_first or dict(_field(info).asks_first)["delete"]
    shown, _, _ = typed.err.partition(QUESTION)
    assert shown.rstrip().endswith(sentence)
    assert shown.strip() != sentence.strip()  # what would go stands over it, or its name
    assert PLANTED not in typed.err and PASSPHRASE not in typed.err
    typed = person.types(at, *words, says=" YES \n")
    assert (typed.code, person.asked) == (0, 1), typed.err
    assert changed(before) or at.secrets.entries != kept or old_runs() < old
    assert runs_of(info.name, had)[-1] is False


def _field(info: Any) -> Any:
    return next(f for f in describe(info.params_cls) if f.deletes_for_good)


@pytest.mark.parametrize("info", DELETES, ids=lambda o: o.name)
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


@pytest.mark.parametrize("info", DRY, ids=lambda o: o.name)
def test_a_dry_run_is_asked_nothing(info, place, person):
    at, words = ready(place, info)
    before, had = contents(), len(runs_of(info.name))
    typed = person.types(at, *words, "--dry-run")
    assert (typed.code, person.asked) == (0, 0), typed.err
    assert not changed(before) and runs_of(info.name, had) == [True]


def test_what_may_find_nothing_to_delete_says_which_counts_tell_it():
    """One that is given no name looks for what may go. Without its counts it would ask about
    nothing, and drop out of the test below."""
    looks = {o.name for o in DRY if not any(f.required for f in describe(o.params_cls))}
    assert looks == {o.name for o in COUNTED}


@pytest.mark.parametrize("info", COUNTED, ids=lambda o: o.name)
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
    """The console that Task Scheduler gives a command: a question there would wait for ever."""
    monkeypatch.setattr("toft.core.terminal.is_seen", lambda: False)
    monkeypatch.setattr("toft.cli.prompts.is_seen", lambda: False)


def test_where_nobody_sees_the_console_nobody_is_asked(place, person, unseen):
    assert person.types(place("storage.gc"), *GC).code == 0 and person.asked == 0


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


def test_what_is_refused_is_refused_without_a_question(place, person):
    at = place("backup.delete")
    for words, code in (
        (("backup", "delete", "nope"), "BACKUP_NOT_FOUND"),  # its dry run is refused
        (("vault", "archive", "@last-run"), "NOT_AVAILABLE"),
    ):
        typed = person.types(at, "--tenant", "acme", *words)
        assert (typed.result.errors[0].code, person.asked) == (code, 0), typed.err


def test_what_was_asked_about_is_what_goes(place, person):
    """`@last` is another profile once one is added, while the question stands there."""
    at = place("vault.archive")

    def meanwhile() -> str:
        at.call("vault.add", name="newer", platform="sqlite", settings={"path": "x.db"})
        return "y\n"

    typed = person.types(at, "--tenant", "acme", "vault", "archive", "@last", says=meanwhile)
    asked = re.findall(r"^vault\.archive: (\w+)$", typed.err, re.MULTILINE)
    assert asked == [typed.result.report["name"]] != ["newer"]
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
    given = {o.name: GIVEN.get(o.name, {}).get("action") for o in DELETES if not o.deletes_for_good}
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
