"""Subset.

Copies a small slice of a database that still holds together: the rows you pick from a start
table, every parent row they reference through foreign keys (and their parents, up to the
top), and, with ``--children N``, child rows down N levels, each of which brings its own
parents. The slice goes into a target database whose tables already exist, in one
transaction and parent-first order, or into a folder of CSVs numbered in load order. The
source is only read.

Run it with::

    uv run subset.py --start orders --where "order_date >= '2026-11-01'" --limit 200 --out slice
    uv run subset.py --start customers --limit 50 --children 1 --truncate
    uv run subset.py --start orders --limit 10 --dry-run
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

import csv  # noqa: E402
import datetime as dt  # noqa: E402
import sqlite3  # noqa: E402
from decimal import Decimal  # noqa: E402

# --- database block: begin (from template/blocks/database.py; do not edit) ---
ENGINES = {
    "oracle": "oracle",
    "postgresql": "postgres",
    "postgres": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
    "mssql": "mssql",
    "sqlserver": "mssql",
    "sqlite": "sqlite",
}
DEFAULT_PORTS = {"oracle": 1521, "postgres": 5432, "mysql": 3306, "mssql": 1433}
# The settings a carrier reads unless it names others: CHARSETCHECK_URL, CHARSETCHECK_PASSWORD.
DB_URL, DB_PASSWORD = f"{SCRIPT_NAME.upper()}_URL", f"{SCRIPT_NAME.upper()}_PASSWORD"


def db_rules(url: str = DB_URL, password: str = DB_PASSWORD) -> tuple[Rule, ...]:
    """What the drivers say, as codes, with hints naming the settings ``url`` and ``password``
    (a carrier with two databases names both: "SCHEMADIFF_SOURCE or SCHEMADIFF_TARGET")."""
    return (
        (
            r"ORA-01017|ORA-28000|password authentication failed|Access denied for user|"
            r"Login failed|Authentication failed",
            "LOGIN_FAILED",
            EXIT_REFUSED,
            "The database refused the login",
            f"Check the user in {url} and {password}.",
        ),
        # Before NO_TABLE: pymssql says "TDS server is unavailable or does not exist".
        (
            r"DPY-6005|DPY-6000|connection refused|timed out|timeout expired|could not connect|"
            r"Can't connect|Unable to connect|Adaptive Server is unavailable|TDS server is "
            r"unavailable|No route to host",
            "UNREACHABLE",
            EXIT_FAILED,
            "The database did not answer",
            network_hint(f"the host and port in {url}"),
        ),
        (
            r"ORA-00942|ORA-04043|does not exist|no such table|Invalid object name|doesn't exist",
            "NO_TABLE",
            EXIT_INPUT,
            "A table does not exist, or this login cannot see it",
            "Check the name (schema.table) and the grants.",
        ),
    )


def db_errors(url: str = DB_URL, password: str = DB_PASSWORD) -> tuple[ErrorRow, ...]:
    """The block's rows for the carrier's ERRORS table, so its README lists every code the
    block can stop with: ERRORS = (..., *DB_ERRORS), or *db_errors(...) with the carrier's
    settings. MISSING_SETTING is a common row already."""
    return (
        ("BAD_URL", EXIT_INPUT, f"{url} cannot be read.",
         f"Set {url} like postgresql://user@host:5432/db."),
        ("FILE_NOT_FOUND", EXIT_INPUT,
         f"A file does not exist: one given, or the SQLite file in {url}.",
         "Check the path; sqlite:///app.db is next to the script."),
        *((code, exit_code, f"{meaning}.", hint)
          for _, code, exit_code, meaning, hint in db_rules(url, password)),
    )  # fmt: skip


DB_RULES = db_rules()
DB_ERRORS = db_errors()


@dataclass(frozen=True)
class DbTarget:
    engine: str
    host: str
    port: int
    database: str
    user: str
    password: str | None
    path: Path | None = None
    keys: tuple[str, str] = (DB_URL, DB_PASSWORD)  # the settings that hold the URL and password


def db_target(
    url: str, password: str | None, keys: tuple[str, str] = (DB_URL, DB_PASSWORD)
) -> DbTarget:
    """The database ``url`` names, read from the settings ``keys`` (URL, password)."""
    parts = urlsplit(url)
    engine = ENGINES.get(parts.scheme.lower().split("+")[0])
    if engine is None:
        raise bad_input(
            "BAD_URL",
            f"Unsupported database URL scheme {parts.scheme!r}.",
            f"Use oracle://, postgresql://, mysql://, mssql:// or sqlite:/// in {keys[0]}.",
        )
    if engine == "sqlite":
        # As in SQLAlchemy: sqlite:///app.db is relative (to this folder), sqlite:////srv/app.db
        # and sqlite:///C:/data/app.db are absolute.
        raw = unquote(url.split("://", 1)[1]).removeprefix("/")
        path = Path(raw) if Path(raw).is_absolute() else local_path(raw)
        if not raw or path is None or not path.is_file():
            raise bad_input("FILE_NOT_FOUND", f"SQLite file {raw or '(none)'} does not exist.",
                            f"Check the path in {keys[0]}; sqlite:///app.db is next to the "
                            "script.")  # fmt: skip
        return DbTarget("sqlite", "", 0, "", "", None, path, keys)
    if not parts.hostname:
        raise bad_input("BAD_URL", f"The {engine} URL has no host.",
                        f"Set {keys[0]} like {engine}://user@host/db.")  # fmt: skip
    try:
        port = parts.port or DEFAULT_PORTS[engine]
    except ValueError:
        raise bad_input("BAD_URL", f"The {engine} URL has an invalid port.",
                        f"Check the port in {keys[0]}.") from None  # fmt: skip
    return DbTarget(
        engine=engine,
        host=parts.hostname,
        port=port,
        database=unquote(parts.path.lstrip("/")),
        user=unquote(parts.username or ""),
        password=password if password is not None else unquote(parts.password or "") or None,
        keys=keys,
    )


def db_connect(target: DbTarget, timeout: float, write: bool = False) -> Any:
    """A connection to ``target``; SQLite opens read-only unless ``write``."""
    if target.engine == "sqlite":
        assert target.path is not None
        if write:
            return sqlite3.connect(str(target.path), timeout=timeout)
        return sqlite3.connect(f"{target.path.resolve().as_uri()}?mode=ro", uri=True)
    if target.engine == "oracle":
        if not target.password:  # oracledb says only DPY-4001: no credentials specified
            url_key, password_key = target.keys
            raise bad_input("MISSING_SETTING", "The Oracle login has no password.",
                            f"Set {password_key}, or the password in {url_key}.")  # fmt: skip
        oracledb = need("oracledb")
        dsn = f"{target.host}:{target.port}/{target.database}"
        return oracledb.connect(
            user=target.user, password=target.password, dsn=dsn, tcp_connect_timeout=timeout
        )
    if target.engine == "postgres":
        psycopg = need("psycopg")
        return psycopg.connect(
            host=target.host,
            port=target.port,
            dbname=target.database or None,
            user=target.user or None,
            password=target.password,
            connect_timeout=max(1, int(timeout)),
        )
    if target.engine == "mysql":
        pymysql = need("pymysql")
        return pymysql.connect(
            host=target.host,
            port=target.port,
            user=target.user,
            password=target.password or "",
            database=target.database or None,
            connect_timeout=timeout,
        )
    pymssql = need("pymssql")
    return pymssql.connect(
        server=target.host,
        port=str(target.port),
        user=target.user,
        password=target.password or "",
        database=target.database or "",
        login_timeout=max(1, int(timeout)),
    )


DB_DEFAULT_SCHEMA = {"postgres": "public", "mssql": "dbo", "sqlite": "main"}


def db_schema(engine: str, given: str | None, con: Any) -> str:
    """The schema to look in: ``given`` (upper case on Oracle, unless quoted: "Sales"), else
    the login's own on Oracle and MySQL, else the engine's default (public, dbo, main)."""
    if given:
        if given.startswith('"'):
            return given.strip('"')
        return given.upper() if engine == "oracle" else given
    if engine == "oracle":
        return str(db_fetch(con, engine, "SELECT user FROM dual")[0][0])
    if engine == "mysql":
        return str(db_fetch(con, engine, "SELECT database()")[0][0] or "")
    return DB_DEFAULT_SCHEMA[engine]


def quote_ident(engine: str, name: str) -> str:
    if engine == "mysql":
        return "`" + name.replace("`", "``") + "`"
    if engine == "mssql":
        return "[" + name.replace("]", "]]") + "]"
    return '"' + name.replace('"', '""') + '"'


def bind(engine: str, sql: str) -> str:
    """Turn ? placeholders into the driver's style (no ? or % may appear in literals)."""
    if engine == "sqlite":
        return sql
    if engine == "oracle":
        parts = sql.split("?")
        return "".join(p + (f":{i}" if i < len(parts) else "") for i, p in enumerate(parts, 1))
    return sql.replace("%", "%%").replace("?", "%s")


def db_fetch(con: Any, engine: str, sql: str, params: Sequence[Any] = ()) -> list[tuple]:
    cursor = con.cursor()
    try:
        if params:
            cursor.execute(bind(engine, sql), tuple(params))
        else:
            cursor.execute(sql)
        return [tuple(row) for row in cursor.fetchall()]
    finally:
        cursor.close()


def open_database(
    ctx: Ctx,
    url: str,
    password: str | None,
    timeout: float,
    write: bool = False,
    keys: tuple[str, str] = (DB_URL, DB_PASSWORD),
) -> tuple[Any, str]:
    """Connect to ``url`` (closed when the run ends); returns the connection and the engine.
    ``keys`` are the settings that hold the URL and the password, which a refused or
    unanswered login names."""
    target = db_target(url, password, keys)
    ctx.report.add_secret(target.password)
    try:
        con = db_connect(target, timeout, write)
    except Exception as exc:  # noqa: BLE001 - told with this database's settings, or raised on
        error = classify_error(exc, db_rules(*keys), ctx.report.secrets)
        if error.code == "UNEXPECTED":
            raise
        raise error from None
    ctx.stack.callback(con.close)
    return con, target.engine


# --- database block: end ---

# The two databases' settings, which a stop names.
SOURCE_KEYS = ("SUBSET_SOURCE", "SUBSET_SOURCE_PASSWORD")
TARGET_KEYS = ("SUBSET_TARGET", "SUBSET_TARGET_PASSWORD")
EITHER = ("SUBSET_SOURCE or SUBSET_TARGET", "SUBSET_SOURCE_PASSWORD or SUBSET_TARGET_PASSWORD")

EXAMPLES = (
    ('uv run subset.py --start orders --where "order_date >= \'2026-11-01\'" --limit 200 '
     "--out slice", "200 orders, their customers and products, as CSVs"),
    ("uv run subset.py --start customers --limit 50 --children 1 --truncate",
     "50 customers with their orders, into SUBSET_TARGET"),
    ("uv run subset.py --start orders --limit 10 --dry-run", "show what would be copied"),
)  # fmt: skip
ERRORS = (
    ("MISSING_SETTING", 2, "SUBSET_SOURCE is not set, or there is no target.",
     "Set SUBSET_SOURCE, and SUBSET_TARGET or --out FOLDER."),
    ("BAD_INPUT", 2, "The start table is unknown, a name cannot be read, or --out is not empty.",
     "Use a table in SUBSET_SCHEMA; --out needs an empty or new folder."),
    ("TOO_MANY_ROWS", 1, "The slice grew past SUBSET_MAX_ROWS.",
     "Lower --limit, or raise SUBSET_MAX_ROWS."),
    ("LOAD_FAILED", 1, "The target refused a batch; nothing was kept.",
     "Check that SUBSET_TARGET has the same tables and columns."),
    *db_errors(*EITHER),
)  # fmt: skip
CHUNK = 200
FK_SQL = {
    "oracle": """
        SELECT c.table_name, cc.column_name, r.table_name, rc.column_name, c.constraint_name,
               cc.position
        FROM all_constraints c
        JOIN all_cons_columns cc ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name
        JOIN all_constraints r ON r.owner = c.r_owner AND r.constraint_name = c.r_constraint_name
        JOIN all_cons_columns rc ON rc.owner = r.owner AND rc.constraint_name = r.constraint_name
             AND rc.position = cc.position
        WHERE c.constraint_type = 'R' AND c.owner = ?""",
    "postgres": """
        SELECT cl.relname, a.attname, rcl.relname, ra.attname, con.conname, k.n
        FROM pg_constraint con
        JOIN pg_class cl ON cl.oid = con.conrelid
        JOIN pg_namespace ns ON ns.oid = cl.relnamespace
        JOIN pg_class rcl ON rcl.oid = con.confrelid
        CROSS JOIN LATERAL unnest(con.conkey, con.confkey) WITH ORDINALITY AS k(c, rc, n)
        JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.c
        JOIN pg_attribute ra ON ra.attrelid = con.confrelid AND ra.attnum = k.rc
        WHERE con.contype = 'f' AND ns.nspname = ?""",
    "mysql": """
        SELECT table_name, column_name, referenced_table_name, referenced_column_name,
               constraint_name, ordinal_position
        FROM information_schema.key_column_usage
        WHERE referenced_table_name IS NOT NULL AND table_schema = ?""",
    "mssql": """
        SELECT t.name, c.name, rt.name, rc.name, fk.name, fkc.constraint_column_id
        FROM sys.foreign_keys fk
        JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id
        JOIN sys.tables t ON t.object_id = fk.parent_object_id
        JOIN sys.columns c ON c.object_id = fkc.parent_object_id
             AND c.column_id = fkc.parent_column_id
        JOIN sys.tables rt ON rt.object_id = fk.referenced_object_id
        JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id
             AND rc.column_id = fkc.referenced_column_id
        WHERE SCHEMA_NAME(t.schema_id) = ?""",
}


@dataclass(frozen=True)
class ForeignKey:
    child: str
    child_cols: tuple[str, ...]
    parent: str
    parent_cols: tuple[str, ...]


@dataclass
class Slice:
    columns: dict[str, list[str]] = field(default_factory=dict)
    rows: dict[str, dict[tuple, None]] = field(default_factory=dict)  # ordered, deduplicated
    seen: dict[tuple[str, tuple[str, ...]], set[tuple]] = field(default_factory=dict)

    def total(self) -> int:
        return sum(len(r) for r in self.rows.values())

    def add(self, table: str, columns: list[str], rows: list[tuple]) -> list[tuple]:
        self.columns.setdefault(table, columns)
        bucket = self.rows.setdefault(table, {})
        new = [row for row in rows if row not in bucket]
        bucket.update(dict.fromkeys(new))
        return new


def foreign_keys(con: Any, engine: str, schema: str) -> list[ForeignKey]:
    grouped: dict[tuple[str, str, str], list[tuple[int, str, str]]] = {}
    if engine == "sqlite":
        listed = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        tables = [r[0] for r in db_fetch(con, engine, listed)]
        for table in tables:
            pragma = f"PRAGMA foreign_key_list({quote_ident(engine, table)})"
            for row in db_fetch(con, engine, pragma):
                ident, seq, parent, child_col, parent_col = row[0], row[1], row[2], row[3], row[4]
                grouped.setdefault((table, parent, str(ident)), []).append(
                    (seq, child_col, parent_col)
                )
    else:
        for child, child_col, parent, parent_col, name, position in db_fetch(
                con, engine, FK_SQL[engine], [schema]):  # fmt: skip
            grouped.setdefault((str(child), str(parent), str(name)), []).append(
                (int(position), str(child_col), str(parent_col))
            )
    keys = []
    for (child, parent, _), parts in sorted(grouped.items()):
        parts.sort()
        keys.append(ForeignKey(child, tuple(p[1] for p in parts), parent,
                               tuple(p[2] for p in parts)))  # fmt: skip
    return keys


def table_names(con: Any, engine: str, schema: str) -> list[str]:
    if engine == "sqlite":
        sql = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        return [str(r[0]) for r in db_fetch(con, engine, sql)]
    sql = {"oracle": "SELECT table_name FROM all_tables WHERE owner = ?"}.get(
        engine, "SELECT table_name FROM information_schema.tables WHERE table_schema = ? "
        "AND table_type = 'BASE TABLE'")  # fmt: skip
    return [str(r[0]) for r in db_fetch(con, engine, sql, [schema])]


def full_name(engine: str, schema: str, table: str) -> str:
    if engine == "sqlite":
        return quote_ident(engine, table)
    return f"{quote_ident(engine, schema)}.{quote_ident(engine, table)}"


def select(
    con: Any, engine: str, sql: str, params: Sequence[Any] = ()
) -> tuple[list[str], list[tuple]]:
    cursor = con.cursor()
    try:
        if params:
            cursor.execute(bind(engine, sql), tuple(params))
        else:
            cursor.execute(sql)
        return [str(d[0]) for d in cursor.description], [tuple(r) for r in cursor.fetchall()]
    finally:
        cursor.close()


# --- row copy block: begin (from template/blocks/row_copy.py; do not edit) ---


def limited(engine: str, sql: str, limit: int | None) -> str:
    """``sql`` (a SELECT * ...) that returns at most ``limit`` rows, as ``engine`` writes it."""
    if not limit:
        return sql
    if engine == "oracle":
        return f"{sql} FETCH FIRST {limit} ROWS ONLY"
    if engine == "mssql":
        return sql.replace("SELECT *", f"SELECT TOP {limit} *", 1)
    return f"{sql} LIMIT {limit}"


def bindable(engine: str, value: Any) -> Any:
    """``value`` as ``engine``'s driver takes it: sqlite3 binds no dates or Decimals."""
    if engine == "sqlite" and isinstance(value, (dt.date, dt.datetime, Decimal)):
        return value.isoformat(sep=" ") if isinstance(value, dt.datetime) else str(value)
    return value


# --- row copy block: end ---


def fetch_matching(
    con: Any,
    engine: str,
    table: str,
    cols: tuple[str, ...],
    values: list[tuple],
    limit: int | None = None,
) -> tuple[list[str], list[tuple]]:
    columns: list[str] = []
    rows: list[tuple] = []
    for start in range(0, len(values), CHUNK):
        chunk = values[start : start + CHUNK]
        if len(cols) == 1:
            where = f"{quote_ident(engine, cols[0])} IN ({', '.join('?' for _ in chunk)})"
            params = [v[0] for v in chunk]
        else:
            one = "(" + " AND ".join(f"{quote_ident(engine, c)} = ?" for c in cols) + ")"
            where = " OR ".join(one for _ in chunk)
            params = [x for v in chunk for x in v]
        columns, got = select(con, engine, limited(engine, f"SELECT * FROM {table} WHERE {where}",
                                                   limit), params)  # fmt: skip
        rows.extend(got)
        if limit and len(rows) >= limit:
            return columns, rows[:limit]
    return columns, rows


def key_values(columns: list[str], rows: list[tuple], cols: tuple[str, ...]) -> list[tuple]:
    lowered = [c.lower() for c in columns]
    index = [lowered.index(c.lower()) for c in cols]
    values = {tuple(row[i] for i in index) for row in rows}
    return [v for v in values if all(x is not None for x in v)]


def grow(con: Any, engine: str, schema: str, keys: list[ForeignKey], start: str,
         start_rows: tuple[list[str], list[tuple]], children: int, child_limit: int,
         max_rows: int) -> Slice:  # fmt: skip
    piece = Slice()
    queue = [(start, piece.add(start, *start_rows), 0)]
    while queue:
        table, new, depth = queue.pop(0)
        if not new:
            continue
        columns = piece.columns[table]
        for key in (k for k in keys if k.child.lower() == table.lower()):
            wanted = key_values(columns, new, key.child_cols)
            seen = piece.seen.setdefault((key.parent.lower(), key.parent_cols), set())
            wanted = [v for v in wanted if v not in seen]
            seen.update(wanted)
            if wanted:
                cols, rows = fetch_matching(con, engine, full_name(engine, schema, key.parent),
                                            key.parent_cols, wanted)  # fmt: skip
                # Parents never fan out to their other children, or the slice would be the database.
                queue.append((key.parent, piece.add(key.parent, cols, rows), children))
        if depth < children:
            for key in (k for k in keys if k.parent.lower() == table.lower()):
                values = key_values(columns, new, key.parent_cols)
                if values:
                    cols, rows = fetch_matching(con, engine, full_name(engine, schema, key.child),
                                                key.child_cols, values, child_limit)  # fmt: skip
                    queue.append((key.child, piece.add(key.child, cols, rows), depth + 1))
        if piece.total() > max_rows:
            raise UtilError("TOO_MANY_ROWS", EXIT_FAILED, f"The slice passed {max_rows:,} rows.",
                            "Lower --limit or --children, or raise SUBSET_MAX_ROWS.")  # fmt: skip
    return piece


def load_order(tables: list[str], keys: list[ForeignKey]) -> list[str]:
    """Parents before children; a cycle keeps the remaining tables in name order."""
    lowered = {t.lower(): t for t in tables}
    needs = {t.lower(): {k.parent.lower() for k in keys if k.child.lower() == t.lower()
                         and k.parent.lower() in lowered and k.parent.lower() != t.lower()}
             for t in tables}  # fmt: skip
    order: list[str] = []
    while needs:
        ready = sorted(t for t, parents in needs.items() if not parents & needs.keys())
        if not ready:
            ready = sorted(needs)  # a cycle: the target must defer its checks
        for table in ready:
            order.append(lowered[table])
            del needs[table]
    return order


def write_csvs(folder: Path, piece: Slice, order: list[str]) -> list[str]:
    if folder.exists() and any(folder.iterdir()):
        raise bad_input("BAD_INPUT", f"{folder} is not empty.", "Give a new or empty folder.")
    written = []
    for number, table in enumerate(order, start=1):
        name = f"{number:02d}_{re.sub(r'[^A-Za-z0-9_.-]', '_', table)}.csv"
        with (
            write_atomic(folder / name) as staged,
            staged.open("w", encoding="utf-8-sig", newline="") as handle,
        ):
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(piece.columns[table])
            writer.writerows(["" if v is None else v for v in row] for row in piece.rows[table])
        written.append(name)
    return written


def write_target(con: Any, engine: str, schema: str | None, piece: Slice, order: list[str],
                 truncate: bool) -> None:  # fmt: skip
    cursor = con.cursor()
    try:
        names = {t: (full_name(engine, schema, t) if schema else quote_ident(engine, t))
                 for t in order}  # fmt: skip
        if truncate:
            for table in reversed(order):
                cursor.execute(f"DELETE FROM {names[table]}")
        for table in order:
            columns = ", ".join(quote_ident(engine, c) for c in piece.columns[table])
            marks = ", ".join("?" for _ in piece.columns[table])
            sql = bind(engine, f"INSERT INTO {names[table]} ({columns}) VALUES ({marks})")
            rows = [tuple(bindable(engine, v) for v in row) for row in piece.rows[table]]
            try:
                cursor.executemany(sql, rows)
            except Exception as exc:  # boundary: the driver's refusal, named by table
                first = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
                raise UtilError(
                    "LOAD_FAILED",
                    EXIT_FAILED,
                    f"{table}: {first[:200]}",
                    "Nothing was kept. Check the target's tables.",
                ) from None
        con.commit()
    except BaseException:
        with contextlib.suppress(Exception):
            con.rollback()
        raise
    finally:
        cursor.close()


def work(ctx: Ctx) -> None:
    env, args, report = ctx.env, ctx.args, ctx.report
    env.require("SUBSET_SOURCE")
    if not args.start:
        raise bad_input(
            "BAD_INPUT", "Give --start, the table to begin from.", "e.g. --start orders"
        )
    target_url = env.text("SUBSET_TARGET")
    if not args.dry_run and not args.out and not target_url:
        raise bad_input("MISSING_SETTING", "Say where the slice goes.",
                        "Set SUBSET_TARGET, or give --out FOLDER.")  # fmt: skip
    timeout = env.seconds("SUBSET_TIMEOUT", 15.0)
    source, engine = open_database(ctx, env.text("SUBSET_SOURCE"),
                                   env.secret("SUBSET_SOURCE_PASSWORD"), timeout,
                                   keys=SOURCE_KEYS)  # fmt: skip
    schema = db_schema(engine, args.schema or env.text("SUBSET_SCHEMA") or None, source)
    tables = {t.lower(): t for t in table_names(source, engine, schema)}
    start = tables.get(args.start.strip('"').lower())
    if start is None:
        raise bad_input("BAD_INPUT", f"No table {args.start} in {schema}.",
                        "Check --start and SUBSET_SCHEMA.")  # fmt: skip
    keys = foreign_keys(source, engine, schema)
    sql = f"SELECT * FROM {full_name(engine, schema, start)}"
    if args.where:
        sql += f" WHERE {args.where}"
    start_rows = select(source, engine, limited(engine, sql, args.limit or 100))
    piece = grow(source, engine, schema, keys, start, start_rows, args.children,
                 args.child_limit, env.integer("SUBSET_MAX_ROWS", 100_000, low=1))  # fmt: skip
    order = load_order(list(piece.rows), keys)
    counts = {t: len(piece.rows[t]) for t in order}
    report.say(f"{engine} {schema}: {piece.total():,} rows in {len(order)} tables, load order:")
    for table in order:
        report.say(f"  {table:<30} {counts[table]:>8,}")
    report.result.update({"engine": engine, "schema": schema, "order": order, "rows": counts,
                          "foreign_keys": len(keys)})  # fmt: skip
    if args.dry_run:
        report.say("dry run: nothing written")
        return
    if args.out:
        report.result["files"] = write_csvs(Path(args.out).expanduser(), piece, order)
        report.say(f"wrote {len(order)} CSV files to {args.out}")
        return
    target, target_engine = open_database(ctx, target_url, env.secret("SUBSET_TARGET_PASSWORD"),
                                          timeout, write=True, keys=TARGET_KEYS)  # fmt: skip
    write_target(target, target_engine, args.target_schema, piece, order, args.truncate)
    report.say(f"copied {piece.total():,} rows into the target")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--start", help="table to begin from")
    parser.add_argument("--where", help="SQL condition for the start rows")
    parser.add_argument("--limit", type=int, help="start rows (default 100)")
    parser.add_argument("--children", type=int, default=0,
                        help="levels of child rows to add (default 0: parents only)")  # fmt: skip
    parser.add_argument("--child-limit", type=int, default=1000,
                        help="most child rows per table per step (default 1000)")  # fmt: skip
    parser.add_argument("--schema", help="schema to follow (default SUBSET_SCHEMA or the login's)")
    parser.add_argument("--target-schema", help="schema of the tables on the target")
    parser.add_argument("--truncate", action="store_true", help="empty the target tables first")
    parser.add_argument("--out", help="write one CSV per table to this folder instead")
    parser.add_argument("--dry-run", action="store_true", help="show the slice, write nothing")


def check_offline(report: Report) -> None:
    for module in ("oracledb", "psycopg", "pymysql", "pymssql"):
        need(module)
    keys = [ForeignKey("lines", ("order_id",), "orders", ("id",)),
            ForeignKey("orders", ("customer_id",), "customers", ("id",))]  # fmt: skip
    assert load_order(["lines", "orders", "customers"], keys) == ["customers", "orders", "lines"]
    report.say("drivers and load order: ok")


def main(argv: list[str] | None = None, environ: MutableMapping[str, str] | None = None) -> int:
    return run(
        "Subset: copy a small, referentially consistent slice of a database.",
        work,
        argv=argv,
        environ=environ,
        shape="check",
        add_arguments=add_arguments,
        self_check=check_offline,
        rules=db_rules(*EITHER),
    )


if __name__ == "__main__":
    sys.exit(main())
