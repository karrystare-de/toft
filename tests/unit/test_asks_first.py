"""What an operation says before it deletes, stops or replaces something (`Handler.asks_first`, a
field's `asks_first`): the console asks with it. Each operation that may change something, an S0
one included (`Handler.reads_only` alone promises that it doesn't), says it, or is here with why
it needn't: a new one fails until it is."""

from __future__ import annotations

import pytest

from toft.core.params import describe
from toft.dispatch import Handler
from toft.dispatch.handler import has_late_params
from toft.modules import MODULES
from toft.session import operations

from .conftest import opens

# what a person may call that asks nothing first, by why
UNDONE = "artifacts.undo takes it back"
MAKES = "it makes something new, and refuses to replace what is there unless a field says so"
PUT_BACK = "the same operation, or its opposite, puts it back"
DESIGN_UNDONE = "docs.undo takes it back for an hour, and it changes no text"
INBOX_UNDONE = "inbox.undo takes it back for an hour, and the trash keeps what was deleted"
KEPT_IN_GIT = "it changes the project's own files, which git keeps"
OWN_TASK = "it runs what the project's owner wrote, in the project's folder"
FINDS = "it reads, and says what it found"  # S0, and not in main or not sure enough: no reads_only
FETCHES = "its answer is rows"
ASKS_FOR_IT = "it asks itself what the call it makes asks first"
ENDS_GONE = "it ends only what a process that is gone left open"
NEEDS_NO_QUESTION = {
    "artifacts.archive_many": UNDONE,
    "artifacts.describe": UNDONE,
    "artifacts.link": UNDONE,
    "artifacts.set_stage": UNDONE,
    "artifacts.set_status": UNDONE,
    "artifacts.sort": UNDONE,
    "artifacts.tag": UNDONE,
    "artifacts.tag_many": UNDONE,
    "artifacts.undo": PUT_BACK,
    "artifacts.unlink": UNDONE,
    "artifacts.untag": UNDONE,
    "artifacts.untag_many": UNDONE,
    "backup.create": MAKES,
    "dataset.download": MAKES,
    "dataset.restore": MAKES,
    "dataset.write": "it needs rows, so a form never runs it; a version of the table is kept",
    "dataset.write_query": "its mode says what becomes of the table, none is picked for anybody, "
    "and the version before is kept",
    "db.download": MAKES,
    "db.forget_names": "db.load_names reads them again",
    "db.load_columns": "it adds the columns of one table to the names that are there",
    "db.load_names": "it replaces the names it read before, which are of an earlier day",
    "docs.add": "it makes a new document; with mode=move the file's text is kept, and only then "
    "the file deleted",
    "day.seen": "day.undo takes it back for an hour, and the runs stay in run history",
    "day.tick": "day.undo gives the line its box and the task its status back for an hour",
    "day.undo": PUT_BACK,
    "day.week_finish": "it is refused while anything is left to decide, and day.undo takes it back "
    "for an hour",
    "docs.add_sections": "it changes no letter of what is there, and every version is kept",
    "docs.archive": PUT_BACK,
    "docs.daily": MAKES,
    "docs.daily_carry": "docs.undo takes the lines out again, and the last log keeps them",
    "docs.daily_line": "docs.undo takes the line out again for an hour",
    "docs.daily_tick": "docs.undo takes the tick off again for an hour",
    "docs.design_add_line": DESIGN_UNDONE,
    "docs.design_baseline": DESIGN_UNDONE,
    "docs.design_remove_line": DESIGN_UNDONE,
    "docs.design_tick": DESIGN_UNDONE,
    "docs.draft": "it replaces the document's draft with its next text, as a page does every few "
    "seconds, and never one its caller has not seen",
    "docs.edit": "it opens your editor, and every version is kept",
    "docs.library_add": "it keeps one more file; with mode=move the file leaves its place only "
    "once the library has it",
    "docs.library_put_back": "it gives a missing file back, and only the same one",
    "docs.library_rename": PUT_BACK,
    "docs.library_restore": PUT_BACK,
    "docs.library_set_source": PUT_BACK,
    "docs.make_task": "it is asked for one line, and docs.undo takes the task back for an hour",
    "docs.name_version": "it changes a name alone, and says which one the version had",
    "docs.new": MAKES,
    "docs.rename": PUT_BACK,
    "docs.restore": PUT_BACK,
    "docs.save": "every version is kept",
    "docs.set_fields": PUT_BACK,
    "docs.set_kind": PUT_BACK,
    "docs.set_kind_many": "docs.undo takes it back",
    "docs.start_project": "it makes new things, and docs.undo takes them back for an hour",
    "docs.still_right": "it changes nothing of the thing, and docs.undo takes it back",
    "docs.template_reset": "docs.undo takes it back for an hour, and every version is kept",
    "docs.template_save": "docs.undo takes it back for an hour, and every version is kept",
    "docs.tick_question": "docs.undo takes it back for an hour, and every version is kept",
    "docs.unarchive": PUT_BACK,
    "docs.undo": "it keeps what you typed since, and what it took back can be done again",
    "files.pack": MAKES,
    "files.unpack": MAKES,
    "files.write": MAKES,
    "inbox.capture": MAKES,
    "inbox.delete": INBOX_UNDONE,
    "inbox.sort": INBOX_UNDONE,
    "inbox.undo": PUT_BACK,
    "httpapi.download": MAKES,
    "lookups.copy": "it replaces only a copy of personal's",
    "mail.download": MAKES,
    "notebook.open": MAKES,
    "notebook.start": MAKES,
    "parcel.export": MAKES,
    "parcel.take": "parcel.undo takes it back, and nothing that is here is replaced",
    "parcel.undo": "the trash keeps what it takes away",
    "pipeline.new": MAKES,
    "pipeline.prepare": "it changes the pipeline's own runtime alone, as its next run would",
    "pipeline.rename": PUT_BACK,
    "pipeline.run": "it does what its owner wrote and saved, a dry run shows it first, and every "
    "version of a lake table is kept",
    "pipeline.save": "every revision is kept",
    "query.draft": "it replaces the draft its caller has seen, as a page does every few seconds, "
    "and `discard` says itself that it throws the typed text away",
    "query.rename": PUT_BACK,
    "query.save": "every revision is kept",
    "runtimes.create": MAKES,
    "runtimes.download": MAKES,
    "runtimes.install": PUT_BACK,
    "runtimes.test": "it changes only what the runtime's record says of it",
    "runtimes.uninstall": PUT_BACK,
    "storage.add": KEPT_IN_GIT,
    "storage.approve_secrets": "it has a question of its own: confirm",
    "storage.build": "it makes dist/ again, which is made of the project's own files",
    "storage.context": "it replaces only copies that toft wrote, and leaves any other file there",
    "storage.copy_in": MAKES,
    "storage.create": MAKES,
    "storage.debug": OWN_TASK,
    "storage.format": KEPT_IN_GIT,
    "storage.lock": KEPT_IN_GIT,
    "storage.mark": PUT_BACK,
    "storage.mkdir": MAKES,
    "storage.move": PUT_BACK,
    "storage.project_update": MAKES,
    "storage.python_pin": KEPT_IN_GIT,
    "storage.remove": KEPT_IN_GIT,
    "storage.rename": PUT_BACK,
    "storage.restore": MAKES,
    "storage.run": OWN_TASK,
    "storage.sync": "it makes the venv its lock file says",
    "storage.upgrade": KEPT_IN_GIT,
    "storage.uv": KEPT_IN_GIT,
    "storage.write_file": MAKES,
    "tenant.archive": PUT_BACK,
    "tenant.create": MAKES,
    "tenant.promote": "it makes new things in personal, and only with confirm",
    "tenant.set_colour": "it says what takes it back: `was` and `swapped_with`",
    "tenant.set_promote_words": "tenant.undo_settings takes it back, for an hour",
    "tenant.undo_settings": PUT_BACK,
    "tenant.unarchive": PUT_BACK,
    "tenant.use_here": "it makes a copy, and refuses a name that the tenant has",
    "transfer.download": MAKES,
    "vault.add": MAKES,
    "vault.export": MAKES,
    "vault.import": MAKES,
}
NEEDS_NO_QUESTION |= dict.fromkeys(
    [
        "dataset.check", "dataset.reconcile", "dataset.stats", "db.list", "db.probe",
        "db.show", "files.show", "httpapi.probe",
        "lookups.get", "lookups.list", "lookups.search", "mail.list", "mail.probe",
        "notebook.doctor", "runtimes.doctor",
        "runtimes.list", "runtimes.plugins",
        "storage.doctor", "storage.outdated",
        "storage.project_status", "storage.search",
        "transfer.list", "transfer.probe", "vault.doctor",
        "vault.test",
    ],
    FINDS,
)  # fmt: skip
NEEDS_NO_QUESTION |= {
    f"{plugin}.fetch_{how}": FETCHES
    for plugin in ("dataset", "db", "files", "httpapi", "mail", "query", "transfer")
    for how in ("all", "many", "one")
}
NEEDS_NO_QUESTION |= {
    "artifacts.doctor": "only its repair changes something, and that asks",
    "artifacts.views": "only save and delete lose something, and they ask",
    "dataset.doctor": "only its repair changes something, and that asks",
    "db.doctor": "its repair forgets names that no profile has any more",
    "docs.doctor": "its repair brings the two catalogs in step, and deletes no text",
    "lookups.doctor": "its repair makes the search index again from the lookups",
    "runs.preset_run": ASKS_FOR_IT,
    "runs.preset_save": "only an overwrite loses something, and that asks",
    "runs.rerun": ASKS_FOR_IT,
    "parcel.doctor": "its repair deletes only what was never whole, and nobody had",
    "query.doctor": "its repair makes the search index again, and reads in revisions no row names",
    "runs.doctor": "its repair ends runs whose process is gone and makes an index anew, and "
    "deletes only logs that no run has",
    "sessions.doctor": ENDS_GONE,
    "sessions.finish": ENDS_GONE,
    "storage.lint": OWN_TASK,
    "storage.open": "it opens the project in VS Code",
    "storage.path": "it gives a path, and at most makes the folder it is in",
    "storage.test": OWN_TASK,
}
NEEDS_NO_QUESTION |= {
    "toolkit.bundle": MAKES,
    "toolkit.cache": "only clean deletes something, and that asks",
    "toolkit.doctor": FINDS,
    "toolkit.show": FINDS,
    "toolkit.verify": FINDS,
    "toolkit.zip": MAKES,
    "vault.copy": "it replaces what is on the clipboard, as every copy does",
    "schedule.create": MAKES,
    "schedule.import": MAKES,
    "schedule.notes": MAKES,
    "schedule.doctor": "its repair brings the entries and their artifacts in step, and takes away "
    "only a rule that toft can't read",
    "schedule.put_back": "schedule.undo takes it back for an hour",
    "schedule.remove": "schedule.undo takes it back for an hour, and the entry stays in toft's "
    "artifacts, archived",
    "schedule.undo": PUT_BACK,
    "schedule.update": "schedule.undo takes it back for an hour",
    "work.add": MAKES,
    "work.create": MAKES,
    "work.doctor": "its repair brings the tasks and their artifacts in step, and takes away only "
    "a repeat rule that nothing can read",
    "work.initiative_create": MAKES,
    "work.initiative_link": "work.undo takes it back, also what --instead took out of others",
    "work.initiative_set_status": "work.undo takes it back; tasks still open are warned about",
    "work.initiative_unlink": "work.undo takes it back; the things stay as they are",
    "work.initiative_update": "work.undo takes it back",
    "work.set_due": "work.undo takes it back",
    "work.set_priority": "work.undo takes it back",
    "work.set_status": "work.undo takes it back",
    "work.undo": PUT_BACK,
    "work.update": "work.undo takes it back",
}
# each kit, by one rule: what it writes goes through if_exists, as any file does
NEEDS_NO_QUESTION |= {
    o.name: MAKES if o.safety_tier == "S1" else FINDS
    for o in operations()
    if o.module == "toolkit" and o.late
}

# What asks in the console and doesn't in a terminal, by why: only what deletes for good does there
# (`deletes_for_good`, the owner's word of 2026-12-28). `runtimes.remove` does, though its files
# are in the trash: which plugins and packages the runtime had goes with its record, so nothing
# makes it again as `runtimes.reset` does.
KEPT = "what it takes away is in the trash, or kept beside, and a command brings it back"
MADE_AGAIN = "what it deletes is made again, by the call itself or by the next that needs it"
STOPS = "it only stops something, which can be started again"
EDIT = "it edits: what is given takes the place of what was there"
TOOLS = "another program does it, with the words that the person typed for it"
SAID = "the value itself says so, and a person types it for that"
NO_QUESTION_IN_A_TERMINAL = {
    "backup.restore": KEPT,
    "dataset.annotate": EDIT,
    "dataset.contract": EDIT,
    "dataset.drop": KEPT,
    "docs.delete": KEPT,
    "docs.library_delete": KEPT,
    "lookups.set": EDIT,
    "notebook.stop": STOPS,
    "notebook.trash": KEPT,
    "query.forget": "it is typed for just that, and the values are typed again in a moment",
    "runs.cancel": STOPS,
    "runtimes.reset": MADE_AGAIN,
    "storage.command": TOOLS,
    "storage.git": TOOLS,
    "storage.project_reset": MADE_AGAIN,
    "storage.trash": KEPT,
    "toolkit.zip_delete": MADE_AGAIN,
    "vault.edit": EDIT,
}
# the same of a field's value: whatever operation has it, or of one operation's field alone
NO_QUESTION_FOR = {
    ("if_exists", "overwrite"): SAID,
    ("mode", "move"): SAID,
    ("on_conflict", "replace"): SAID,
    ("repair", True): SAID,
    ("without_secrets", True): SAID,
    ("artifacts.views.action", "save"): EDIT,
    **{("toolkit.cache.clean", what): MADE_AGAIN
       for what in ("all", "uv", "python", "wheels", "instantclient")},
}  # fmt: skip
HANDLERS = [h for m in MODULES for h in m.handlers]
SAYS = {o.name for o in operations() if o.asks_first}
READ_ONLY = {h.name for m in MODULES for h in m.handlers if h.reads_only}
CALLED = {o.name for o in operations() if not (o.hidden or o.child_only)}


def handler_of(operation: str) -> type[Handler]:
    return next(h for h in HANDLERS if h.name == operation)


def test_each_operation_says_what_is_lost_or_is_here_with_why_nothing_is():
    assert SAYS & NEEDS_NO_QUESTION.keys() == set()
    assert NEEDS_NO_QUESTION.keys() == CALLED - READ_ONLY - SAYS


@pytest.mark.parametrize(
    ("operation", "field", "value"),
    [
        ("artifacts.doctor", "repair", True),  # it deletes links
        ("artifacts.views", "action", "delete"),
        ("artifacts.views", "action", "save"),  # over a view of that name
        ("dataset.annotate", None, None),
        ("dataset.doctor", "repair", True),  # it deletes notes and contracts
    ],
)
def test_what_replaces_or_deletes_without_a_copy_says_so(operation, field, value):
    handler = handler_of(operation)
    said = {f.name: dict(f.asks_first) for f in describe(handler.params_cls)}
    text = handler.asks_first if field is None else said[field].get(value)
    assert text is not None and "keeps no copy" in text


def test_deleting_the_kits_cache_says_what_it_costs():
    (clean,) = [f for f in describe(handler_of("toolkit.cache").params_cls) if f.asks_first]
    assert clean.name == "clean" and {value for value, _ in clean.asks_first} == {*clean.choices}
    assert all("downloads it again" in text for _, text in clean.asks_first)


def test_each_s2_operation_says_it():
    assert {o.name for o in operations() if o.safety_tier == "S2"} <= SAYS


def test_a_kit_loses_nothing_unless_its_tier_and_if_exists_say_so():
    """The rule NEEDS_NO_QUESTION has for the kits: one that writes takes `if_exists`, whose
    `overwrite` asks (the test below), and one that is S0 has nothing to write to."""
    for handler in HANDLERS:
        if handler.module == "toolkit" and has_late_params(handler) and opens(handler):
            takes = {f.name for f in describe(handler.params_cls)}
            assert ("if_exists" in takes) == (handler.safety_tier == "S1"), handler.name


@pytest.mark.parametrize("handler", [h for h in HANDLERS if opens(h)], ids=lambda h: h.name)
def test_it_is_a_sentence_and_a_fields_is_said_of_a_value_it_takes(handler):
    fields = describe(handler.params_cls)
    said = {f.name: dict(f.asks_first) for f in fields if f.asks_first}
    for text in [handler.asks_first, *(t for values in said.values() for t in values.values())]:
        assert text is None or (text[0].isalpha() and text.endswith((".", ").")))
    for f in fields:
        choices = (True, False) if f.type is bool else f.choices or ()
        assert set(said.get(f.name, ())) <= set(choices)
    if any(f.name == "if_exists" and "overwrite" in (f.choices or ()) for f in fields):
        assert "overwrite" in said["if_exists"]


def test_what_asks_first_deletes_for_good_or_is_here_with_why_a_terminal_asks_nothing():
    """A new operation with an `asks_first` fails here until it says which of the two it is."""
    ours = [h for h in HANDLERS if opens(h)]
    asks = {h.name for h in ours if h.asks_first and h.deletes_for_good is None}
    assert asks == NO_QUESTION_IN_A_TERMINAL.keys()
    values = {
        (h.name, f.name, value)
        for h in ours
        for f in describe(h.params_cls)
        for value, _ in f.asks_first
        if value not in f.deletes_for_good
    }

    def here(operation: str, field: str, value: object) -> object:
        own = (f"{operation}.{field}", value)
        return own if own in NO_QUESTION_FOR else (field, value)

    assert {here(*one) for one in values} == NO_QUESTION_FOR.keys()


@pytest.mark.parametrize("handler", [h for h in HANDLERS if opens(h)], ids=lambda h: h.name)
def test_what_deletes_for_good_says_what_is_lost(handler):
    fields = describe(handler.params_cls)
    for f in fields:
        assert set(f.deletes_for_good) <= {value for value, _ in f.asks_first}
    if handler.deletes_for_good is not None or any(f.deletes_for_good for f in fields):
        assert "dry_run" in {f.name for f in fields}  # what it says of it: test_deleting
        assert handler.asks_first or handler.deletes_for_good is None
