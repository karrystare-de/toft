"""The vault's own shapes (ticket 19's review): a profile is one type wherever it comes from, an
import's step is one of its actions, and no handler inherits a method it refuses."""

from __future__ import annotations

import inspect
import typing
from dataclasses import fields

import pytest

from toft.core.classification import Classification
from toft.dispatch import Outcome
from toft.testing import MemorySecrets, add_profile
from toft.vault import exports, handlers, portable
from toft.vault.catalog import Profile, ProfileRow, VaultCatalog
from toft.vault.doctor import Doctor
from toft.vault.handlers import AddParams, ProfileHandler

PROFILE_FIELDS = ("name", "platform", "environment", "settings", "connector", "classification")


def test_each_handler_implements_what_it_inherits():
    """A catalog operation implements `run`, which gives the call's Outcome; export and import
    implement `on_handle` and inherit no `run` they would refuse."""
    for cls in (*handlers.HANDLERS, *exports.HANDLERS, Doctor):
        assert not inspect.isabstract(cls), cls.name
        if issubclass(cls, ProfileHandler):
            assert typing.get_type_hints(cls.run)["return"] is Outcome, cls.name
        else:
            assert not hasattr(cls, "run"), cls.name
    assert {exports.Export, exports.Import}.isdisjoint(
        c for c in handlers.HANDLERS if issubclass(c, ProfileHandler)
    )


def test_a_profile_is_one_type():
    assert tuple(f.name for f in fields(Profile)) == PROFILE_FIELDS
    assert issubclass(ProfileRow, Profile) and issubclass(portable.Entry, Profile)
    p = AddParams(name="erp", platform="echo", tag="dev", classification=Classification.PUBLIC)
    assert p.profile() == Profile(
        name="erp", platform="echo", environment="dev", classification=Classification.PUBLIC
    )
    assert {"environment"} <= {f.name for f in fields(portable.Entry)}  # never `tag`
    assert "tag" not in {f.name for f in fields(portable.Entry)}


def test_a_row_has_a_classification_level(s):
    add_profile(s, "erp", "echo", environment="prod")
    with VaultCatalog.for_tenant(s.context) as cat:
        row = cat.active("erp")
    assert row.classification is Classification.CONFIDENTIAL


def test_an_imports_step_is_one_of_its_actions():
    entry = portable.Entry(name="erp", platform="echo")
    steps = exports._plan([entry], {"erp"}, "rename", {})
    assert [s.action for s in steps] == [exports._Action.RENAME]
    assert isinstance(steps[0].action, exports._Action)
    with pytest.raises(ValueError):
        exports._Action("rename-ish")


def test_the_memory_store_is_copied_like_any_object():
    """No `__deepcopy__` that hands back the same store: a copy is a copy."""
    assert "__deepcopy__" not in vars(MemorySecrets)


def _help_texts():
    """What a person reads of the vault's operations, echo's probe and connector_schema: each
    one-line help and each param's help."""
    import toft_echo
    from toft.dispatch.connectors import ConnectorSchema

    ops = (*handlers.HANDLERS, *exports.HANDLERS, Doctor, ConnectorSchema)
    ops += tuple(h for h in toft_echo.MODULE.handlers if h.name in ("echo.probe",))
    for op in ops:
        yield op.__name__, (op.__doc__ or "").split("\n")[0]
        for f in fields(op.params_cls):
            yield f"{op.__name__}.{f.name}", f.metadata.get("help", "")


@pytest.mark.parametrize(("where", "text"), list(_help_texts()))
def test_the_help_speaks_the_glossary(where, text):
    """GLOSSARY.md: "check" is only data against rules (a doctor tests, a probe tests), and a
    profile is a profile, not a "connection profile"."""
    lower = text.lower()
    assert "check" not in lower, where
    assert "connection profile" not in lower, where
