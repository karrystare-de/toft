"""`runs.log_find`: the line of a run's log that has the words that were typed, the next one or the
one before, over all of a log that is long, that grows, or that was a secret's."""

from __future__ import annotations

import random
import re
import string
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.api import command_groups
from toft.core.redact import Scrubber
from toft.core.search import folded_words, holds_words
from toft.core.tenant import TenantContext
from toft.dispatch import RunLog
from toft.dispatch.jobs import LOG_FILE, open_log
from toft.runs import log_finding, logs
from toft.runs.catalog import RunHistory, RunsConfig
from toft.runs.logs import Held, LogParams, part_of
from toft.session import Session, operations

from .conftest import CONNECTIONS, LEAK, MARKER, catalog_bytes, err, ok


def write(job, text: str | bytes, *, more: bool = False) -> None:
    """What the job's worker has written to its log so far (`more`: after what is there)."""
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    with (Path(job.temp_folder) / LOG_FILE).open("ab" if more else "wb") as log:
        log.write(data)


def look(s: Session, run_id: str, text: str, **bounds: Any) -> dict[str, Any]:
    return ok(s.read("runs.log_find", run_id=run_id, text=text, **bounds))


def each(s: Session, run_id: str, text: str, *, back: bool = False) -> Iterator[dict[str, Any]]:
    """Every hit, one after the other, asked as a page asks: on from where the last answer got."""
    way = "before" if back else "after"
    at: dict[str, int] = {way: 1 << 40} if back else {}
    while True:
        said = look(s, run_id, text, **at)
        if said["found"] is not None:
            yield said["found"]
            at = {way: said["found"]["at" if back else "end"]}
        elif said["done"]:
            return
        else:
            assert said["reached"] != at.get(way), "it goes no further"
            at = {way: said["reached"]}


def lines_with(s: Session, run_id: str, text: str, **more: Any) -> list[int]:
    return [hit["line"] for hit in each(s, run_id, text, **more)]


def shown_at(s: Session, run_id: str, hit: dict[str, Any]) -> str:
    """The text that a page has from the hit on."""
    return ok(s.read("runs.log", run_id=run_id, after=hit["at"], limit=128 * 1024))["log"]


LOG = (
    "reading raw/orders.csv\nrow 1: ok\nERROR: row 2 of Orders is bad\nrow 3: ok\nWrote Đơn hàng\n"
)


# -- which line ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        ("ok", [2, 4]),
        ("orders", [1, 3]),
        ("BAD orders", [3]),  # in any order, in any case
        ("don hang", [5]),  # and without its marks
        ("đơn", [5]),
        ("orders ok", []),  # in no one line
        ("row", [2, 3, 4]),
        (".csv", [1]),
        ("r.w", []),  # every letter is itself
    ],
)
def test_a_line_is_found_that_has_each_word(s, running_job, text, lines):
    write(running_job, LOG)
    assert lines_with(s, running_job.run_id, text) == lines
    assert lines_with(s, running_job.run_id, text, back=True) == lines[::-1]


def test_a_hit_says_its_line_and_where_a_page_splits_the_log_to_show_it(s, running_job):
    write(running_job, LOG)
    said = look(s, running_job.run_id, "bad")
    hit = said["found"]
    assert (hit["line"], hit["lines"], said["live"]) == (3, 5, True)
    assert shown_at(s, running_job.run_id, hit).startswith("ERROR: row 2 of Orders is bad\n")
    before = ok(s.read("runs.log", run_id=running_job.run_id, before=hit["at"], limit=1000))
    assert before["log"].endswith("row 1: ok\n") and before["end"] == hit["at"]


def test_a_line_ends_where_the_page_ends_it(s, running_job):
    write(running_job, "one\r\ntwo\r 10%\r 20% two\r\n\r\nlast two\n")
    assert lines_with(s, running_job.run_id, "two") == [2, 4, 6]
    assert lines_with(s, running_job.run_id, "one 10%") == []


def test_what_a_log_holds_is_text_whatever_it_is(s, running_job):
    write(running_job, b"\x1b[31mred <b>bold</b>\x1b[0m\n\xff\xfe\x00broken\nfine\n")
    assert lines_with(s, running_job.run_id, "<b>bold</b>") == [1]
    assert lines_with(s, running_job.run_id, "RED") == [1]
    assert lines_with(s, running_job.run_id, "broken") == [2]


@pytest.mark.parametrize("text", ["", "  \t "])
def test_no_word_is_refused_with_what_to_pass(s, running_job, text):
    write(running_job, LOG)
    error = err(s.read("runs.log_find", run_id=running_job.run_id, text=text))
    assert error.code == "INVALID_PARAMS" and "text" in error.message


@pytest.mark.parametrize("bounds", [{"after": -1}, {"before": -1}, {"after": 0, "before": 9}])
def test_bounds_that_name_no_place_are_refused(s, running_job, bounds):
    write(running_job, LOG)
    error = err(s.read("runs.log_find", run_id=running_job.run_id, text="ok", **bounds))
    assert error.code == "INVALID_PARAMS"


def test_a_text_that_is_too_long_is_refused_and_not_repeated(s, running_job):
    write(running_job, LOG)
    error = err(s.read("runs.log_find", run_id=running_job.run_id, text=MARKER * 50))
    assert error.code == "INVALID_PARAMS" and MARKER not in error.message + error.hint


# -- a log that grows ---------------------------------------------------------------------------


def test_what_is_written_meanwhile_is_found_once_its_line_is_whole(s, running_job):
    write(running_job, "row 1\nrow 2\nrow")
    assert lines_with(s, running_job.run_id, "row") == [1, 2]
    said = look(s, running_job.run_id, "row", after=6 + 6)
    assert (said["found"], said["done"], said["reached"]) == (None, True, 12)
    write(running_job, " 3\r\n", more=True)
    assert look(s, running_job.run_id, "row", after=said["reached"])["found"]["line"] == 3
    write(running_job, "row 4\r", more=True)  # its \n may still come
    assert lines_with(s, running_job.run_id, "row") == [1, 2, 3]


def test_a_position_past_the_end_finds_nothing_and_is_no_error(s, running_job):
    write(running_job, LOG)
    said = look(s, running_job.run_id, "row", after=10_000)
    assert said["found"] is None and said["done"] and said["reached"] == said["size"]


# -- a long log ---------------------------------------------------------------------------------


@pytest.fixture(params=["whole", "in small parts", "a part at a time"])
def in_parts(request, monkeypatch) -> None:
    """How much is looked through at once, and in one answer: neither may change what is found."""
    if request.param != "whole":
        monkeypatch.setattr(log_finding, "LONG", 64)
        monkeypatch.setattr(log_finding, "FIRST", 256)
        monkeypatch.setattr(log_finding, "MOST", 1024)
        monkeypatch.setattr(log_finding, "REST", 40)
    if request.param == "a part at a time":
        monkeypatch.setattr(log_finding, "AT_ONCE", 1)


def searched(log: bytes, text: str, *, back: bool = False) -> list[int]:
    """The line of every hit in `log`, as `each` asks for them, without a call for each."""
    held = Held(lambda start, stop: log[start:stop], len(log), growing=True)
    search = log_finding._Search(held, folded_words(text))
    lines, at = [], len(log) if back else 0
    while at > 0 if back else at < search.end:
        hit, at = search.back_from(at) if back else search.on_from(at)
        lines += [] if hit is None else [search.place_of(hit)[0]]
    return lines


@pytest.mark.usefixtures("in_parts")
@pytest.mark.parametrize("seed", range(20))
def test_every_line_with_the_words_is_found_wherever_the_parts_end(seed):
    rnd = random.Random(seed)
    words = ["alpha", "beta", "gâmma", "đelta", "x", ""]
    ends = ["\n", "\n", "\r\n", "\r"]
    log = "".join(
        " ".join(rnd.choices(words, k=rnd.randrange(6))) + rnd.choice(ends) for _ in range(150)
    )
    log += "\n"
    lines = log.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for text in ("alpha", "gamma beta", "delta", "alpha beta gamma delta", "nowhere"):
        wanted = [i for i, line in enumerate(lines, 1) if holds_words(line, folded_words(text))]
        assert searched(log.encode(), text) == wanted
        assert searched(log.encode(), text, back=True) == wanted[::-1]


@pytest.mark.usefixtures("in_parts")
def test_one_very_long_line_is_looked_through_in_stretches_and_none_is_cut(s, running_job):
    """A word is found though a stretch ends in it, and each hit has the word near its start."""
    size = 5_000 if log_finding.LONG == 64 else 400_000
    marks = [i * (size // 20) + i for i in range(1, 19)]
    line = bytearray(b"." * size)
    for at in (*marks, log_finding.LONG * 2 - 3):  # and right over where one ends
        line[at : at + 6] = b"needle"
    write(running_job, b"first\n" + bytes(line) + b"\nlast needle\n")
    found = list(each(s, running_job.run_id, "needle"))
    assert [hit["line"] for hit in found][-1] == 3
    assert {hit["line"] for hit in found[:-1]} == {2}
    assert [hit["at"] for hit in found] == [
        hit["at"] for hit in each(s, running_job.run_id, "needle", back=True)
    ][::-1]
    near = log_finding.LONG * 2 + 10
    for hit in found:
        assert "needle" in shown_at(s, running_job.run_id, hit)[:near]
    for at in marks:  # none is passed over
        assert any(hit["at"] - 7 <= at < hit["end"] for hit in found), at


@pytest.mark.usefixtures("in_parts")
def test_a_stretch_takes_no_word_of_the_next_line_and_leaves_the_next_one_its_own(s, running_job):
    """What is read beyond a stretch is the rest of its line, for a word that goes on there."""
    full = log_finding.LONG
    text = "." * (full - 20) + "alpha" + "." * 25 + "\nbeta\n"  # it ends soon after its first one
    place = 3 * full + 5  # right behind where the long line's first stretch ends
    write(running_job, text + "." * (place - len(text)) + "needle" + "." * full + "\n")
    assert lines_with(s, running_job.run_id, "alpha beta") == []
    for back in (False, True):
        (hit,) = each(s, running_job.run_id, "needle", back=back)
        assert (hit["at"], hit["line"]) == (3 * full, 3)


@pytest.mark.parametrize("letter", ["ộ", "."])
def test_next_and_previous_find_the_same_in_a_long_line(monkeypatch, letter):
    """Whether a word that stands a while behind a stretch belongs to it is told in one way,
    however far the look got: also where a letter takes three bytes, and where a mark is shorter
    than the secret it stands for."""
    monkeypatch.setattr(log_finding, "LONG", 256)
    monkeypatch.setattr(log_finding, "REST", 64)
    for size in (600, 2000):  # bytes looked through at once: one stretch, or some
        monkeypatch.setattr(log_finding, "FIRST", size)
        for gap in range(0, 90, 3):
            secret = f" PGPASSWORD={MARKER} " if gap % 2 else " "
            line = f"alpha{letter * 90}".encode()[:250].ljust(250, b".")
            log = line + secret.encode() + b"." * gap + b"beta" + b"." * 900 + b"\n"
            held = Held(lambda start, stop, log=log: log[start:stop], len(log))
            search = log_finding._Search(held, folded_words("alpha beta"))
            on, back = search.on_from(0)[0], search.back_from(len(log))[0]
            assert on == back, (size, gap)
            assert (on is not None) == (len(line + secret.encode()) + gap + 4 <= 256 + 64), gap


@pytest.mark.usefixtures("in_parts")
@pytest.mark.parametrize("before", range(3))
def test_a_stretch_begins_with_a_whole_letter(s, running_job, before):
    """A letter of three bytes stands over where a stretch would end."""
    log = ("." * before + "ộ" * log_finding.LONG + "\n").encode()
    write(running_job, log)
    hits = list(each(s, running_job.run_id, "ộ"))
    assert [hit["at"] for hit in hits] == [0, *(hit["end"] for hit in hits[:-1])]
    assert len(hits) > 2
    for hit in hits:
        log[hit["at"] : hit["end"]].decode("utf-8")  # it raises when one is cut


def test_a_letter_that_what_is_read_beyond_a_stretch_ends_in_is_found_in_the_next(monkeypatch):
    """Both are scrubbed as one text, in which no letter may be cut in two."""
    monkeypatch.setattr(log_finding, "LONG", 64)
    monkeypatch.setattr(log_finding, "REST", 40)
    for shift in range(3):
        line = "ộ" + "." * 61 + "." * (39 - shift) + "ộ" + "." * 100 + "\n"
        data = line.encode()
        held = Held(lambda a, z, d=data: d[a:z], len(data))
        hit, _ = log_finding._Search(held, folded_words("ộ")).back_from(len(data))
        assert hit is not None and hit.start == 64, shift


def test_a_line_of_10_mb_is_looked_through_quickly(s, running_job):
    write(running_job, b"a b=c " * 1_700_000 + b"needle\n")
    began = time.perf_counter()
    (hit,) = each(s, running_job.run_id, "needle")
    assert time.perf_counter() - began < 10.0
    assert hit["line"] == 1 and "needle" in shown_at(s, running_job.run_id, hit)


def test_a_log_of_200_mb_is_looked_through_in_parts_that_can_be_stopped(s, running_job):
    line = b"2026-12-22 10:00:00 loaded one more row of the table\n"
    write(running_job, line * (200_000_000 // len(line)) + b"needle\n")
    longest, asked, at = 0.0, 0, {}
    while True:
        began = time.perf_counter()
        said = look(s, running_job.run_id, "needle", **at)
        longest, asked = max(longest, time.perf_counter() - began), asked + 1
        if said["found"] or said["done"]:
            break
        at = {"after": said["reached"]}
    assert said["found"]["line"] == said["found"]["lines"] == 200_000_000 // len(line) + 1
    assert longest < 3.0, f"one of {asked} answers took {longest:.2f} s"


def test_an_answer_says_how_far_it_got_once_it_looked_through_enough(s, running_job, monkeypatch):
    monkeypatch.setattr(log_finding, "AT_ONCE", 1)
    monkeypatch.setattr(log_finding, "FIRST", 256)
    write(running_job, "needle\n" + "row\n" * 1000 + "needle\n")
    on = look(s, running_job.run_id, "needle", after=7)
    assert (on["found"], on["done"]) == (None, False) and 7 < on["reached"] < 600
    back = look(s, running_job.run_id, "needle", before=on["size"] - 7)
    assert (back["found"], back["done"]) == (None, False)
    assert on["size"] - 600 < back["reached"] < on["size"] - 7


# -- what is hidden -----------------------------------------------------------------------------


def pieces(secret: str) -> Iterator[str]:
    """What someone would type to feel for a secret: each run of four of its letters."""
    yield secret
    for at in range(0, len(secret) - 3):
        yield secret[at : at + 4]


def test_a_secret_is_not_found_by_its_letters_only_that_there_was_one(s, running_job):
    """The worker scrubs its log before it is written; what still looks like a secret is hidden
    from a search as it is from a reader."""
    write(running_job, f'PGPASSWORD={MARKER}\n"postgres://bob:{MARKER}@db/x", next\n')
    for piece in pieces(MARKER):
        assert lines_with(s, running_job.run_id, piece) == [], piece
    assert lines_with(s, running_job.run_id, 'string>",') == [2]
    assert lines_with(s, running_job.run_id, "pgpassword") == [1]
    assert lines_with(s, running_job.run_id, "redacted") == [1]
    assert lines_with(s, running_job.run_id, "PGPASSWORD=<red") == [1]


@pytest.mark.parametrize("connection", CONNECTIONS)
def test_no_shape_of_a_secret_is_found(s, running_job, connection):
    write(running_job, f"cannot reach {connection}\nnext\n")
    for text in (LEAK, LEAK[2:7], f"reach {LEAK}"):
        assert lines_with(s, running_job.run_id, text) == [], text


@pytest.mark.usefixtures("in_parts")
def test_a_secret_that_begins_just_before_a_part_does_not_show_by_its_pieces(s, running_job):
    """Wherever a part ends: in the secret, right before it, or in what names it."""
    unit = log_finding.LONG
    for shift in range(-24, 6, 3):
        lead = b"." * (unit * 2 + shift - 1) + b" "
        secret = f"PGPASSWORD={MARKER}".encode()
        write(running_job, lead + secret + b" " + b"." * (unit * 3) + b"\nend\n")
        for piece in ("hunter", "marker", "secret", "2-ma"):
            assert lines_with(s, running_job.run_id, piece) == [], (shift, piece)
        inside = len(lead) + len("PGPASSWORD=hunter")
        said = look(s, running_job.run_id, "marker", after=inside)
        assert said["found"] is None, shift


@pytest.mark.usefixtures("in_parts")
def test_a_long_secret_does_not_show_by_its_pieces_wherever_a_part_ends(s, running_job):
    """What tells that it is one, its `@`, stands far behind the stretch that it begins in."""
    unit = log_finding.LONG
    size = min(3 * log_finding.REST, 2000)  # a scrubber knows none that is much longer
    secret = "".join(random.Random(1).choices(string.ascii_letters, k=size))
    for shift in (-unit, -200, -20, -4, 0, 3):
        lead = "." * (unit * 2 + shift - 1) + " "
        write(running_job, f"{lead}postgres://bob:{secret}@db/x {'.' * unit * 2}\n")
        for piece in (secret[:4], secret[10:16], secret[-4:]):
            assert lines_with(s, running_job.run_id, piece) == [], (shift, piece)


@pytest.mark.usefixtures("in_parts")
def test_no_answer_tells_one_secret_from_another(s, running_job):
    """Neither what is found, nor how far the look got: for the letters of the one and the other,
    in two logs that differ in nothing else."""
    one, other = "Qz7Kp2mV9xRbW4tY", "Lw3Nd8sJ5cGh1fUe"
    lines = "".join(f"row {i} of PGPASSWORD=SECRET ok\n" for i in range(300))
    said = []
    for secret in (one, other):
        write(running_job, lines.replace("SECRET", secret))
        found = []
        for text in (*pieces(one), *pieces(other), "ok nowhere", "password ok"):
            for way in ({"after": 0}, {"before": 1 << 40}, {"after": 3000}):
                found.append((text, way, look(s, running_job.run_id, text, **way)))
        said.append(found)
    assert said[0] == said[1]


def test_little_is_scrubbed_for_a_word_that_stands_in_a_secret(monkeypatch):
    """So that the time of an answer tells next to nothing of one: 8 KB on both sides of it."""
    scrubbed = []

    class Counted(Scrubber):
        def scrub_parts(self, text, cuts):
            scrubbed.append(len(text))
            return super().scrub_parts(text, cuts)

    monkeypatch.setattr(log_finding, "Scrubber", Counted)
    line = "2026-12-22 INFO loaded a row of sales.orders\n"
    log = line * 20_000 + f"PGPASSWORD={MARKER}\n" + line * 20_000
    assert searched(log.encode(), MARKER[:8]) == []
    assert len(scrubbed) == 1 and scrubbed[0] < 20_000
    # nor for a word that each line has: the first one is the hit
    data = (line * 20_000).encode()
    search = log_finding._Search(Held(lambda a, z: data[a:z], len(data)), ("loaded",))
    for look in (lambda: search.on_from(0), lambda: search.back_from(len(data))):
        scrubbed.clear()
        assert look()[0] is not None
        assert len(scrubbed) == 1 and scrubbed[0] < 40_000


@pytest.mark.usefixtures("in_parts")
@pytest.mark.parametrize("seed", range(5))
def test_what_is_found_is_shown_there_and_no_piece_of_a_secret_is(seed):
    """As a page shows it: the part of the log that begins at the hit has the words in its first
    line, wherever secrets stand, and however long the lines are."""
    rnd = random.Random(seed)
    plain = ["orders", "row", "PGPASSWORD", "of", "x" * 90, "raw/a.csv", "đơn"]
    secret = f"PGPASSWORD={MARKER}"
    log = "".join(
        " ".join(rnd.choices([*plain, secret, CONNECTIONS[3]], k=rnd.randrange(1, 9)))
        + rnd.choice("\n\n\r ")
        for _ in range(40)
    )
    data = f"{log}\n".encode()
    held = Held(lambda start, stop: data[start:stop], len(data), growing=True)
    for text in ("orders row", "redacted", "pgpassword=<redacted>", "don csv", "orders redacted"):
        search, at = log_finding._Search(held, folded_words(text)), 0
        hits = 0
        while at < search.end:
            hit, at = search.on_from(at)
            if hit is not None:
                hits += 1
                part = part_of(held, LogParams(run_id="", after=hit.start), 128 * 1024)
                first = re.split(r"[\r\n]", part.text, maxsplit=1)[0]
                assert holds_words(first, folded_words(text)), (text, hit)
        assert hits
    for piece in ("hunter", "marker", "r2-m", LEAK[1:6]):
        assert searched(data, piece) == [], piece


def test_a_search_is_no_run_and_its_words_are_kept_nowhere(home, s, running_job):
    write(running_job, LOG)
    before = ok(s.read("runs.list", all=True))["runs"]
    assert look(s, running_job.run_id, f"{MARKER} row")["found"] is None
    # neither as the console asks, nor as a call of a module or a notebook, which are recorded
    for text in (f"{MARKER} row", "row"):
        ok(s.dispatch("runs.log_find", run_id=running_job.run_id, text=text))
    after = ok(s.read("runs.list", all=True))["runs"]
    assert [r["run_id"] for r in after] == [r["run_id"] for r in before]
    assert MARKER.encode() not in catalog_bytes(home)


def test_the_search_is_for_modules_and_the_console_and_no_command():
    (found,) = (one for one in operations() if one.name == "runs.log_find")
    assert found.hidden
    assert "log_find" not in command_groups(operations())["runs"]


def test_a_jobs_log_is_closed_after_each_look(s, running_job, monkeypatch):
    """An open file cannot be deleted on Windows, and the job's folder is once it ended."""
    opened = []

    def noted(folder: str) -> Any:
        opened.append(open_log(folder))
        return opened[-1]

    monkeypatch.setattr(logs, "open_log", noted)
    write(running_job, LOG)
    look(s, running_job.run_id, "row")
    ok(s.read("runs.log", run_id=running_job.run_id, limit=10))
    assert len(opened) == 2 and all(log.closed for log in opened)


# -- a kept log ---------------------------------------------------------------------------------


def test_a_kept_log_is_looked_through_to_its_last_line_ended_or_not(home, s):
    said = s.dispatch("probe.ok")
    history = RunHistory(TenantContext.at(home, "acme"), RunsConfig())
    history.cancelled(said.run_id, "KeyboardInterrupt", log=RunLog("one\ntwo\nthree two", 17, 0))
    assert lines_with(s, said.run_id, "two") == [2, 3]
    found = look(s, said.run_id, "three")
    assert (found["found"]["line"], found["found"]["lines"], found["live"]) == (3, 3, False)


def test_a_run_without_a_log_has_nothing_to_find(s):
    top = s.dispatch("probe.parent")
    said = look(s, top.run_id, "parent")
    assert said["found"]["line"] == 1
    quiet = s.dispatch("probe.ok")
    said = look(s, quiet.run_id, "parent")
    assert (said["found"], said["done"], said["size"]) == (None, True, 0)


def test_a_run_that_is_not_there_is_refused(s):
    assert err(s.read("runs.log_find", run_id="0" * 26, text="x")).code == "RUN_NOT_FOUND"
