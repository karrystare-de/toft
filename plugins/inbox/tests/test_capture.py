"""`inbox.capture`: a text becomes what it is, in the Inbox of the level it was typed in, and a
refusal makes nothing."""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import count
from typing import Any

import pytest

from toft.dispatch import HandlerContext
from toft.testing import inline_session, tenant_command
from toft_inbox.words import titled

from .conftest import MODULES, capture, ok, refused, rows, show, undo, waiting, warned

SECRET = "password=Hunter2-Zx91!"


def test_a_thought_needs_nothing_but_its_text(s):
    made = capture(s, "Postgres keeps WAL for a dead slot\nSeen on orders.")
    assert (made["name"], made["kind"], made["level"]) == (
        "Postgres keeps WAL for a dead slot", "note", "t",
    )  # fmt: skip
    doc = show(s, made["id"])
    assert (doc["kind"], doc["text"]) == ("note", "Seen on orders.")
    assert waiting(s) == [made["name"]]


@pytest.mark.parametrize(
    ("text", "kind", "type_", "kept_as"),
    [
        ("What if the load ran by SCN", "idea", "document", "idea"),
        ("https://docs.oracle.com/en/database", "link", "document", "reference"),
        ("Call Anna", "task", "task", None),
    ],
)
def test_each_kind_is_made_as_what_it_is(s, text, kind, type_, kept_as):
    made = capture(s, text, kind=kind)
    (one,) = ok(s.dispatch("artifacts.find", unsorted=True, wide=True))["artifacts"]
    assert (one["id"], one["type"], one["kind"]) == (made["id"], type_, kept_as)


def test_a_file_is_copied_into_the_library(s, tmp_path):
    file = tmp_path / "slot notes.txt"
    file.write_text("WAL", encoding="utf-8")
    made = capture(s, "Anna's notes", file=str(file))
    assert (made["name"], made["kind"], made["added"]) == ("slot notes.txt", "file", True)
    about = ok(s.dispatch("docs.library_show", file=made["id"]))
    assert about["description"] == "Anna's notes" and file.exists()
    assert waiting(s) == ["slot notes.txt"]
    again = warned(s.dispatch("inbox.capture", file=str(file)), "LIBRARY_FILE_THERE")
    assert again["id"] == made["id"] and again["added"] is False and "undo" not in again


PNG = b"\x89PNG\r\n\x1a\n12"


@pytest.mark.parametrize("how", ["path", "bytes"])
@pytest.mark.parametrize("gone", ["undone", "deleted after it was sorted"])
def test_a_file_that_is_in_the_trash_comes_back_to_the_inbox(s, tmp_path, how, gone):
    path = tmp_path / "slot.png"
    path.write_bytes(PNG)

    def again(**more: Any) -> dict[str, Any]:
        if how == "path":
            return capture(s, file=str(path), **more)
        return ok(s.dispatch("inbox.capture_file", value=PNG, name="slot.png", **more))

    first = again(text="Anna's")
    if gone == "undone":
        undo(s, first)
    else:
        ok(s.dispatch("artifacts.sort", id=first["id"]))
        ok(s.dispatch("docs.library_delete", file=first["id"]))
    assert waiting(s) == []
    made = again(text="The slots of May")
    assert (made["id"], made["name"], made["added"]) == (first["id"], "slot.png", True)
    about = ok(s.dispatch("docs.library_show", file=made["id"]))
    assert (about["status"], about["description"]) == ("active", "The slots of May")
    assert waiting(s) == ["slot.png"]
    undo(s, made)  # and as a new one it is undone
    assert waiting(s) == []
    assert ok(s.dispatch("docs.library_show", file=made["id"]))["status"] == "trashed"


def test_one_from_the_trash_gets_the_title_that_it_is_given_now(s, tmp_path):
    file = tmp_path / "slots.txt"
    file.write_text("WAL", encoding="utf-8")
    undo(s, capture(s, file=str(file)))
    assert capture(s, file=str(file), title="Slots of May")["name"] == "Slots of May"
    assert waiting(s) == ["Slots of May"]


def test_one_that_cannot_come_back_from_the_trash_says_why(s, tmp_path):
    file, other = tmp_path / "slots.txt", tmp_path / "other" / "slots.txt"
    other.parent.mkdir()
    file.write_text("WAL", encoding="utf-8")
    other.write_text("Another", encoding="utf-8")
    undo(s, capture(s, file=str(file)))
    capture(s, file=str(other))  # it has the title now
    done = s.dispatch("inbox.capture", file=str(file))
    said = done.report
    assert said["added"] is False and "undo" not in said
    assert [one.code for one in done.warnings] == ["LIBRARY_FILE_THERE", "LIBRARY_FILE_EXISTS"]
    assert f"toft docs library-restore {said['id']} --as" in done.warnings[1].hint


def test_bytes_are_a_file_under_the_name_they_come_with(s):
    name = "2026-12-21 09.00.png"
    done = s.dispatch("inbox.capture_file", value=b"\x89PNG\r\n\x1a\n12", name=name, text="A plan")
    assert ok(done)["name"] == name and waiting(s) == [name]
    undo(s, ok(done))
    assert waiting(s) == []


def test_a_web_address_alone_is_a_link_and_nothing_is_fetched(s):
    made = capture(s, "https://www.postgresql.org/docs/18/logicaldecoding.html ")
    assert made["kind"] == "link"
    assert made["name"] == "www.postgresql.org/docs/18/logicaldecoding.html"
    text = show(s, made["id"])["text"]
    assert text == "https://www.postgresql.org/docs/18/logicaldecoding.html"
    assert capture(s, "Read https://a.example/x")["kind"] == "note"
    said = capture(s, "https://a.example/x Slots, in short #postgres", kind="link")
    assert (said["name"], said["tags"]) == ("Slots, in short", ["postgres"])
    assert "https://a.example/x" in show(s, said["id"])["text"]
    error = refused(s.dispatch("inbox.capture", text="a.example", kind="link"), "INVALID_PARAMS")
    assert "https://" in error.message


def test_a_task_s_line_is_read_and_what_is_under_it_is_kept(s):
    made = capture(s, "Ask the DBA fri !high #oracle\nabout the lock", kind="task")
    assert (made["name"], made["due"], made["priority"]) == ("Ask the DBA", "2026-12-25", "high")
    assert made["tags"] == ["oracle"]
    assert ok(s.dispatch("work.show", task=made["id"]))["description"] == "about the lock"
    kept = capture(s, "Watch the film fri", kind="task", keep=["fri"])
    assert (kept["name"], kept["due"]) == ("Watch the film fri", None)


def test_a_note_keeps_its_day_in_the_title_and_gives_its_tags(s):
    made = capture(s, "Lunch with Bo fri !high #people")
    assert (made["name"], made["tags"]) == ("Lunch with Bo fri !high", ["people"])


def test_call_anna_twice_works_without_a_question(s):
    names = [capture(s, "Call Anna")["name"] for _ in range(3)]
    assert names == ["Call Anna", "Call Anna (2)", "Call Anna (3)"]
    assert [capture(s, "Call Anna", kind="task")["name"] for _ in range(2)] == ["Call Anna"] * 2


@pytest.mark.parametrize(
    "text",
    ["x " * 300, "\u202ea b", "@anna has the key", "personal: a thought", "# Slots",
     "- [ ] check\tit"],
)  # fmt: skip
def test_no_first_line_is_refused_and_no_word_of_it_is_lost(s, text):
    made = capture(s, text)
    assert 0 < len(made["name"]) <= 200
    assert show(s, made["id"])["text"] == text.strip()


@pytest.mark.parametrize("kind", ["note", "idea", "task", "link", "log", None])
@pytest.mark.parametrize("text", ["", " \n\t", None])
def test_nothing_is_refused_with_how_to_say_something(s, kind, text):
    error = refused(s.dispatch("inbox.capture", text=text, kind=kind), "INVALID_PARAMS")
    assert "toft capture" in error.hint
    assert waiting(s) == [] and ok(s.dispatch("docs.daily_days"))["id"] is None


@pytest.mark.parametrize(
    ("text", "kind"),
    [(SECRET, "note"), (SECRET, "task"), (f"Call Anna\n{SECRET}", "task"),
     ("https://bo:Hunter2-Zx91!@host.example/x", "link"),
     ("https://host.example/x?token=Hunter2-Zx91-abcdefgh", None)],
)  # fmt: skip
def test_a_password_is_refused_and_not_repeated(s, text, kind):
    error = refused(s.dispatch("inbox.capture", text=text, kind=kind), "SECRET_IN_TEXT")
    assert "Hunter2" not in f"{error.message} {error.hint}"
    assert waiting(s) == []
    assert "Hunter2" not in str(rows("runs", "SELECT * FROM runs"))


def test_no_run_says_what_was_captured(s):
    capture(s, "Bo has the flu\nand Atreyu too", kind="task")
    capture(s, "Bo has the flu\nand Atreyu too")
    capture(s, "Bo has the flu", kind="log")
    kept = str(rows("runs", "SELECT * FROM runs"))
    assert "inbox.capture" in kept and "flu" not in kept and "Atreyu" not in kept


def test_it_lands_in_the_level_it_was_typed_in_and_in_no_other(s, personal):
    capture(s, "Of the tenant")
    capture(personal, "Of the owner")
    assert (waiting(s), waiting(personal)) == (["Of the tenant"], ["Of the owner"])


def test_an_archived_tenant_takes_nothing(s, tmp_path):
    file = tmp_path / "a.txt"
    file.write_text("a", encoding="utf-8")
    id_ = capture(s, "Before")["id"]
    warned(tenant_command("tenant.archive", name="t"), "SECRETS_STAY")
    with inline_session(modules=MODULES) as again:
        for asked in ({"text": "x"}, {"text": "x", "kind": "task"}, {"text": "x", "kind": "log"},
                      {"text": "https://a.example"}, {"file": str(file)}):  # fmt: skip
            error = refused(again.dispatch("inbox.capture", **asked), "TENANT_ARCHIVED")
            assert "unarchive" in error.hint
        refused(again.dispatch("inbox.sort", captures=[id_]), "TENANT_ARCHIVED")
        refused(again.dispatch("inbox.delete", captures=[id_]), "TENANT_ARCHIVED")
        assert waiting(again) == ["Before"]


def test_a_line_for_the_log_waits_nowhere(s):
    made = capture(s, "Restarted the slot", kind="log")
    assert (made["day"], made["at"]) == ("2026-12-21", "09:00")
    assert "- 09:00 Restarted the slot" in show(s, made["id"])["text"]
    assert waiting(s) == []
    undo(s, made)
    assert "Restarted" not in show(s, made["id"])["text"]


@pytest.mark.parametrize("kind", ["note", "task", "link"])
def test_it_is_linked_to_what_it_is_about(s, kind):
    about = ok(s.dispatch("docs.new", title="Orders load", text="x"))["id"]
    text = "https://a.example/x" if kind == "link" else "See why it failed"
    made = capture(s, text, kind=kind, about=about)
    related = ok(s.dispatch("artifacts.related", id=about))
    assert made["id"] in str(related) and made["about"] == about
    undo(s, made)
    assert waiting(s) == []


def test_it_is_linked_to_a_run_by_the_run_s_whole_id(s):
    run = s.dispatch("docs.new", title="Orders load", text="x").run_id
    made = capture(s, "See why", kind="task", about=f"run:{run}")
    assert made["about"] == f"run:{run}"
    linked = ok(s.dispatch("work.show", task=made["id"]))["links"]
    assert [(one["type"], one["id"]) for one in linked] == [("related_to", f"run:{run}")]


def test_what_it_is_about_may_be_gone_and_the_thought_is_kept(s):
    for about in ("run:01K0000000000000000000RVN1", "01K0000000000000000000RVN1"):
        made = warned(s.dispatch("inbox.capture", text="See why", about=about), "NOT_LINKED")
        assert "about" not in made
    assert len(waiting(s)) == 2


def test_a_capture_is_undone_once(s):
    for kind in ("note", "task", "idea"):
        made = capture(s, "Call Anna", kind=kind)
        undo(s, made)
        assert waiting(s) == []
        refused(s.dispatch("inbox.undo", run_id=made["undo"]), "CHANGE_NOT_FOUND")
    assert ok(s.dispatch("docs.list", status="trashed"))["documents"]


def test_a_capture_that_was_worked_on_is_not_undone(s):
    made = capture(s, "Call Anna")
    ok(s.dispatch("docs.save", doc=made["id"], text="She said yes"))
    refused(s.dispatch("inbox.undo", run_id=made["undo"]), "CHANGED_SINCE")
    task = capture(s, "Call Bo", kind="task")
    ok(s.dispatch("work.set_status", status="waiting", tasks=[task["id"]]))
    refused(s.dispatch("inbox.undo", run_id=task["undo"]), "CHANGED_SINCE")
    assert waiting(s) == ["Call Bo", "Call Anna"]


def test_an_hour_later_it_can_t_be_undone(s, clock):
    made = capture(s, "Call Anna")
    assert [one["run_id"] for one in ok(s.dispatch("inbox.undoable"))["changes"]] == [made["undo"]]
    clock.later(minutes=61)
    assert ok(s.dispatch("inbox.undoable"))["changes"] == []
    refused(s.dispatch("inbox.undo", run_id=made["undo"]), "CHANGE_NOT_FOUND")


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("a > b - c # d", "a > b - c # d"),
        ("## Slots", "Slots"),
        ("- [ ] check it", "check it"),
        ("> said Bo", "said Bo"),
        ("#oracle is slow", "#oracle is slow"),
        ("@\nnext", "next"),
        ("personal: @Bo has it", "Bo has it"),
        ("x" * 250, "x" * 199 + "\u2026"),
        ("word " * 60, ("word " * 39).strip() + "\u2026"),
    ],
)
def test_the_title_is_the_first_line_without_what_a_title_can_t_be(text, title):
    found = titled(text)
    assert found is not None and found.title == title


@pytest.mark.parametrize("text", ["", " \n ", "@", "personal:", "\u200b"])
def test_what_shows_nothing_has_no_title(text):
    assert titled(text) is None


def read(s, text, kind="note", keep=()):
    said = ok(s.dispatch("inbox.read", text=text, kind=kind, keep=keep))
    words = [[one["words"] for one in said[part]] for part in ("read", "left")]
    return said["title"], *words


def test_what_is_read_of_a_typed_text_is_what_it_is_captured_as(s):
    line = "Call Anna fri !high #oracle\nabout the lock"
    assert read(s, line, "task") == ("Call Anna", ["fri", "!high", "#oracle"], [])
    assert read(s, line) == ("Call Anna fri !high", ["#oracle"], ["fri", "!high"])
    assert read(s, line, "task", ["fri"]) == ("Call Anna fri", ["!high", "#oracle"], [])
    for kind in ("note", "task", "idea"):
        assert capture(s, line, kind=kind)["name"].startswith(read(s, line, kind)[0])
    assert read(s, "https://a.example/x", "link")[0] == "a.example/x"
    assert read(s, " ") == ("", [], [])
    refused(s.dispatch("inbox.read", text="a.example", kind="link"), "INVALID_PARAMS")


class Killed(BaseException):
    """The process is gone."""


@pytest.mark.parametrize("many", range(1, 9))
def test_a_capture_that_is_killed_over_a_half_made_document_leaves_no_text_that_waits_nowhere(
    s, monkeypatch, many
):
    """A document of its title was made only halfway: the capture finishes that one, and is killed
    itself before its `many`th step."""
    ok(s.dispatch("docs.new", title="Another"))
    real, calls, at = HandlerContext.dispatch, [], [0]

    def dies(self, op, *args, **params):
        if self.module == "docs":
            calls.append(op)
            if len(calls) == at[0]:
                raise Killed
        result = real(self, op, *args, **params)
        if not at[0] and op == "artifacts.register":
            raise Killed
        return result

    monkeypatch.setattr(HandlerContext, "dispatch", dies)
    with pytest.raises(Killed):
        s.dispatch("docs.new", title="Call Bob", text="of the document")
    calls.clear()
    at[0] = many
    try:
        capture(s, "Call Bob\nabout the lock")
    except Killed:
        assert many <= 7
    monkeypatch.setattr(HandlerContext, "dispatch", real)
    says = rows("docs", "SELECT document_id FROM versions WHERE text LIKE '%about the lock%'")
    waits = [one["id"] for one in ok(s.dispatch("inbox.list"))["captures"]]
    assert [id_ for (id_,) in says if id_ not in waits] == []
    capture(s, "Call Bob\nagain")
    assert any(name.startswith("Call Bob") for name in waiting(s))


# -- the same capture, sent again ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "more"),
    [
        ("Call Anna\nabout the lock", {}),
        ("Call Anna fri", {"kind": "task"}),
        ("Restarted orders_daily", {"kind": "log"}),
    ],
)
def test_the_same_word_again_finds_the_capture_it_made(s, text, more):
    first = capture(s, text, once="a1", **more)
    told = {name: first[name] for name in ("id", "name", "kind", "level")}
    again = capture(s, text, once="a1", **more)
    assert {name: again[name] for name in told} == told and again["already"] is True
    assert "undo" not in again  # the first call's run has it
    assert capture(s, text, once="a2", **more).get("already") is None
    assert capture(s, text, **more).get("already") is None
    if more.get("kind") == "log":
        lines = show(s, first["id"])["text"].count("Restarted orders_daily")
        assert (lines, again["at"], again["day"]) == (3, first["at"], first["day"])
    else:
        assert len(waiting(s)) == 3
    with inline_session(modules=MODULES) as other:
        assert capture(other, text, once="a1", **more)["already"] is True  # it outlives the session


def test_a_file_is_sent_again_with_the_text_that_was_beside_it(s):
    given = {"name": "slot.png", "text": "The plan", "once": "f1"}
    first = ok(s.dispatch("inbox.capture_file", value=b"\x89PNG12", **given))
    again = ok(s.dispatch("inbox.capture_file", value=b"\x89PNG12", **given))
    assert (again["id"], again["already"], again["name"]) == (first["id"], True, "slot.png")
    assert waiting(s) == ["slot.png"]


def test_a_path_that_is_captured_again_by_its_word_is_not_copied_again(s, tmp_path):
    file = tmp_path / "slots.txt"
    file.write_text("WAL", encoding="utf-8")
    first = capture(s, file=str(file), once="p1")
    file.write_text("WAL and more", encoding="utf-8")
    again = capture(s, file=str(file), once="p1")
    assert (again["id"], again["already"], waiting(s)) == (first["id"], True, ["slots.txt"])


def test_a_word_is_used_up_by_a_capture_and_not_by_a_refusal(s):
    refused(s.dispatch("inbox.capture", text="a.example", kind="link", once="w"), "INVALID_PARAMS")
    assert capture(s, "Call Anna", once="w").get("already") is None
    for word in ("", "x" * 65, "two\nlines"):
        refused(s.dispatch("inbox.capture", text="Another", once=word), "INVALID_PARAMS")
    assert waiting(s) == ["Call Anna"]


def test_what_was_found_again_is_named_as_it_is_now_or_as_it_was_typed(s):
    made = capture(s, "Call Anna", once="w")
    ok(s.dispatch("docs.rename", doc=made["id"], to="Call Bo"))
    assert capture(s, "Call Anna", once="w")["name"] == "Call Bo"
    ok(s.dispatch("inbox.delete", captures=[made["id"]]))
    gone = capture(s, "Call Anna", once="w")
    assert (gone["name"], gone["already"], waiting(s)) == ("Call Anna", True, [])
    assert "Anna" not in str(rows("inbox", "SELECT * FROM once"))  # no word of the owner's


def test_only_the_last_words_are_known(s, monkeypatch):
    monkeypatch.setattr("toft_inbox.catalog.ONCE_KEPT", 2)
    for word in ("a", "b", "c"):
        capture(s, f"Thought {word}", once=word)
    assert [row[0] for row in rows("inbox", "SELECT word FROM once ORDER BY rowid")] == ["b", "c"]


def test_a_day_that_ends_while_it_is_captured_is_the_day_it_was_read_on(s, monkeypatch):
    """Each look at the clock is an hour later than the last, from 23:30 on."""
    hours = count()
    at = datetime(2026, 12, 21, 23, 30).astimezone()
    monkeypatch.setattr("toft_work.clock.now", lambda: at + timedelta(hours=next(hours)))
    assert capture(s, "Call Anna tomorrow", kind="task")["due"] == "2026-12-22"
