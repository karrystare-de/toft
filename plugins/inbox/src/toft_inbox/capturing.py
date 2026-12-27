"""`inbox.capture` (`toft capture`): one step that keeps what the owner thought of, without asking
where it belongs.

It is made as what it is, by the module that owns that: a note, an idea or a link is a document, a
task is a task, a file is a library file, and each waits in the Inbox (`unsorted`) by the same row
that lists it, so none is ever there without that. A line for the log goes into today's daily log
and waits nowhere. So a call that is killed leaves the capture or nothing, and what stops inside
one of those modules is its doctor's to find.

**Nothing is refused for what it is called**: a title is its first line, cut when that is too long,
with a number after it when another document has it. What is refused is what those modules refuse of
the owner's words: a password in a title, a level that is archived. Then nothing is made.

**The same capture can be sent again**: a page that got no answer can't know whether it was made. It
gives each a word of its own (`once`), and the same word finds the first (`Capturing.before`)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any

from toft.contracts import Issue
from toft.core.descriptions import refuse_secret
from toft.core.errors import HandlerError
from toft.dispatch import Outcome, Request
from toft_inbox.base import DOCUMENT, FILE, RUN, InboxHandler, InboxRead, Record, Report
from toft_inbox.catalog import InboxCatalog
from toft_inbox.params import CaptureFileParams, CaptureParams, DetailsParams, ReadParams, invalid
from toft_inbox.words import Titled, is_address, lone_address, titled, without_scheme

NOTHING = "there is nothing to capture"
SAY = 'Say it in double quotes: toft capture "Call Anna about the lock"'


@dataclass
class Made:
    """What a capture became: what the report says of it, what to tell, and the step that undoes it
    (None: nothing new was made)."""

    report: Report
    step: Report | None
    warnings: list[Issue] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.report["id"])


class Reading(InboxHandler):
    """What reads a typed text the way it is captured."""

    def line(
        self, kind: str, says: Titled, keep: Sequence[str], read_on: str | None = None
    ) -> Report:
        """What the first line says, as `work.read_line` has it. A day and a priority are a task's:
        in any other they stay in the title, and are `left`."""
        leave = () if kind == "task" else ("day", "priority")
        asked = {"line": says.title, "keep": list(keep), "leave": list(leave), "read_on": read_on}
        line = self.context.read("work.read_line", **asked).report
        return dict(line) | ({"title": self.link(line["title"])} if kind == "link" else {})

    def link(self, line: str) -> str:
        """The title of a link: what is said beside its address, or the address."""
        if not is_address(line):
            raise invalid(
                "a link begins with http:// or https://",
                "Type the whole address, or leave --kind out: then it is a note.",
            )
        address, _, more = line.partition(" ")
        refuse_secret(address, "text")
        says = titled(more.strip() or without_scheme(address))
        return line if says is None else says.title


class ReadText(Reading, InboxRead):
    """Read a text that is being typed, as `toft capture` does (screens only).

    It says its title, and the day, the priority and the tags at the end of its first line."""

    name = "inbox.read"
    params_cls = ReadParams
    hidden = True

    def on_handle(self, request: Request[ReadParams]) -> Outcome:
        p = request.params
        self.unsaid(p.text)
        says = titled(p.text)
        if says is None:
            return Outcome(report={"title": "", "read": [], "left": [], "read_on": None})
        line = self.line(p.kind, says, p.keep, p.read_on)
        return Outcome(report={name: line[name] for name in ("title", "read", "left", "read_on")})


class Capturing(Reading):
    """Base of what captures one thing."""

    safety_tier = "S1"
    history_keys = ("id", "kind", "day", "at", "added", "already")

    def before(self, p: DetailsParams, called: str) -> Outcome | None:
        """The capture that a call with the same `once` made: this one is that call, sent again by
        a program that got no answer. It is `called` this when it is gone by now."""
        if p.once is None or (its := InboxCatalog.existing(self.tenant)) is None:
            return None
        with its as catalog:
            made = catalog.made_by(p.once)
        if made is None:
            return None
        found = self.context.read("artifacts.find", ids=[made["id"]], level="all").report
        name = next((one["name"] for one in found["artifacts"]), called)
        report = {**made, "name": name, "already": True, "level": self.tenant.name}
        return Outcome(report=report, artifacts=(made["id"],))

    def finish(self, request: Request[Any], made: Made, about: str | None) -> Outcome:
        record, report = Record(self.context, request), made.report
        if (word := request.params.once) is not None:
            told = {name: report[name] for name in ("id", *self.history_keys) if name in report}
            with InboxCatalog.for_tenant(self.tenant) as catalog:
                catalog.remember(word, told)
        if made.step is not None:
            record.did(made.id, **made.step)
        if about:
            made.warnings += self.relate(record, made, about)
        if record.steps:
            record.end()
            report["added"] = True  # also when only the link of a file that was there is new
        report = {**report, "level": self.tenant.name} | record.undo
        return Outcome(report=report, warnings=tuple(made.warnings), artifacts=(made.id,))

    def relate(self, record: Record, made: Made, about: str) -> list[Issue]:
        """Link it to what it is about. It is captured already, so what fails is a warning."""
        try:
            target = self.target(about)
            linked = self.context.dispatch(
                "artifacts.relink",
                add=[{"source": made.id, "type": "related_to", "target": target}],
            ).report
        except HandlerError as exc:
            why = f"it is captured, but not linked to what it is about: {exc.message}"
            hint = f"Link it: toft artifacts link {made.id} related_to TARGET"
            return [Issue("NOT_LINKED", why, hint, exc.category)]
        made.report["about"] = target
        # what goes to the trash keeps its links; a task that is none any more must have none
        kept = made.step is not None and made.step["did"] == "made"
        if linked["added"] and not kept:
            record.did(made.id, did="filed", added=[one["id"] for one in linked["added"]])
        return []

    def target(self, about: str) -> str:
        """What a link is made to: a run by its whole id, which only run history has."""
        if not about.startswith(RUN):
            return about
        run = self.context.read("runs.show", run_id=about.removeprefix(RUN)).report
        return RUN + str(run["run_id"])

    def file(self, operation: str, p: DetailsParams, text: str | None, **given: Any) -> Made:
        value = given.pop("value", None)
        done = self.context.dispatch(
            operation, value=value, title=p.title, description=text or None, confirm=p.confirm,
            unsorted=True, **given,
        )  # fmt: skip
        said = done.report
        report = {
            "id": said["id"], "name": said["title"], "kind": "file", "bytes": said["bytes"],
            "added": said["added"],
        }  # fmt: skip
        step = {"did": "made", "type": FILE, "id": said["id"]} if said["added"] else None
        return Made(report, step, list(done.warnings))


class Capture(Capturing):
    """Keep a thought, a task, an idea, a link or a file in the Inbox, to be sorted later.

    A web address alone is a link, any other text a note; --kind says otherwise. A day, !high and
    #tags are read at the end of a task's line. --kind log adds a line to today's log instead."""

    name = "inbox.capture"
    params_cls = CaptureParams

    def on_handle(self, request: Request[CaptureParams]) -> Outcome:
        p = request.params
        text = p.text or ""
        self.unsaid(text, p.title)
        kind = p.kind or self.kind_of(p, text)
        if (p.file is not None) != (kind == "file"):
            raise invalid(
                "a file is captured with --file, and with no other --kind",
                "Pass its path: toft capture --file notes.pdf",
            )
        if p.file is not None:
            if (before := self.before(p, p.title or PurePath(p.file.given).name)) is not None:
                return before
            made = self.file("docs.library_add", p, text.strip(), file=p.file)
            return self.finish(request, made, p.about)
        says = titled(text)
        if says is None:
            raise invalid(NOTHING, SAY)
        if (before := self.before(p, says.title)) is not None:
            return before
        if kind == "log":
            if p.about:
                raise invalid("a line of the log is linked to nothing", "Leave `about` out.")
            return self.finish(request, self.log(text), None)
        made = self.task(p, says) if kind == "task" else self.document(p, kind, says, text)
        return self.finish(request, made, p.about)

    @staticmethod
    def kind_of(p: CaptureParams, text: str) -> str:
        if p.file is not None:
            return "file"
        return "note" if lone_address(text) is None else "link"

    def task(self, p: CaptureParams, says: Titled) -> Made:
        done = self.context.dispatch(
            "work.add", line=says.title, keep=p.keep, read_on=p.read_on,
            description=says.rest or None, unsorted=True,
        )  # fmt: skip
        said = done.report
        report = {
            "id": said["id"], "name": said["title"], "kind": "task", "due": said["due"],
            "priority": said["priority"], "tags": said["tags"],
        }  # fmt: skip
        step = {"did": "task", "id": said["id"], "run": done.run_id}
        return Made(report, step, list(done.warnings))

    def document(self, p: CaptureParams, kind: str, says: Titled, text: str) -> Made:
        """A note or an idea: its line is its title, but for the tags at its end. A link keeps its
        address in the text as it was typed; nothing is fetched from there."""
        line = self.line(kind, says, p.keep)
        rest = text.strip() if kind == "link" else says.rest
        done = self.context.dispatch(
            "docs.new", title=line["title"], text=rest, tags=line["tags"] or None,
            kind="reference" if kind == "link" else kind, unsorted=True, numbered=True,
        )  # fmt: skip
        said = done.report
        report = {"id": said["id"], "name": said["title"], "kind": kind, "tags": line["tags"]}
        step = {"did": "made", "type": DOCUMENT, "id": said["id"]}
        return Made(report, step, list(done.warnings))

    def log(self, text: str) -> Made:
        done = self.context.dispatch("docs.daily_line", text=text)
        said = done.report
        report = {
            "id": said["id"], "name": said["title"], "kind": "log", "day": said["day"],
            "at": said["at"],
        }  # fmt: skip
        return Made(report, {"did": "log", "run": done.run_id}, list(done.warnings))


class CaptureFile(Capturing):
    """Keep a file that a page sends, a picture that was pasted say, under the name it gives."""

    name = "inbox.capture_file"
    params_cls = CaptureFileParams
    hidden = True
    value_required = "Pass the file's bytes as the value, or what they are read from with `bytes`."

    def on_handle(self, request: Request[CaptureFileParams]) -> Outcome:
        p = request.params
        text = (p.text or "").strip()
        self.unsaid(text, p.title, p.name)
        if (before := self.before(p, p.title or p.name)) is not None:
            return before
        made = self.file(
            "docs.library_put", p, text, name=p.name, bytes=p.bytes, value=request.value
        )
        return self.finish(request, made, p.about)


HANDLERS = (Capture, CaptureFile, ReadText)
