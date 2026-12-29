"""What a person who types an operation's name alone meets: a terminal asks for each param that it
needs, by its name and with what it is, and a pipe gets a refusal that names the first one."""

from __future__ import annotations

import pytest

from toft.cli.flags import flag
from toft.core.params import describe
from toft.testing import answer_prompts

from .calls import shown

# what takes rows as well has them from Python alone, and says so first (`test_answers.py`)
NEEDS = [
    o for o in shown() if any(f.required for f in describe(o.params_cls)) and not o.value_required
]


# what a name typed alone runs in its place
RUNS_ANOTHER = {"storage.trash": "storage.trash_list"}


@pytest.mark.parametrize("module", sorted({o.module for o in NEEDS}))
def test_what_is_missing_is_asked_for_in_a_terminal_and_refused_elsewhere(
    module, empty_place, monkeypatch, capsys
):
    wrong: list[str] = []
    ours = [o for o in NEEDS if o.module == module]
    at = empty_place(ours[0].name)
    for o in ours:
        name = [module, o.name.partition(".")[2].replace("_", "-")]
        if other := RUNS_ANOTHER.get(o.name):
            assert at.typed(*name, capsys=capsys, tty=True).result.operation == other
            continue
        # what another operation says is asked for comes after these (`vault/test_asks.py`)
        needs = [f for f in describe(o.params_cls) if (f.required or f.ask) and not f.asked_by]
        with monkeypatch.context() as patched:
            asked = answer_prompts(patched)
            patched.setattr("toft.cli.prompts._hidden", input)
            typed = at.typed(*name, capsys=capsys, tty=True)
            named = [q.split(" ")[0].rstrip(":") for q in asked]
            if named != [f.name for f in needs]:
                wrong.append(f"{o.name}: a terminal asks {asked}, and it needs {needs}")
            wrong += [f"{o.name}: {q!r} says not what it is" for q in asked if "(" not in q]
            if typed.code != 2:
                wrong.append(f"{o.name}: nothing was answered, and it exits {typed.code}")
            asked.clear()
            typed = at.typed(*name, capsys=capsys)
            first = typed.result.errors[0]
            if asked or typed.code != 2 or not first.hint or flag(needs[0]) not in typed.err:
                wrong.append(f"{o.name}: {typed.code}, asked {asked}, {typed.err}")
    assert not wrong, "\n".join(wrong)
