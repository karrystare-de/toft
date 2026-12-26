"""toft.contracts.ticket: the ticket main hands a runtime for one job, and the calls in it."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from toft.contracts import (
    TICKET_SCHEMA_VERSION,
    Answer,
    AnsweredPath,
    Call,
    DeferredGrant,
    Issue,
    PlannedOutside,
    RefusedCall,
    Ticket,
)
from toft.core.errors import ErrorCategory

SECRET = "SECRET-MARKER"
TICKET_ID = "01JFZ8Q4V6W7X8Y9Z0TICKET00"
RUN_ID = "01JFZ8Q4V6W7X8Y9Z0ABCDEFGH"
ARTIFACT_ID = "01JFZ8Q4V6W7X8Y9Z0ARTIFACT"
REFUSED = {"code": "NO_ECHO", "message": "it says no", "category": "NOT_FOUND"}
NEW_YORK_WINTER = timezone(timedelta(hours=-5))
# 23:59:59 on main's clock, already 04:59:59 the next day in UTC
PLANNED = datetime(2020, 1, 1, 23, 59, 59, tzinfo=NEW_YORK_WINTER)


def a_ticket() -> Ticket:
    secret = Call("echo", "vault.secret", {"name": "db", "token": SECRET})
    return Ticket(
        ticket_id=TICKET_ID,
        toft_version="0.1.0",
        plugin_versions={"toft-echo": "0.1.0"},
        tenant="acme",
        environment="prod",
        runtime="default",
        run_id=RUN_ID,
        operation="echo.say",
        params={"text": SECRET, "times": 2},
        caller="pipeline",
        features=("echo",),
        configs={"echo": {"loud": True}},
        answers=(Answer(secret, {"password": SECRET}, secret=True),),
        children=(Call("echo", "echo.say", {"text": "hi"}),),
        deferred=(
            DeferredGrant(
                Call("echo", "storage.write_file", {"to_name": "a.csv"}),
                path_under="files/out",
                ids={"artifact_id": ARTIFACT_ID},
                files=("files/out/a.csv", "files/out/b.csv"),
            ),
        ),
        outside=(PlannedOutside("in.csv", "/data/in.csv", "/mnt/data/in.csv", 41, 7, 2),),
        refused=(RefusedCall(Call("echo", "echo.say", {"text": "no"}), Issue(**REFUSED)),),
        temp="tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000",
        value_in="tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/in.arrow",
        planned_at=PLANNED,
    )


def ticket_data() -> dict[str, Any]:
    return json.loads(a_ticket().to_bytes())


def read(data: Any) -> Ticket:
    return Ticket.from_bytes(json.dumps(data).encode("utf-8"))


# -- the ticket's fields -----------------------------------------------------------------


def test_a_ticket_holds_what_the_runtime_needs_and_no_path_to_a_tenants_catalogs():
    assert [f.name for f in dataclasses.fields(Ticket)] == [
        "ticket_id",
        "toft_version",
        "plugin_versions",
        "tenant",
        "environment",
        "runtime",
        "run_id",
        "operation",
        "params",
        "caller",
        "features",
        "configs",
        "answers",
        "children",
        "deferred",
        "outside",
        "refused",
        "temp",
        "value_in",
        "planned_at",
        "schema_version",
    ]
    assert a_ticket().schema_version == TICKET_SCHEMA_VERSION == 1


def test_a_ticket_turns_into_compact_json_bytes():
    assert ticket_data() == {
        "schema_version": 1,
        "ticket_id": TICKET_ID,
        "toft_version": "0.1.0",
        "plugin_versions": {"toft-echo": "0.1.0"},
        "tenant": "acme",
        "environment": "prod",
        "runtime": "default",
        "run_id": RUN_ID,
        "operation": "echo.say",
        "params": {"text": SECRET, "times": 2},
        "caller": "pipeline",
        "features": ["echo"],
        "configs": {"echo": {"loud": True}},
        "answers": [
            {
                "call": {
                    "module": "echo",
                    "operation": "vault.secret",
                    "params": {"name": "db", "token": SECRET},
                },
                "report": {"password": SECRET},
                "secret": True,
                "path": None,
            }
        ],
        "children": [{"module": "echo", "operation": "echo.say", "params": {"text": "hi"}}],
        "deferred": [
            {
                "call": {
                    "module": "echo",
                    "operation": "storage.write_file",
                    "params": {"to_name": "a.csv"},
                },
                "path_under": "files/out",
                "ids": {"artifact_id": ARTIFACT_ID},
                "files": ["files/out/a.csv", "files/out/b.csv"],
            }
        ],
        "outside": [
            {
                "given": "in.csv",
                "folder": "/data/in.csv",
                "root": "/mnt/data/in.csv",
                "device": 41,
                "inode": 7,
                "home_device": 2,
            }
        ],
        "refused": [
            {
                "call": {"module": "echo", "operation": "echo.say", "params": {"text": "no"}},
                "error": REFUSED,
            }
        ],
        "temp": "tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000",
        "value_in": "tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/in.arrow",
        "planned_at": "2020-01-01T23:59:59-05:00",
    }
    assert b": " not in a_ticket().to_bytes()


def test_a_ticket_comes_back_unchanged_from_its_bytes():
    ticket = a_ticket()

    again = Ticket.from_bytes(ticket.to_bytes())

    assert again == ticket
    assert again.answers[0].report["password"] == SECRET  # the runtime gets the secret
    assert again.deferred[0].ids == {"artifact_id": ARTIFACT_ID}
    assert again.deferred[0].path_under == "files/out"
    assert again.outside[0].placement().inode == 7
    assert again.refused[0].error.code == "NO_ECHO"


def test_a_ticket_with_only_what_it_must_have_takes_the_defaults():
    data = {
        "schema_version": 1,
        "ticket_id": TICKET_ID,
        "toft_version": "0.1.0",
        "tenant": "acme",
        "run_id": RUN_ID,
        "operation": "echo.say",
        "params": {},
        "temp": "tenants/acme/temp/x",
        "planned_at": "2020-01-01T23:59:59+00:00",
    }

    ticket = read(data)

    assert ticket == Ticket(
        ticket_id=TICKET_ID,
        toft_version="0.1.0",
        tenant="acme",
        run_id=RUN_ID,
        operation="echo.say",
        params={},
        temp="tenants/acme/temp/x",
        planned_at=datetime(2020, 1, 1, 23, 59, 59, tzinfo=UTC),
    )
    assert (ticket.environment, ticket.runtime, ticket.caller, ticket.value_in) == (None,) * 4
    assert (dict(ticket.plugin_versions), dict(ticket.configs)) == ({}, {})
    assert (ticket.features, ticket.answers, ticket.children, ticket.deferred) == ((),) * 4
    assert ticket.outside == ticket.refused == ()
    assert read(ticket.to_dict()) == ticket


def test_a_ticket_never_changes_after_the_fact():
    params = {"text": "hi"}
    configs = {"echo": {"loud": True}}
    ticket = dataclasses.replace(a_ticket(), params=params, configs=configs)

    params["text"] = "changed"  # the caller's own dicts are copied, not kept
    configs["echo"]["loud"] = False
    assert (ticket.params["text"], ticket.configs["echo"]["loud"]) == ("hi", True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        ticket.operation = "echo.other"  # type: ignore[misc]
    with pytest.raises(TypeError):
        ticket.params["text"] = "x"  # type: ignore[index]
    with pytest.raises(TypeError):
        ticket.configs["echo"]["loud"] = False  # type: ignore[index]
    with pytest.raises(TypeError):
        ticket.plugin_versions["toft-echo"] = "9"  # type: ignore[index]
    with pytest.raises(TypeError):
        ticket.answers[0].report["password"] = "x"  # type: ignore[index]
    with pytest.raises(TypeError):
        ticket.deferred[0].ids["artifact_id"] = "x"  # type: ignore[index]


# -- planned_at --------------------------------------------------------------------------


def test_planned_at_keeps_mains_own_utc_offset_through_a_round_trip():
    again = Ticket.from_bytes(a_ticket().to_bytes())

    assert again.planned_at.utcoffset() == timedelta(hours=-5)
    assert again.planned_at.strftime("%Y-%m-%d %H:%M:%S") == "2020-01-01 23:59:59"  # main's date
    assert again.to_dict()["planned_at"] == "2020-01-01T23:59:59-05:00"


def test_planned_at_keeps_its_microseconds_and_reads_a_z_as_utc():
    precise = datetime(2020, 1, 1, 0, 0, 0, 123456, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    again = Ticket.from_bytes(dataclasses.replace(a_ticket(), planned_at=precise).to_bytes())
    assert (again.planned_at.microsecond, again.planned_at.utcoffset()) == (
        123456,
        timedelta(hours=5, minutes=30),
    )

    data = {**ticket_data(), "planned_at": "2020-01-01T23:59:59Z"}
    assert read(data).planned_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "bad",
    [
        "2020-01-01T23:59:59",  # no offset: whose midnight?
        "2020-01-01",
        "yesterday",
        "2020-13-01T00:00:00+00:00",
        SECRET,
    ],
)
def test_a_planned_time_without_a_utc_offset_is_refused_when_read(bad, refusal):
    error = refusal(lambda: read({**ticket_data(), "planned_at": bad}))

    assert (error.code, error.category) == ("INVALID_CONTRACT", ErrorCategory.INVALID_INPUT)
    assert error.message == "ticket: `planned_at` is not an ISO 8601 time with a UTC offset"


@pytest.mark.parametrize(
    ("bad", "said"),
    [
        (None, "ticket: `planned_at` has the wrong type"),
        (1577923199, "ticket: `planned_at` has the wrong type"),
    ],
)
def test_a_planned_time_that_is_not_text_is_refused(bad, said, refusal):
    assert refusal(lambda: read({**ticket_data(), "planned_at": bad})).message == said
    data = ticket_data()
    del data["planned_at"]
    assert refusal(lambda: read(data)).message == "ticket: missing `planned_at`"


def test_a_ticket_made_with_a_time_without_an_offset_is_refused():
    with pytest.raises(ValueError, match="UTC offset"):
        dataclasses.replace(a_ticket(), planned_at=datetime(2020, 1, 1, 23, 59, 59))


# -- versions and unknown fields ---------------------------------------------------------


def test_an_answer_written_without_secret_is_no_secret():
    data = ticket_data()
    del data["answers"][0]["secret"]
    assert read(data).answers[0].secret is False


def test_the_reader_ignores_fields_it_does_not_know():
    data = ticket_data()
    data["added_later"] = {"anything": [1, 2]}
    data["answers"][0]["added_later"] = 1
    data["answers"][0]["call"]["added_later"] = 1
    data["deferred"][0]["added_later"] = 1
    data["children"][0]["added_later"] = 1

    assert read(data) == a_ticket()


@pytest.mark.parametrize("version", [0, 2, 99])
def test_another_schema_version_is_ticket_version_with_a_hint_naming_a_real_command(
    version, refusal
):
    error = refusal(lambda: read({**ticket_data(), "schema_version": version}))

    assert (error.code, error.category) == ("TICKET_VERSION", ErrorCategory.UNSUPPORTED)
    assert error.message == f"ticket schema version {version} is not supported (this toft reads 1)"
    assert error.hint is not None and "`toft runtimes reset`, naming the runtime" in error.hint


# -- malformed tickets -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"schema_version": "1"}, "ticket: `schema_version` has the wrong type"),
        ({"ticket_id": None}, "ticket: `ticket_id` has the wrong type"),
        ({"params": [SECRET]}, "ticket: `params` has the wrong type"),
        ({"plugin_versions": {"toft-echo": 1}}, "ticket: `plugin_versions` has the wrong type"),
        ({"configs": {"echo": [SECRET]}}, "ticket: `configs` has the wrong type"),
        ({"features": [SECRET, 1]}, "ticket: `features` has the wrong type"),
        ({"environment": 7}, "ticket: `environment` has the wrong type"),
        ({"runtime": [SECRET]}, "ticket: `runtime` has the wrong type"),
        ({"caller": 1}, "ticket: `caller` has the wrong type"),
        ({"value_in": False}, "ticket: `value_in` has the wrong type"),
        ({"answers": {"call": SECRET}}, "ticket: `answers` has the wrong type"),
        ({"answers": [SECRET]}, "ticket.answers[0]: expected an object"),
        ({"answers": [{"call": {}}]}, "ticket.answers[0].call: missing `module`"),
        (
            {"answers": [{"call": {"module": "m", "operation": "m.o", "params": {}}}]},
            "ticket.answers[0]: missing `report`",
        ),
        (
            {
                "answers": [
                    {"call": {"module": "m", "operation": "m.o", "params": {}}, "report": [SECRET]}
                ]
            },
            "ticket.answers[0]: `report` has the wrong type",
        ),
        (
            {
                "answers": [
                    {
                        "call": {"module": "m", "operation": "m.o", "params": {}},
                        "report": {},
                        "secret": "yes",
                    }
                ]
            },
            "ticket.answers[0]: `secret` has the wrong type",
        ),
        (
            {"children": [{"module": "m", "operation": "m.o"}]},
            "ticket.children[0]: missing `params`",
        ),
        ({"outside": [{"given": "a", "folder": "/a"}]}, "ticket.outside[0]: missing `root`"),
        (
            {"outside": [{"given": "a", "folder": "/a", "root": "/a", "inode": "7"}]},
            "ticket.outside[0]: `inode` has the wrong type",
        ),
        (
            {"children": [{"module": 1, "operation": "m.o", "params": {}}]},
            "ticket.children[0]: `module` has the wrong type",
        ),
        ({"deferred": [SECRET]}, "ticket.deferred[0]: expected an object"),
        ({"refused": [{"error": {}}]}, "ticket.refused[0]: missing `call`"),
        (
            {
                "refused": [
                    {"call": {"module": "m", "operation": "m.o", "params": {}}, "error": SECRET}
                ]
            },
            "ticket.refused[0].error: expected an object",
        ),
        ({"deferred": [{"path_under": "x"}]}, "ticket.deferred[0]: missing `call`"),
        (
            {"deferred": [{"call": {"module": "m", "operation": "m.o", "params": [SECRET]}}]},
            "ticket.deferred[0].call: `params` has the wrong type",
        ),
        (
            {
                "deferred": [
                    {"call": {"module": "m", "operation": "m.o", "params": {}}, "path_under": 1}
                ]
            },
            "ticket.deferred[0]: `path_under` has the wrong type",
        ),
        (
            {
                "deferred": [
                    {"call": {"module": "m", "operation": "m.o", "params": {}}, "ids": {"a": 1}}
                ]
            },
            "ticket.deferred[0]: `ids` has the wrong type",
        ),
    ],
)
def test_malformed_data_is_an_invalid_contract_that_names_where_and_echoes_no_value(
    change, said, refusal
):
    error = refusal(lambda: read({**ticket_data(), **change}))

    assert (error.code, error.category) == ("INVALID_CONTRACT", ErrorCategory.INVALID_INPUT)
    assert error.message == said
    assert error.hint is not None and "`toft runtimes reset`, naming the runtime" in error.hint


@pytest.mark.parametrize(
    "key", ["ticket_id", "toft_version", "tenant", "run_id", "operation", "params", "temp"]
)
def test_a_ticket_missing_a_field_it_must_have_is_refused(key, refusal):
    data = ticket_data()
    del data[key]

    assert refusal(lambda: read(data)).message == f"ticket: missing `{key}`"


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        (b"[1, 2]", "ticket: expected an object"),
        (b'"' + SECRET.encode() + b'"', "ticket: expected an object"),
        (b"null", "ticket: expected an object"),
        (b"{not json " + SECRET.encode(), "ticket: not UTF-8 JSON"),
        (b"\xff\xfe" + SECRET.encode(), "ticket: not UTF-8 JSON"),
        (b"", "ticket: not UTF-8 JSON"),
    ],
)
def test_bytes_that_are_not_a_json_object_are_an_invalid_contract(raw, said, refusal):
    error = refusal(lambda: Ticket.from_bytes(raw))

    assert error.code == "INVALID_CONTRACT"
    assert error.message == said


# -- what prints -------------------------------------------------------------------------


def test_repr_and_str_of_a_ticket_show_only_its_id_and_operation():
    ticket = a_ticket()

    assert repr(ticket) == f"Ticket(ticket_id='{TICKET_ID}', operation='echo.say')"
    assert str(ticket) == repr(ticket)
    assert f"{ticket}" == repr(ticket)
    assert SECRET not in f"{ticket!r} {ticket!s} {[ticket]!r} {(ticket,)}"


def test_no_part_of_a_ticket_prints_a_param_or_an_answer():
    ticket = a_ticket()
    parts = (*ticket.answers, *ticket.children, *ticket.deferred, ticket.answers[0].call)

    for part in parts:
        assert SECRET not in f"{part!r} {part!s}"
    assert repr(ticket.children[0]) == "Call(module='echo', operation='echo.say')"


# -- the calls in it ---------------------------------------------------------------------


def test_a_call_key_is_the_same_for_the_same_params_in_any_order():
    one = Call("echo", "echo.say", {"a": 1, "b": {"x": 1, "y": [1, {"p": 1, "q": 2}]}})
    two = Call("echo", "echo.say", {"b": {"y": [1, {"q": 2, "p": 1}], "x": 1}, "a": 1})

    assert one.key() == two.key()
    assert one.key() != Call("echo", "echo.say", {"a": 2, "b": {}}).key()
    assert one.key() != Call("other", "echo.say", dict(one.params)).key()
    assert one.key() != Call("echo", "echo.other", dict(one.params)).key()
    assert Call.from_bytes(one.to_bytes()).key() == one.key()


@pytest.mark.parametrize(
    "contract",
    [
        Call("echo", "echo.say", {"text": SECRET, "nested": {"list": [1, "two"]}}),
        Answer(Call("echo", "storage.path", {"lake": "sales"}), {"path": "files/sales"}),
        DeferredGrant(
            Call("echo", "storage.write_file", {"to_name": "a.csv"}),
            path_under="files/out",
            ids={"artifact_id": ARTIFACT_ID},
            files=["files/out/a.csv"],  # type: ignore[arg-type]
        ),
        DeferredGrant(Call("echo", "artifacts.register", {})),
    ],
    ids=["call", "answer", "deferred grant", "deferred grant with defaults"],
)
def test_each_part_of_a_ticket_comes_back_unchanged_from_its_bytes(contract):
    assert type(contract).from_bytes(contract.to_bytes()) == contract


def test_a_grant_from_before_it_named_its_files_names_none():
    """A ticket an older toft made, and the grant record it kept of a job."""
    data = json.loads(DeferredGrant(Call("db", "storage.write_file", {}), "out").to_bytes())
    del data["files"]
    assert DeferredGrant.from_dict(data) == DeferredGrant(
        Call("db", "storage.write_file", {}), "out", {}, ()
    )


def test_a_grant_shows_no_file_s_name():
    grant = DeferredGrant(Call("db", "storage.write_file", {}), "out", files=("out/x.csv",))
    assert "x.csv" not in repr(grant)


@pytest.mark.parametrize("files", ["out/a.csv", [1], {"a": 1}])
def test_a_grant_s_files_are_a_list_of_texts(files, refusal):
    data = {**DeferredGrant(Call("db", "storage.write_file", {}), "out").to_dict(), "files": files}
    error = refusal(lambda: DeferredGrant.from_dict(data))
    assert error.code == "INVALID_CONTRACT" and "files" in error.message


@pytest.mark.parametrize(
    ("cls", "where"), [(Call, "call"), (Answer, "answer"), (DeferredGrant, "deferred grant")]
)
def test_a_part_of_a_ticket_that_is_not_an_object_is_an_invalid_contract(cls, where, refusal):
    error = refusal(lambda: cls.from_bytes(b"[1]"))

    assert (error.code, error.message) == ("INVALID_CONTRACT", f"{where}: expected an object")
    assert refusal(lambda: cls.from_bytes(b"{")).message == f"{where}: not UTF-8 JSON"


def test_the_contracts_are_frozen():
    call = Call("echo", "echo.say", {})
    for contract, name in [
        (call, "module"),
        (Answer(call, {}), "report"),
        (DeferredGrant(call), "path_under"),
    ]:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(contract, name, None)


def test_a_ticket_made_with_lists_holds_tuples():
    call = Call("echo", "echo.say", {})
    ticket = dataclasses.replace(
        a_ticket(),
        features=["echo"],  # type: ignore[arg-type]
        answers=[Answer(call, {})],  # type: ignore[arg-type]
        children=[call],  # type: ignore[arg-type]
        deferred=[DeferredGrant(call)],  # type: ignore[arg-type]
    )

    assert (ticket.features, ticket.children) == (("echo",), (call,))
    assert (type(ticket.answers), type(ticket.deferred)) == (tuple, tuple)
    assert Ticket.from_bytes(ticket.to_bytes()) == ticket


def test_a_call_with_tuples_or_lists_in_its_params_comes_back_equal():
    call = Call("echo", "echo.say", {"columns": ("a", "b"), "nested": {"ids": [1, (2, 3)]}})

    again = Call.from_bytes(call.to_bytes())

    assert again == call
    assert again.key() == call.key()
    assert again == Call(
        "echo", "echo.say", {"columns": ["a", "b"], "nested": {"ids": [1, [2, 3]]}}
    )


def test_nothing_the_caller_holds_can_change_a_ticket():
    nested = {"columns": ["a", "b"], "options": {"limit": 5}}
    report = {"rows": [{"id": 1}]}
    configs = {"echo": {"tags": ["x"]}}
    ticket = dataclasses.replace(
        a_ticket(),
        params={"query": nested},
        configs=configs,
        answers=(Answer(Call("echo", "storage.path", {"q": nested}), report),),
    )

    nested["columns"].append("c")  # the caller changes everything it still holds
    nested["options"]["limit"] = 6
    report["rows"][0]["id"] = 2
    configs["echo"]["tags"].append("y")

    assert ticket.params["query"] == {"columns": ("a", "b"), "options": {"limit": 5}}
    assert ticket.answers[0].call.params["q"]["columns"] == ("a", "b")
    assert ticket.answers[0].report["rows"][0]["id"] == 1
    assert ticket.configs["echo"]["tags"] == ("x",)
    with pytest.raises(TypeError):
        ticket.params["query"]["options"]["limit"] = 7  # type: ignore[index]
    with pytest.raises(TypeError):
        ticket.answers[0].report["rows"][0]["id"] = 3  # type: ignore[index]
    assert Ticket.from_bytes(ticket.to_bytes()) == ticket


def test_params_nested_deeper_than_python_can_freeze_are_an_invalid_contract(refusal):
    deep = b"[" * 2_500 + b"]" * 2_500  # JSON may parse it; freezing it is refused either way
    raw = b'{"module": "m", "operation": "m.o", "params": {"x": ' + deep + b"}}"

    error = refusal(lambda: Call.from_bytes(raw))

    assert (error.code, error.message) == ("INVALID_CONTRACT", "call: nested too deeply")


def test_an_answer_carries_a_path_as_data_and_one_written_without_it_has_none(refusal):
    """A read whose value is a ScopedPath (storage.path) carries it as data beside its report:
    where storage placed the scope and the folder's real path then, for the runtime to make
    the same path (`values.answered_path`)."""
    placed = AnsweredPath("work", "C:/f/work", "C:/real/work", "a/b", writable=True)
    call = Call("echo", "storage.path", {"scope": "work"})
    made = dataclasses.replace(a_ticket(), answers=(Answer(call, {"path": "x"}, path=placed),))
    (back,) = Ticket.from_bytes(made.to_bytes()).answers
    assert (back.path, back.report) == (placed, {"path": "x"})
    assert back.path.read_only is False
    old = ticket_data()
    del old["answers"][0]["path"]
    assert read(old).answers[0].path is None
    old["answers"][0]["path"] = {"scope": "work"}
    assert "missing `folder`" in refusal(lambda: read(old)).message
