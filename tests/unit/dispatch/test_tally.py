"""What a module tells the global view: its days, and the refusal of an operation that is not made
for telling."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from toft.core.config import ModuleConfig
from toft.core.ids import first_id
from toft.dispatch import (
    Busy,
    Daily,
    Dispatcher,
    Handler,
    HandlerError,
    Held,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Span,
    Tallied,
    Tally,
    TallyHandler,
)
from toft.testing import inline_session

SPAN = Span(date(2026, 10, 24), date(2026, 10, 26))


def at(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """A moment by this computer's clock, in October 2026."""
    return datetime(2026, 10, day, hour, minute, second).astimezone()


def stored(moment: datetime, timespec: str = "seconds") -> str:
    return moment.astimezone(UTC).isoformat(timespec=timespec)


@pytest.mark.parametrize("timespec", ["seconds", "milliseconds", "microseconds"])
def test_a_day_begins_at_midnight_here_however_a_catalog_writes_it(timespec):
    assert SPAN.day_of(stored(at(24, 0), timespec)) == 0
    assert SPAN.day_of(stored(at(24, 23, 59, 59), timespec)) == 0
    assert SPAN.day_of(stored(at(25, 0), timespec)) == 1
    assert SPAN.day_of(stored(at(23, 23, 59, 59), timespec)) == -1
    assert SPAN.day_of(stored(at(27, 0), timespec)) == len(SPAN) == 3
    assert SPAN.begins <= stored(at(24, 0), timespec) < SPAN.ends


def test_an_id_tells_the_day_its_thing_was_made_on():
    moments = [at(23, 23, 59, 59), at(24, 0), at(25, 0), at(26, 23, 59, 59), at(27, 0)]
    assert [SPAN.made_on(first_id(moment)) for moment in moments] == [-1, 0, 1, 2, 3]


def test_what_falls_before_or_after_the_days_is_counted_on_none():
    times = [stored(at(23, 12)), stored(at(24, 12)), stored(at(26, 1)), stored(at(26, 2))]
    assert SPAN.counted([*times, stored(at(27, 0))]) == [1, 0, 2]


def test_time_that_goes_past_midnight_is_told_on_both_days():
    assert SPAN.seconds(at(24, 23), at(25, 0, 30)) == {0: 3600, 1: 1800}
    assert SPAN.seconds(at(23, 23), at(24, 1)) == {0: 3600}  # the rest was before the days
    assert SPAN.seconds(at(26, 23), at(27, 5)) == {2: 3600}
    assert SPAN.seconds(at(22, 1), at(23, 1)) == {}
    assert SPAN.seconds(at(25, 1), at(25, 1)) == {}


class Told(TallyHandler):
    name = "notes.tally"
    module = "notes"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        return Tally({Held.DOCUMENTS: 1}, {Daily.CREATED: [0] * len(span)})


class Plain(Handler):
    """Read something."""

    name = "notes.tally"
    module = "notes"
    safety_tier = "S0"
    hidden = child_only = reads_only = True
    recorded = False

    def on_handle(self, request) -> Outcome:
        return Outcome(report={"title": "x"})


class Open(Told):
    child_only = False


class Seen(Told):
    hidden = False


class Kept(Told):
    recorded = True


class Writes(Told):
    reads_only = False


class Booked(Told):
    """It tells when its owner is busy, too."""

    def busy(self, span: Span) -> Busy:
        return Busy([(at(24, 9), at(24, 10))], [(span.since, span.until)], left_out=1)


def spec(
    handler: type[Handler], operation: str = "notes.tally", *, busy: bool = False
) -> ModuleSpec:
    return ModuleSpec("notes", ModuleConfig, (handler,), tally=Tallied(operation, busy=busy))


@pytest.mark.parametrize(
    ("module", "says"),
    [
        (spec(Told, "notes.taly"), "no such operation"),
        (spec(Plain), "TallyHandler"),
        (spec(Open), "child-only"),
        (spec(Seen), "hidden"),
        (spec(Kept), "unrecorded"),
        (spec(Writes), "only read"),
        (spec(Told, busy=True), "never says when"),
    ],
)
def test_only_an_operation_made_for_it_tells(module, says):
    with Dispatcher(None, {}, NullRunStore()) as d, pytest.raises(HandlerError) as refused:
        d.register(module)
    assert refused.value.code == "INVALID_TALLY" and says in str(refused.value.hint)


class Far(Handler):
    """Read where its data is."""

    name = "notes.far"
    module = "notes"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request) -> Outcome:
        return Outcome(report={"ran": True})


def test_a_module_that_tells_runs_in_a_runtime_too():
    """There the operation that tells is a stand-in for main's, which nobody asks."""
    notes = ModuleSpec("notes", ModuleConfig, (Told, Far), tally=Tallied("notes.tally"))
    with inline_session(modules=(notes,)) as s:
        assert s.dispatch("notes.far").raise_for_error().report["ran"]


def test_a_number_has_one_module_that_tells_it():
    class More(Told):
        name = "more.tally"
        module = "more"

    mine = Tallied("more.tally", held=(Held.TASKS, Held.DOCUMENTS), daily=(Daily.CREATED,))
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(
            ModuleSpec(
                "notes",
                ModuleConfig,
                (Told,),
                tally=Tallied("notes.tally", held=(Held.DOCUMENTS,), daily=(Daily.CREATED,)),
            )
        )
        with pytest.raises(HandlerError) as refused:
            d.register(ModuleSpec("more", ModuleConfig, (More,), tally=mine))
    assert refused.value.code == "INVALID_TALLY"
    assert "notes tells `created`, notes tells `documents`" in str(refused.value.hint)


def test_when_its_owner_is_busy_is_asked_of_the_modules_that_tell_it_and_of_them_alone(tenant):
    days = {"since": "2026-10-24", "until": "2026-10-26"}

    class More(Told):
        name = "more.tally"
        module = "more"

    with Dispatcher(tenant, {}, NullRunStore()) as d:
        d.register(spec(Booked, busy=True))
        d.register(ModuleSpec("more", ModuleConfig, (More,), tally=Tallied("more.tally")))
        assert [told.module for told in d.tallies(days)] == ["notes", "more"]
        (told,) = d.tallies({**days, "busy": True})
    assert told.module == "notes" and told.result.raise_for_error().report == {
        "times": [[stored(at(24, 9), "milliseconds"), stored(at(24, 10), "milliseconds")]],
        "days": [["2026-10-24", "2026-10-26"]],
        "left_out": 1,
    }


def test_without_a_gateway_no_level_is_asked():
    class Asks(Handler):
        """Ask."""

        name, module, safety_tier, needs_tenant = "tenant.asks", "tenant", "S0", False

        def on_handle(self, request) -> Outcome:
            self.context.tally_level("acme", since="2026-12-01", until="2026-12-01")
            return Outcome()

    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(ModuleSpec("tenant", ModuleConfig, (Asks,)))
        assert d.dispatch("tenant.asks").errors[0].code == "NO_GATEWAY"


def test_a_top_level_call_is_refused(tenant):
    with Dispatcher(tenant, {}, NullRunStore()) as d:
        d.register(spec(Told))
        for call in (d.dispatch, d.read):
            (error,) = call("notes.tally", since="2026-12-01", until="2026-12-02").errors
            assert error.code == "CHILD_ONLY"
