"""What a downloaded file is called (light): the name the server gives in Content-Disposition,
else the last part of the path that was asked for. Both are a source's names, untrusted: the
file is written under a safe one (`toft.dispatch.files.safe_name`)."""

from __future__ import annotations

from email.message import Message
from email.utils import collapse_rfc2231_value

MAX_HEADER = 4096  # a longer header is no name's


def disposition_name(header: str | None) -> str | None:
    """The file name a Content-Disposition header gives (`filename*` before `filename`), or
    None when it gives none that can be read."""
    if not header or len(header) > MAX_HEADER:
        return None
    message = Message()
    try:
        message["Content-Disposition"] = " ".join(_utf8(header).split())
        given = message.get_params([], header="content-disposition")
        names = [value for key, value in given if key.lower() == "filename" and value]
        encoded = [n for n in names if isinstance(n, tuple)]  # filename*=UTF-8''...
        return collapse_rfc2231_value((encoded or names)[0]) if names else None
    except (ValueError, LookupError):
        return None


def _utf8(header: str) -> str:
    """A header's text: its bytes come as Latin-1, and most servers mean UTF-8."""
    try:
        return header.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return header
