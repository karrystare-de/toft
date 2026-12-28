"""Grants: what one ticket allows inside a runtime. A runtime child, an answered read or a
deferred write runs only as the ticket says; anything else is NOT_GRANTED. Each deferred grant
allows one write, and a folder grant one per file inside its folder: a file written twice
follows the planned `if_exists`."""

from __future__ import annotations

import contextlib
import dataclasses
import os
import sys
import threading

import pytest

from toft.contracts import Answer, Call, DeferredGrant, Effect
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.dispatch.downloads import part_name
from toft.dispatch.grants import Grants
from toft.dispatch.handler import Handler
from toft.testing import LINK_KINDS, act_as_looked_up, folder_link

WRITE = "storage.write_file"


def write(path: str, **more) -> dict:
    """The params of a `storage.write_file` call, as `call_of` gives them (every field)."""
    return {"scope": "in", "path": path, "staged": None, "if_exists": "fail", **more}


def folder_grant(folder: str = "out", if_exists: str = "fail") -> DeferredGrant:
    return DeferredGrant(Call("dl", WRITE, write(folder, if_exists=if_exists)), path_under=folder)


def written_twice(grants: Grants, path: str) -> HandlerError:
    """The refusal of a second write of one file through a folder grant planned to fail."""
    with pytest.raises(HandlerError) as e:
        grants.use(Call("dl", WRITE, write(path)))
    assert (e.value.code, e.value.category) == ("FILE_EXISTS", ErrorCategory.CONFLICT)
    assert "this call already wrote" in e.value.message and "if_exists=" in e.value.hint
    return e.value


def refused(grants: Grants, caller: str, operation: str, params: dict) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        grants.use(Call(caller, operation, params))
    assert (e.value.code, e.value.category) == ("NOT_GRANTED", ErrorCategory.PERMISSION)
    return e.value


def test_a_call_is_granted_as_a_child_an_answer_or_a_deferred_write(make_ticket):
    child = Call("echo", "echo.say", {"text": "hi"})
    answer = Answer(Call("echo", "storage.path", {"scope": "work"}), {"path": "/p"})
    deferred = DeferredGrant(Call("echo", "artifacts.register", {"type": "echo", "name": "a"}))
    grants = Grants.from_ticket(
        make_ticket("echo.nested", children=(child,), answers=(answer,), deferred=(deferred,))
    )
    assert grants.find(child) == ("child", child)
    assert grants.find(answer.call) == ("answer", answer)
    assert (
        grants.match(Call("echo", "artifacts.register", {"name": "a", "type": "echo"}))
        == "deferred"
    )
    assert grants.plans_operation("echo", "storage.path")
    assert not grants.plans_operation("other", "storage.path")
    assert grants.module == "echo"


def test_a_call_the_ticket_does_not_name_is_not_granted_and_says_which_plan_declares_it(
    make_ticket,
):
    answer = Answer(Call("echo", "storage.path", {"scope": "work"}), {"path": "/p"})
    grants = Grants.from_ticket(make_ticket("echo.ask_path", answers=(answer,)))
    for caller, operation, params in (
        ("echo", "storage.path", {"scope": "elsewhere"}),  # planned, with other params
        ("echo", "storage.list", {}),
        ("other", "storage.path", {"scope": "work"}),  # another module's call
    ):
        with pytest.raises(HandlerError) as e:
            grants.match(Call(caller, operation, params))
        assert e.value.code == "NOT_GRANTED", (caller, operation)
        assert f"`{operation}`" in e.value.hint and f"`{caller}`'s plan()" in e.value.hint
        assert "a param left out matches its default" in e.value.hint


def test_each_deferred_grant_allows_one_write_and_two_defers_allow_two(make_ticket):
    params = {"type": "echo", "name": "a"}
    one = DeferredGrant(Call("echo", "artifacts.register", params))
    grants = Grants.from_ticket(make_ticket("echo.register", deferred=(one,)))
    assert grants.match(Call("echo", "artifacts.register", params)) == "deferred"  # a look, no use
    assert grants.use(Call("echo", "artifacts.register", params)) is one
    for again in (grants.match, grants.use):
        with pytest.raises(HandlerError) as e:
            again(Call("echo", "artifacts.register", params))
        assert e.value.code == "NOT_GRANTED" and "already used" in e.value.hint
        assert "one defer per write" in e.value.hint

    twice = Grants.from_ticket(make_ticket("echo.register", deferred=(one, one)))
    twice.use(Call("echo", "artifacts.register", params))
    twice.use(Call("echo", "artifacts.register", params))  # the plan deferred it twice
    refused(twice, "echo", "artifacts.register", params)


def test_a_grant_is_taken_by_one_thread_only(make_ticket, monkeypatch):
    """Two threads take the one grant at once (a plugin dispatching from threads): one gets
    it, the other is refused. `use` holds a lock from its look to its mark."""
    params = {"type": "echo", "name": "a"}
    one = DeferredGrant(Call("echo", "artifacts.register", params))
    grants = Grants.from_ticket(make_ticket("echo.register", deferred=(one,)))
    meet = threading.Barrier(2, timeout=0.5)  # without the lock, both looks pass here
    look = Grants._free

    def slow_look(self, *args):
        slot = look(self, *args)
        with contextlib.suppress(threading.BrokenBarrierError):
            meet.wait()
        return slot

    monkeypatch.setattr(Grants, "_free", slow_look)
    got: list[str] = []

    def take() -> None:
        try:
            grants.use(Call("echo", "artifacts.register", params))
            got.append("used")
        except HandlerError as exc:
            got.append(exc.code)

    threads = [threading.Thread(target=take) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(got) == ["NOT_GRANTED", "used"]


def test_allocated_params_are_mains_whatever_the_runtime_passes(make_ticket):
    planned = {"type": "echo", "name": "a", "id": "ID-MAIN"}
    grant = DeferredGrant(Call("echo", "artifacts.register", planned), ids={"id": "ID-MAIN"})
    grants = Grants.from_ticket(make_ticket("echo.register", deferred=(grant,)))
    assert grants.match(Call("echo", "artifacts.register", {**planned, "id": None})) == "deferred"
    assert grants.match(Call("echo", "artifacts.register", {**planned, "id": "MINE"})) == "deferred"
    refused(grants, "echo", "artifacts.register", {**planned, "name": "b"})  # the rest must match


# what storage reads as no file inside `out` (relative_parts and name_problem)
NOT_INSIDE = (
    "out/../x",
    "out/..\\x",
    "other/a.csv",
    "/out/a.csv",
    "C:/out/a.csv",
    "\\\\server\\share\\out\\a.csv",
    "out",  # the folder itself is no file inside it
    "outer/a.csv",
    "out/a.csv.",  # Windows drops a trailing dot or space: another name than the one given
    "out/a.csv ",
    "out/CON",  # a device, not a file
    "out/con.txt",
    "out/a\x00.csv",
    "out/a.csv:s",  # a stream of a.csv
    "out/a?.csv",
)


def test_a_folder_grant_matches_only_a_file_inside_its_folder(make_ticket):
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(folder_grant(),)))
    # storage reads `\` as a separator on every system, so these are inside `out` too
    for ok in ("out/a.csv", "out/sub/b.csv", "out/./c.csv", "out\\a.csv", "out/sub\\a.csv"):
        assert grants.match(Call("dl", WRITE, write(ok))) == "deferred", ok
    for path in (*NOT_INSIDE, 3, None):
        with pytest.raises(HandlerError) as e:
            grants.match(Call("dl", WRITE, write(path)))
        assert e.value.code == "NOT_GRANTED", path
    with pytest.raises(HandlerError):  # every other param must match the plan
        grants.match(Call("dl", WRITE, write("out/a.csv", if_exists="overwrite")))
    with pytest.raises(HandlerError):  # another module's write
        grants.match(Call("other", WRITE, write("out/a.csv")))
    whole = Grants.from_ticket(make_ticket("dl.get", deferred=(folder_grant(""),)))
    assert whole.match(Call("dl", WRITE, write("a.csv"))) == "deferred"  # "" is the scope itself


def test_a_folder_grant_allows_only_storage_write_file(make_ticket):
    other = DeferredGrant(Call("dl", "storage.mkdir", write("out")), path_under="out")
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(other,)))
    with pytest.raises(HandlerError) as e:
        grants.match(Call("dl", "storage.mkdir", write("out/a")))
    assert e.value.code == "NOT_GRANTED"


def test_a_grant_to_write_many_files_covers_exactly_the_files_it_names(make_ticket):
    """`storage.write_files` is granted by its params, names included: one name more, fewer or
    other, another folder, rule or level is another call. No folder grant allows it."""
    op = "storage.write_files"
    planned = {
        "scope": "in",
        "dir": "out",
        "names": ["a.csv", "d/b.csv"],
        "staged": "/temp/unpacked",
        "if_exists": "fail",
        "classification": "internal",
        "allow_classification": None,
        "dry_run": False,
    }
    grants = Grants.from_ticket(
        make_ticket("dl.get", deferred=(DeferredGrant(Call("dl", op, planned)),))
    )
    for other in (
        {"names": ["a.csv", "d/b.csv", "c.csv"]},
        {"names": ["a.csv"]},
        {"names": ["a.csv", "d/c.csv"]},
        {"names": ["a.csv", "../b.csv"]},
        {"dir": ""},
        {"scope": "hr"},
        {"staged": "/elsewhere"},
        {"if_exists": "overwrite"},
        {"classification": "public"},
        {"allow_classification": "restricted"},
    ):
        refused(grants, "dl", op, {**planned, **other})
    grants.use(Call("dl", op, planned))
    assert "already used" in refused(grants, "dl", op, planned).hint

    folder = DeferredGrant(Call("dl", op, planned), path_under="out")
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(folder,)))
    refused(grants, "dl", op, {**planned, "names": ["c.csv"]})


def test_a_folder_grant_planned_to_fail_writes_each_file_once(make_ticket):
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(folder_grant(),)))
    grants.use(Call("dl", WRITE, write("out/a.csv")))
    grants.use(Call("dl", WRITE, write("out/b.csv")))
    grants.use(Call("dl", WRITE, write("out/caf\u00e9.csv")))  # composed (NFC)
    for same in ("out/a.csv", "out/./a.csv", "out//a.csv", "out\\a.csv", "out/cafe\u0301.csv"):
        written_twice(grants, same)
    for other in ("out/a.csv.", "out/a.csv "):  # never a second spelling of a.csv: refused
        assert "already" not in refused(grants, "dl", WRITE, write(other)).message


@pytest.mark.parametrize("rule", ["overwrite", "skip"])
def test_a_folder_grant_lets_storage_apply_overwrite_or_skip_to_a_file_written_twice(
    make_ticket, rule
):
    """Storage applies the rule in order: the later file wins, or the first is kept."""
    grant = folder_grant(if_exists=rule)
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(grant,)))
    for _ in range(3):
        assert grants.use(Call("dl", WRITE, write("out/a.csv", if_exists=rule))) == grant
    # the rule is the planned one: a write can't change it to get a second go
    with pytest.raises(HandlerError) as e:
        grants.use(Call("dl", WRITE, write("out/a.csv", if_exists="fail")))
    assert e.value.code == "NOT_GRANTED"


def test_an_exact_grant_with_overwrite_still_allows_one_write(make_ticket):
    planned = write("out/a.csv", if_exists="overwrite")
    grants = Grants.from_ticket(
        make_ticket("dl.get", deferred=(DeferredGrant(Call("dl", WRITE, planned)),))
    )
    grants.use(Call("dl", WRITE, planned))
    assert "already used" in refused(grants, "dl", WRITE, planned).hint


def test_a_folder_grant_counts_names_differing_in_case_once_where_case_is_ignored(make_ticket):
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(folder_grant(),)))
    grants.use(Call("dl", WRITE, write("out/Report.csv")))
    if sys.platform in ("win32", "darwin"):  # the volume would write one file for both
        written_twice(grants, "out/report.CSV")
    else:  # two names on a case-sensitive volume are two files
        grants.use(Call("dl", WRITE, write("out/report.CSV")))


def test_only_a_file_in_the_calls_temp_is_looked_at_for_its_size(make_ticket, tmp_path):
    """A job may name any place, such as one on another computer: it is refused, not asked."""
    temp, outside = tmp_path / "temp", tmp_path / "outside.csv"
    temp.mkdir()
    for file in (temp / "a.csv", outside):
        file.write_bytes(b"12345")
    grants = Grants.from_ticket(make_ticket("dl.get", temp=temp, deferred=(folder_grant(),)))

    def size(staged: str | None) -> int:
        return grants.staged_size(Call("dl", WRITE, write("out/a.csv", staged=staged)))

    assert size(str(temp / "a.csv")) == 5
    over = f"{temp}{os.sep}..{os.sep}outside.csv"
    for other in (str(outside), over, str(temp / "gone.csv"), "a.csv", None):
        assert size(other) == 0


def test_a_folder_grant_takes_only_a_file_staged_in_the_calls_temp(make_ticket, tmp_path):
    temp = tmp_path / "temp"
    temp.mkdir()
    staged = temp / "a.csv"
    staged.write_bytes(b"x")
    outside = tmp_path / "secret.txt"
    outside.write_bytes(b"x")
    grants = Grants.from_ticket(make_ticket("dl.get", temp=temp, deferred=(folder_grant(),)))
    assert grants.match(Call("dl", WRITE, write("out/a.csv", staged=str(staged)))) == "deferred"
    for source in (str(outside), "a.csv", str(temp), str(temp / "a\x00.csv")):
        with pytest.raises(HandlerError) as e:
            grants.match(Call("dl", WRITE, write("out/a.csv", staged=source)))
        assert e.value.code == "NOT_GRANTED", source


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_that_leads_to_itself_is_no_file_that_a_call_staged(make_ticket, tmp_path, kind):
    """What a job says of where a file is may be anything: it is refused, and no bug's error."""
    temp, there = tmp_path / "temp", tmp_path / "there"
    temp.mkdir()
    there.mkdir()
    folder_link(temp / "ring", there, kind)
    there.rmdir()
    folder_link(there, temp / "ring", kind)
    ring = temp / "ring"
    for its, file in ((temp, ring), (ring, ring / "a.csv")):  # and the call's own folder is one
        grants = Grants.from_ticket(make_ticket("dl.get", temp=its, deferred=(folder_grant(),)))
        params = write("out/a.csv", staged=str(file))
        refused(grants, "dl", WRITE, params)
        assert grants.own_words(Effect(Call("dl", WRITE, params), grant=0))["path"] == "out/"


KNOWN = dataclasses.replace(folder_grant(), files=("out/a-1.csv", "out/in/a-2.csv"))
WHOLE_SCOPE = DeferredGrant(Call("dl", WRITE, write("")), path_under="", files=("a-1.csv",))
OF_OLD = folder_grant()  # what a toft without `files` planned, or left in a job's record


@pytest.mark.parametrize(
    ("path", "grant", "own"),
    [
        ("out/a-1.csv", KNOWN, "out/a-1.csv"),
        ("out/in/a-2.csv", KNOWN, "out/in/a-2.csv"),
        ("out/a-2.csv", KNOWN, "out/"),  # in another folder than the plan's
        ("out/A-1.csv", KNOWN, "out/"),  # one file on Windows, and not the plan's letters
        ("out/a-1.csv.gz", KNOWN, "out/"),
        ("out/b.csv", OF_OLD, "out/"),
        ("outer/a-1.csv", KNOWN, ""),
        ("OUT/a-1.csv", KNOWN, ""),
        ("a-1.csv", KNOWN, ""),
        ("a-1.csv", WHOLE_SCOPE, "a-1.csv"),
        ("b/a-1.csv", WHOLE_SCOPE, ""),
    ],
)
def test_main_s_own_words_in_a_file_s_path_are_those_its_plan_wrote(make_ticket, path, grant, own):
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(grant,)))
    assert grants.own_words(Effect(Call("dl", WRITE, write(path)), grant=0)) == {"path": own}


def test_main_s_own_words_in_where_a_file_is_staged(make_ticket, tmp_path):
    temp = tmp_path / "temp"
    temp.mkdir()
    ticket = make_ticket("dl.get", temp=temp, deferred=(KNOWN,))
    grants, delivery = Grants.from_ticket(ticket), new_id()
    top, own = f"{temp.resolve()}{os.sep}", part_name(ticket.run_id, delivery, 12)
    for staged, words in {
        f"{top}{own}": f"{top}{own}",
        f"{top}b.csv": top,
        f"{top}download-1.part": top,
        f"{top}{own}.csv": top,
        f"{top}{own.replace('.part', '-part')}": top,
        f"{top}{part_name(new_id(), delivery, 12)}": top,  # another job's
        f"{top}{part_name(ticket.run_id, 'pw123', 12)}": top,
        f"{top}{own.replace('-12.', '-pw123.')}": top,
        f"{top}{os.path.join('x', own)}": top,
        f"{tmp_path.resolve()}{os.sep}temp-2{os.sep}{own}": "",  # another folder
        own: "",
    }.items():
        effect = Effect(Call("dl", WRITE, write("out/x", staged=staged)), grant=0)
        assert grants.own_words(effect)["staged"] == words, staged


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_main_knows_the_temp_folder_however_its_place_is_written(make_ticket, tmp_path, kind):
    """The ticket's way goes through a link in a home that is behind one, and `Delivery` sends the
    system's."""
    (tmp_path / "real").mkdir()
    folder_link(tmp_path / "link", tmp_path / "real", kind)
    ticket = make_ticket("dl.get", temp=tmp_path / "link", deferred=(KNOWN,))
    grants, own = Grants.from_ticket(ticket), part_name(ticket.run_id, new_id(), 1)
    for folder in (tmp_path / "link", (tmp_path / "real").resolve()):
        staged = f"{folder}{os.sep}{own}"
        effect = Effect(Call("dl", WRITE, write("out/x", staged=staged)), grant=0)
        assert grants.own_words(effect)["staged"] == staged, folder


def test_main_knows_its_own_name_of_a_file_under_whichever_grant_of_the_folder(make_ticket):
    """Two downloads into one folder: either grant allows a file of the other's, and a write takes
    the first that is free."""
    other = dataclasses.replace(folder_grant(), files=("out/b-1.csv",))
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(KNOWN, other)))
    call = Call("dl", WRITE, write("out/b-1.csv"))
    place, _ = grants.take(call)
    assert (place, grants.own_words(Effect(call, grant=place))) == (0, {"path": "out/b-1.csv"})


def test_an_effect_under_no_folder_grant_has_no_words_of_main_s(make_ticket):
    exact = DeferredGrant(Call("dl", WRITE, write("out/a-1.csv")), files=("out/a-1.csv",))
    grants = Grants.from_ticket(make_ticket("dl.get", deferred=(exact, KNOWN)))
    for place in (0, 2, -1, None):
        effect = Effect(Call("dl", WRITE, write("out/a-1.csv")), grant=place)
        assert grants.own_words(effect) == {}, place


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_file_staged_in_the_calls_temp_is_granted_though_it_changes_meanwhile(
    make_ticket, tmp_path, monkeypatch, after
):
    """A virus scanner, or the runtime itself, may move it as main looks where it is. Storage
    says what is wrong with it then."""
    staged = tmp_path / "temp" / "a.csv"
    staged.parent.mkdir()
    staged.write_bytes(b"x")
    grants = Grants.from_ticket(
        make_ticket("dl.get", temp=staged.parent, deferred=(folder_grant(),))
    )
    act_as_looked_up(monkeypatch, staged, lambda: staged.rename(tmp_path / "gone.csv"), after=after)
    assert grants.match(Call("dl", WRITE, write("out/a.csv", staged=str(staged)))) == "deferred"
    assert not staged.exists()


def test_the_tickets_own_call_runs_once_and_only_as_what_a_runtime_runs(make_ticket):
    def handler(name: str, **said: object) -> type[Handler]:
        return type("Said", (Handler,), {"name": name, **said})

    grants = Grants.from_ticket(make_ticket("echo.say", {"text": "hi"}))
    with pytest.raises(HandlerError) as main_side:
        grants.take_ticket_call(handler("echo.say", planned_in_main=True))
    assert main_side.value.code == "NOT_GRANTED"
    with pytest.raises(HandlerError) as other:
        grants.take_ticket_call(handler("echo.nested", runs_in="runtime"))
    assert other.value.code == "NOT_GRANTED" and "`echo`'s plan()" in other.value.hint
    grants.take_ticket_call(handler("echo.say", runs_in="runtime"))
    with pytest.raises(HandlerError) as again:
        grants.take_ticket_call(handler("echo.say", runs_in="runtime"))
    assert again.value.code == "NOT_GRANTED" and "runs once" in again.value.message


def test_the_tickets_own_call_may_be_one_of_mains_that_turned_out_to_be_a_job(make_ticket):
    said = {"name": "echo.say", "planned_in_main": True, "may_be_job": True}
    grants = Grants.from_ticket(make_ticket("echo.say", {"text": "hi"}))
    grants.take_ticket_call(type("Said", (Handler,), said))


def test_grants_never_show_an_answer(make_ticket, marker):
    answer = Answer(Call("echo", "vault.secret", {"name": "prod"}), {"secret": marker})
    grants = Grants.from_ticket(make_ticket("echo.secret", answers=(answer,)))
    assert marker not in repr(grants) and marker not in str(grants)
