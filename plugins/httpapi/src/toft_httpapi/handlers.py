"""The httpapi operations (light: a transport is imported in the job alone).

`fetch_*` reads an API's JSON answer as rows, a page at a time; with `format` the answer is a
file, and the call is a shortcut (`toft.dispatch.shortcuts`): a child `httpapi.download` into
the call's own temp scope, then a child `files.fetch_*`. `download` writes a file an API gives
into a scope. `probe` is what `toft vault test NAME` reaches.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.shell import word
from toft.dispatch import (
    Delivery,
    FetchHandler,
    Handler,
    HandlerContext,
    Outcome,
    RemoteFile,
    Request,
    connector_schema_handler,
)
from toft.dispatch.fetch import Ask, Asking
from toft.dispatch.files import planned_dir, planned_name, safe_name
from toft.dispatch.jsonrows import JsonRows, Limits, Record
from toft.dispatch.profiles import level_from, level_of
from toft_httpapi import errors
from toft_httpapi.client import Body, Call, HttpClient
from toft_httpapi.configs import HttpApiConfig, Paginate
from toft_httpapi.engines import RESOLVE, Profile, job_profile, open_client, planned_profile
from toft_httpapi.names import disposition_name
from toft_httpapi.paging import Page, Pages, page_query
from toft_httpapi.params import DownloadParams, ProbeParams, SourceParams
from toft_httpapi.templates import LOOKUP_GET, Filled, fill
from toft_httpapi.transport import Answer

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch import Planner

MODULE_NAME = "httpapi"
DOWNLOAD = "httpapi.download"
LIMITS = Limits(columns=4_096)  # how wide an answer's records may be
MAX_CELLS = 50_000_000  # of one page: records of few keys each, no two alike, fill it with nothing
_FROM_SOURCE = re.compile(r"\{(?:name|stem|ext)\}")


class Probe(Handler):
    """Test a profile: send one GET to its base_url and say what the API answers.

    `toft vault test NAME` runs it for a profile on http. A 401 or a 403 is ACCESS_DENIED; any
    other answer says the API was reached. One that is no success (an API with nothing at its
    base_url gives a 404) does not prove the login, and warns LOGIN_NOT_TESTED. No redirect is
    followed."""

    name = "httpapi.probe"
    module = MODULE_NAME
    params_cls = ProbeParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("platform", "ok", "server", "login", "status")

    @classmethod
    def plan(cls, params: ProbeParams, planner: Planner) -> None:
        planned_profile(params.profile, planner)

    def on_handle(self, request: Request) -> Outcome:
        profile = job_profile(request.params.profile, self.context)
        client = open_client(profile, self.context)
        settings = profile.settings
        status = client.reach(Call(method="GET", target=client.target("")), "its base_url")
        if status in (401, 403):
            raise errors.status_refused(
                profile.name, "its base_url", status, login=settings.logs_in
            )
        warnings = list(client.warnings)
        if settings.logs_in and not 200 <= status < 300:
            warnings.append(
                Issue(
                    "LOGIN_NOT_TESTED",
                    f"profile {profile.name!r}: the API was reached, and answered its base_url "
                    f"with {errors.status_text(status)}, which says nothing of the login",
                    f"Test it with a path of the API's own: toft httpapi fetch-one "
                    f"{word(profile.name)} /PATH",
                )
            )
        report = {
            "platform": "http",
            "ok": True,
            "server": settings.site.netloc,
            "tls": settings.site.scheme == "https",
            "login": settings.login,
            "status": status,
        }
        return Outcome(report=report, warnings=tuple(warnings))


class HttpFetch(FetchHandler):
    """Fetch an API's JSON answer as rows, or with `format` the file it answers with.

    The path is added to the profile's base_url, and {{name}} in path, params and body is filled
    from `binds` as a value, {{lookup:NAME}} from a lookup. `json={"records": "data.items"}` names
    the list of records, and `paginate` how the next page is asked for, one page at a time as
    rows are read. The rows carry the profile's classification."""

    module = MODULE_NAME
    source_cls = SourceParams

    def __init__(self) -> None:
        super().__init__()
        self._warnings: list[Issue] = []
        self._pages: Pages | None = None
        self._client: HttpClient | None = None
        self._profile: Profile | None = None

    @classmethod
    def plan(cls, params: SourceParams, planner: Planner) -> None:
        profile = planned_profile(params.profile, planner)
        params.check_options("json")
        params.json_options()
        _planned_request(params, planner, profile, params.paging())

    @classmethod
    def remote_file(cls, params: SourceParams) -> RemoteFile | None:
        if params.format is None:
            return None
        if params.paginate is not None:
            raise errors.invalid(
                "`paginate` is given with `format`, and a file is one answer",
                "Remove `paginate`, or read JSON pages: leave out `format`.",
            )
        source = {
            name: getattr(params, name)
            for name in ("profile", "path", "method", "params", "body", "binds", "repeat_post")
        }
        # a file under its format's name: the server's own is known only once it answers
        name = f"response.{params.format}"
        return RemoteFile(download=DOWNLOAD, source=source, name=name, options=params)

    def batches(self, params: SourceParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self._warnings, self._pages = [], None
        profile = self._profile = job_profile(params.profile, context)
        config = self.context.config
        assert isinstance(config, HttpApiConfig)
        options = params.json_options()
        client = self._client = open_client(profile, context)
        paging = params.paging()
        filled = page_query(fill(params, Asking(context)), paging, profile.config)
        rows = JsonRows(options, self._warn, [_label(profile)], limits=LIMITS, name_keys=False)
        call = Call(
            method=params.method,
            target=client.target(filled.path, filled.query),
            body=filled.body,
            repeat=params.method == "GET" or params.repeat_post,
        )
        self._pages = Pages(client, call, filled, paging, rows, config)
        one_page = self.op == "fetch_one"
        first = self.first_rows(params)
        wanted = options.sample_rows if first is None else min(options.sample_rows, first)
        yield from _shaped(self._pages, rows, params, wanted, config.fetch_size, one_page=one_page)

    def _warn(self, issue: Issue) -> None:
        if len(self._warnings) < 100:  # a server's thousand odd columns are no thousand warnings
            self._warnings.append(issue)

    def source_report(self) -> Mapping[str, Any]:
        if self._pages is None or self._profile is None:
            return {}
        return {
            "profile": self._profile.name,
            "server": self._profile.settings.site.netloc,
            "pages": self._pages.read,
            "bytes": self._pages.bytes,
        }

    def source_warnings(self) -> tuple[Issue, ...]:
        more = () if self._pages is None else tuple(self._pages.warnings)
        clear = () if self._client is None else self._client.warnings
        return (*clear, *self._warnings, *more)

    def source_classification(self, params: Params) -> Classification | None:
        return None if self._profile is None else self._profile.level

    @classmethod
    def planned_classification(cls, params: Any, ask: Ask) -> Classification | None:
        return level_of(ask(RESOLVE, name=params.profile))

    @classmethod
    def classification_origin(cls, params: Any, ask: Ask) -> str | None:
        return level_from(params.profile)

    def source_label(self, params: Any) -> str:
        return f"the answer of profile {params.profile!r}"


def _shaped(
    pages: Pages, rows: JsonRows, p: SourceParams, wanted: int, size: int, *, one_page: bool
) -> Iterator[pa.RecordBatch]:
    """The pages' records as batches, `size` rows at most in each and none across two pages.
    The types come from the records of the first pages, as many pages as hold `wanted`
    records: no page is asked for that the call's first rows do not need."""
    import pyarrow as pa

    coming = iter(pages)
    if one_page:
        coming = itertools.islice(coming, 1)
    head: list[Page] = []
    have = 0
    for page in coming:
        head.append(page)
        have += len(page.values)
        if have >= wanted:
            break
    sample: list[Record] = []
    for page in head:  # only what is read for the types: a page may hold millions
        sample += page.records(0, rows.options.sample_rows - len(sample))
    schema = rows.infer(sample)
    columns = _columns(p, schema.names)
    given = False
    try:
        for page in itertools.chain(head, coming):
            if len(page.values) * len(schema.names) > MAX_CELLS:
                raise errors.outside(
                    "JSON_TOO_WIDE",
                    f"the records of page {page.number} have {len(schema.names):_} columns between "
                    f"them, which makes more than {MAX_CELLS:_} cells",
                    "Read each record as text in one column: json={'flatten': 'none'}.",
                )
            for start in range(0, len(page.values), size):
                batch = rows.batch(page.records(start, start + size), schema)
                yield batch if columns is None else batch.select(columns)
                given = True
    except HandlerError as exc:
        if exc.code == "SCHEMA_DRIFT":
            exc.hint = (
                f"The types came from the first {len(sample):_} records. Set the column's own "
                "with json={'types': {...}} ('string' reads anything), read more records first "
                "(json={'sample_rows': ...}; for a cursor, a larger size too), or read each record "
                "as text: json={'flatten': 'none'}."
            )
        raise
    if not given:
        empty = pa.RecordBatch.from_pylist([], schema=schema)
        yield empty if columns is None else empty.select(columns)


def _columns(p: SourceParams, names: list[str]) -> list[str] | None:
    """The columns asked for, each one of the answer's; an answer of no records has none."""
    if p.columns is None:
        return None
    if not names:
        return []
    for name in p.columns:
        if name not in names:
            raise errors.invalid(
                f"the answer has no column `{name}`",
                f"Its records have {len(names)} columns, nested keys joined with dots "
                "(customer.name): see them with toft httpapi fetch-one.",
                "COLUMN_NOT_FOUND",
            )
    return list(p.columns)


class Download(Handler):
    """Write the file an API answers with into a scope.

    The request is made as a fetch's is. The file is named by the API (Content-Disposition), or
    by the path's last part, made safe; `to_name` names it instead. It is read in pieces into the
    call's temp scope and moved into place by storage, which checks the scope's classification
    and `if_exists`; `dry_run` sends nothing."""

    name = DOWNLOAD
    module = MODULE_NAME
    params_cls = DownloadParams
    safety_tier = "S1"
    runs_in = "runtime"
    history_keys = ("profile", "bytes", "dry_run")

    @classmethod
    def plan(cls, params: DownloadParams, planner: Planner) -> None:
        dry_run = params.dry_run or planner.call_dry_run
        profile = planned_profile(params.profile, planner, dry_run=dry_run)
        _planned_request(params, planner, profile, None)
        planner.download_targets(
            params,
            classification=profile.level,
            # a name the caller fixed is known now, so a file already there is refused now
            sources=("file",) if _own_name(params) else (),
            level_from=level_from(params.profile),
        )

    def on_handle(self, request: Request) -> Outcome:
        p: DownloadParams = request.params
        if p.dry_run:  # main tested the request, the scope and the folder: nothing is sent
            would = {
                "to_scope": p.to_scope,
                "to_dir": planned_dir(p, request),
                "to_name": planned_name(p, request, "file") if _own_name(p) else None,
            }
            return Outcome(report={"profile": p.profile, "dry_run": True, "would_write": [would]})
        config = self.context.config
        assert isinstance(config, HttpApiConfig)
        profile = job_profile(p.profile, self.context)
        filled = fill(p, Asking(self.context))
        client = open_client(profile, self.context)
        delivery = Delivery(self.context, request, classification=profile.level)
        staged = delivery.staging()

        def read(answer: Answer, body: Body) -> tuple[str, int]:
            name = _name_of(p, answer, filled)
            planned_name(p, request, name)  # INVALID_NAME before the file is read
            with staged.open("wb") as sink:
                for piece in body.chunks():
                    sink.write(piece)
            return name, body.size

        name, size = client.exchange(
            Call(
                method=p.method,
                target=client.target(filled.path, filled.query),
                body=filled.body,
                accept="*/*",
                repeat=p.method == "GET" or p.repeat_post,
            ),
            read,
            place="the file",
            limit=config.max_download_bytes,
            limit_name="max_download_bytes",
            seconds=None,
        )
        delivery.put(staged, name)
        return Outcome(
            report={"profile": p.profile, "bytes": size, "dry_run": False},
            warnings=client.warnings,
            metrics={"bytes": size},
            classification=profile.level,
        )


def _own_name(p: DownloadParams) -> bool:
    """Whether `to_name` alone names the file, whatever the server calls it."""
    return p.to_name is not None and _FROM_SOURCE.search(p.to_name) is None


def _name_of(p: DownloadParams, answer: Answer, filled: Filled) -> str:
    """What the file is called at its source, made safe."""
    given = disposition_name(answer.header("Content-Disposition"))
    if _own_name(p):  # the source's name is only told, so one that is no name stops nothing
        try:
            return safe_name(given or filled.last_segment)
        except HandlerError:
            return "file"
    try:
        return safe_name(given or filled.last_segment)
    except HandlerError as exc:
        exc.hint = f"Name the file yourself: to_name='orders.csv'. {exc.hint}"
        raise


def _planned_request(
    params: Any, planner: Planner, profile: Profile, paging: Paginate | None
) -> None:
    """Refuse while planning whatever the job's request would be refused for, and plan the
    lookups it refers to."""

    def ask(operation: str, /, **asked: Any) -> Mapping[str, Any]:
        if operation == LOOKUP_GET and not planner.has_operation(LOOKUP_GET):
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "NEEDS_LOOKUPS",
                "the request refers to a lookup, and no installed plugin keeps lookups",
                "Main installs the lookups plugin with its `main` extra (uv sync --extra main), "
                "or give the value as a bind: {{name}} and binds={'name': ...}.",
            )
        return planner.ask(operation, **asked)

    if params.method == "GET" and params.body is not None:
        raise errors.invalid(
            "`body` is given, and a GET has none", "Send it with method='POST', or give params."
        )
    if params.method == "GET" and params.repeat_post:
        raise errors.invalid(
            "`repeat_post` is given, and the method is GET",
            "Remove it: a GET is always safe to send again.",
        )
    filled = page_query(fill(params, ask), paging, profile.config)
    settings = profile.settings
    if settings.login == "api_key_query" and any(
        n == settings.login_param for n, _ in filled.query
    ):
        raise errors.invalid(
            "params gives the parameter the profile sends its key as",
            "Leave it out: the profile's secret is sent as that parameter with every request.",
        )


def _label(profile: Profile) -> str:
    return f"the answer of profile {profile.name!r}"


HANDLERS: tuple[type[Handler], ...] = (
    Probe,
    Download,
    *HttpFetch.verbs(),
    connector_schema_handler(MODULE_NAME),
)
