"""What a module says of how its things are carried in a parcel, the refusal of one that can't be
asked, and the reading of a document that came with one."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome
from toft.dispatch.carried import (
    BackParams,
    Carried,
    Fields,
    NeedsParams,
    OutParams,
    TakeParams,
    digest_of,
)

CARRIED = Carried(1, needs="notes.needs", out="notes.out", take="notes.take", back="notes.back")
PARAMS = {"needs": NeedsParams, "out": OutParams, "take": TakeParams, "back": BackParams}


def op(word: str, **fields: Any) -> type[Handler]:
    changes = word in ("take", "back")
    made = {
        "name": f"notes.{word}",
        "module": "notes",
        "params_cls": PARAMS[word],
        "hidden": True,
        "child_only": True,
        "safety_tier": "S1" if changes else "S0",
        "reads_only": not changes,
        "on_handle": lambda self, request: Outcome(),
        "__doc__": "Carry it.",
        **fields,
    }
    return type(word.title(), (Handler,), made)


def spec(carried: Carried | None = CARRIED, types=("note",), **odd: dict[str, Any]) -> ModuleSpec:
    handlers = tuple(op(word, **odd.get(word, {})) for word in PARAMS)
    of = {} if carried is None else {"note": carried}
    return ModuleSpec("notes", ModuleConfig, handlers, artifact_types=types, carried=of)


def registered(module: ModuleSpec) -> ModuleSpec:
    with Dispatcher(None, {}, NullRunStore()) as dispatcher:
        dispatcher.register(module)
    return module


def test_a_module_says_by_type_how_its_things_are_carried():
    assert registered(spec()).carried["note"] == CARRIED
    assert registered(spec(None)).carried == {}


@pytest.mark.parametrize(
    ("module", "says"),
    [
        (spec(types=()), "no artifact type of notes"),
        (spec(replace(CARRIED, schema=0)), "from 1 on"),
        (spec(replace(CARRIED, needs="notes.need")), "notes.needs"),
        (spec(needs={"hidden": False}), "hidden"),
        (spec(take={"child_only": False}), "child-only"),
        (spec(take={"params_cls": NeedsParams}), "TakeParams"),
        (spec(out={"reads_only": False, "safety_tier": "S1"}), "only read"),
        (spec(back={"reads_only": True, "safety_tier": "S0"}), "changes"),
        (spec(take={"runs_in": "runtime"}), "main"),
    ],
)
def test_one_that_can_t_be_asked_is_refused(module, says):
    with pytest.raises(HandlerError) as refused:
        registered(module)
    assert refused.value.code == "INVALID_CARRIED"
    assert says in f"{refused.value.message} {refused.value.hint}"


DOCUMENT = {
    "title": "Kafka naming",
    "edit": 3,
    "own": True,
    "draft": None,
    "saved_at": "2026-12-14T11:00:00.000+00:00",
    "versions": [{"version": 1}, {"version": 2}],
    "fields": {"status": "accepted"},
    "from_the_future": {"any": "thing"},
}


def test_a_document_is_read_field_by_field_and_what_is_new_to_it_is_left():
    said = Fields(DOCUMENT)

    assert said.text("title") == "Kafka naming"
    assert said.number("edit") == 3
    assert said.yes("own") is True and said.yes("hidden") is False
    assert said.maybe_text("draft") is None is said.maybe_text("nothing")
    assert said.moment("saved_at") == DOCUMENT["saved_at"]
    assert [one.number("version") for one in said.each("versions")] == [1, 2]
    assert said.texts_by_name("fields") == {"status": "accepted"}
    assert said.within("draft") is None


@pytest.mark.parametrize(
    "read",
    [
        lambda said: said.text("edit"),
        lambda said: said.text("nothing"),
        lambda said: said.text("title", most=5),
        lambda said: said.number("title"),
        lambda said: said.number("own"),  # True is an int to Python
        lambda said: said.number("edit", least=4),
        lambda said: said.yes("title"),
        lambda said: said.moment("title"),
        lambda said: said.each("fields"),
        lambda said: said.each("title"),
        lambda said: said.within("versions"),
        lambda said: said.texts_by_name("versions"),
        lambda said: Fields({"title": "\ud800"}).text("title"),
        lambda said: Fields({"title": "a\0b"}).text("title"),
        lambda said: Fields({"n": 2**63}).number("n"),
        lambda said: Fields({"at": "2026-12-14T11:00:00"}).moment("at"),  # of which clock?
        lambda said: Fields({"at": "2026-12-14T11:00:00+02:00"}).moment("at"),
        lambda said: Fields([1]),
    ],
)
def test_what_is_not_as_its_kind_is_refused_without_its_value(read):
    with pytest.raises(HandlerError) as refused:
        read(Fields(DOCUMENT))
    assert refused.value.code == "PARCEL_THING_INVALID" and refused.value.hint
    assert "Kafka" not in f"{refused.value.message} {refused.value.hint}"


def test_two_documents_have_one_digest_whatever_order_their_fields_came_in():
    one, other = {"a": 1, "b": [1, {"c": "ü"}]}, {"b": [1, {"c": "ü"}], "a": 1}
    assert digest_of(one) == digest_of(other) and len(digest_of(one)) == 64
    others = ({"a": 1}, {"a": 1, "b": None}, {"a": "1"}, {"a": True}, {"b": 1})
    assert len({digest_of(each) for each in others}) == len(others)
