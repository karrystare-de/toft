"""The quoted login block: a URL whose login is typed raw (http://user:p@ss/w0rd@host)
rewritten with the login percent-encoded, as urllib and websockets read it. Typed raw, a
password holding @, / or a space ends the host early, so the request goes to the wrong host
and the error names part of the password. The utilities that pass a URL with a login on to
a library carry it (proxycheck, wsprobe).

A carrier imports quote and unquote from urllib.parse for it.
"""

from __future__ import annotations

from urllib.parse import quote, unquote

from kit_util import url_login

# --- quoted login block: begin (from template/blocks/quoted_login.py; do not edit) ---


def quoted_login(url: str) -> str:
    """``url`` with its user and password percent-encoded; unchanged when it has no login.
    The login runs to the last @ a host follows (kit_util's url_login)."""
    login, bare = url_login(url)
    if not login:
        return url
    scheme, _, rest = bare.partition("://")
    user, colon, password = login.partition(":")
    login = quote(unquote(user), safe="") + (
        ":" + quote(unquote(password), safe="") if colon else ""
    )
    return f"{scheme}://{login}@{rest}"


# --- quoted login block: end ---
