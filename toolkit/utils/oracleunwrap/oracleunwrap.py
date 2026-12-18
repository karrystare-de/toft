"""Oracle PL/SQL unwrap.

Turns PL/SQL that was obfuscated with Oracle's `wrap` utility or `DBMS_DDL.WRAP` (the 10g and
later format) back into readable source, so you can recover your own code when the original
files are lost. It reads `.plb`/`.sql` files or folders, or reads the wrapped objects straight
from `ALL_SOURCE` in a database, and writes one runnable `CREATE OR REPLACE` script per
object. The older 9i format is recognised and reported, not decoded.

Use it only on code you own or are allowed to read: wrapping is how vendors protect theirs.

Run it with::

    uv run oracleunwrap.py pkg_body.plb
    uv run oracleunwrap.py ./wrapped/ --out ./source/
    uv run oracleunwrap.py --db             # objects in UNWRAP_OBJECTS, from ALL_SOURCE
"""

from __future__ import annotations

# --- kit util: begin (generated from toolkit/template/kit_util.py; do not edit) ---
# Shared by every toolkit utility. Edit toolkit/template/kit_util.py, then run
# `uv run python toolkit/template/sync_common.py` to copy it into each script.
import argparse
import contextlib
import dataclasses
import importlib
import json
import math
import os
import re
import ssl
import sys
import tempfile
import threading
import time
import tomllib
import typing
from collections.abc import Callable, Iterator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from inspect import signature
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, unquote, unquote_plus, urlsplit

EXIT_OK, EXIT_FAILED, EXIT_INPUT, EXIT_REFUSED, EXIT_DRIVER = 0, 1, 2, 3, 4
EXIT_INTERRUPTED = 130
# One row of a utility's ERRORS table: code, exit code, what happened, the hint.
ErrorRow = tuple[str, int, str, str]
REPORT_SCHEMA = "kit-utility-report"
REPORT_SCHEMA_VERSION = 1
SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPT_NAME = Path(__file__).stem
DEFAULT_ENV = SCRIPT_DIR / ".env"
MIN_SCRUB_LENGTH = 3  # shorter "secrets" would blank out ordinary letters
MAX_DETAIL = 500  # a library's message is cut to this, after the scrub

_ENV_LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_PLACEHOLDER = re.compile(r"^<[^<>]+>$")
_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")
_SECRET_NAME = re.compile(r"(password|passwd|pwd|secret|token|apikey|accountkey|accesskey|sig)$")
# Headers whose whole value is a credential, whatever their name ends with.
_SECRET_HEADERS = ("authorization", "proxyauthorization", "cookie", "setcookie")
# Schemes before a credential in a header value: "Bearer X" makes X a secret too.
_AUTH_SCHEMES = frozenset(
    {"basic", "bearer", "token", "digest", "negotiate", "ntlm", "apikey", "key", "ssws", "dpop"}
)
# key=value pairs in a connection string or a query string; a query may follow a path
# with no scheme, as in md:shop?motherduck_token=...
_PAIR = re.compile(r"""(?:^|[;\s&?])([A-Za-z][\w.\- ]*?)\s*=\s*('[^']*'|"[^"]*"|[^;\s&]+)""")
# A URL's host[:port], or a list of them (mongodb://h1,h2:27017).
_ONE_HOST = r"(?:\[[0-9A-Fa-f:.]+\]|[\w.-]+)(?::\d+)?"
_HOST = re.compile(rf"{_ONE_HOST}(?:,{_ONE_HOST})*")
_NEXT_URL = re.compile(r",(?=\s*[A-Za-z][\w+.-]*://)")  # the comma before a URL in a list
# What RFC 3986 lets a URL's user and password hold unencoded; @, /, ?, #, a space or a lone %
# must be percent-encoded, or the URL's host ends early.
_USERINFO = re.compile(r"(?:[\w\-.~!$&'()*+,;=:]|%[0-9A-Fa-f]{2})*", re.ASCII)

# (regex searched in "<ExceptionType>: <message>", code, exit code, message, hint)
Rule = tuple[str, str, int, str, str]


class UtilError(Exception):
    """A failure with a code, an exit code and a hint. Never contains a secret. A failure
    found after the work had findings (broken rows, lines rejected) carries them in
    ``result``, so the report still shows them."""

    def __init__(
        self,
        code: str,
        exit_code: int,
        message: str,
        hint: str = "",
        *,
        result: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code
        self.message = message
        self.hint = hint or table_hint(code)  # so process says how to fix it from Python too
        self.result = result


def bad_input(
    code: str, message: str, hint: str = "", *, result: dict[str, Any] | None = None
) -> UtilError:
    """Invalid settings or input: exit 2."""
    return UtilError(code, EXIT_INPUT, message, hint, result=result)


def _unquote(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("#"):
        return ""  # KEY= # comment
    if raw[:1] in ("'", '"'):
        end = raw.find(raw[0], 1)
        if end > 0 and (raw[end + 1 :].strip() == "" or raw[end + 1 :].lstrip().startswith("#")):
            return raw[1:end]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def load_env(path: Path, environ: MutableMapping[str, str], *, required: bool = False) -> None:
    """Read KEY=VALUE lines into ``environ``; real environment variables win."""
    if not path.is_file():
        if required:
            raise bad_input("ENV_NOT_FOUND", f"Settings file {path.name} does not exist.")
        return
    values: dict[str, str] = {}
    for line in read_utf8(path).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ENV_LINE.match(stripped)
        if match:
            values[match.group(1)] = _unquote(match.group(2))
    for key, value in values.items():
        if key not in environ:
            environ[key] = value


def local_path(value: str | None) -> Path | None:
    """Relative paths in .env are relative to this script's folder."""
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else SCRIPT_DIR / path


# Tokens known by their shape, whatever holds them: GitHub's, GitLab's, Slack's, OpenAI's and
# Stripe's keys, Google's, npm's, PyPI's, Hugging Face's and SendGrid's tokens, AWS key ids and
# JWTs. A pattern to build on (anchor it, or put \b before it).
TOKEN_SHAPE = (
    r"(?:gh[pousr]_|github_pat_|glpat-|xox[abposr]-|sk-|sk_live_|rk_live_|AIza|ya29\.|npm_"
    r"|pypi-|hf_|SG\.)[\w.-]{6,}|(?:AKIA|ASIA)[A-Z0-9]{16}"
    r"|eyJ[\w-]{4,}\.eyJ[\w-]{2,}\.[\w-]{8,}"
)


def _decoded(value: str) -> list[str]:
    """A value as typed and as drivers decode it: unquote, or unquote_plus (+ is a space)."""
    return [value, unquote(value), unquote_plus(value)]


def secret_name(name: str) -> bool:
    """Whether a setting, header or parameter of this name carries a secret: names ending in
    password, secret, token, key (api, account, access) or sig, and the credential headers."""
    plain = re.sub(r"[^a-z]", "", name.lower())
    return bool(_SECRET_NAME.search(plain)) or plain in _SECRET_HEADERS


def url_login(url: str) -> tuple[str, str]:
    """A URL's user info and the URL without it; ("", url) when it has none. A password may
    hold @, /, ? or #, so the user info runs to the last @ a host follows, unless the URL
    starts with an ordinary host (an @ in its path or query is no login)."""
    scheme, sep, rest = url.partition("://")
    if not sep:
        return "", url
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    if "@" not in authority and _HOST.fullmatch(authority):
        return "", url
    for at in reversed([m.start() for m in re.finditer("@", rest)]):
        if _HOST.fullmatch(re.split(r"[/?#]", rest[at + 1 :], maxsplit=1)[0]):
            return rest[:at], f"{scheme}://{rest[at + 1 :]}"
    return "", url


def embedded_secrets(value: str) -> list[str]:
    """Credentials inside a URL (user:password@, a token as user info, ?token=) or a key=value
    string (password=..., AccountKey=..., sig=...), so they are scrubbed like any other
    secret. User info with no password (nats://TOKEN@host, or postgresql://postgres@host)
    comes as //TOKEN@, which scrub hides only inside its URL."""
    found: list[str] = []
    if "://" in value:
        for part in _NEXT_URL.split(value):
            login, bare = url_login(part.strip())
            user, colon, password = login.partition(":")
            if password:
                found += _decoded(password)
            elif user and not colon:
                found.append(f"//{user}@")
            with contextlib.suppress(ValueError):
                for name, val in parse_qsl(urlsplit(bare).query):
                    if secret_name(name):
                        found.append(val)
    if "=" in value:
        for name, raw in _PAIR.findall(value):
            if secret_name(name):
                found += _decoded(raw.strip("'\""))
    found = [s for s in found if s and len(s) >= MIN_SCRUB_LENGTH]
    return list(dict.fromkeys(found))


def scrub(text: str, secrets: Sequence[str]) -> str:
    for secret in sorted(secrets, key=len, reverse=True):
        if secret and len(secret) >= MIN_SCRUB_LENGTH:
            # A user alone (//user@, see embedded_secrets) goes only where its URL shows it.
            in_url = secret.startswith("//") and secret.endswith("@")
            # The secret as typed, and as a URL path (%20) or a query string (+) carries it.
            for form in dict.fromkeys((secret, quote(secret, safe=""), quote_plus(secret))):
                text = text.replace(form, "//***@" if in_url and form == secret else "***")
    return text


def clip(text: str, secrets: Sequence[str], limit: int = 200) -> str:
    """The first line of ``text``, scrubbed and then cut to ``limit`` characters. A cut made
    first could leave part of a secret, which the scrub no longer recognises."""
    lines = scrub(text, secrets).strip().splitlines()
    return lines[0][:limit] if lines else ""


def failure_reason(exc: BaseException, secrets: Sequence[str] = ()) -> str:
    """'<Type>: <first line>' of a failure, for a warning or a message; scrubbed, then cut. A
    driver that gives its message as bytes (pymssql) shows the text, not its repr."""
    if any(isinstance(arg, bytes) for arg in exc.args):
        text = " ".join(
            arg.decode("utf-8", "replace") if isinstance(arg, bytes) else str(arg)
            for arg in exc.args
        )
    else:
        text = str(exc)
    return clip(f"{type(exc).__name__}: {text}", secrets)


def header_pairs(
    items: Sequence[str], report: Report, code: str = "BAD_INPUT", setting: str = ""
) -> dict[str, str]:
    """HTTP headers given as 'Name: value', one per item (each --header, or each of
    ``setting``'s values, which the hint names). The value of a header whose name carries a
    secret (see secret_name) is scrubbed, and so is the credential after an auth scheme: an
    error may echo either."""
    headers: dict[str, str] = {}
    for item in items:
        name, sep, value = item.partition(":")
        if not sep or not name.strip():
            where = f" in --header or {setting}" if setting else ""
            raise bad_input(code, f"Cannot read the header {name.strip()[:40]!r}.",
                            f"Write each header as 'Name: value'{where}.")  # fmt: skip
        name, value = name.strip(), value.strip()
        headers[name] = value
        if secret_name(name):
            report.add_secret(value)
            scheme, _, credential = value.partition(" ")
            if scheme.lower() in _AUTH_SCHEMES and credential.strip():
                report.add_secret(credential.strip())
    return headers


def network_hint(*settings: str) -> str:
    """The hint for a connection that cannot get through, naming what to check:
    ``network_hint("DEMO_HOST", "DEMO_PORT")``."""
    names = settings[0] if len(settings) == 1 else f"{', '.join(settings[:-1])} and {settings[-1]}"
    return f"Check {names}, and whether a firewall, proxy or VPN blocks the connection."


def tls_context(
    ca: str | None = None, verify: bool = True, cert: str | None = None, key: str | None = None
) -> ssl.SSLContext:
    """A client TLS context: trust ``ca`` (or the system store), check the server unless
    ``verify`` is off, and present ``cert`` with ``key`` when a client certificate is set."""
    context = ssl.create_default_context(cafile=ca)
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    if cert:
        context.load_cert_chain(cert, key)
    return context


def scrub_value(value: Any, secrets: Sequence[str]) -> Any:
    """``scrub`` through strings, lists, tuples and dicts."""
    if not secrets:
        return value
    if isinstance(value, str):
        return scrub(value, secrets)
    if isinstance(value, (list, tuple)):
        return type(value)(scrub_value(v, secrets) for v in value)
    if isinstance(value, dict):
        return {scrub_value(k, secrets): scrub_value(v, secrets) for k, v in value.items()}
    return value


def _encoded_login(key: str, value: str) -> None:
    """Refuse a URL in setting ``key`` whose user or password is typed raw: a driver would
    take part of the password for the host, and its error would show it. Never shows it."""
    for part in _NEXT_URL.split(value) if "://" in value else ():
        login = url_login(part.strip())[0]
        if login and not _USERINFO.fullmatch(login):
            raise bad_input(
                "BAD_SETTING",
                f"{key} holds a URL whose user or password is not percent-encoded.",
                f"In {key}, write @ as %40, / as %2F, ? as %3F, # as %23, % as %25 and a space "
                "as %20 in the user and password, or give them in the utility's own user and "
                "password settings where it has them.",
            )


class Env:
    """Typed access to settings. Every error exits 2 and names the key, never its value."""

    def __init__(self, environ: Mapping[str, str], secrets: list[str] | None = None) -> None:
        self._environ = environ
        self.secrets: list[str] = secrets if secrets is not None else []

    def _raw(self, key: str) -> str:
        value = (self._environ.get(key) or "").strip()
        if _PLACEHOLDER.match(value):
            raise bad_input(
                "PLACEHOLDER_SETTING",
                f"{key} still has its placeholder value.",
                f"Set {key} in .env.",
            )
        for secret in embedded_secrets(value) if value else ():
            if secret not in self.secrets:
                self.secrets.append(secret)
        _encoded_login(key, value)
        return value

    def get(self, key: str, default: str | None = None) -> str | None:
        return self._raw(key) or default

    def text(self, key: str, default: str = "") -> str:
        return self._raw(key) or default

    def secret(self, key: str) -> str | None:
        """The value, unstripped, and scrubbed from every message from now on."""
        value = self._environ.get(key) or ""
        if _PLACEHOLDER.match(value.strip()):
            raise bad_input("PLACEHOLDER_SETTING", f"{key} still has its placeholder value.")
        if value and value not in self.secrets:
            self.secrets.append(value)
        _encoded_login(key, value)
        return value or None

    def require(self, *keys: str) -> None:
        missing = [key for key in keys if not self._raw(key)]
        if missing:
            names = " and ".join([", ".join(missing[:-1]), missing[-1]] if missing[1:] else missing)
            raise bad_input(
                "MISSING_SETTING",
                f"Missing settings: {', '.join(missing)}.",
                f"Set {names} in .env.",
            )

    def integer(self, key: str, default: int, low: int = 0, high: int = 2**31) -> int:
        raw = self._raw(key)
        if not raw:
            return default
        if not re.fullmatch(r"-?[0-9]+", raw) or not low <= int(raw) <= high:
            raise bad_input("BAD_SETTING", f"{key} must be a whole number from {low} to {high}.")
        return int(raw)

    def seconds(self, key: str, default: float) -> float:
        raw = self._raw(key)
        if not raw:
            return default
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if not math.isfinite(value) or value <= 0:
            raise bad_input("BAD_SETTING", f"{key} must be a number of seconds above 0.")
        return value

    def boolean(self, key: str, default: bool) -> bool:
        raw = self._raw(key).lower()
        if not raw:
            return default
        if raw in _TRUE:
            return True
        if raw in _FALSE:
            return False
        raise bad_input("BAD_SETTING", f"{key} must be 1 or 0 (or true/false, yes/no, on/off).")

    def choice(self, key: str, choices: Sequence[str], default: str) -> str:
        value = (self._raw(key) or default).lower()
        if value not in choices:
            raise bad_input("BAD_SETTING", f"{key} must be one of: {', '.join(choices)}.")
        return value

    def items(self, key: str, default: Sequence[str] = ()) -> list[str]:
        """A comma-separated list; empty items are dropped."""
        raw = self._raw(key)
        if not raw:
            return list(default)
        return [part.strip() for part in raw.split(",") if part.strip()]

    def ports(self, key: str, default: Sequence[int] = ()) -> list[int]:
        """``80, 8080-8082`` -> [80, 8080, 8081, 8082]."""
        raw = self._raw(key)
        return parse_ports(raw, key) if raw else list(default)

    def path(self, key: str, *, must_exist: bool = False) -> Path | None:
        value = local_path(self._raw(key) or None)
        if value is not None and must_exist and not value.exists():
            raise bad_input("FILE_NOT_FOUND", f"{key} points to a path that does not exist.")
        return value


_DURATION = re.compile(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([smhd]?)\s*", re.IGNORECASE)
_DURATION_SCALE = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> float | None:
    """Seconds in a duration like 90, 90s, 30m, 2h or 1d; None when it is not one."""
    match = _DURATION.fullmatch(text)
    if not match:
        return None
    return float(match.group(1)) * _DURATION_SCALE[match.group(2).lower()]


def short_duration(seconds: float) -> str:
    """45s, 3m05s, 2h10m or 1d04h: the two largest units, for messages."""
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d{hours:02d}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m{rest:02d}s" if minutes else f"{rest}s"


def human_size(size: float) -> str:
    """A byte count in B, KB, MB, GB or TB (powers of 1024)."""
    for unit in ("B", "KB", "MB", "GB"):
        if abs(size) < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def open_url(
    request: Any,
    timeout: float,
    context: ssl.SSLContext | None = None,
    handlers: Sequence[Any] = (),
) -> Any:
    """urllib's urlopen under one name, so a test can stand in for the network. ``handlers``
    (a ProxyHandler for one proxy, a redirect handler that follows none) join urllib's own
    for this request."""
    import urllib.request  # most utilities never open a URL: keep it off the start-up path

    if not handlers:
        return urllib.request.urlopen(request, timeout=timeout, context=context)  # noqa: S310
    https = urllib.request.HTTPSHandler(context=context)
    return urllib.request.build_opener(*handlers, https).open(request, timeout=timeout)


def read_url(
    request: Any,
    timeout: float,
    context: ssl.SSLContext | None = None,
    handlers: Sequence[Any] = (),
) -> tuple[int, bytes]:
    """The status and body of any HTTP answer, error statuses included; a network failure
    (no answer at all) raises OSError or ValueError."""
    import urllib.error

    try:
        with open_url(request, timeout, context, handlers) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read()
        finally:
            exc.close()


def read_utf8(path: Path, setting: str = "") -> str:
    """A text file's text, read as UTF-8 with a BOM dropped and every line ending made \n, as
    Path.read_text reads it. A file saved in another encoding stops with NOT_UTF8 (the carrier
    lists it in ERRORS), saying where the first byte that is not UTF-8 is; ``setting`` names
    the carrier's setting for another encoding, if it has one."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        line = data.count(b"\n", 0, exc.start) + 1
        other = f", or name its encoding in {setting}" if setting else ""
        raise bad_input(
            "NOT_UTF8",
            f"{path.name} is not UTF-8: byte 0x{data[exc.start]:02x} on line {line} is not "
            "(a Windows code page such as cp1252 is likely).",
            f"Save it as UTF-8 (in Notepad: Save as, Encoding: UTF-8){other}.",
        ) from None


@contextlib.contextmanager
def write_atomic(target: Path, *, private: bool = False) -> Iterator[Path]:
    """A path to write ``target`` at, beside it: it replaces ``target`` in one move when the
    block ends and is removed when the block fails, so a reader never sees half a file. The
    path does not exist yet (DuckDB's COPY makes its own file); with ``private`` it is an
    empty file only its owner may read, for keys and decrypted files."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=f".{SCRIPT_NAME}-", suffix=target.suffix)
    os.close(fd)
    staging = Path(name)
    if not private:
        staging.unlink()
    try:
        yield staging
        os.replace(staging, target)
    except BaseException:
        with contextlib.suppress(OSError):
            staging.unlink()
        raise


def parse_ports(raw: str, name: str = "ports") -> list[int]:
    ports: list[int] = []
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        if not match:
            raise bad_input("BAD_SETTING", f"{name}: cannot read {part!r} as a port or range.")
        low = int(match.group(1))
        high = int(match.group(2) or low)
        if not 0 < low <= high < 65536 or high - low > 1000:
            raise bad_input(
                "BAD_SETTING", f"{name}: {part} is not a port range from 1 to 65535 (max 1000)."
            )
        ports += [p for p in range(low, high + 1) if p not in ports]
    return ports


def need(module: str) -> Any:
    """Import a dependency, never this script (a script named like its module would import
    itself, because Python puts the script's folder first on sys.path)."""
    loaded = sys.modules.get(module)
    spec = getattr(loaded, "__spec__", None)
    # import_module's own shortcut, without rebuilding sys.path (ms a call). A module another
    # thread is still importing takes the long way, where import_module waits for it.
    if loaded is not None and not getattr(spec, "_initializing", False):
        return loaded
    saved = sys.path[:]
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != SCRIPT_DIR]
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError as exc:
        what = exc.name or module
        raise UtilError(
            "DRIVER_MISSING",
            EXIT_DRIVER,
            f"The {what} package is not installed.",
            f"Run with `uv run {SCRIPT_NAME}.py`, `run.sh` or `run.cmd`, not plain python.",
        ) from None
    except ImportError as exc:  # a native library did not load
        first = (str(exc).splitlines() or [type(exc).__name__])[0]
        raise UtilError(
            "DRIVER_LOAD_FAILED",
            EXIT_DRIVER,
            f"{module} could not load: {first}",
            "On Windows install the Microsoft Visual C++ Redistributable (x64).",
        ) from None
    finally:
        sys.path[:] = saved


@dataclass
class Report:
    """What a utility found. ``say`` prints at once (scrubbed); ``result`` goes to --json."""

    json_mode: bool = False
    quiet: bool = False
    shape: str = "oneshot"
    result: dict[str, Any] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: UtilError | None = None
    secrets: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add_secret(self, value: str | None) -> None:
        if value and value not in self.secrets:
            self.secrets.append(value)

    def say(self, text: str = "") -> None:
        text = scrub(text, self.secrets)
        with self._lock:
            self.lines.append(text)
            if not self.json_mode and not self.quiet:
                print(text, flush=True)

    def warn(self, text: str) -> None:
        self.warnings.append(scrub(text, self.secrets))

    def event(self, kind: str, text: str, **fields: Any) -> None:
        """A server event: one human line, or one JSON line with --json."""
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            if self.json_mode:
                data = {"time": stamp, "event": kind, **fields}
                print(json.dumps(scrub_value(data, self.secrets), default=str), flush=True)
            elif not self.quiet:
                print(scrub(f"{stamp} {kind:<8} {text}", self.secrets), flush=True)


def build_info() -> dict[str, Any]:
    """What `kit bundle` stamped into pyproject.toml ([tool.kit.build]); empty when not bundled."""
    with contextlib.suppress(Exception):
        data = tomllib.loads((SCRIPT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
        return dict(data["tool"]["kit"].get("build", {}))
    return {}


def _dependencies() -> list[str]:
    with contextlib.suppress(Exception):
        data = tomllib.loads((SCRIPT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
        return [
            re.split(r"[\s\[<>=!~;]", dep, maxsplit=1)[0]
            for dep in data.get("project", {}).get("dependencies", [])
        ]
    return []


def self_test(report: Report, check: Callable[[Report], None] | None) -> None:
    """--self-test: every dependency is installed, every module the script needs imports,
    and the utility's own offline check passes. No settings, no network."""
    from importlib import metadata  # noqa: PLC0415 - only here

    report.say(f"python {sys.version.split()[0]} at {sys.executable}")
    for dist in _dependencies():
        try:
            report.say(f"{dist} {metadata.version(dist)}")
        except metadata.PackageNotFoundError:
            raise UtilError(
                "DRIVER_MISSING", EXIT_DRIVER, f"The {dist} package is not installed."
            ) from None
    source = Path(__file__).read_text(encoding="utf-8")
    for module in dict.fromkeys(re.findall(r"""need\(\s*["']([\w.]+)["']\s*\)""", source)):
        need(module)
        report.say(f"import {module}: ok")
    if check is not None:
        check(report)
    report.result["self_test"] = "ok"


def serve(report: Report, duration: float | None, stop: threading.Event | None = None) -> str:
    """Block until Ctrl-C, ``duration`` seconds or ``stop``. Returns why it stopped."""
    stop = stop or threading.Event()
    deadline = time.monotonic() + duration if duration else None
    try:
        while not stop.is_set():
            left = 0.5 if deadline is None else min(0.5, deadline - time.monotonic())
            if left <= 0:
                return "duration"
            stop.wait(left)
        return "stopped"
    except KeyboardInterrupt:
        return "interrupted"


@dataclass
class Ctx:
    env: Env
    args: argparse.Namespace
    report: Report
    environ: MutableMapping[str, str]
    stack: contextlib.ExitStack


def classify_error(exc: BaseException, rules: Sequence[Rule], secrets: Sequence[str]) -> UtilError:
    if isinstance(exc, UtilError):
        return exc
    text = scrub(f"{type(exc).__name__}: {exc}".strip(), secrets)
    first = clip(text, (), MAX_DETAIL) or type(exc).__name__
    for pattern, code, exit_code, message, hint in rules:
        if re.search(pattern, text, re.IGNORECASE):
            return UtilError(code, exit_code, f"{message} ({first})", hint)
    return UtilError("UNEXPECTED", EXIT_FAILED, type(exc).__name__)


def table_hint(code: str) -> str:
    """The hint this script's ERRORS table gives ``code``: the first of its rows that has one.
    A failure raised with no hint gets it, so every code says how to fix it; a raise site that
    knows the cause better gives its own."""
    rows = globals().get("ERRORS", ())
    return next((row[3] for row in rows if row[0] == code and row[3]), "")


def print_json(report: Report, exit_code: int, duration_ms: int) -> None:
    error = report.error
    data = {
        "schema": REPORT_SCHEMA,
        "schema_version": REPORT_SCHEMA_VERSION,
        "tool": SCRIPT_NAME,
        "build": build_info(),
        "kind": "utility",
        "shape": report.shape,
        "ok": error is None,
        "exit_code": exit_code,
        "duration_ms": duration_ms,
        "result": report.result,
        "warnings": report.warnings,
        "error": (
            {"code": error.code, "message": error.message, "hint": error.hint} if error else None
        ),
    }
    indent = None if report.shape == "server" else 2
    print(json.dumps(scrub_value(data, report.secrets), indent=indent, default=str))


def parse_command_line(parser: argparse.ArgumentParser, argv: list[str] | None) -> Any:
    """Let options sit between positionals ("hex -d 41"); REMAINDER needs the plain parser."""
    if any(action.nargs == argparse.REMAINDER for action in parser._actions):
        return parser.parse_args(argv)
    return parser.parse_intermixed_args(argv)


def utf8_streams() -> None:
    """Redirected output on Windows uses the ANSI code page, which cannot hold Vietnamese and
    most other text; switch stdout and stderr to UTF-8, which holds anything."""
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if encoding != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def run(
    description: str,
    work: Callable[[Ctx], None],
    *,
    argv: Sequence[str] | None,
    environ: MutableMapping[str, str] | None,
    shape: str,
    add_arguments: Callable[[argparse.ArgumentParser], None] | None = None,
    self_check: Callable[[Report], None] | None = None,
    rules: Sequence[Rule] = (),
    argument_secrets: bool = True,
) -> int:
    """Parse flags, load .env, run ``work`` and print the report. Returns the exit code.
    Credentials in a URL given as an argument are secrets, like those in .env, unless
    ``argument_secrets`` is off (a utility whose job is to print what it is given)."""
    utf8_streams()
    parser = argparse.ArgumentParser(prog=f"{SCRIPT_NAME}.py", description=description)
    parser.add_argument("--json", action="store_true", help="print JSON on stdout")
    parser.add_argument("--quiet", action="store_true", help="print only the outcome")
    parser.add_argument("--env", type=Path, help="settings file (default: .env next to the script)")
    parser.add_argument(
        "--self-test", action="store_true", help="check the dependencies load (offline)"
    )
    parser.add_argument("--version", action="store_true", help="print the build and exit")
    if shape == "server":
        parser.add_argument(
            "--duration", type=float, metavar="SECONDS", help="stop after this many seconds"
        )
    if add_arguments:
        add_arguments(parser)
    try:
        args = parse_command_line(parser, argv)
    except SystemExit as exc:
        return int(exc.code or 0) and EXIT_INPUT
    if args.version:
        build = build_info()
        stamp = " ".join(f"{k}={v}" for k, v in build.items()) or "not bundled with kit"
        print(f"{SCRIPT_NAME} ({stamp})")
        return EXIT_OK
    merged: MutableMapping[str, str] = dict(os.environ if environ is None else environ)
    report = Report(json_mode=args.json, quiet=args.quiet, shape=shape)
    if argument_secrets:
        for item in sys.argv[1:] if argv is None else argv:
            for secret in embedded_secrets(item) if "://" in item else ():
                report.add_secret(secret)
    env = Env(merged, report.secrets)
    stack = contextlib.ExitStack()
    started = time.monotonic()
    try:
        if args.self_test:
            self_test(report, self_check)
        else:
            load_env(args.env or DEFAULT_ENV, merged, required=args.env is not None)
            work(Ctx(env=env, args=args, report=report, environ=merged, stack=stack))
    except UtilError as exc:
        report.error = exc
    except KeyboardInterrupt:
        report.error = UtilError("INTERRUPTED", EXIT_INTERRUPTED, "Interrupted.")
    except Exception as exc:  # noqa: BLE001 - classified, never a traceback with secrets
        report.error = classify_error(exc, rules, report.secrets)
    finally:
        with contextlib.suppress(Exception, KeyboardInterrupt):
            stack.close()
    report.warnings = [scrub(w, report.secrets) for w in report.warnings]
    if report.error:
        report.error.hint = report.error.hint or table_hint(report.error.code)
        report.error.message = scrub(report.error.message, report.secrets)
        report.error.hint = scrub(report.error.hint, report.secrets)
    exit_code = report.error.exit_code if report.error else EXIT_OK
    if args.json:
        print_json(report, exit_code, int((time.monotonic() - started) * 1000))
    elif args.quiet and report.error is None:
        print(f"ok: {SCRIPT_NAME}")
    for warning in report.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if report.error:
        print(f"error: {report.error.code}: {report.error.message}", file=sys.stderr)
        if report.error.hint:
            print(f"hint: {report.error.hint}", file=sys.stderr)
    return exit_code


# The importable interface. A kit defines Config (its .env settings), Params (what one run is
# given) and process(config, params) -> dict: the work only. It returns the findings (--json's
# result), with "warnings" among them when there are any, and raises UtilError. A process that
# also takes ``progress`` gets a callable for the lines it measures as it goes, which
# run_standalone prints at once; called from Python it gets none, or the caller's own.
# run_standalone is the script around it. Field metadata it reads:
#   both: "secret" (scrubbed everywhere), "placeholder_ok" (a <placeholder> counts as unset:
#     a setting only some inputs need), "range" ((low, high) of a whole number read from
#     .env), "seconds" (a number of seconds above 0).
#   Params: "file" ("input", "output" or "output_dir"), "positional", "flags", "help", "env"
#     (left out, it takes its .env setting; given, even as 0, "" or false, it wins),
#     "choices" (False: a Literal takes any text, and process refuses it in its own words),
#     "command_line" (False: no argument), "by_hand" (a function of the other values that
#     gives the value a run by hand takes when none is given, such as a folder beside the
#     input; its docstring says which).
_AS_TYPED: dict[Path, str] = {}


def setting_key(name: str) -> str:
    """The .env key of a Config field, or of a Params field marked env: <PREFIX>_<FIELD>."""
    return f"{SCRIPT_NAME.upper()}_{name.upper()}"


def argument_name(item: dataclasses.Field[Any]) -> str:
    """How the command line takes a Params field: <name>, or its last flag."""
    if item.metadata.get("positional"):
        return f"<{item.name}>"
    return (item.metadata.get("flags") or (f"--{item.name.replace('_', '-')}",))[-1]


def given_as(params_cls: type, name: str) -> str:
    """A Params field for a hint, by its name and its argument: `out` (--out)."""
    item = next(f for f in dataclasses.fields(params_cls) if f.name == name)
    return f"`{name}` ({argument_name(item)})"


def as_typed(path: Path) -> str:
    """A path as it was typed on the command line (sub/in.csv stays sub/in.csv on Windows),
    else as Python writes it."""
    return _AS_TYPED.get(path, str(path))


def _optional(kind: Any) -> Any:
    """``X`` for ``X | None``, else ``kind`` itself."""
    args = typing.get_args(kind)
    if type(None) in args and typing.get_origin(kind) is not typing.Literal:
        return next(arg for arg in args if arg is not type(None))
    return kind


def _item_type(kind: Any) -> Any:
    """What one value of a field holds: ``X`` for ``tuple[X, ...]``."""
    return typing.get_args(kind)[0] if typing.get_origin(kind) is tuple else kind


def _setting(env: Env, key: str, kind: Any, meta: Mapping[str, Any]) -> Any:
    """A setting that is not empty, read with Env's reader for ``kind``."""
    if typing.get_origin(kind) is tuple:
        one = _item_type(kind)
        return tuple(local_path(part) if one is Path else part for part in env.items(key))
    if typing.get_origin(kind) is typing.Literal:
        return env.choice(key, [str(choice) for choice in typing.get_args(kind)], "")
    if kind is bool:
        return env.boolean(key, False)
    if kind is int:
        return env.integer(key, 0, *meta.get("range", (0, 2**31)))
    if kind is float and meta.get("seconds"):
        return env.seconds(key, 0.0)
    if kind is float:
        try:
            value = float(env.text(key))
        except ValueError:
            value = math.nan
        if not math.isfinite(value):
            raise bad_input("BAD_SETTING", f"{key} must be a number.")
        return value
    return env.path(key) if kind is Path else env.text(key)


def _from_env(item: dataclasses.Field[Any], kind: Any, env: Env) -> Any:
    """A field's .env setting, or None when it is empty. One that cannot be read says how to
    fix that key."""
    key, meta = setting_key(item.name), item.metadata
    try:
        raw = env.secret(key) if meta.get("secret") else env.text(key)
        if not raw:
            return None
        return raw if meta.get("secret") else _setting(env, key, kind, meta)
    except UtilError as exc:
        if exc.code == "PLACEHOLDER_SETTING" and meta.get("placeholder_ok"):
            return None
        if exc.code == "BAD_SETTING":
            exc.hint = f"Fix {key} in .env, or leave it empty for the default."
        raise


def _required(item: dataclasses.Field[Any]) -> bool:
    return item.default is dataclasses.MISSING and item.default_factory is dataclasses.MISSING


def interface_arguments(params_cls: type) -> Callable[[argparse.ArgumentParser], None]:
    """The command line of ``params_cls``: a field marked positional is an argument (``*``
    for a tuple, else optional, so a missing one is reported, not refused by argparse), a
    bool is a switch, a tuple an option to repeat, and a Literal takes only its values. The
    help of a field marked env names its .env key."""

    def add(parser: argparse.ArgumentParser) -> None:
        hints = typing.get_type_hints(params_cls)
        for item in dataclasses.fields(params_cls):
            if item.metadata.get("command_line", True) is False:
                continue
            kind = _optional(hints[item.name])
            one = _item_type(kind)
            text = item.metadata.get("help")
            if item.metadata.get("env"):
                text = f"{text} ({setting_key(item.name)})" if text else setting_key(item.name)
            options: dict[str, Any] = {"help": text, "default": None}
            if typing.get_origin(one) is typing.Literal:
                if item.metadata.get("choices", True) is not False:
                    options["choices"] = typing.get_args(one)
            elif one in (int, float):
                options["type"] = one
            elif one is Path:
                options["type"] = _command_path
            many = typing.get_origin(kind) is tuple
            flags = item.metadata.get("flags") or (f"--{item.name.replace('_', '-')}",)
            if item.metadata.get("positional"):
                parser.add_argument(item.name, nargs="*" if many else "?", **options)
            elif kind is bool:
                parser.add_argument(*flags, dest=item.name, action="store_true", default=None,
                                    help=text)  # fmt: skip
            else:
                metavar = None if "choices" in options else (
                    flags[-1].lstrip("-").replace("-", "_").upper())  # fmt: skip
                parser.add_argument(*flags, dest=item.name, metavar=metavar,
                                    action="append" if many else "store", **options)  # fmt: skip

    return add


def _command_path(text: str) -> Path:
    path = Path(text).expanduser()
    _AS_TYPED[path] = text
    return path


def _and(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _missing_input(
    missing: Sequence[dataclasses.Field[Any]], wording: tuple[str, str] | None
) -> UtilError:
    if wording:
        return bad_input("MISSING_INPUT", *wording)
    shown_names = [argument_name(f) for f in missing]
    keys = [setting_key(f.name) for f in missing if f.metadata.get("env")]
    where = f", or set {_and(keys)} in .env" if keys else " on the command line"
    return bad_input(
        "MISSING_INPUT",
        f"Missing input: {_and(shown_names)}.",
        f"Give {_and(shown_names)}{where}.",
    )


def _inputs(values: Mapping[str, Any], params_cls: type) -> list[Path]:
    paths: list[Path] = []
    for item in dataclasses.fields(params_cls):
        value = values.get(item.name)
        if item.metadata.get("file") == "input" and value is not None:
            paths += list(value) if isinstance(value, tuple) else [value]
    return paths


def read_interface(
    config_cls: type,
    params_cls: type,
    args: argparse.Namespace,
    env: Env,
    missing: tuple[str, str] | None = None,
) -> tuple[Any, Any]:
    """``config_cls`` from .env and ``params_cls`` from the command line, in the kits' order:
    a missing input (MISSING_INPUT, in the kit's ``missing`` wording when it has one), then
    an input file that does not exist when a setting cannot be read, then that setting. A
    field marked by_hand that is not given takes its by-hand value."""
    late: list[UtilError] = []

    def setting(item: dataclasses.Field[Any], kind: Any) -> Any:
        try:
            return _from_env(item, kind, env)
        except UtilError as exc:
            if exc.code != "BAD_SETTING":
                raise
            late.append(exc)
            return None

    hints = typing.get_type_hints(params_cls)
    values: dict[str, Any] = {}
    for item in dataclasses.fields(params_cls):
        kind = _optional(hints[item.name])
        value = getattr(args, item.name, None)
        value = tuple(value) if isinstance(value, list) else value
        # Given, even as 0, "" or false, an argument beats its setting; a positional list
        # left out comes as [] from argparse, so an empty one is left out too.
        if item.metadata.get("env") and (value is None or value == ()):
            value = setting(item, kind)
        if value is not None and value != ():
            values[item.name] = value
    lacking = [
        item
        for item in dataclasses.fields(params_cls)
        if item.name not in values and _required(item) and "by_hand" not in item.metadata
    ]
    if lacking:
        raise _missing_input(lacking, missing)
    config_hints = typing.get_type_hints(config_cls)
    settings: dict[str, Any] = {}
    for item in dataclasses.fields(config_cls):
        value = setting(item, _optional(config_hints[item.name]))
        if value is not None:
            settings[item.name] = value
        elif _required(item) and not late:
            env.require(setting_key(item.name))
    if late:
        for path in _inputs(values, params_cls):
            if not path.is_file():
                raise bad_input("FILE_NOT_FOUND", f"{as_typed(path)} does not exist.")
        raise late[0]
    for item in dataclasses.fields(params_cls):
        if item.name not in values and "by_hand" in item.metadata:
            values[item.name] = item.metadata["by_hand"](values)
    return config_cls(**settings), params_cls(**values)


@contextlib.contextmanager
def carrying(found: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """``found``, the findings so far, travels with a failure raised inside (a UtilError
    that carries none of its own) or with Ctrl-C, so the report still shows them."""
    try:
        yield found
    except UtilError as exc:
        if exc.result is None:
            exc.result = found
        raise
    except KeyboardInterrupt as exc:
        exc.result = found  # type: ignore[attr-defined]
        raise


def _report_findings(
    report: Report,
    params: Any,
    found: Mapping[str, Any],
    render: Callable[[Any, dict[str, Any]], list[str]] | None,
) -> None:
    result = dict(found)
    for warning in result.pop("warnings", None) or ():
        report.warn(str(warning))
    report.result.update(result)
    if result and render is not None:  # a failure with warnings only has nothing to show
        for line in render(params, result):
            report.say(line)


def run_standalone(
    config_cls: type,
    params_cls: type,
    process: Callable[..., dict[str, Any]],
    argv: Sequence[str] | None = None,
    environ: MutableMapping[str, str] | None = None,
    *,
    description: str = "",
    shape: str = "oneshot",
    missing: tuple[str, str] | None = None,
    prepare: Callable[[Any, Any, Report], tuple[Any, Any]] | None = None,
    render: Callable[[Any, dict[str, Any]], list[str]] | None = None,
    self_check: Callable[[Report], None] | None = None,
) -> int:
    """A kit's script: .env to ``config_cls``, the command line to ``params_cls`` (local
    paths as given; ``missing`` is the kit's (message, hint) for a missing input), ``prepare``
    for what only a person at a terminal gives (a prompt, text piped in), then ``process``
    (given ``progress=`` a function that prints each line at once, when it takes one), then
    the report printed (``render`` makes its lines; without one, the progress lines said it
    all) and the exit code, as ``run`` does. Findings carried by a failure or Ctrl-C are
    reported too."""
    takes_progress = "progress" in signature(process).parameters

    def call_process(ctx: Ctx) -> None:
        config, params = read_interface(config_cls, params_cls, ctx.args, ctx.env, missing)
        if prepare is not None:
            config, params = prepare(config, params, ctx.report)
        for item in dataclasses.fields(config_cls):
            if item.metadata.get("secret"):
                ctx.report.add_secret(getattr(config, item.name))
        try:
            if takes_progress:
                found = process(config, params, progress=ctx.report.say)
            else:
                found = process(config, params)
        except (UtilError, KeyboardInterrupt) as exc:
            carried = getattr(exc, "result", None)
            if carried is not None:
                _report_findings(ctx.report, params, carried, render)
            raise
        _report_findings(ctx.report, params, found, render)

    return run(
        description,
        call_process,
        argv=argv,
        environ=environ,
        shape=shape,
        add_arguments=interface_arguments(params_cls),
        self_check=self_check,
    )


# --- kit util: end ---

import base64  # noqa: E402
import binascii  # noqa: E402
import zlib  # noqa: E402

# The byte substitution Oracle applies before base64 (10g and later), as published by
# Pete Finnigan and David Litchfield. Byte b of the decoded payload maps to TABLE[b].
TABLE = bytes(
    (
        0x3D,
        0x65,
        0x85,
        0xB3,
        0x18,
        0xDB,
        0xE2,
        0x87,
        0xF1,
        0x52,
        0xAB,
        0x63,
        0x4B,
        0xB5,
        0xA0,
        0x5F,
        0x7D,
        0x68,
        0x7B,
        0x9B,
        0x24,
        0xC2,
        0x28,
        0x67,
        0x8A,
        0xDE,
        0xA4,
        0x26,
        0x1E,
        0x03,
        0xEB,
        0x17,
        0x6F,
        0x34,
        0x3E,
        0x7A,
        0x3F,
        0xD2,
        0xA9,
        0x6A,
        0x0F,
        0xE9,
        0x35,
        0x56,
        0x1F,
        0xB1,
        0x4D,
        0x10,
        0x78,
        0xD9,
        0x75,
        0xF6,
        0xBC,
        0x41,
        0x04,
        0x81,
        0x61,
        0x06,
        0xF9,
        0xAD,
        0xD6,
        0xD5,
        0x29,
        0x7E,
        0x86,
        0x9E,
        0x79,
        0xE5,
        0x05,
        0xBA,
        0x84,
        0xCC,
        0x6E,
        0x27,
        0x8E,
        0xB0,
        0x5D,
        0xA8,
        0xF3,
        0x9F,
        0xD0,
        0xA2,
        0x71,
        0xB8,
        0x58,
        0xDD,
        0x2C,
        0x38,
        0x99,
        0x4C,
        0x48,
        0x07,
        0x55,
        0xE4,
        0x53,
        0x8C,
        0x46,
        0xB6,
        0x2D,
        0xA5,
        0xAF,
        0x32,
        0x22,
        0x40,
        0xDC,
        0x50,
        0xC3,
        0xA1,
        0x25,
        0x8B,
        0x9C,
        0x16,
        0x60,
        0x5C,
        0xCF,
        0xFD,
        0x0C,
        0x98,
        0x1C,
        0xD4,
        0x37,
        0x6D,
        0x3C,
        0x3A,
        0x30,
        0xE8,
        0x6C,
        0x31,
        0x47,
        0xF5,
        0x33,
        0xDA,
        0x43,
        0xC8,
        0xE3,
        0x5E,
        0x19,
        0x94,
        0xEC,
        0xE6,
        0xA3,
        0x95,
        0x14,
        0xE0,
        0x9D,
        0x64,
        0xFA,
        0x59,
        0x15,
        0xC5,
        0x2F,
        0xCA,
        0xBB,
        0x0B,
        0xDF,
        0xF2,
        0x97,
        0xBF,
        0x0A,
        0x76,
        0xB4,
        0x49,
        0x44,
        0x5A,
        0x1D,
        0xF0,
        0x00,
        0x96,
        0x21,
        0x80,
        0x7F,
        0x1A,
        0x82,
        0x39,
        0x4F,
        0xC1,
        0xA7,
        0xD7,
        0x0D,
        0xD1,
        0xD8,
        0xFF,
        0x13,
        0x93,
        0x70,
        0xEE,
        0x5B,
        0xEF,
        0xBE,
        0x09,
        0xB9,
        0x77,
        0x72,
        0xE7,
        0xB2,
        0x54,
        0xB7,
        0x2A,
        0xC7,
        0x73,
        0x90,
        0x66,
        0x20,
        0x0E,
        0x51,
        0xED,
        0xF8,
        0x7C,
        0x8F,
        0x2E,
        0xF4,
        0x12,
        0xC6,
        0x2B,
        0x83,
        0xCD,
        0xAC,
        0xCB,
        0x3B,
        0xC4,
        0x4E,
        0xC0,
        0x69,
        0x36,
        0x62,
        0x02,
        0xAE,
        0x88,
        0xFC,
        0xAA,
        0x42,
        0x08,
        0xA6,
        0x45,
        0x57,
        0xD3,
        0x9A,
        0xBD,
        0xE1,
        0x23,
        0x8D,
        0x92,
        0x4A,
        0x11,
        0x89,
        0x74,
        0x6B,
        0x91,
        0xFB,
        0xFE,
        0xC9,
        0x01,
        0xEA,
        0x1B,
        0xF7,
        0xCE,
    )
)

_HEADER = re.compile(
    r"^[ \t]*(?:create\s+(?:or\s+replace\s+)?(?:(?:editionable|noneditionable)\s+)?)?"
    r"(?P<kind>package\s+body|type\s+body|package|procedure|function|type|trigger|library)"
    r"\s+(?P<name>(?:\"[^\"]+\"|[\w$#]+)(?:\s*\.\s*(?:\"[^\"]+\"|[\w$#]+))?)"
    r"(?:\s+\S.*?)?\s+wrapped\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_BLOCK = re.compile(
    r"^a000000[ \t]*\n[0-9a-f]+[ \t]*\n(?:abcd[ \t]*\n){15}[0-9a-f]+[ \t]*\n"
    r"(?P<lengths>[0-9a-f]+ [0-9a-f]+)[ \t]*\n(?P<body>(?:[A-Za-z0-9+/=]+[ \t]*\n?)+)",
    re.IGNORECASE | re.MULTILINE,
)
_OLD = re.compile(r"^a000000[ \t]*\n1\s*\n", re.MULTILINE)
SUFFIXES = (".plb", ".pls", ".sql", ".pkb", ".pks", ".prc", ".fnc", ".trg", ".typ", ".tpb", ".txt")

EXAMPLES = (
    ("uv run oracleunwrap.py pkg_body.plb", "write pkg_body.sql next to it"),
    ("uv run oracleunwrap.py ./wrapped --out ./src", "every wrapped file in a folder"),
    ("uv run oracleunwrap.py pkg.plb --stdout", "print the source instead of writing files"),
    ("uv run oracleunwrap.py --db", "UNWRAP_OBJECTS from the database (ALL_SOURCE)"),
)

ERRORS = (
    (
        "NOT_WRAPPED",
        1,
        "The file or object holds no wrapped PL/SQL.",
        "Check the file; it may be plain source already.",
    ),
    (
        "OLD_FORMAT",
        1,
        "The code was wrapped by Oracle 9i or older, a format this tool does not decode.",
        "Re-wrap is not possible; find the source elsewhere.",
    ),
    (
        "CORRUPT",
        1,
        "The wrapped text is damaged (base64 or compressed data is broken).",
        "Copy the whole file again, with no lines cut.",
    ),
    ("EXISTS", 1, "The output file already exists.", "Add --force to replace it, or pick --out."),
    (
        "MISSING_INPUT",
        2,
        "No file, folder or --db given.",
        "Name a file or folder, or use --db with UNWRAP_OBJECTS.",
    ),
    (
        "NOT_FOUND",
        1,
        "An object in UNWRAP_OBJECTS was not found in ALL_SOURCE.",
        "Check the owner and name; the account must be able to see the source.",
    ),
    (
        "LOGIN_FAILED",
        3,
        "The database refused the login.",
        "Check UNWRAP_USER and UNWRAP_PASSWORD.",
    ),
    (
        "DB_UNREACHABLE",
        1,
        "The database did not answer.",
        "Check UNWRAP_DSN, the listener and the firewall (the listener utility helps).",
    ),
    ("BAD_SERVICE", 2, "The service name or SID is unknown.", "Check the service in UNWRAP_DSN."),
    (
        "FILE_NOT_FOUND",
        2,
        "A file or folder given does not exist.",
        "Check the path, or UNWRAP_IN.",
    ),
    (
        "SOME_FAILED",
        1,
        "Inputs failed for different reasons.",
        "The message lists the codes; the lines above name each input.",
    ),
)
RULES: tuple[Rule, ...] = (
    (
        r"ORA-01017|ORA-28000|ORA-01045",
        "LOGIN_FAILED",
        EXIT_REFUSED,
        "The database refused the login.",
        "Check UNWRAP_USER and UNWRAP_PASSWORD.",
    ),
    (
        r"ORA-12541|ORA-12170|DPY-6005|DPY-6000|timed out|refused",
        "DB_UNREACHABLE",
        EXIT_FAILED,
        "The database did not answer.",
        "Check UNWRAP_DSN.",
    ),
    (
        r"ORA-12514|ORA-12505|ORA-12154",
        "BAD_SERVICE",
        EXIT_INPUT,
        "The service name or SID is unknown.",
        "Check the service in UNWRAP_DSN.",
    ),
)


@dataclass
class Unwrapped:
    kind: str
    name: str
    source: str


def unwrap_block(body: str) -> str:
    """The base64 payload of one wrapped unit -> its source text."""
    try:
        raw = base64.b64decode("".join(body.split()), validate=True)
    except (binascii.Error, ValueError):
        raise UtilError("CORRUPT", EXIT_FAILED, "The base64 text is broken.") from None
    if len(raw) <= 20:
        raise UtilError("CORRUPT", EXIT_FAILED, "The wrapped payload is too short.")
    mapped = bytes(TABLE[b] for b in raw[20:])  # the first 20 bytes are a SHA-1 hash
    try:
        data = zlib.decompress(mapped)
    except zlib.error:
        raise UtilError("CORRUPT", EXIT_FAILED, "The compressed data is broken.") from None
    data = data.rstrip(b"\0")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def unwrap_text(text: str) -> list[Unwrapped]:
    """Every wrapped unit in ``text``, in order."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    found: list[Unwrapped] = []
    headers = list(_HEADER.finditer(text))
    for block in _BLOCK.finditer(text):
        before = [h for h in headers if h.end() <= block.start()]
        kind, name = ("unit", f"unit{len(found) + 1}")
        if before:
            kind = " ".join(before[-1].group("kind").upper().split())
            name = re.sub(r"\s+", "", before[-1].group("name"))
        source = unwrap_block(block.group("body"))
        found.append(Unwrapped(kind, name, source))
    if not found:
        if _OLD.search(text) or (re.search(r"\bwrapped\b", text, re.I) and "a000000" in text):
            raise UtilError(
                "OLD_FORMAT",
                EXIT_FAILED,
                "This is wrapped in the Oracle 9i (or older) format, which this tool does not "
                "decode.",
            )
        raise UtilError("NOT_WRAPPED", EXIT_FAILED, "No wrapped PL/SQL found.")
    return found


def as_script(unit: Unwrapped) -> str:
    body = unit.source.strip("\n")
    if not re.match(r"\s*create\b", body, re.IGNORECASE):
        body = "CREATE OR REPLACE " + body.lstrip()
    return body.rstrip() + "\n/\n"


def _file_name(unit: Unwrapped) -> str:
    name = re.sub(r"[^\w.$#-]+", "_", unit.name.replace('"', ""))
    return f"{name}.{unit.kind.lower().replace(' ', '_')}.sql"


def inputs(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            files += sorted(
                p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SUFFIXES
            )
        elif path.is_file():
            files.append(path)
        else:
            raise bad_input("FILE_NOT_FOUND", f"{raw} does not exist.",
                            "Check the path, or UNWRAP_IN.")  # fmt: skip
    return files


def write(
    report: Report, units: list[Unwrapped], out: Path, *, force: bool, single: str | None
) -> list[dict]:
    rows = []
    for unit in units:
        target = out / (single if single and len(units) == 1 else _file_name(unit))
        row = {
            "kind": unit.kind,
            "name": unit.name,
            "lines": unit.source.count("\n") + 1,
            "file": str(target),
        }
        if target.exists() and not force:
            row["error"] = "EXISTS"
            report.say(f"[skip] {unit.kind} {unit.name}: {target} exists (add --force)")
        else:
            with write_atomic(target) as staged:
                staged.write_text(as_script(unit), encoding="utf-8")
            report.say(f"[ok] {unit.kind} {unit.name}: {row['lines']} lines -> {target}")
        rows.append(row)
    return rows


def from_files(ctx: Ctx, files: list[Path], out: Path | None) -> list[dict]:
    report, args = ctx.report, ctx.args
    rows: list[dict] = []
    for path in files:
        try:
            text = path.read_bytes().decode("utf-8", "replace")
            units = unwrap_text(text)
        except UtilError as exc:
            report.say(f"[{exc.code.lower()}] {path}: {exc.message}")
            rows.append({"input": str(path), "error": exc.code})
            continue
        if args.stdout:
            for unit in units:
                report.say(as_script(unit))
            rows += [{"input": str(path), "kind": u.kind, "name": u.name} for u in units]
            continue
        single = (
            f"{path.stem}.sql" if path.suffix.lower() != ".sql" else f"{path.stem}.unwrapped.sql"
        )
        for row in write(report, units, out or path.parent, force=args.force, single=single):
            rows.append({"input": str(path), **row})
    return rows


def _split_object(item: str) -> tuple[str, str, str | None]:
    """OWNER.NAME[:TYPE] -> (OWNER, NAME, TYPE or None)."""
    match = re.fullmatch(r"\s*([\w$#]+)\.([\w$#*]+)\s*(?::\s*([A-Za-z ]+))?\s*", item)
    if not match:
        raise bad_input("BAD_SETTING", f"UNWRAP_OBJECTS: write {item!r} as OWNER.NAME or OWNER.*")
    kind = match.group(3).strip().upper() if match.group(3) else None
    return match.group(1).upper(), match.group(2).upper(), kind


def from_database(ctx: Ctx, out: Path, driver: Any = None) -> list[dict]:
    env, report, args = ctx.env, ctx.report, ctx.args
    env.require("UNWRAP_DSN", "UNWRAP_USER", "UNWRAP_OBJECTS")
    wanted = [_split_object(i) for i in env.items("UNWRAP_OBJECTS")]
    password = env.secret("UNWRAP_PASSWORD") or ""
    oracledb = driver or need("oracledb")
    conn = oracledb.connect(
        user=env.text("UNWRAP_USER"), password=password, dsn=env.text("UNWRAP_DSN")
    )
    ctx.stack.callback(conn.close)
    cursor = conn.cursor()
    rows: list[dict] = []
    for owner, name, kind in wanted:
        if name == "*":
            cursor.execute(
                "select distinct name, type from all_source where owner = :1 and line = 1 "
                "and lower(text) like '%wrapped%' order by name, type",
                [owner],
            )
            targets = [(owner, n, t) for n, t in cursor.fetchall()]
        else:
            targets = [(owner, name, kind)]
        for o, n, t in targets:
            sql = "select type, text from all_source where owner = :1 and name = :2"
            params = [o, n]
            if t:
                sql += " and type = :3"
                params.append(t)
            cursor.execute(sql + " order by type, line", params)
            by_type: dict[str, list[str]] = {}
            for typ, text in cursor.fetchall():
                by_type.setdefault(typ, []).append(text or "")
            if not by_type:
                report.say(f"[not_found] {o}.{n}: not in ALL_SOURCE (or not visible)")
                rows.append({"name": f"{o}.{n}", "error": "NOT_FOUND"})
                continue
            for typ, lines in by_type.items():
                try:
                    units = unwrap_text("".join(lines))
                except UtilError as exc:
                    report.say(f"[{exc.code.lower()}] {o}.{n} ({typ}): {exc.message}")
                    rows.append({"name": f"{o}.{n}", "type": typ, "error": exc.code})
                    continue
                for unit in units:
                    unit.name = f"{o}.{n}" if "." not in unit.name else unit.name
                    unit.kind = typ
                if args.stdout:
                    for unit in units:
                        report.say(as_script(unit))
                    rows += [{"name": u.name, "kind": u.kind} for u in units]
                else:
                    rows += write(report, units, out, force=args.force, single=None)
    return rows


def work(ctx: Ctx, driver: Any = None) -> None:
    env, args, report = ctx.env, ctx.args, ctx.report
    out_arg = args.out or env.get("UNWRAP_OUT")
    out = Path(out_arg).expanduser() if out_arg else None
    paths = args.inputs or env.items("UNWRAP_IN")
    if args.db:
        rows = from_database(ctx, out or Path.cwd() / "unwrapped", driver)
    elif paths:
        files = inputs(paths)
        if not files:
            raise bad_input("MISSING_INPUT", "No .plb, .sql or similar files found there.")
        rows = from_files(ctx, files, out)
    else:
        raise bad_input(
            "MISSING_INPUT",
            "Name a wrapped file or folder, or use --db.",
            "uv run oracleunwrap.py file.plb  (or set UNWRAP_IN)",
        )
    failed = [r for r in rows if "error" in r]
    report.result.update(
        {"objects": rows, "unwrapped": len(rows) - len(failed), "failed": len(failed)}
    )
    report.say(f"{len(rows) - len(failed)} unwrapped, {len(failed)} failed")
    if failed:
        codes = sorted({r["error"] for r in failed})
        raise UtilError(
            codes[0] if len(codes) == 1 else "SOME_FAILED",
            EXIT_FAILED,
            f"{len(failed)} of {len(rows)} could not be unwrapped ({', '.join(codes)}).",
            "See the lines above; --force replaces existing files.",
        )


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("inputs", nargs="*", help="wrapped files or folders (UNWRAP_IN)")
    parser.add_argument("--db", action="store_true", help="read UNWRAP_OBJECTS from the database")
    parser.add_argument("--out", help="folder for the .sql files (UNWRAP_OUT)")
    parser.add_argument("--force", action="store_true", help="replace existing .sql files")
    parser.add_argument("--stdout", action="store_true", help="print the source, write nothing")


def check_offline(report: Report) -> None:
    sample = (
        "a000000\n1\n"
        + "abcd\n" * 15
        + "7\n1 2\n"
        + base64.b64encode(
            bytes(20)
            + bytes(TABLE.index(b) for b in zlib.compress(b"PROCEDURE p IS BEGIN NULL; END;\0"))
        ).decode()
        + "\n"
    )
    assert unwrap_text(sample)[0].source.startswith("PROCEDURE p")
    report.say("unwrap of a built-in sample: ok")


def main(
    argv: list[str] | None = None,
    environ: MutableMapping[str, str] | None = None,
    *,
    driver: Any = None,
) -> int:
    return run(
        "Oracle PL/SQL unwrap: turn wrapped (10g+) code back into source.",
        lambda ctx: work(ctx, driver),
        argv=argv,
        environ=environ,
        shape="oneshot",
        add_arguments=add_arguments,
        self_check=check_offline,
        rules=RULES,
    )


if __name__ == "__main__":
    sys.exit(main())
