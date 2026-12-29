"""The mail operations (light: the driver is imported in the job alone).

`list` says which messages a folder holds; `download` brings their attachments into a scope;
`fetch_*` reads one as rows, a shortcut (`toft.dispatch.shortcuts`): a child `mail.download` into
the call's own temp scope, then a child `files.fetch_*`. `probe` is what `toft vault test NAME`
reaches. All of them only read: nothing in the mailbox is marked read, moved, answered or deleted.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterator, Sequence
from dataclasses import replace
from itertools import islice
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import HandlerError
from toft.core.shell import word
from toft.dispatch import (
    Delivery,
    FetchHandler,
    Handler,
    Outcome,
    RemoteFile,
    Request,
    connector_schema_handler,
)
from toft.dispatch.downloads import Downloading, fixed_name, listed, would_download
from toft.dispatch.fetch import Ask
from toft.dispatch.profiles import RESOLVE, job_profile, level_from, level_of, planned_profile
from toft_mail import errors
from toft_mail.configs import MODULE, OWA, MailConfig
from toft_mail.engines import opened, read_profile
from toft_mail.mailbox import ITS_OWN, Kind, Message, WellKnown, cut, utc_second
from toft_mail.params import (
    AttachmentParams,
    DownloadParams,
    MessageParams,
    ProbeParams,
    SourceParams,
)
from toft_mail.query import label_of, name_to_ask
from toft_mail.search import Found, Gathered, Search, Wanted
from toft_mail.settings import OwaSettings

if TYPE_CHECKING:
    from toft.dispatch import Planner

DOWNLOAD = "mail.download"
SHOWN_MESSAGES = 100  # a list's
# after one of these no other attachment can come: the server or the sign-in is at fault
LAST = (
    "ACCESS_DENIED",
    "AUTH_FAILED",
    "HTTP_TIMEOUT",
    "HTTP_UNREACHABLE",
    "RATE_LIMITED",
    "SIGN_IN_EXPIRED",
    "TLS_FAILED",
)


class Probe(Handler):
    """Test a mailbox's profile: sign in, and open its Inbox.

    `toft vault test NAME` runs it for a profile on owa or ews. No message is listed or read. A
    sign-in that fails says what to do: AUTH_FAILED, SIGN_IN_REQUIRED and SIGN_IN_EXPIRED for the
    profile's secret, ACCESS_DENIED for what the organisation must allow."""

    name = "mail.probe"
    module = MODULE
    params_cls = ProbeParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("platform", "ok", "server", "login")

    @classmethod
    def plan(cls, params: ProbeParams, planner: Planner) -> None:
        planned_profile(params.profile, planner, read_profile)

    def on_handle(self, request: Request) -> Outcome:
        profile = job_profile(request.params.profile, self.context, read_profile)
        with opened(profile, self.context) as box:
            inbox = box.well_known(WellKnown.INBOX)
        settings = profile.settings
        online = isinstance(settings, OwaSettings)
        report = {
            "platform": OWA if online else "ews",
            "ok": True,
            "server": settings.server,
            "login": settings.login if online else "ntlm",
            "mailbox": settings.mailbox,
            "folder": cut(inbox.name),
        }
        return Outcome(report=report)


class List(Handler):
    """List a folder's messages: when each came, who sent it, its subject and attachments.

    The newest come first; `since` and `query` keep some of them. `message` is what `download
    --messages` takes. A report, not data: no message's text and no attachment is read, and none
    is marked read."""

    name = "mail.list"
    module = MODULE
    params_cls = MessageParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("profile", "shown")
    tables = {
        "messages": {
            "message": str,
            "received": str,
            "sender": str,
            "subject": str,
            "attachments": list,
        }
    }

    @classmethod
    def plan(cls, params: MessageParams, planner: Planner) -> None:
        Wanted.of(params)
        planned_profile(params.profile, planner, read_profile)

    def on_handle(self, request: Request) -> Outcome:
        p: MessageParams = request.params
        profile = job_profile(p.profile, self.context, read_profile)
        wanted = Wanted.of(p)
        with opened(profile, self.context, wanted.fewer) as box:
            search = Search(box, profile.name, wanted, _config(self))
            found = list(islice(search.messages(), SHOWN_MESSAGES + 1))
            unknown: list[HandlerError] = []
            rows = [self._row(search, message, unknown) for message in found[:SHOWN_MESSAGES]]
        warnings = list(_unsure(p, search))
        if unknown:
            warnings.append(_not_listed(p, unknown))
        if not found:
            exc = _no_message(p, wanted, search)
            warnings.append(Issue(exc.code, exc.message, exc.hint))
        if len(found) > SHOWN_MESSAGES:
            warnings.append(
                Issue(
                    "LIST_SHORTENED",
                    f"the newest {SHOWN_MESSAGES} messages are shown, and there are more",
                    "Keep the ones you want: --query 'invoice acme'; or --since with a time.",
                )
            )
        report = {
            "profile": p.profile,
            "folder": p.folder,
            "since": None if wanted.since is None else utc_second(wanted.since),
            "shown": len(rows),
            "messages": rows,
        }
        return Outcome(report=report, warnings=tuple(warnings))

    @staticmethod
    def _row(search: Search, message: Message, unknown: list[HandlerError]) -> dict[str, Any]:
        """The message's row. One whose attachments can't be listed is shown with what is known
        of it, and why goes into `unknown`."""
        try:
            held = search.attachments(message)
            told = [
                cut(a.name) if a.kind is Kind.FILE else f"{cut(a.name)} ({a.kind})"
                for a in held
                if not a.picture
            ]
            if pictures := sum(a.picture for a in held):
                told.append(f"({pictures} picture(s) in its text)")
        except HandlerError as exc:
            if exc.code not in ITS_OWN:
                raise
            unknown.append(exc)
            told = ["(not known)"]
        return {
            "message": label_of(message),
            "received": utc_second(message.received),
            "sender": cut(message.sender),
            "subject": cut(message.subject),
            "attachments": told,
        }


class Download(Handler):
    """Download messages' attachments into a scope.

    `messages`, or `since` and `query`, say which messages, and `attachment` which of their
    attachments (a name or a pattern); the pictures in a message's text only when it is given.
    Each file is named as the attachment, made safe, with its message's day and id
    (`invoice_20261204-3fa9c1d2.pdf`), so two messages' `invoice.pdf` are two files; or by
    `to_name` ({name}, {stem}, {ext}, {date}). One that can't be read does not stop the others:
    the call is then partial, and names it. Nothing in the mailbox changes."""

    name = DOWNLOAD
    module = MODULE
    params_cls = DownloadParams
    safety_tier = "S1"
    runs_in = "runtime"
    history_keys = ("profile", "messages", "matched", "bytes", "dry_run")

    @classmethod
    def plan(cls, params: DownloadParams, planner: Planner) -> None:
        Wanted.of(params)
        dry_run = params.dry_run or planner.call_dry_run
        profile = planned_profile(params.profile, planner, read_profile, dry_run=dry_run)
        planner.download_targets(
            params,
            classification=profile.level,
            sources=("file",) if fixed_name(params) else (),
            level_from=level_from(params.profile),
        )

    def on_handle(self, request: Request) -> Outcome:
        p: DownloadParams = request.params
        if p.dry_run:
            return _would_download(request)
        profile = job_profile(p.profile, self.context, read_profile)
        delivery = Delivery(self.context, request, classification=profile.level)
        config, wanted = _config(self), Wanted.of(p)
        done = Downloading(
            delivery,
            profile=profile.name,
            max_files=config.max_files,
            max_bytes=config.max_download_bytes,
            last=LAST,
        )
        with opened(profile, self.context, wanted.fewer) as box:
            search = Search(box, profile.name, wanted, config)
            got = search.gather(p.attachment)
            if not got.files and not got.lost:
                raise _no_attachment(p, wanted, got, search)
            one = _named_alone(got.files[0]) if got.files else ""
            delivery.refuse_many([_told_apart(f) for f in got.files], one)
            done.take(
                got.files,
                lambda f, sink, room: box.read(f.message, f.attachment, sink, room),
                label=lambda f: f.label,
                told=lambda f: f.told,
                own_call=lambda f: _own_call(p, f),
                lost=got.lost,
            )
        report = {"profile": p.profile, "folder": p.folder, "messages": got.messages}
        warnings = (*_unsure(p, search), *_left_out(p, got))
        return done.outcome(report, profile.level, warnings)


class MailFetch(FetchHandler):
    """Read one attachment as rows: CSV, JSON, JSON Lines, Parquet, Excel or XML, by the
    extension in `attachment` or by `format`.

    The attachment is downloaded into the call's own temp scope, read there with the options
    `files.fetch_*` takes, and gone when the fetch is done. More than one match is
    MULTIPLE_FILES, which lists them. The rows carry the profile's classification."""

    module = MODULE
    source_cls = SourceParams

    @classmethod
    def remote_file(cls, params: SourceParams) -> RemoteFile:
        source = {
            "profile": params.profile,
            "folder": params.folder,
            "since": params.since,
            "query": params.query,
            "messages": params.messages,
            "attachment": params.attachment,
        }
        name = params.attachment if params.attachment and params.attachment.strip() else "file"
        return RemoteFile(download=DOWNLOAD, source=source, name=name, options=params)

    @classmethod
    def planned_classification(cls, params: Any, ask: Ask) -> Classification:
        return level_of(ask(RESOLVE, name=params.profile))

    @classmethod
    def classification_origin(cls, params: Any, ask: Ask) -> str:
        return level_from(params.profile)


def _config(handler: Handler) -> MailConfig:
    config = handler.context.config
    assert isinstance(config, MailConfig)
    return config


def _would_download(request: Request) -> Outcome:
    """A dry run: main tested the profile, the scope and the folder, and nothing is asked of
    the server, whose messages are then not known."""
    p: DownloadParams = request.params
    see = "toft mail list " + " ".join(_as_typed(p))
    unknown = Issue(
        "FILES_NOT_KNOWN",
        "which attachments there are is known only to the server, and a dry run asks it nothing",
        f"See them: {see}",
    )
    return replace(would_download(request, [None], "the server"), warnings=(unknown,))


def _as_typed(params: MessageParams) -> Iterator[str]:
    """The profile and which messages, as `toft mail list` takes them."""
    yield word(params.profile)
    for name in ("folder", "since", "query"):
        if (value := getattr(params, name)) is not None:
            yield _option(name, value)


def _option(name: str, value: str) -> str:
    """`--query invoice`; `--query=-x` for a value that would be taken for an option."""
    return f"--{name}{'=' if value.startswith('-') else ' '}{word(value)}"


def _told_apart(found: Found) -> str:
    """An attachment as a call can name it: its name, and its message's subject and label."""
    subject = cut(found.message.subject) or "no subject"
    return f"{cut(found.name)} ({subject}, {label_of(found.message)})"


def _named_alone(found: Found) -> str:
    """The options that mean this attachment and no other, empty for one with no name."""
    asked = name_to_ask(found.name)
    return asked and f"--messages {label_of(found.message)} {_option('attachment', asked)}"


def _own_call(params: DownloadParams, found: Found) -> str:
    """The hint for an attachment whose name no file can have, among others."""
    alone = _named_alone(found)
    if not alone:
        return "It has no name to ask for it by: save it from the message itself, in Outlook."
    ending = re.search(r"\.[A-Za-z0-9]{1,10}$", found.name)
    options = [word(params.profile), _option("folder", params.folder), alone]
    options.append(_option("to-scope", params.to_scope))
    if params.to_dir:
        options.append(_option("to-dir", params.to_dir))
    options.append(f"--to-name attachment{ending[0] if ending else ''}")
    return (
        f"Bring it in a call of its own, under another name: toft mail download {' '.join(options)}"
    )


def _asked(params: MessageParams, wanted: Wanted) -> str:
    """The messages a call asked for, in words."""
    said = f"in `{params.folder}`"
    if wanted.since is not None:
        said += f" since {utc_second(wanted.since)}"
    if wanted.query is not None:
        said += " that the query matches"
    return said


def _no_message(params: MessageParams, wanted: Wanted, search: Search) -> HandlerError:
    tries = [f"{issue.message}. {issue.hint}" for issue in _unsure(params, search)]
    if wanted.query is not None:
        tries.append(
            f"{search.looked:_} message(s) were looked through: `query` is matched in the subject "
            "and the sender only, each word anywhere in them; try fewer words."
        )
    if wanted.since is not None:
        tries.append("Try an earlier --since; a time without a zone is local time.")
    tries.append("Another folder is named by its path: --folder Inbox/Invoices.")
    what = f"with profile {params.profile!r}, there is no message {_asked(params, wanted)}"
    return errors.nothing_matches(what, tries)


def _no_attachment(
    params: AttachmentParams, wanted: Wanted, got: Gathered, search: Search
) -> HandlerError:
    """NOTHING_MATCHES for a download: no message, or none with such an attachment."""
    if not got.found:
        return _no_message(params, wanted, search)
    tries = []
    if params.attachment is not None:
        what = f"has an attachment that is or matches `{cut(params.attachment)}`"
        tries.append(_close_name(params.attachment, got.names))
        tries.append(f"They hold {listed([cut(n) for n in got.names])}." if got.names else "")
    else:
        what = "has a file attached"
    if got.pictures:
        tries.append(f"{got.pictures} picture(s) in their text are left out: --attachment '*'.")
    if got.others:
        tries.append(f"Not files: {listed(got.others)}.")
    tries.append(f"See them: toft mail list {' '.join(_as_typed(params))}.")
    message = f"with profile {params.profile!r}, none of {got.found} message(s) {what}"
    return errors.nothing_matches(message, [t for t in tries if t])


def _close_name(asked: str, names: Sequence[str]) -> str:
    """The name closest to `asked`, in any case, as they are matched."""
    folded = {cut(name).casefold(): cut(name) for name in names}
    near = difflib.get_close_matches(asked.casefold(), folded, n=1)
    return f"Did you mean `{folded[near[0]]}`?" if near else ""


def _unsure(params: MessageParams, search: Search) -> Iterator[Issue]:
    """A warning for the messages the query may match all the same: one that is not whole."""
    if search.unsure:
        yield Issue(
            "MESSAGES_NOT_KNOWN",
            f"with profile {params.profile!r}, the server could not give message(s) "
            f"{listed(search.unsure)} whole: the query does not match what is known of them, and "
            "may match the rest",
            "Run it again. If they stay, see what each is: toft mail list "
            f"{word(params.profile)} --folder {word(params.folder)}, without --query.",
        )


def _not_listed(params: MessageParams, unknown: Sequence[HandlerError]) -> Issue:
    why = [exc.message.removeprefix(f"with profile {params.profile!r}, ") for exc in unknown]
    return Issue(
        "ATTACHMENTS_NOT_KNOWN",
        f"with profile {params.profile!r}, {len(unknown)} message(s) are shown without their "
        f"attachments: {'; '.join(why)}",
        "A message moved or deleted meanwhile is gone when you run it again. Open any other in "
        "Outlook.",
    )


def _left_out(params: AttachmentParams, got: Gathered) -> Iterator[Issue]:
    if got.others:
        yield Issue(
            "ATTACHMENTS_LEFT_OUT",
            f"with profile {params.profile!r}, {got.no_files} attachment(s) are no files: "
            f"{listed(got.others)}",
            "toft downloads files only: open the message in Outlook to save one attached to it, "
            "or to follow a link.",
        )
    if got.pictures:
        yield Issue(
            "PICTURES_LEFT_OUT",
            f"with profile {params.profile!r}, {got.pictures} picture(s) shown in the messages' "
            "text are left out",
            "Bring them too with a pattern: --attachment '*'.",
        )


HANDLERS: tuple[type[Handler], ...] = (
    Probe,
    List,
    Download,
    *MailFetch.verbs(),
    connector_schema_handler(MODULE),
)
