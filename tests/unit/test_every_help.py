"""What each operation's `--help` says of it, against what the operation is: `toft MODULE` lists
the first line, the console shows it, and the plugins' READMEs copy it. A command that a help names
is `test_every_command.py`'s."""

from __future__ import annotations

import re

import pytest

from toft import modules
from toft.core.params import FieldInfo, describe
from toft.dispatch import OperationInfo
from toft.session import operations

# (operation, param) -> why it takes a thing of personal's from a tenant, though it changes some
TAKES_PERSONALS = {
    ("artifacts.link", "target"): "the link is the tenant's; what it names stays as it is",
    ("lookups.copy", "name"): "the copy is the tenant's",
    ("parcel.export", "things"): "the parcel has a copy: what is here stays as it is",
    ("tenant.use_here", "name"): "the copy is the tenant's",
    ("work.initiative_link", "things"): "the links are the tenant's",
    ("work.initiative_unlink", "things"): "the links are the tenant's",
}


def shown() -> list[OperationInfo]:
    return [o for o in operations() if not (o.hidden or o.child_only)]


def texts() -> list[tuple[str, FieldInfo]]:
    """Each param that a person sees, with its operation's name."""
    return [(o.name, f) for o in shown() if not o.late for f in describe(o.params_cls)]


@pytest.mark.parametrize("operation", [o.name for o in shown()])
def test_the_first_line_is_one_whole_sentence(operation):
    info = {o.name: o for o in shown()}[operation]
    assert info.help.endswith("."), "its docstring's first line stops in mid-sentence"
    assert info.late or len(info.help) <= 100, "a kit's own is as long as its README has it"


def test_a_thing_of_personals_is_offered_only_where_it_is_not_changed():
    """From a tenant, personal is there to read (`PERSONAL_READ_ONLY`)."""
    reads = {o.name for o in shown() if o.safety_tier == "S0"}
    offered = {(name, f.name) for name, f in texts() if "personal:" in f.help}
    assert {one for one in offered if one[0] not in reads} == set(TAKES_PERSONALS)


def written(value: object) -> set[str]:
    """How a help may write a param's default."""
    if isinstance(value, bool):
        return {str(value), str(value).lower(), "yes" if value else "no"}
    return {str(value), f"{value:,}"} if isinstance(value, int) else {str(value)}


def test_a_default_that_a_help_names_is_the_params_own():
    said = [
        f"{name}.{f.name}: {f.help}"
        for name, f in texts()
        if f.default not in (None, "", (), {})
        for value in re.findall(r"\(default:? (\S+?)\)", f.help)
        if value.strip("`") not in written(f.default)
    ]
    assert said == []


def test_a_help_on_a_classification_calls_it_no_level():
    """A level is personal or a tenant (GLOSSARY.md)."""
    of = [(name, f) for name, f in texts() if "classification" in f.name]
    assert len(of) > 30
    assert [f"{name}.{f.name}: {f.help}" for name, f in of if re.search(r"\blevel", f.help)] == []


def test_a_help_is_a_sentence_and_says_nothing_twice():
    said = []
    for name, f in texts():
        sentences = [s.strip() for s in re.split(r"(?<=[.:]) ", f.help)]
        twice = {s for s in sentences if len(s) > 12 and sentences.count(s) > 1}
        if twice or not re.search(r"[.)?]$", f.help):
            said.append(f"{name}.{f.name}: {f.help}")
    assert said == []


def test_the_platforms_that_a_help_names_are_those_that_there_are():
    of = {spec.name: set(spec.connector_configs) for spec in modules.MODULES}
    kits = of.pop("toolkit")
    help = next(f.help for name, f in texts() if (name, f.name) == ("vault.add", "platform"))
    named = set(re.findall(r"[a-z]+", help))
    assert set().union(*of.values()) <= named
    assert "pdftools" in kits & named
