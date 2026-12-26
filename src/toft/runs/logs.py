"""`runs.log`: what a run wrote to stderr. A run that ended has its log kept in the catalog,
redacted and cut to its end; a running job's is read live, from the `worker.log` its worker
writes in the job's temp scope, scrubbed by the worker before it was written. That of a call which
this very process runs in main (the console's own) is read live too, from its memory
(`toft.dispatch.runlog`).

Either is read whole or a part at a time (`--after`, `--before`, `--limit`), by where a part
starts and ends in bytes, so a reader follows a log as it grows and goes back through a long
one, however long: a part reads no more than it shows, and `MAX_SPAN` before and after it. So a
secret that the first scrub missed, and that one part begins and the next one ends, is known in
both: its mark stands in the one, and the other has nothing of it. What was not written yet nobody
can tell: a part that ends in a line that is still being written shows it as it is, and the next
one leaves out the rest of a secret begun there. A part holds whole lines, unless one line is
longer than the part."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from toft.core.errors import HandlerError
from toft.core.redact import MAX_SPAN, Scrubber
from toft.core.sizes import human_size
from toft.dispatch import HandlerContext
from toft.dispatch.jobs import JobReport, open_log
from toft.dispatch.runlog import Capture, running
from toft.runs.catalog import (
    INTERRUPTED,
    MIB,
    RUNNING,
    LogRow,
    RunCatalog,
    RunRow,
    RunsConfig,
    log_cutoff,
    status_of,
)
from toft.runs.reading import Read, Report, RunParams, find, invalid, running_job

type Reader = Callable[[int, int], bytes]  # the log's bytes from one position to another

# what is said of a job whose worker is gone while its run has no end yet
ENDED = "it has ended, and a session has yet to collect it"
NOTHING_YET = "it is still running, and has written nothing yet"


@dataclass(frozen=True, kw_only=True)
class LogParams(RunParams):
    after: int | None = field(
        default=None,
        metadata={"help": "Only what was written after this byte: the `end` of the last part."},
    )
    before: int | None = field(
        default=None,
        metadata={"help": "Only what was written before this byte: the `start` of a later part."},
    )
    limit: int | None = field(
        default=None,
        metadata={"help": "At most this many bytes, in whole lines (default: all that is kept)."},
    )

    @property
    def parted(self) -> bool:
        return (self.after, self.before, self.limit) != (None, None, None)


@dataclass(frozen=True)
class Held:
    """What there is of a log, to read by bytes. `growing`: more may be written, so a last line
    that has no end yet waits for it. `first`: where what is still held of it begins."""

    read: Reader
    size: int
    first: int = 0
    growing: bool = False


@dataclass(frozen=True)
class Part:
    """A part of a log: its text, where it starts and ends, and how long the log is now."""

    text: str
    start: int
    end: int
    size: int

    def report(self) -> Report:
        return {"start": self.start, "end": self.end, "size": self.size, "log": self.text}


def refuse_no_part(p: LogParams) -> None:
    """INVALID_PARAMS for bounds that name no part of a log."""
    for name, value, least in (
        ("after", p.after, 0),
        ("before", p.before, 0),
        ("limit", p.limit, 1),
    ):
        if value is not None and value < least:
            raise invalid(
                f"`{name}` is below {least}",
                "Pass a part's own `start` or `end`, and a limit of 1 or more, e.g. --limit 65536.",
            )
    if p.after is not None and p.before is not None:
        raise invalid(
            "`after` and `before` are both given",
            "Pass one of them: --after goes on from a part, --before goes back from one.",
        )


def part_of(held: Held, p: LogParams, most: int) -> Part:
    """The part of a log that `p` asks for, at most `most` bytes of it: after a position, before
    one, or its end."""
    size, first, most = held.size, held.first, p.limit or most
    if p.after is not None:
        start = min(max(p.after, first), size)
        stop = min(start + most, size)
    else:
        stop = size if p.before is None else min(max(p.before, first), size)
        start = max(first, stop - most)
    context = max(first, start - MAX_SPAN)
    raw = held.read(context, min(stop + MAX_SPAN, size))
    lead, piece = raw[: start - context], raw[start - context : stop - context]
    if p.after is None and start > first and not lead.endswith(b"\n"):
        skipped = _to_line_start(piece)
        lead, piece, start = lead + piece[:skipped], piece[skipped:], start + skipped
    if p.before is None and (held.growing or stop < size):
        piece = piece[: _to_line_end(piece, full=stop < size or len(piece) >= most)]
    end = start + len(piece)
    texts = [text.decode("utf-8", errors="replace") for text in (lead, piece, raw[end - context :])]
    begins = len(texts[0])
    (text,) = Scrubber().scrub_parts("".join(texts), (begins, begins + len(texts[1])))
    return Part(text, start, end, size)


def _to_line_start(piece: bytes) -> int:
    """How much of `piece`, which starts inside a line, to leave out: the rest of that line,
    or of the character it starts in when the piece holds no other line."""
    for end in (b"\n", b"\r"):
        at = piece.find(end) + 1
        if 0 < at < len(piece):
            return at
    return next((i for i, byte in enumerate(piece[:4]) if byte & 0xC0 != 0x80), 0)


def _to_line_end(piece: bytes, *, full: bool) -> int:
    """How much of `piece` ends with a line (a progress bar ends its with `\\r`). With no line
    end in it: nothing, as the line is still being written, or, of a `full` part, all but a
    character cut in two at its end."""
    if at := piece.rfind(b"\n") + 1:
        return at
    if at := piece.rfind(b"\r", 0, max(0, len(piece) - 1)) + 1:  # one at the end may be \\r\\n's
        return at
    if not full:
        return 0
    for back in range(1, min(4, len(piece)) + 1):
        byte = piece[-back]
        if byte & 0xC0 == 0x80:
            continue  # inside a character: its first byte is further back
        wide = 1 if byte < 0x80 else 2 if byte < 0xE0 else 3 if byte < 0xF0 else 4
        return len(piece) - back if wide > back and len(piece) > back else len(piece)
    return len(piece)


def _kept(cat: RunCatalog, row: RunRow, config: RunsConfig) -> LogRow | None:
    """The log that was kept of a run when it ended, until it is pruned."""
    cutoff = log_cutoff(datetime.now(UTC), config.keep_log_days)
    return cat.one(
        "SELECT * FROM logs WHERE run_id = ? AND kept_at >= ?", (row.id, cutoff), row=LogRow
    )


def _of_kept(kept: LogRow) -> Held:
    text = kept.text.encode("utf-8", errors="replace")
    return Held(lambda start, stop: text[start:stop], len(text))


def _of_capture(capture: Capture) -> Held:
    """What a call that this process runs has written so far."""
    first, data = capture.live()

    def read(start: int, stop: int) -> bytes:
        return data[start - first : stop - first]

    return Held(read, first + len(data), first, growing=True)


@contextmanager
def _of_job(job: JobReport) -> Iterator[Held | None]:
    """What a job has written so far; None when it is about to start, or just ended."""
    try:
        log = open_log(job.temp_folder)
    except (OSError, HandlerError):
        yield None
        return

    def read(start: int, stop: int) -> bytes:
        log.seek(start)
        return log.read(stop - start)

    with log:
        yield Held(read, log.seek(0, 2), growing=True)


@contextmanager
def held_log(context: HandlerContext, cat: RunCatalog, row: RunRow) -> Iterator[Held | None]:
    """What there is of a run's log now, as `runs.log` reads it; None when there is none."""
    config: RunsConfig = context.config  # type: ignore[assignment]
    if (kept := _kept(cat, row, config)) is not None:
        yield _of_kept(kept)
    elif row.status != RUNNING:
        yield None
    elif (job := running_job(context, row)) is not None:
        with _of_job(job) as held:
            yield held
    else:
        here = running(row.id)
        yield None if here is None else _of_capture(here)


class Log(Read):
    """Print what a run wrote to stderr: its log, redacted, the end kept."""

    name = "runs.log"
    params_cls = LogParams

    def run(self, cat: RunCatalog | None, p: LogParams) -> Report:
        refuse_no_part(p)
        row = find(cat, p.run_id, elsewhere=self.elsewhere)
        assert cat is not None  # find raised RUN_NOT_FOUND without one
        config: RunsConfig = self.context.config  # type: ignore[assignment]
        report: Report = {"run_id": row.id, "operation": row.operation}
        if p.parted:  # who follows it by parts asks again while it is live
            report["live"] = False
        if (kept := _kept(cat, row, config)) is not None:
            report |= {"written": kept.written, "cut": kept.cut}
            if kept.cut:
                report["note"] = (
                    f"the first {human_size(kept.cut)} were cut: a log keeps the end of what a "
                    f"call wrote, at most {human_size(config.max_log_bytes)} "
                    "(RunsConfig.max_log_bytes)"
                )
            if not p.parted:
                return {**report, "log": kept.text}
            held = _of_kept(kept)
            return {**report, **part_of(held, p, held.size).report()}
        job = running_job(self.context, row) if row.status == RUNNING else None
        if job is not None:
            live = self._live(job, p, config.max_log_bytes or MIB)
            if "note" in live and status_of(row) == INTERRUPTED:  # its worker is gone
                live["note"] = ENDED if live["log"] is None else f"{ENDED}: this is what it wrote"
            return {**report, "live": True, **live}
        here = running(row.id) if row.status == RUNNING else None
        if here is not None:
            live = self._here(here, p, config.max_log_bytes or MIB)
            return {**report, "live": True, **live}
        if row.parent_run_id and row.log_written is None:
            report["kept_in"] = _top_level(cat, row.id)
        return {**report, "log": None, "note": self._none(cat, row, config)}

    @staticmethod
    def _here(capture: Capture, p: LogParams, most: int) -> Report:
        """The same of a call that this process runs. `first`: where what it still holds of a long
        log begins."""
        held = _of_capture(capture)
        if not held.size:
            return {"log": None, "note": NOTHING_YET}
        first = {"first": held.first} if held.first else {}
        report = {**part_of(held, p, most).report(), **first}
        if p.parted:
            return report
        return {**report, "note": "it is still running: this is what it wrote so far"}

    @staticmethod
    def _live(job: JobReport, p: LogParams, most: int) -> Report:
        """What the job has written so far; no more of its end than is kept of a log when no
        part of it is asked for."""
        with _of_job(job) as held:
            if held is None:
                return {"log": None, "note": NOTHING_YET}
            part = part_of(held, p, most)
        if p.parted:
            return part.report()
        return {**part.report(), "note": "it is still running: this is what it wrote so far"}

    def _none(self, cat: RunCatalog, row: RunRow, config: RunsConfig) -> str:
        """Why a run has no log to show."""
        written = row.log_written
        if written:
            return (
                f"its log was pruned: logs are kept {config.keep_log_days} days "
                f"(RunsConfig.keep_log_days); the run itself stays: toft runs show {row.id}"
            )
        if written == 0:
            return "it wrote nothing to stderr"
        if row.parent_run_id:
            top = _top_level(cat, row.id)
            return (
                "a child run keeps no log of its own: what it wrote is in the log of the "
                f"call it was part of: toft runs log {top}"
            )
        status = status_of(row)
        if status == RUNNING:
            return "it is still running: its log is kept when it ends"
        if status == INTERRUPTED:
            return "its process ended before it finished, so no log was kept"
        if status == "cancelled":
            return (
                "no log was kept for it: what its worker wrote was gone when it was cancelled, "
                "or RunsConfig.max_log_bytes was 0"
            )
        return "no log was kept for it (RunsConfig.max_log_bytes was 0)"


def _top_level(cat: RunCatalog, run_id: str) -> str:
    """The outermost recorded run above `run_id`."""
    found = cat.one(
        "WITH RECURSIVE up(id, parent, depth) AS ("
        " SELECT id, parent_run_id, 0 FROM runs WHERE id = ?"
        " UNION ALL SELECT r.id, r.parent_run_id, up.depth + 1"
        " FROM runs r JOIN up ON r.id = up.parent WHERE up.depth < 20)"
        " SELECT id FROM up ORDER BY depth DESC LIMIT 1",
        (run_id,),
    )
    return str(found["id"]) if found else run_id
