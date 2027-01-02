"""A dry run changes nothing, and what it says is what then happens; and what changes several
things, or takes something away, has one, or is here with why it has none."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from toft.core.ids import is_id
from toft.core.params import describe, list_type

from ..test_reads_only import contents
from .calls import shown
from .test_params import may_change

DRY = [o for o in shown() if any(f.name == "dry_run" for f in describe(o.params_cls))]
UNDONE = "it is undone by `undo`, and says how"
ONE_ASKED = "it changes the one thing that it names, and a form asks first, saying what is lost"
TAGS = "it changes one thing, whose tags it takes"
TRASHED = "one thing goes to the trash, and its answer says how to put it back"
TOOLS = "the tool's own words decide what it does, and it is asked first"
OWN_WORDS = "it runs what the project's owner wrote, with the words given to it"
MAKES_ONE = "it makes or changes the one thing that it names, and takes nothing away"
CALLS_ANOTHER = "it makes the call of another operation, and takes that one's `dry_run`"
NO_DRY_RUN = {
    "artifacts.tag": UNDONE,
    "artifacts.unlink": UNDONE,
    "artifacts.untag": UNDONE,
    "dataset.annotate": ONE_ASKED,
    "dataset.contract": ONE_ASKED,
    "day.seen": UNDONE,
    "db.forget_names": "it forgets what `db.load_names` reads again",
    "docs.add": TAGS,
    "docs.delete": TRASHED,
    "docs.design_baseline": UNDONE,
    "docs.design_remove_line": UNDONE,
    "docs.library_delete": TRASHED,
    "inbox.capture": "it makes one thing, and `keep` says which files it is",
    "lookups.set": ONE_ASKED,
    "notebook.stop": ONE_ASKED,
    "query.draft": "`discard` throws away the one draft that it names, and says so itself",
    "query.forget": ONE_ASKED,
    "runs.cancel": ONE_ASKED,
    "runtimes.download": "it only fetches, for later: nothing that is there changes",
    "schedule.create": TAGS,
    "schedule.remove": UNDONE,
    "schedule.update": UNDONE,
    "storage.command": TOOLS,
    "storage.debug": OWN_WORDS,
    "storage.git": TOOLS,
    "storage.run": OWN_WORDS,
    "storage.uv": OWN_WORDS,
    "tenant.promote": "it is one, unless it is told to go on",
    "toolkit.zip_delete": ONE_ASKED,
    "vault.edit": ONE_ASKED,
    "work.add": TAGS,
    "work.create": TAGS,
}
# the same of those that change nothing themselves (S0), and do more than read
NO_CHANGE = {
    "runs.preset_run": CALLS_ANOTHER,
    "runs.rerun": CALLS_ANOTHER,
    "sessions.finish": "it says of one session, whose process is gone, that it ended",
    "storage.lint": OWN_WORDS,
    "storage.open": "it opens the project in VS Code",
    "storage.path": "it gives a path, and with `write` makes the folder that it is in",
    "storage.test": OWN_WORDS,
}
TAKES_AWAY = re.compile(r"[._](gc|prune|delete|remove|reset|import|all|many|forget|unlink)(_|$)")
# the files that a dry run may leave: the runs' and the sessions' history, and a project's temp
# folder, where uv works out what would change on a copy
OWN = re.compile(
    r"/(catalogs/(runs|sessions)\.sqlite|temp/projects/\w+/(bin|dry-run)/[^/]+)$|^sessions\.sqlite$"
)
# what a dry run says otherwise than the call, by why
OTHERWISE = {
    "backup.create.bytes": "about how large it will be",
    "backup.create.size": "the same, as people read it",
    "pipeline.run.samples": "the first rows of each step, which are kept of no real run",
    "runs.gc.before": "90 days before now",
    "runs.gc.size_was": "the dry run is in the history too, which may be a page larger by then",
    "runtimes.install.packages": "those there are: `would_add` says what comes",
    "runtimes.uninstall.packages": "those there are: `would_remove` says what goes",
    "tenant.set_promote_words.edit": "the number that the words have now",
}
SAID_OF_IT = {"dry_run", "note", "action", "seconds", "built_at"}  # of the call, not the change


@pytest.mark.parametrize("info", DRY, ids=lambda o: o.name)
def test_it_changes_nothing_and_says_what_then_happens(info, place):
    at = place(info.name)
    before, secrets = contents(), dict(at.secrets.entries)
    said = at.run(dry_run=True).raise_for_error().to_dict()["report"]
    after = contents()
    changed = {f for f in {*before, *after} if before.get(f) != after.get(f) and not OWN.search(f)}
    assert not changed and at.secrets.entries == secrets
    done = at.run(dry_run=False).raise_for_error().to_dict()["report"]
    wrong = [why for why in differs(said, done) if f"{info.name}.{why}" not in OTHERWISE]
    assert not wrong, (said, done)


def differs(said: Any, done: Any, at: str = "") -> Iterator[str]:
    """Where a dry run said something else than what was done. It may say nothing of a thing (None):
    an id that the call makes, or what only the call can know."""
    if isinstance(said, dict) and isinstance(done, dict):
        for key in (said.keys() & done.keys()) - SAID_OF_IT:
            yield from differs(said[key], done[key], f"{at}.{key}".lstrip("."))
    elif isinstance(said, list) and isinstance(done, list) and len(said) == len(done):
        for one, other in zip(said, done, strict=True):
            yield from differs(one, other, at)
    elif said is not None and said != done and not (isinstance(done, str) and is_id(done)):
        yield at


def test_what_changes_several_things_or_takes_one_away_has_one():
    needs = {
        o.name
        for o in shown()
        if o.name in may_change() and (o.safety_tier != "S0" or o.asks_first)  # S0 keeps nothing
        if o.asks_first
        or TAKES_AWAY.search(o.name)
        or any(
            list_type(f.type) or f.asks_first or f.name in ("clear", "discard")
            for f in describe(o.params_cls)
        )
    }
    assert NO_DRY_RUN.keys() == needs - {o.name for o in DRY}


def test_each_that_changes_nothing_is_of_the_first_tier():
    tiers = {o.name: o.safety_tier for o in shown()}
    assert {tiers[name] for name in NO_CHANGE} == {"S0"}


def test_each_reason_is_of_a_field_there_is():
    named = ("bytes", "size", "samples", "packages", "edit", "before", "size_was")
    fields = {f"{o.name}.{f}" for o in DRY for f in named}
    assert OTHERWISE.keys() <= fields
