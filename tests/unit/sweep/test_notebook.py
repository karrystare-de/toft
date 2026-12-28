"""Each operation as a notebook shows it before it is called: `help()` and Shift+Tab say what it
takes, Tab offers it, and a name with a letter too many gets the one that is meant."""

from __future__ import annotations

import inspect
import re

import pytest

from toft.api import method_name
from toft.core.params import describe

from .calls import shown

# methods that a module's own face makes, which say what they take in their own words
OWN = {
    "pipeline.load": "it gives a pipeline to go on from, and takes its name first",
    "pipeline.rename": "a step's name too: its last lines say what it is with `to`",
}
OURS = [o for o in shown() if o.needs_tenant]  # a session has no commands without a tenant


def text_of(method: object) -> str:
    return f"{inspect.signature(method)} {inspect.getdoc(method)}"  # type: ignore[arg-type]


@pytest.mark.parametrize("module", sorted({o.module for o in OURS}))
def test_a_method_says_what_it_takes_and_a_wrong_name_what_is_meant(module, empty_place):
    ours = [o for o in OURS if o.module == module]
    wrong: list[str] = []
    with empty_place(ours[0].name).session() as s:
        for o in ours:
            group, name = getattr(s, o.name.partition(".")[0]), method_name(o.name)
            method = getattr(group, name)
            if o.name in OWN:
                assert {f.name for f in describe(o.params_cls)} <= {
                    *re.findall(r"\w+", text_of(method))
                }
                continue
            fields = {f.name: f for f in describe(o.params_cls)}
            takes = inspect.signature(method).parameters
            text = inspect.getdoc(method) or ""
            if missing := fields.keys() - takes.keys():
                wrong.append(f"{o.name}: its signature lacks {missing}")
            wrong += [
                f"{o.name}: its signature says {f} is {takes[f].default!r}"
                for f in fields.keys() & takes.keys()
                if (takes[f].default is inspect.Parameter.empty) != fields[f].required
            ]
            if not text.startswith(o.help.splitlines()[0]):
                wrong.append(f"{o.name}: its docstring begins {text[:60]!r}")
            wrong += [f"{o.name}: its docstring lacks {f}" for f in fields if f"{f}:" not in text]
            if name not in dir(group):
                wrong.append(f"{o.name}: Tab does not offer it")
            if all(p.kind is p.KEYWORD_ONLY for p in takes.values()):
                # the command line takes the first ones without their names
                with pytest.raises(TypeError) as bare:
                    method("hunter2")
                first = next(
                    (p for p in takes if takes[p].default is inspect.Parameter.empty), None
                )
                named = f"{name}({first or next(iter(takes))}=...)" if takes else "takes no values"
                if named not in str(bare.value) or "hunter2" in str(bare.value):
                    wrong.append(f"{o.name}: a value without its name is told {bare.value}")
            typed = name.rstrip("_") + name.rstrip("_")[-1]
            with pytest.raises(AttributeError) as told:
                getattr(group, typed)
            if not re.search(rf"Did you mean `{name}", str(told.value)):
                wrong.append(f"{o.name}: {typed} is told {told.value}")
    assert not wrong, "\n".join(wrong)
