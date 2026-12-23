"""The commands a doctor's fix names (`screens/fixes.py`): each read as the command line reads it
and written out again for the level it is about, so that what is copied works as it is; nothing
that is only like a command, and never one that says less than the fix did."""

from __future__ import annotations

import shlex

import pytest

from toft.cli.main import read_words
from toft.console.run_script import RUN_SCRIPT
from toft.console.screens import fixes as screens
from toft.console.screens.fixes import Fix, fixes_in
from toft.core.shell import quoted
from toft.session import operations
from toft.storage import temp_problems

OPS = {op.name: op for op in operations()}


def fixes(hint: str, level: str = "acme") -> list[Fix]:
    return fixes_in(hint, list(OPS.values()), level, None)


def lines(hint: str, level: str = "acme") -> list[str]:
    return [fix.command for fix in fixes(hint, level)]


# a fix of each shape the doctors give, and how its commands are written out. That every fix a
# doctor gives can be read at all, its own tests say (`_doctors_fixes_open` in conftest.py).
KNOWN = {
    "Rewrite it: toft storage mark erp --alias erp": ["storage mark --alias erp erp"],
    "Add them: toft storage project_update tools (--dry-run lists them first); it changes no "
    "line the project has, and commits nothing.": ["storage project_update tools"],
    "See what it removes: toft runtimes gc --dry-run; then: toft runtimes gc. To keep it, "
    "rebuild it: toft runtimes reset q4": [
        "runtimes gc --dry-run", "runtimes gc", "runtimes reset q4",
    ],
    "If a remove is running, wait for it; otherwise finish it: toft runtimes remove dev (or: "
    "toft runtimes gc)": ["runtimes remove dev", "runtimes gc"],
    "Rebuild it from its runtime.toml: toft runtimes reset dev (see it first: toft runtimes show "
    "dev)": ["runtimes reset dev", "runtimes show dev"],
    'Pin them at the version installed now: toft runtimes install dev --package "a==1.2" '
    '--package "b[x]==3"': ["runtimes install --package 'a==1.2' --package 'b[x]==3' dev"],
    "toft docs doctor --repair gives it the fields a new one has": ["docs doctor --repair"],
    "Delete them for good: toft docs gc": ["docs gc"],
    "The table is in the trash: toft dataset restore 01KDFAKE brings it back to them. Otherwise "
    "toft dataset doctor --repair removes them.": [
        "dataset restore 01KDFAKE", "dataset doctor --repair",
    ],
    "Move it out of the lake's folder by hand (toft storage show erp shows where the folder is)": [
        "storage show erp"
    ],
    "Put it back where it was (toft storage show erp shows where), or, if the lake is gone for "
    "good, trash it: toft storage trash erp. Until then the doctor repairs none.": [
        "storage show erp", "storage trash erp",
    ],
    "or drop the table to the trash: toft dataset drop erp.orders": ["dataset drop erp.orders"],
    "once it is fixed, run: toft dataset doctor --deep --lake erp": [
        "dataset doctor --lake erp --deep"
    ],
    "Archive it (toft artifacts set-status 01KDFAKE archived): its table's next write": [
        "artifacts set_status 01KDFAKE archived"
    ],
    "Set it again: toft vault edit dwh --secret -": ["vault edit '--secret=-' dwh"],
}  # fmt: skip


@pytest.mark.parametrize("hint", KNOWN)
def test_each_command_a_doctor_names_is_found_whole_for_its_level(hint):
    assert lines(hint) == [f"toft --tenant acme {line}" for line in KNOWN[hint]]


def test_a_command_says_its_own_level_and_none_where_there_is_none():
    repair = "Make it again: toft --tenant personal docs doctor --repair"
    (fix,) = fixes(repair)
    assert fix.command == "toft --tenant personal docs doctor --repair"
    assert (fix.operation, fix.level) == ("docs.doctor", "personal")
    assert lines("Run: toft tenant create NAME") == ["toft tenant create NAME"]
    assert lines("Stop it: toft --tenant beta notebook stop") == [
        "toft --tenant beta notebook stop"
    ]


@pytest.mark.parametrize(
    "hint",
    [
        temp_problems.BUSY_FIX,
        "The next toft command tries again; delete it by hand.",
        "toft makes and deletes nothing through it. Then run toft again; its sweep removes it.",
        "Run toft doctor again to see it gone.",
        "toft",
        "toft storage",
        "",
        "Pass storage trash work to it.",
        "mytoft storage list",
        "toft storage no_such thing",
        "toft storage mark",  # it lacks its scope
        "toft storage mark erp --alias",
        'toft storage mark "erp',  # a quote that never ends
        'toft storage trash work "raw',  # and one that is no word of prose: not all of `work`
        'toft runtimes install dev --package "a',
        "toft storage trash work raw to drop only that",  # PATH, or prose: never the whole scope
    ],
)
def test_what_is_no_whole_command_gives_none(hint):
    assert fixes(hint) == []


NAMES = [
    "Sam's plan", 'the "big" one', "a b", "it's 100% $HOME `x`", "Đặng 日本", "a;b", "x (1)",
    "it's \"both\"", "~", "@last-run", "*.csv", "tail.", "end;", "a, b",
]  # fmt: skip


@pytest.mark.parametrize("name", NAMES)
def test_a_name_with_spaces_and_quotes_is_that_name_in_the_command(name):
    """Scope names hold none, but a document's, an artifact's or a preset's does."""
    (fix,) = fixes(f"Read it: toft docs show {quoted(name)}; then: go on")
    assert fix.values == {"doc": name}


def test_a_quote_of_the_sentence_around_it_takes_no_command_away():
    assert lines("toft docs doctor --repair gives it the owner's fields") == [
        "toft --tenant acme docs doctor --repair"
    ]


def test_a_name_with_an_end_of_a_sentence_in_it_is_whole():
    (fix,) = fixes(f"See it (toft docs show {quoted('a). b')}).")
    assert fix.values == {"doc": "a). b"}


def test_the_command_reads_back_as_the_call_the_fix_named():
    (fix,) = fixes('Pin it: toft runtimes install dev --package "a==1.2".')
    words = shlex.split(fix.command.removeprefix("toft --tenant acme "))
    assert read_words(OPS["runtimes.install"], words) == {"name": "dev", "package": ("a==1.2",)}
    assert fix.values == {"name": "dev", "package": ["a==1.2"]}


def test_a_word_to_fill_in_is_said():
    (fix,) = fixes("Fix its values: toft vault edit dwh --connector KEY=VALUE (KEY=null removes)")
    assert fix.fill == ("KEY=VALUE",)
    (fix,) = fixes("Rewrite it: toft storage mark erp --alias erp")
    assert fix.fill == ()


def test_a_command_that_asks_for_a_secret_is_for_a_terminal_and_none_holds_one():
    (fix,) = fixes("Set it again: toft vault edit dwh --secret -")
    assert fix.values is None
    assert fixes("Set it again: toft vault edit dwh --secret hunter2") == []


def test_a_command_that_takes_a_file_outside_toft_has_its_path_as_text():
    hint = "Save its text again as `orders`: toft query save orders --file FILE --engine sqlite."
    (fix,) = fixes(hint)
    assert fix.command == "toft --tenant acme query save --file FILE --engine sqlite orders"
    assert fix.values == {"name": "orders", "file": "FILE", "engine": "sqlite"}
    assert fix.fill == ("FILE",)
    (add,) = fixes("Read it again: toft docs add 'C:/my notes/a.md' --title a")
    assert add.values == {"file": "C:/my notes/a.md", "title": "a"}


@pytest.mark.parametrize(
    ("hint", "command"),
    [
        ("See it: toft storage show erp", True),
        ("toft runtimes list says which", True),
        ("See what it removes: toft runtimes gc --dry-run", True),
        ("Delete them: toft runtimes gc", False),
        ("Stop it: toft notebook stop", False),  # S0 as well, and it ends a program
        ("toft docs doctor --repair makes it again", False),
    ],
)
def test_a_command_that_only_answers_is_told_from_one_that_does_something(hint, command):
    (fix,) = fixes(hint)
    assert fix.only_answers is command


@pytest.mark.parametrize(
    ("hint", "changes"),
    [
        ("Rewrite it: toft storage mark erp --alias erp", True),
        ("toft docs doctor --repair makes it again", True),  # S0, and refused there all the same
        ("Look again: toft dataset doctor --deep", False),
        ("Stop it: toft --tenant acme notebook stop", False),  # an archived tenant's fix
    ],
)
def test_a_command_that_an_archived_tenant_refuses_is_told(hint, changes):
    (fix,) = fixes(hint)
    assert fix.changes is changes


@pytest.mark.parametrize(
    ("hint", "commands"),
    [
        (
            'Write it again: uv run --no-project python "D:/my toft/gen.py". If a kit\'s packages '
            "changed, then run uv lock in the checkout. A notebook's session: restart its kernel.",
            ['uv run --no-project python "D:/my toft/gen.py"', "uv lock"],
        ),
        (
            "Install it with the `main` extra: uv sync --extra main (in a checkout: uv sync "
            "--all-packages --extra all).",
            ["uv sync --extra main", "uv sync --all-packages --extra all"],
        ),
        ("Clone it and run uv sync in it.", ["uv sync"]),
        ("Run it with `uv run toft`, not alone", ["uv run toft"]),
        ("Run: uv sync --no-such-flag x", []),  # which word is whose, nobody can tell
        ("Run: uv sync --extra", []),
        ("Run: uv run", []),
        ('Run: uv run python "a', []),
        ("uv add x", []),
    ],
)
def test_a_command_of_uv_ends_where_its_sentence_does(hint, commands):
    assert [fix.command for fix in fixes(hint)] == commands


def test_a_command_of_the_checkout_is_given_as_it_is():
    fix, lock = fixes("Run: uv run python scripts/gen_kit_extras.py, then: uv lock")
    assert (fix.command, fix.operation) == ("uv run python scripts/gen_kit_extras.py", None)
    assert fix.in_checkout and lock.command == "uv lock"
    (sync,) = fixes("In toft's checkout, run: uv sync --all-packages --extra all")
    assert sync.command == "uv sync --all-packages --extra all"


def test_a_console_a_run_script_started_names_the_script(monkeypatch):
    monkeypatch.setenv(RUN_SCRIPT, "/opt/my toft/run.sh")
    (fix,) = fixes("Rewrite it: toft storage mark erp --alias erp")
    assert fix.command.endswith(" -- --tenant acme storage mark --alias erp erp")
    assert "run.sh" in fix.command and fix.in_folder


def test_an_environment_the_console_was_given_is_said():
    (fix,) = fixes_in("Rewrite it: toft storage mark erp", list(OPS.values()), "acme", "prod")
    assert fix.command == "toft --tenant acme --environment prod storage mark erp"


def test_a_long_or_hostile_hint_takes_no_time(monkeypatch):
    """Each command read is a command line parsed: how many there are is the time it takes."""
    read = []
    real = screens.read_words
    monkeypatch.setattr(screens, "read_words", lambda *args: read.append(args) or real(*args))
    hint = "toft storage mark " * 5000 + '"' * 5000 + "(" * 5000
    assert len(fixes(hint)) <= 10
    assert 0 < len(read) <= screens.LOOKS


def test_the_commands_after_many_that_say_the_same_are_still_named():
    hint = "toft docs gc. " * (screens.MOST * 2) + "Then: toft runtimes gc"
    assert lines(hint) == ["toft --tenant acme docs gc", "toft --tenant acme runtimes gc"]
