"""What an operation says before it deletes, stops or replaces something (`Handler.asks_first`, a
field's `asks_first`): the console asks with it. Each operation that changes something says it,
or is here with why it needn't."""

from __future__ import annotations

import pytest

from toft.core.params import describe
from toft.modules import MODULES
from toft.session import operations

# what a person may call that changes something and asks nothing first, by why
UNDONE = "artifacts.undo takes it back"
MAKES = "it makes something new, and refuses to replace what is there unless a field says so"
PUT_BACK = "the same operation, or its opposite, puts it back"
KEPT_IN_GIT = "it changes the project's own files, which git keeps"
OWN_TASK = "it runs what the project's owner wrote, in the project's folder"
NEEDS_NO_QUESTION = {
    "artifacts.describe": UNDONE,
    "artifacts.link": UNDONE,
    "artifacts.set_stage": UNDONE,
    "artifacts.set_status": UNDONE,
    "artifacts.sort": UNDONE,
    "artifacts.tag": UNDONE,
    "artifacts.undo": PUT_BACK,
    "artifacts.unlink": UNDONE,
    "artifacts.untag": UNDONE,
    "dataset.annotate": MAKES,
    "dataset.restore": MAKES,
    "dataset.write": "it needs rows, so a form never runs it; a version of the table is kept",
    "db.download": MAKES,
    "files.pack": MAKES,
    "files.unpack": MAKES,
    "files.write": MAKES,
    "httpapi.download": MAKES,
    "lookups.copy": "it replaces only a copy of personal's",
    "notebook.open": MAKES,
    "notebook.start": MAKES,
    "runtimes.create": MAKES,
    "runtimes.download": MAKES,
    "runtimes.install": PUT_BACK,
    "runtimes.test": "it changes only what the runtime's record says of it",
    "runtimes.uninstall": PUT_BACK,
    "storage.add": KEPT_IN_GIT,
    "storage.approve_secrets": "it has a question of its own: confirm",
    "storage.build": MAKES,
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
    "tenant.unarchive": PUT_BACK,
    "transfer.download": MAKES,
    "vault.add": MAKES,
    "vault.export": MAKES,
    "vault.import": MAKES,
}
SAYS = {o.name for o in operations() if o.asks_first}
CHANGES = {o.name for o in operations() if o.safety_tier != "S0" and not (o.hidden or o.child_only)}


def test_each_operation_that_changes_something_says_what_is_lost_or_why_nothing_is():
    assert SAYS & NEEDS_NO_QUESTION.keys() == set()
    assert NEEDS_NO_QUESTION.keys() == CHANGES - SAYS


def test_each_s2_operation_says_it():
    assert {o.name for o in operations() if o.safety_tier == "S2"} <= SAYS


@pytest.mark.parametrize("handler", [h for m in MODULES for h in m.handlers], ids=lambda h: h.name)
def test_it_is_a_sentence_and_a_fields_is_said_of_a_value_it_takes(handler):
    fields = describe(handler.params_cls)
    said = {f.name: dict(f.asks_first) for f in fields if f.asks_first}
    for text in [handler.asks_first, *(t for values in said.values() for t in values.values())]:
        assert text is None or (text[0].isalpha() and text.endswith((".", ").")))
    for f in fields:
        choices = (True, False) if f.type is bool else f.choices or ()
        assert set(said.get(f.name, ())) <= set(choices)
    if any(f.name == "if_exists" for f in fields):
        assert "overwrite" in said["if_exists"]
