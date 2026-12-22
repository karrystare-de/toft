"""An Exchange server as a test plays it: Exchange Web Services over TLS on 127.0.0.1 and a free
port, behind a real NTLM login (pyspnego's own acceptor). It answers from a `World`, a page at a
time, in the elements Microsoft's documentation shows. It knows only operations that read:
anything else is answered with a fault, and stays in `asked`."""

from __future__ import annotations

import base64
import ssl
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

import spnego

from .world import MAILBOX, File, Mail, World, an_id

DOMAIN, USER = "CORP", "ann"
S = "http://schemas.xmlsoap.org/soap/envelope/"
T = "http://schemas.microsoft.com/exchange/services/2006/types"
M = "http://schemas.microsoft.com/exchange/services/2006/messages"
E = "http://schemas.microsoft.com/exchange/services/2006/errors"
_KINDS = {"file": "FileAttachment", "item": "ItemAttachment", "reference": "ReferenceAttachment"}
type Reply = Callable[[Any], None]


class ExchangeServer:
    """`asked` are the operations that were signed in for, `gave` what the server itself answered
    each with, `logins` how many NTLM logins were tried. `on(operation, *replies)` answers it
    another way, the last reply again and again; None is what the server would answer anyway.
    `now` is the clock of a job that reaches it, which stands still unless a reply moves it."""

    def __init__(self) -> None:
        self.world, self.page, self.port, self.now = World(), 1000, 0, 0.0
        self.asked: list[str] = []
        self.gave: list[tuple[str, bytes]] = []
        self.logins = 0
        self.hosts: set[str] = set()
        self._replies: dict[str, list[Reply | None]] = {}

    def on(self, operation: str, *replies: Reply | None) -> None:
        self._replies[operation] = list(replies)

    def answer(self, handler: Any, body: bytes) -> None:
        self.hosts.add(handler.headers["Host"])
        (asked,) = ElementTree.fromstring(body).find(f"{{{S}}}Body")  # type: ignore[misc]
        operation = asked.tag.rpartition("}")[2]
        self.asked.append(operation)
        replies = self._replies.get(operation, [])
        reply = replies.pop(0) if len(replies) > 1 else replies[0] if replies else None
        if reply is None:
            act = getattr(self, f"_{operation}", None)
            body = soap(act(asked) if act else fault("ErrorInvalidRequest"))
            self.gave.append((operation, body))
            reply = send(body)
        reply(handler)

    # -- the operations ------------------------------------------------------------------------

    def _GetFolder(self, asked: Any) -> str:
        path = self._folder(asked)
        inside = "" if path is None else f"<m:Folders>{_folder(path)}</m:Folders>"
        return message("GetFolder", inside, "" if path is not None else "ErrorFolderNotFound")

    def _FindFolder(self, asked: Any) -> str:
        path = self._folder(asked)
        if path is None:
            return message("FindFolder", "", "ErrorFolderNotFound")
        found = [_folder(p) for p in self.world.inside(path)]
        return message("FindFolder", self._paged(asked, "Folder", "Folders", found))

    def _FindItem(self, asked: Any) -> str:
        path = self._folder(asked)
        if path is None:
            return message("FindItem", "", "ErrorFolderNotFound")
        order = asked.find(f"{{{M}}}SortOrder/{{{T}}}FieldOrder")
        assert order.get("Order") == "Descending"
        held = [m for m in self.world.folders[path] if _wanted(asked, m)]
        held.sort(key=lambda m: m.at, reverse=True)
        page = self._paged(asked, "Item", "Items", [_mail(m) for m in held])
        self.world.page_read()
        return message("FindItem", page)

    def _GetItem(self, asked: Any) -> str:
        mail = self.world.mail(asked.find(f".//{{{T}}}ItemId").get("Id"))
        if mail is None:
            return message("GetItem", "", "ErrorItemNotFound")
        held = "".join(_file(mail, n, f) for n, f in enumerate(mail.files))
        inside = f"<t:Attachments>{held}</t:Attachments>" if held else ""
        return message(
            "GetItem", f"<m:Items><t:Message>{_item_id(mail)}{inside}</t:Message></m:Items>"
        )

    def _GetAttachment(self, asked: Any) -> str:
        key = asked.find(f".//{{{T}}}AttachmentId").get("Id")
        for mail in self.world.mails():
            if (file := self.world.file(mail, key)) is not None:
                return content(file.data, key)
        return message("GetAttachment", "", "ErrorItemNotFound")

    def _folder(self, asked: Any) -> tuple[str, ...] | None:
        """The folder a request is about; None for one that is not there."""
        known = asked.find(f".//{{{T}}}DistinguishedFolderId")
        if known is None:
            return self.world.path_of(asked.find(f".//{{{T}}}FolderId").get("Id"))
        if known.findtext(f"{{{T}}}Mailbox/{{{T}}}EmailAddress") != MAILBOX:
            return None
        return () if known.get("Id") == "msgfolderroot" else self.world.path_of(known.get("Id"))

    def _paged(self, asked: Any, view: str, name: str, records: list[str]) -> str:
        page = asked.find(f"{{{M}}}IndexedPage{view}View")
        start = int(page.get("Offset"))
        end = min(start + min(self.page, int(page.get("MaxEntriesReturned"))), len(records))
        last = end >= len(records)
        more = "" if last else f' IndexedPagingOffset="{end}"'
        return (
            f'<m:RootFolder TotalItemsInView="{len(records)}"{more} '
            f'IncludesLastItemInRange="{str(last).lower()}">'
            f"<t:{name}>{''.join(records[start:end])}</t:{name}></m:RootFolder>"
        )


# -- answers ---------------------------------------------------------------------------------------


def soap(body: str) -> bytes:
    version = '<t:ServerVersionInfo MajorVersion="15" MinorVersion="2" MajorBuildNumber="1118" '
    return (
        f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="{S}" xmlns:t="{T}" '
        f'xmlns:m="{M}"><s:Header>{version}MinorBuildNumber="7" Version="V2017_07_11"/>'
        f"</s:Header><s:Body>{body}</s:Body></s:Envelope>"
    ).encode()


def message(operation: str, inside: str, code: str = "") -> str:
    kind = "Error" if code else "Success"
    said = "<m:MessageText>said-by-exchange</m:MessageText>" if code else ""
    return (
        f"<m:{operation}Response><m:ResponseMessages><m:{operation}ResponseMessage "
        f'ResponseClass="{kind}">{said}<m:ResponseCode>{code or "NoError"}</m:ResponseCode>'
        f"{inside}</m:{operation}ResponseMessage></m:ResponseMessages></m:{operation}Response>"
    )


def content(data: bytes, key: str = "A") -> str:
    return message(
        "GetAttachment",
        f'<m:Attachments><t:FileAttachment><t:AttachmentId Id="{key}"/><t:Name>x</t:Name>'
        f"<t:Content>{base64.b64encode(data).decode()}</t:Content></t:FileAttachment>"
        "</m:Attachments>",
    )


def fault(code: str) -> str:
    return (
        f"<s:Fault><faultcode>x</faultcode><faultstring>said-by-exchange</faultstring><detail>"
        f'<e:ResponseCode xmlns:e="{E}">{code}</e:ResponseCode></detail></s:Fault>'
    )


def send(body: bytes, status: int = 200, **headers: str) -> Reply:
    def reply(handler: Any) -> None:
        handler.send_response(status)
        named = {k.replace("_", "-"): v for k, v in headers.items()}
        for name, value in {"content-length": str(len(body)), **named}.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(body)

    return reply


def cut(body: bytes, share: float = 1.0) -> Reply:
    """The first `share` of `body`, and then the connection is gone: the server says no length,
    so only what came tells that there was more."""

    def reply(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Connection", "close")
        handler.end_headers()
        handler.wfile.write(body[: int(len(body) * share)])

    return reply


def refused(operation: str, code: str) -> Reply:
    return send(soap(message(operation, "", code)))


def _item_id(mail: Mail) -> str:
    return f'<t:ItemId Id="{mail.id}" ChangeKey="CQ"/>'


def _folder(path: tuple[str, ...]) -> str:
    return (
        f'<t:Folder><t:FolderId Id="{an_id("folder", *path)}" ChangeKey="AQ"/>'
        f"<t:DisplayName>{escape(path[-1])}</t:DisplayName></t:Folder>"
    )


def _mail(mail: Mail) -> str:
    name, address = mail.sender
    subject = "" if mail.subject is None else f"<t:Subject>{escape(mail.subject)}</t:Subject>"
    return (
        f"<t:Message>{_item_id(mail)}{subject}<t:DateTimeReceived>{mail.received}"
        f"</t:DateTimeReceived><t:HasAttachments>{str(mail.has_attachments).lower()}"
        f"</t:HasAttachments><t:From><t:Mailbox><t:Name>{escape(name)}</t:Name>"
        f"<t:EmailAddress>{escape(address)}</t:EmailAddress></t:Mailbox></t:From></t:Message>"
    )


def _file(mail: Mail, at: int, file: File) -> str:
    kind = _KINDS.get(file.kind, "HologramAttachment")
    name = "" if file.name is None else f"<t:Name>{escape(file.name)}</t:Name>"
    return (
        f"<t:{kind}><t:AttachmentId Id={quoteattr(an_id('file', str(mail.number), str(at)))}/>"
        f"{name}<t:ContentType>{file.type}</t:ContentType><t:Size>{len(file.data) + 180}</t:Size>"
        f"<t:IsInline>{str(file.inline).lower()}</t:IsInline></t:{kind}>"
    )


def _wanted(asked: Any, mail: Mail) -> bool:
    """Whether a message passes the request's restriction."""
    for test in asked.iter():
        kind = test.tag.rpartition("}")[2]
        if not kind.startswith("Is"):
            continue
        value = test.find(f".//{{{T}}}Constant").get("Value")
        if test.find(f"{{{T}}}FieldURI").get("FieldURI") == "item:HasAttachments":
            passes = mail.has_attachments is (value in ("1", "true"))
        elif kind == "IsGreaterThanOrEqualTo":
            passes = mail.at.replace(microsecond=0) >= datetime.fromisoformat(value)
        else:
            assert kind == "IsLessThan"
            passes = mail.at < datetime.fromisoformat(value)
        if not passes:
            return False
    return True


# -- the server itself -----------------------------------------------------------------------------


@contextmanager
def exchange_server(context: ssl.SSLContext) -> Iterator[ExchangeServer]:
    """One running. NTLM_USER_FILE names the file with who may sign in."""
    exchange = ExchangeServer()

    class Handler(BaseHTTPRequestHandler):  # one for each connection, which NTLM signs in
        protocol_version = "HTTP/1.1"
        login: Any = None

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if not self._signed_in() and not self._signs_in():
                return
            assert self.path == "/EWS/Exchange.asmx"
            exchange.answer(self, body)

        def _signed_in(self) -> bool:
            return self.login is not None and self.login.complete

        def _signs_in(self) -> bool:
            kind, _, token = self.headers.get("Authorization", "").partition(" ")
            if kind != "NTLM":
                self._refuse("NTLM")
                return False
            if self.login is None:
                exchange.logins += 1
                use = spnego.NegotiateOptions.use_ntlm
                self.login = spnego.server(protocol="ntlm", options=use)
            try:
                answer = self.login.step(base64.b64decode(token))
            except spnego.exceptions.SpnegoError:
                self.login = None
                self._refuse("NTLM")
                return False
            if self.login.complete:
                return True
            self._refuse(f"NTLM {base64.b64encode(answer).decode()}")
            return False

        def _refuse(self, how: str) -> None:
            send(b"said-by-exchange", 401, www_authenticate=how)(self)

        def log_message(self, *args: object) -> None:
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True  # a connection kept open ends with the test

        def finish_request(self, request: Any, client_address: Any) -> None:
            # the handshake is each connection's own thread's: a client that breaks it off
            # does not stop the server
            super().finish_request(context.wrap_socket(request, server_side=True), client_address)

        def handle_error(self, request: Any, client_address: Any) -> None:
            pass  # a client that hangs up is what some of these tests are for

    server = Server(("127.0.0.1", 0), Handler)
    exchange.port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield exchange
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
