"""Exchange Online as a test plays it: Entra ID's token address and Microsoft Graph, behind a
fake transport (`toft.testing.FakeServer`). It answers from a `World`, a page at a time, as
Graph's documentation says, and only what is asked with a GET: anything else fails the test."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal
from urllib.parse import parse_qs, parse_qsl, unquote

from toft.dispatch.http import Sent
from toft.testing import FakeAnswer, FakeServer, http_answer

from .world import MAILBOX, File, Mail, World, an_id

GRAPH = "https://graph.microsoft.com"
TOKENS = "https://login.microsoftonline.com"
TENANT = "11111111-2222-3333-4444-555555555555"
TOKEN_PATH = f"/{TENANT}/oauth2/v2.0/token"
TOKEN = "eyJ0eXAi.graph-token-91ab.sig"
NEXT_REFRESH = "0.AX-the-next-refresh-token"
_FILTER = re.compile(r"receivedDateTime ge (\S+?Z)(?: and receivedDateTime lt (\S+?Z))?")
_EXPAND = re.compile(r"attachments\(\$select=([\w,]+)\)")


class GraphServer(FakeServer):
    """`world` is the mailbox; `page` how many records a page holds, whatever is asked;
    `granted` the secret a token is given for. `on(path, ...)` answers a path another way,
    and `on(path)` as before. Microsoft documents that one message can bring its attachments
    along, not that a list of them can: `brings` is what this server makes of being asked."""

    def __init__(self, secret: str) -> None:
        super().__init__()
        self.world, self.granted, self.page = World(), secret, 1000
        self.brings: Literal["what is asked", "their bytes too", "an error"] = "what is asked"

    def send(self, request: Sent, timeout_s: float) -> FakeAnswer:
        path = request.target.partition("?")[0]
        if not self._replies.get(path):
            self._replies[path] = [self._answer]
            try:
                return super().send(request, timeout_s)
            finally:
                del self._replies[path]
        return super().send(request, timeout_s)

    # -- what a test asks ---------------------------------------------------------------------

    @property
    def asked(self) -> list[str]:
        """The paths asked of Graph, without its version and the mailbox, and the query."""
        start = f"/v1.0/users/{MAILBOX.replace('@', '%40')}/"
        return [
            unquote(r.target.partition("?")[0].removeprefix(start))
            for r in self.sent
            if r.site.origin == GRAPH
        ]

    def form(self, index: int = 0) -> dict[str, str]:
        """What the token was asked for with, the `index`th time."""
        asked = [r for r in self.sent if r.target == TOKEN_PATH]
        return dict(parse_qsl((asked[index].body or b"").decode()))

    def path(self, *parts: str) -> str:
        """The address of something in the mailbox, for `on`."""
        return "/".join(["/v1.0/users", MAILBOX.replace("@", "%40"), *parts])

    # -- the server --------------------------------------------------------------------------

    def _answer(self, request: Sent) -> FakeAnswer:
        if request.site.origin == TOKENS and request.target == TOKEN_PATH:
            return self._token(request)
        assert request.site.origin == GRAPH, "a request left for another server"
        assert request.method == "GET", "a request could change the mailbox"
        headers = {n.lower(): v for n, v in request.headers}
        assert headers["prefer"] == 'IdType="ImmutableId"'
        if headers.get("authorization") != f"Bearer {TOKEN}":
            return http_answer({"error": {"code": "InvalidAuthenticationToken"}}, 401)
        path, _, query = request.target.partition("?")
        _, _, _, user, *rest = map(unquote, path.split("/"))
        if user != MAILBOX:
            return _missing()
        asked = {k: v[0] for k, v in parse_qs(query).items()}
        match rest:
            case ["mailFolders", *folder]:
                return self._folders(folder, path, asked)
            case ["messages", key, *more]:
                mail = self.world.mail(key)
                return _missing() if mail is None else self._message(mail, more, path, asked)
        raise AssertionError(f"Graph has no {path}")

    def _token(self, request: Sent) -> FakeAnswer:
        assert request.method == "POST"
        form = dict(parse_qsl((request.body or b"").decode()))
        assert form["scope"] == f"{GRAPH}/.default"
        match form["grant_type"]:
            case "client_credentials" if form["client_secret"] == self.granted:
                return http_answer({"access_token": TOKEN, "expires_in": 3599})
            case "refresh_token" if form["refresh_token"] == self.granted:
                return http_answer({"access_token": TOKEN, "refresh_token": NEXT_REFRESH})
            case "refresh_token":
                return refused("invalid_grant")
        return refused("invalid_client", 401)

    def _folders(self, asked: list[str], path: str, query: dict[str, str]) -> FakeAnswer:
        world, at = self.world, ()
        if asked:
            found = world.path_of(asked[0])
            if found is None:
                return _missing()
            at = found
        match asked[1:]:
            case ["messages"]:
                along = self._along(query)
                if along is None:
                    return http_answer({"error": {"code": "ErrorInvalidRequest"}}, 400)
                found = _wanted(world.folders[at], query)
                answer = self._page(path, query, [{**_mail(m, query), **along(m)} for m in found])
                world.page_read()
                return answer
            case [] if asked:
                return http_answer(_folder(at))
            case [] | ["childFolders"]:
                return self._page(path, query, [_folder(p) for p in world.inside(at)])
        raise AssertionError(f"Graph has no {path}")

    def _along(self, query: dict[str, str]) -> Callable[[Mail], dict[str, Any]] | None:
        """What each message of a list brings along; None for a request that is refused."""
        if "$expand" not in query:
            return lambda mail: {}
        if self.brings == "an error":
            return None
        found = _EXPAND.fullmatch(query["$expand"])
        assert found is not None and "contentBytes" not in found[1]
        more = {"contentBytes": "aWQ="} if self.brings == "their bytes too" else {}
        return lambda mail: {
            "attachments": [{**_file(mail, n), **more} for n in range(len(mail.files))]
        }

    def _message(
        self, mail: Mail, asked: list[str], path: str, query: dict[str, str]
    ) -> FakeAnswer:
        match asked:
            case ["attachments"]:
                assert "contentBytes" not in query["$select"], "every attachment would be read"
                return self._page(path, query, [_file(mail, n) for n in range(len(mail.files))])
            case ["attachments", key, "$value"]:
                file = self.world.file(mail, key)
                return _missing() if file is None else http_answer(file.data)
        raise AssertionError(f"Graph has no {path}")

    def _page(self, path: str, query: dict[str, str], records: list[Any]) -> FakeAnswer:
        start = int(query.get("$skiptoken", 0))
        end = start + min(self.page, int(query.get("$top", 10)))
        more = {}
        if end < len(records) or (self.world.endless and path.endswith("/messages")):
            rest = "&".join(f"{k}={v}" for k, v in query.items() if k != "$skiptoken")
            link = f"{GRAPH}{path}?{rest}&$skiptoken={end}".replace(" ", "%20")
            more = {"@odata.nextLink": link}
        return http_answer({"value": records[start:end], **more})


def refused(error: str, status: int = 400) -> FakeAnswer:
    """Entra ID's refusal of a token: OAuth's word for it, and its own words."""
    said = "AADSTS70000: said-by-entra. Trace ID: 1"
    return http_answer({"error": error, "error_description": said}, status)


def _missing() -> FakeAnswer:
    return http_answer({"error": {"code": "ErrorItemNotFound", "message": "said-by-graph"}}, 404)


def _wanted(mails: list[Mail], query: dict[str, str]) -> list[Mail]:
    found = _FILTER.fullmatch(query["$filter"])
    assert found is not None and query["$orderby"] == "receivedDateTime desc"
    since = datetime.fromisoformat(found[1])
    until = datetime.fromisoformat(found[2]) if found[2] else None
    held = [m for m in mails if m.at.replace(microsecond=0) >= since]
    held = [m for m in held if until is None or m.at < until]
    return sorted(held, key=lambda m: m.at, reverse=True)


def _folder(path: tuple[str, ...]) -> dict[str, Any]:
    return {"id": an_id("folder", *path), "displayName": path[-1]}


def _mail(mail: Mail, query: dict[str, str]) -> dict[str, Any]:
    name, address = mail.sender
    given = {
        "id": mail.id,
        "subject": mail.subject,
        "from": {"emailAddress": {"name": name, "address": address}},
        "receivedDateTime": mail.received,
        "hasAttachments": mail.has_attachments,
    }
    return {field: given[field] for field in query["$select"].split(",")}


def _file(mail: Mail, at: int) -> dict[str, Any]:
    file: File = mail.files[at]
    return {
        "@odata.type": f"#microsoft.graph.{file.kind}Attachment",
        "id": an_id("file", str(mail.number), str(at)),
        "name": file.name,
        "size": file.size,
        "contentType": file.type,
        "isInline": file.inline,
    }
