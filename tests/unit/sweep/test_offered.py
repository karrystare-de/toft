"""A question in a terminal, and Tab, offer what the call can take. Every operation that takes a
name is looked at, by the call of its own that `calls.py` has: what that names is among what is
offered; and another one that is offered is taken too, or refused for a reason that is here with
why the list can't know it. So a new operation that takes what is in the trash, say, and offers
what is not, is found without a word about it here."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import groupby
from typing import Any

import pytest

from toft.cli.complete import LazyRunner, NameFinder, values
from toft.core.params import FieldInfo, list_type, type_text
from toft.modules import MODULES
from toft.session import Session, TenantCommands, operations

from .calls import VALUES, needs_more
from .level import Place
from .test_names import CHANGES, MAKES, NAMES

# what a call may be given that no list of names has
HAS_NOT = {
    **dict.fromkeys(("artifacts.tag.tags", "artifacts.tag_many.tags"), MAKES),
    **dict.fromkeys(("dataset.write.table", "pipeline.new.table"), MAKES),
    "dataset.write_query.table": MAKES,
    **dict.fromkeys(("lookups.set.name", "query.save.name", "runs.preset_save.name"), MAKES),
    **dict.fromkeys(("storage.mkdir.path", "storage.write_file.path"), MAKES),
    "storage.move.under": "a folder of scopes, which is no scope",
    "inbox.sort.as_": "a word of its own beside the kinds: `task`",
    "runs.show.run_id": "any run, and the last ten are offered",
    "runtimes.create.features": "the plugin of the tests",
    "runtimes.download.features": "the plugin of the tests",
}
OF_EVERY_KIND = "the list has the things of every kind, and the refusal says which kind is taken"
ITS_OWN = "personal's is offered with the level's own, and a change of it says where to make it"
GOES_WITH = "it depends on what else is given, and the refusal says so"
# why something that is offered may be refused: by the code, as the reason is one for many
REFUSED = {
    "ARTIFACT_ID_AMBIGUOUS": "two things have one name, and the refusal lists them",
    **dict.fromkeys(("PERSONAL_READ_ONLY", "PERSONAL_NOT_COPIED"), ITS_OWN),
    **dict.fromkeys(("PERSONAL_HAS_ITS_COLOUR", "PERSONAL_HAS_NO_WORDS"), ITS_OWN),
    **dict.fromkeys(("NO_STAGE", "NOT_A_DESIGN", "NOT_REVIEWED", "NO_SECRET"), OF_EVERY_KIND),
    **dict.fromkeys(("NOT_A_DATABASE_PROFILE", "NOT_AN_HTTP_PROFILE"), OF_EVERY_KIND),
    **dict.fromkeys(("NOT_A_MAILBOX", "NOT_AN_SFTP_PROFILE", "ENGINE_MISMATCH"), OF_EVERY_KIND),
    **dict.fromkeys(("SCOPE_OWNED", "LAKE_READ_ONLY", "LAKE_FILES_REFUSED"), OF_EVERY_KIND),
    **dict.fromkeys(("NOT_AN_ARCHIVE", "PLUGIN_NOT_INSTALLED", "RERUN_REFUSED"), OF_EVERY_KIND),
    "PARCEL_CANT_HOLD": OF_EVERY_KIND,
    **dict.fromkeys(("INVALID_PARAMS", "MISSING_PARAMS", "SETTINGS_INVALID"), GOES_WITH),
    **dict.fromkeys(("PROFILE_WRONG_ENVIRONMENT", "EXPORT_NOT_DECRYPTED"), GOES_WITH),
    **dict.fromkeys(("RULES_REQUIRED", "NO_SUCH_TABLE", "SELF_LINK"), GOES_WITH),
    "TABLE_EXISTS": GOES_WITH,
    **dict.fromkeys(("FILE_NOT_FOUND", "FILE_EXISTS", "PRESET_EXISTS"), GOES_WITH),
    **dict.fromkeys(("LINE_NOT_FOUND", "QUESTION_CHANGED"), GOES_WITH),
    **dict.fromkeys(("ENTRY_REPEATS", "DAY_NOT_CHANGED"), GOES_WITH),
    "CHANGED_SINCE": "what was changed after it is looked at as it is undone",
    "SESSION_CURRENT": "the session that the test calls in: a terminal has none of its own",
}

# the same of one operation, as the reason is another's fault
OF_ONE = {("tenant.undo_settings.name", "CHANGE_NOT_FOUND"): "the run is of another tenant"}


@pytest.mark.parametrize("module", sorted({o.module for o, _ in NAMES}))
def test_what_the_call_takes_is_offered_and_what_is_offered_it_takes(module, place):
    """One session goes from operation to operation, until one of them may change something."""
    wrong: list[str] = []
    left = [
        (info, [f for _, f in named])
        for info, named in groupby(NAMES, key=lambda one: one[0])
        if info.module == module
    ]
    while left:
        at = place(left[0][0].name)
        with at.session() as s, TenantCommands() as commands:
            finder = NameFinder(MODULES, operations(), in_tenant=LazyRunner(given=s))
            while left:
                info, fields = left[0]
                if info.name != at.operation:
                    if needs_more(info.name) or at.operation in CHANGES:
                        break
                    at = place(info.name)
                del left[0]
                each = [(f, [str(one) for one in values(f, finder, at.params)]) for f in fields]
                at_tab = [(f, [*finder.at_tab(f.listed, at.params)]) for f in fields]
                each += [one for one in at_tab if one[1] and one not in each]
                for f, offered in each:  # all read before the first call: that may change them
                    found = faults(at, f, offered, s if info.needs_tenant else commands, s)
                    wrong += [f"{info.name}.{f.name}: {why}" for why in found]
        at.closed()
    assert not wrong, "\n".join(wrong)


def test_each_name_and_each_reason_is_of_an_operation_there_is():
    assert not HAS_NOT.keys() - {f"{o.name}.{f.name}" for o, f in NAMES}


def faults(at: Place, f: FieldInfo, offered: list[str], runs: Any, s: Session) -> Iterator[str]:
    given = at.params.get(f.name)
    if given is None or "Mapping" in type_text(f.type):
        return
    own = [called(s, one) for one in (given if isinstance(given, list) else [given])]
    is_offered = all(names & {*offered} for names in own)
    if is_offered == (f"{at.operation}.{f.name}" in HAS_NOT):
        yield f"it takes {given!r}, offered are {offered[:12]}, and HAS_NOT says otherwise"
    if at.operation not in CHANGES or not f.required:
        return
    others = [one for one in offered if not any(one in names for names in own)]
    for other in dict.fromkeys((*others[:1], *others[-1:])):
        name = [other] if list_type(f.type) is not None else other
        with_it = {**at.params, f.name: name}
        result = runs.dispatch(at.operation, VALUES.get(at.operation), **with_it)
        if result.ok:  # it changed the level: the rest would look at another one
            if result.report.get("already"):
                yield f"{other!r} is offered, and is so already"
            return
        code = result.errors[0].code
        if code not in REFUSED and (f"{at.operation}.{f.name}", code) not in OF_ONE:
            yield f"{other!r} is offered, and refused: {code}: {result.errors[0].message}"


def called(s: Session, name: Any) -> set[str]:
    """What a thing is called where names are listed: as it is given, and an artifact's name."""
    found = s.dispatch("artifacts.get", id=str(name))
    return {str(name), found.report["name"]} if found.ok else {str(name)}
