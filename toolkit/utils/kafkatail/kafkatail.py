"""Kafka tail.

Prints the messages on a Kafka topic, so "did my event arrive, and what did it look like?"
takes one command. Start from the beginning, the end, the last N messages per partition, an
offset, a point in time or an age such as 15m (minutes ago); keep only messages that contain
some text or whose JSON field has a value; and see each message's partition, offset, time,
key, headers and value. JSON is pretty printed, and Avro in the Confluent wire format is
decoded with the schema from your Schema Registry. Read-only: it joins with a throwaway
consumer group and never commits an offset, so it cannot move any real consumer.

Run it with::

    uv run kafkatail.py orders
    uv run kafkatail.py orders --from 15m --where status=FAILED
    uv run kafkatail.py orders --from end --follow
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
import io  # noqa: E402
import logging  # noqa: E402
import struct  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402
import uuid  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402

# --- kafka block: begin (from template/blocks/kafka.py; do not edit) ---
KAFKA_PREFIX = SCRIPT_NAME.upper()  # of the carrier's settings: KAFKATAIL_BOOTSTRAP, ...
SECURITY = ("plaintext", "ssl", "sasl_plaintext", "sasl_ssl")
MECHANISMS = ("plain", "scram-sha-256", "scram-sha-512")

KAFKA_RULES = (
    (r"SASL authentication|Authentication failed|_AUTHENTICATION|SSL handshake",
     "LOGIN_FAILED", EXIT_REFUSED, "The broker refused the login",
     f"Check {KAFKA_PREFIX}_USER, {KAFKA_PREFIX}_PASSWORD, {KAFKA_PREFIX}_MECHANISM and "
     f"{KAFKA_PREFIX}_SECURITY."),
    (r"AUTHORIZATION_FAILED|not authorized", "DENIED", EXIT_REFUSED,
     "The login may not do this", "Ask for the ACLs the README lists."),
    (r"_TRANSPORT|_ALL_BROKERS_DOWN|Timed out|_TIMED_OUT|_RESOLVE|Failed to resolve",
     "CANNOT_CONNECT", EXIT_FAILED, "No broker answered",
     network_hint(f"{KAFKA_PREFIX}_BOOTSTRAP", f"{KAFKA_PREFIX}_SECURITY")),
    (r"ssl\.(?:key|certificate|ca)\.location failed", "BAD_CLIENT_CERT", EXIT_INPUT,
     "The client certificate, its key or the CA cannot be read",
     f"Check {KAFKA_PREFIX}_CLIENT_CERT, {KAFKA_PREFIX}_CLIENT_KEY, "
     f"{KAFKA_PREFIX}_CLIENT_KEY_PASSWORD and {KAFKA_PREFIX}_CA (PEM files)."),
)  # fmt: skip
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *KAFKA_ERRORS).
KAFKA_ERRORS = (
    *((code, exit_code, f"{meaning}.", hint) for _, code, exit_code, meaning, hint in KAFKA_RULES),
    ("FILE_NOT_FOUND", EXIT_INPUT,
     "A CA, certificate or key file the settings name does not exist.",
     f"Check {KAFKA_PREFIX}_CA, {KAFKA_PREFIX}_CLIENT_CERT and {KAFKA_PREFIX}_CLIENT_KEY."),
)  # fmt: skip


def kafka_config(env: Env, timeout: float) -> dict[str, Any]:
    """The client settings every Kafka client of the carrier starts from."""
    p = KAFKA_PREFIX
    env.require(f"{p}_BOOTSTRAP")
    user = env.get(f"{p}_USER")
    security = env.choice(f"{p}_SECURITY", SECURITY, "sasl_ssl" if user else "plaintext")
    mechanism = env.choice(f"{p}_MECHANISM", MECHANISMS, "plain")
    config: dict[str, Any] = {
        "bootstrap.servers": env.text(f"{p}_BOOTSTRAP"),
        "security.protocol": security.upper(),
        "client.id": f"toft-kit-{SCRIPT_NAME}",
        "socket.timeout.ms": int(timeout * 1000),
    }
    if security.startswith("sasl"):
        env.require(f"{p}_USER", f"{p}_PASSWORD")
        config |= {
            "sasl.mechanism": mechanism.upper(),
            "sasl.username": user,
            "sasl.password": env.secret(f"{p}_PASSWORD"),
        }
    elif user:
        raise bad_input(
            "BAD_SETTING",
            f"{p}_USER is set but {p}_SECURITY={security} has no login.",
            f"Set {p}_SECURITY to sasl_ssl or sasl_plaintext, or empty {p}_USER.",
        )
    if security in ("ssl", "sasl_ssl"):
        ca = env.path(f"{p}_CA", must_exist=True)
        cert = env.path(f"{p}_CLIENT_CERT", must_exist=True)
        key = env.path(f"{p}_CLIENT_KEY", must_exist=True)
        if ca:
            config["ssl.ca.location"] = str(ca)
        if bool(cert) != bool(key):
            raise bad_input("MISSING_SETTING", f"Set both {p}_CLIENT_CERT and {p}_CLIENT_KEY.")
        if cert and key:
            config |= {"ssl.certificate.location": str(cert), "ssl.key.location": str(key)}
            password = env.secret(f"{p}_CLIENT_KEY_PASSWORD")
            if password:
                config["ssl.key.password"] = password
        if not env.boolean(f"{p}_VERIFY", True):
            config |= {
                "enable.ssl.certificate.verification": False,
                "ssl.endpoint.identification.algorithm": "none",
            }
    return config


class BrokerErrors:
    """librdkafka tells a refused login only to the client's error_cb (the call that failed
    says just that no broker answered) and writes its own log lines to stderr. Made on a
    client's settings, this keeps the first and silences the second; inside talking(), a
    failed call stops with both, so the rules see the real reason."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.seen: list[str] = []
        config["error_cb"] = self.record
        quiet = logging.getLogger(f"kit.{SCRIPT_NAME}")
        if not quiet.handlers:  # one per process, however often main() runs
            quiet.addHandler(logging.NullHandler())
        quiet.propagate = False
        config["logger"] = quiet

    def record(self, error: Any) -> None:
        self.seen.append(f"{error.name()}: {error.str()}" if hasattr(error, "name") else str(error))

    @contextlib.contextmanager
    def talking(self, client: Any) -> Iterator[None]:
        try:
            yield
        except (need("confluent_kafka").KafkaException, TimeoutError) as exc:
            with contextlib.suppress(Exception):
                client.poll(0.2)  # error_cb runs only while the client polls
            raise RuntimeError("; ".join([*dict.fromkeys(self.seen)][:5] + [str(exc)])) from None


def kafka_admin() -> Any:
    """confluent_kafka.admin (a submodule the package does not import on its own)."""
    need("confluent_kafka")
    return importlib.import_module("confluent_kafka.admin")


def make_admin(config: dict[str, Any]) -> Any:
    """The admin client, under a name of its own so a test can stand in for the cluster."""
    return kafka_admin().AdminClient(config)


def kafka_self_check(report: Report) -> None:
    """--self-test: the client library loads; no broker needed."""
    kafka = need("confluent_kafka")
    report.say(f"confluent-kafka {kafka.version()[0]}: ok")


def wait(future: Any, timeout: float) -> Any:
    """A confluent_kafka future's result; its KafkaException carries the broker's error name.
    A future still pending after ``timeout`` means no broker answered: CANNOT_CONNECT."""
    try:
        return future.result(timeout=timeout)
    except TimeoutError:
        raise TimeoutError(f"Timed out after {timeout:g} s: no broker answered") from None


# --- kafka block: end ---


# --- schema registry block: begin (from template/blocks/schema_registry.py; do not edit) ---
REGISTRY_PREFIX = f"{SCRIPT_NAME.upper()}_REGISTRY"  # of the carrier's settings


def schema_registry_errors(prefix: str = REGISTRY_PREFIX) -> tuple[ErrorRow, ...]:
    """The block's rows for the carrier's ERRORS table, their hints naming the settings that
    start with ``prefix``: ERRORS = (..., *SCHEMA_REGISTRY_ERRORS), or
    *schema_registry_errors("X") for a carrier whose settings are X_URL, X_USER..."""
    return (
        ("LOGIN_FAILED", EXIT_REFUSED, "The registry refused the login.",
         f"Check {prefix}_USER and {prefix}_PASSWORD."),
        ("DENIED", EXIT_REFUSED, "The login may not read the schema.",
         "Ask for read access to its subject."),
        ("UNREACHABLE", EXIT_FAILED, "The registry did not answer.",
         network_hint(f"{prefix}_URL")),
        ("NO_SCHEMA_ID", EXIT_INPUT, "The registry has no schema with this id.",
         "Is this the registry the producer used?"),
        ("REGISTRY_ERROR", EXIT_FAILED, "The registry answered with an error.",
         "Check its health and logs."),
        ("FILE_NOT_FOUND", EXIT_INPUT, "The registry's CA file does not exist.",
         f"Check {prefix}_CA."),
    )  # fmt: skip


SCHEMA_REGISTRY_ERRORS = schema_registry_errors()


class RegistryError(Exception):
    """A registry answer other than 2xx, 401 and 403: its HTTP status and error_code."""

    def __init__(self, status: int, code: int, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Registry:
    url: str
    auth: tuple[str, str] | None
    ca: Path | None
    verify: bool
    timeout: float
    prefix: str  # of its settings, for the hints: AVRODECODE_REGISTRY


def registry_from(
    env: Env, timeout: float, prefix: str = REGISTRY_PREFIX, ca_fallback: str = ""
) -> Registry | None:
    """The registry ``<prefix>_URL`` names, with ``_USER``, ``_PASSWORD``, ``_CA`` (or the
    ``ca_fallback`` setting when that is empty) and ``_VERIFY``; None when the URL is empty."""
    url = env.text(f"{prefix}_URL")
    if not url:
        return None
    if not re.match(r"https?://", url, re.IGNORECASE):
        raise bad_input("BAD_SETTING", f"{prefix}_URL must start with http:// or https://.")
    user = env.get(f"{prefix}_USER")
    password = env.secret(f"{prefix}_PASSWORD")
    if bool(user) != bool(password):
        raise bad_input("MISSING_SETTING", f"Set both {prefix}_USER and {prefix}_PASSWORD.")
    auth = (user, password) if user and password else None
    ca = env.path(f"{prefix}_CA", must_exist=True)
    if ca is None and ca_fallback:
        ca = env.path(ca_fallback, must_exist=True)
    verify = env.boolean(f"{prefix}_VERIFY", True)
    return Registry(url.rstrip("/"), auth, ca, verify, timeout, prefix)


def call(registry: Registry, method: str, path: str, body: Any = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(registry.url + path, data=data, method=method)
    request.add_header("Accept", "application/vnd.schemaregistry.v1+json, application/json")
    if data is not None:
        request.add_header("Content-Type", "application/vnd.schemaregistry.v1+json")
    if registry.auth:
        token = base64.b64encode(":".join(registry.auth).encode("utf-8")).decode("ascii")
        request.add_header("Authorization", f"Basic {token}")
    context = tls_context(str(registry.ca) if registry.ca else None, registry.verify)
    try:
        with open_url(request, registry.timeout, context) as response:
            return json.loads(response.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise UtilError("LOGIN_FAILED" if exc.code == 401 else "DENIED", EXIT_REFUSED,
                            f"The registry answered {exc.code}.",
                            f"Check {registry.prefix}_USER and {registry.prefix}_PASSWORD.",
                            ) from None  # fmt: skip
        try:
            detail = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            detail = {}
        detail = detail if isinstance(detail, dict) else {}
        raise RegistryError(exc.code, int(detail.get("error_code") or exc.code),
                            str(detail.get("message") or exc.reason)) from None  # fmt: skip
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise UtilError("UNREACHABLE", EXIT_FAILED, f"The registry did not answer ({reason}).",
                        network_hint(f"{registry.prefix}_URL")) from None  # fmt: skip


def schema_by_id(registry: Registry, schema_id: int) -> tuple[str, Any]:
    """The schema with ``schema_id`` and its type (AVRO, JSON or PROTOBUF); Avro and JSON
    schemas come parsed, Protobuf as its text."""
    try:
        answer = call(registry, "GET", f"/schemas/ids/{schema_id}")
    except RegistryError as exc:
        if exc.status == 404:
            raise bad_input("NO_SCHEMA_ID", f"The registry has no schema id {schema_id}.",
                            "Is this the registry the producer used?") from None  # fmt: skip
        raise UtilError("REGISTRY_ERROR", EXIT_FAILED,
                        f"The registry answered {exc.status}: {exc.message}") from None  # fmt: skip
    kind = str(answer.get("schemaType") or "AVRO").upper()
    text = str(answer.get("schema", ""))
    return kind, (json.loads(text) if kind in ("AVRO", "JSON") else text)


def segment(text: str) -> str:
    return urllib.parse.quote(text, safe="")


# --- schema registry block: end ---

_AGE = re.compile(r"^-?(\d+)([smhd])$")
_AGE_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}

EXAMPLES = (
    ("uv run kafkatail.py orders", "the last 10 messages of each partition"),
    ("uv run kafkatail.py orders --from 15m --where status=FAILED", "recent failures only"),
    ("uv run kafkatail.py orders --from 2026-12-05T08:00:00Z --max 5", "from a point in time"),
    ("uv run kafkatail.py orders --partitions 2 --from 41870 --max 1", "one message by offset"),
    ("uv run kafkatail.py orders --from end --follow", "wait for new messages (Ctrl+C stops)"),
)

ERRORS = (
    ("MISSING_INPUT", 2, "No topic given.", "uv run kafkatail.py <topic> (or KAFKATAIL_TOPIC)"),
    ("MISSING_SETTING", 2, "KAFKATAIL_BOOTSTRAP (or a login value) is not set.",
     "Set KAFKATAIL_BOOTSTRAP, and KAFKATAIL_USER with KAFKATAIL_PASSWORD for a login."),
    (
        "BAD_FROM",
        2,
        "--from is not a position this utility knows.",
        "Use beginning, end, end-N, an offset, an ISO time or an age like 15m.",
    ),
    ("NO_TOPIC", 2, "The topic does not exist (or this login cannot see it).", "Check the name."),
    ("NO_PARTITION", 2, "A partition in --partitions does not exist.", "The message lists them."),
    ("BAD_SETTING", 2, "A setting cannot be read: a login without SASL, or --where.",
     "The message names the setting."),
    *KAFKA_ERRORS,
    *SCHEMA_REGISTRY_ERRORS,
)  # fmt: skip


def consumer_config(env: Env, timeout: float) -> dict[str, Any]:
    """The kafka block's settings, for a consumer in a group of its own that commits nothing."""
    return kafka_config(env, timeout) | {
        "group.id": f"kit-kafkatail-{uuid.uuid4().hex[:12]}",
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "auto.offset.reset": "earliest",
        "session.timeout.ms": max(6000, int(timeout * 1000)),
    }


def make_consumer(config: dict[str, Any]) -> Any:
    return need("confluent_kafka").Consumer(config)


@dataclass
class Decoder:
    registry: Registry | None
    report: Report
    schemas: dict[int, Any] = field(default_factory=dict)
    warned: bool = False

    def decode(self, raw: bytes | None) -> dict[str, Any]:
        if raw is None:
            return {"format": "null", "value": None}
        if len(raw) > 5 and raw[0] == 0:
            schema_id = struct.unpack(">I", raw[1:5])[0]
            if not self.registry:
                if not self.warned:
                    self.report.warn(
                        "Avro messages found; set KAFKATAIL_REGISTRY_URL to decode them."
                    )
                    self.warned = True
                return {"format": "avro?", "schema_id": schema_id, "value": raw.hex()}
            fastavro = need("fastavro")
            if schema_id not in self.schemas:
                kind, schema = schema_by_id(self.registry, schema_id)
                self.schemas[schema_id] = fastavro.parse_schema(schema) if kind == "AVRO" else kind
            schema = self.schemas[schema_id]
            if isinstance(schema, str):  # a JSON Schema or Protobuf message: shown as it came
                return {"format": f"{schema.lower()}?", "schema_id": schema_id, "value": raw.hex()}
            value = fastavro.schemaless_reader(io.BytesIO(raw[5:]), schema)
            return {"format": "avro", "schema_id": schema_id, "value": value}
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return {"format": "binary", "value": raw.hex()}
        if "\x00" in text:
            return {"format": "binary", "value": raw.hex()}
        try:
            return {"format": "json", "value": json.loads(text)}
        except ValueError:
            return {"format": "text", "value": text}


def start_offsets(
    consumer: Any, topic: str, partitions: list[int], start: str, timeout: float
) -> dict[int, tuple[int, int]]:
    """partition -> (first offset to read, high watermark when we started)."""
    tp = need("confluent_kafka").TopicPartition
    marks = {p: consumer.get_watermark_offsets(tp(topic, p), timeout=timeout) for p in partitions}
    text = start.strip().lower()
    when: datetime | None = None
    if text in ("beginning", "earliest"):
        return {p: (low, high) for p, (low, high) in marks.items()}
    if text in ("end", "latest"):
        return {p: (high, high) for p, (low, high) in marks.items()}
    if match := re.fullmatch(r"end-(\d+)", text):
        back = int(match.group(1))
        return {p: (max(low, high - back), high) for p, (low, high) in marks.items()}
    if re.fullmatch(r"\d+", text):
        return {p: (min(max(int(text), low), high), high) for p, (low, high) in marks.items()}
    if match := _AGE.match(text):
        when = datetime.now(UTC) - timedelta(**{_AGE_UNITS[match.group(2)]: int(match.group(1))})
    else:
        try:
            when = datetime.fromisoformat(start.strip().replace("Z", "+00:00"))
        except ValueError:
            raise bad_input(
                "BAD_FROM",
                f"Cannot read --from {start!r}.",
                "Use beginning, end, end-N, an offset, an ISO time or an age like 15m.",
            ) from None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
    stamp = int(when.timestamp() * 1000)
    found = consumer.offsets_for_times([tp(topic, p, stamp) for p in partitions], timeout=timeout)
    result: dict[int, tuple[int, int]] = {}
    for item in found:
        low, high = marks[item.partition]
        result[item.partition] = (high if item.offset < 0 else item.offset, high)
    return result


def lookup(value: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def matches(entry: dict[str, Any], grep: str | None, where: list[tuple[str, str]]) -> bool:
    if grep:
        text = json.dumps([entry.get("key"), entry["value"]], default=str, ensure_ascii=False)
        if grep.lower() not in text.lower():
            return False
    for path, wanted in where:
        found = lookup(entry["value"], path)
        if found is None or str(found).lower() != wanted.lower():
            return False
    return True


def _text(raw: bytes | None) -> str | None:
    if raw is None:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.hex()


def as_entry(message: Any, decoder: Decoder) -> dict[str, Any]:
    kind, stamp = message.timestamp()
    entry: dict[str, Any] = {
        "partition": message.partition(),
        "offset": message.offset(),
        "timestamp": (
            datetime.fromtimestamp(stamp / 1000, UTC).isoformat(timespec="milliseconds")
            if kind and stamp > 0
            else None
        ),
        "key": _text(message.key()),
        "headers": {k: _text(v) for k, v in (message.headers() or [])},
    }
    entry |= decoder.decode(message.value())
    return entry


def show(entry: dict[str, Any], report: Report) -> None:
    head = f"p{entry['partition']}@{entry['offset']}  {entry['timestamp'] or '-'}"
    if entry["key"] is not None:
        head += f"  key={entry['key']}"
    if entry["headers"]:
        head += "  headers=" + ",".join(f"{k}={v}" for k, v in entry["headers"].items())
    report.say(f"{head}  [{entry['format']}]")
    value = entry["value"]
    if isinstance(value, (dict, list)):
        for line in json.dumps(value, indent=2, ensure_ascii=False, default=str).splitlines():
            report.say(f"  {line}")
    else:
        report.say(f"  {value}")


def work(ctx: Ctx) -> None:
    env, args, report = ctx.env, ctx.args, ctx.report
    topic = args.topic or env.text("KAFKATAIL_TOPIC")
    if not topic:
        raise bad_input("MISSING_INPUT", "Name a topic.", "uv run kafkatail.py <topic>")
    timeout = env.seconds("KAFKATAIL_TIMEOUT", 10.0)
    limit = args.max if args.max is not None else env.integer("KAFKATAIL_MAX", 100, 1, 1_000_000)
    start = args.start or env.text("KAFKATAIL_FROM", "end-10")
    where: list[tuple[str, str]] = []
    for item in args.where or []:
        path, sep, value = item.partition("=")
        if not sep or not path.strip():
            raise bad_input("BAD_SETTING", f"--where {item!r} must look like field=value.")
        where.append((path.strip(), value.strip()))
    config = consumer_config(env, timeout)
    # KAFKATAIL_CA, which debox read the registry with, still serves it when it has none.
    decoder = Decoder(registry_from(env, timeout, ca_fallback="KAFKATAIL_CA"), report)

    errors = BrokerErrors(config)
    consumer = make_consumer(config)
    ctx.stack.callback(consumer.close)
    with errors.talking(consumer):
        metadata = consumer.list_topics(topic, timeout=timeout).topics.get(topic)
    if metadata is None or metadata.error is not None:
        detail = metadata.error.str() if metadata is not None else "missing"
        if "authoriz" in detail.lower():
            raise UtilError("DENIED", EXIT_REFUSED, f"No access to topic {topic}: {detail}.")
        raise bad_input("NO_TOPIC", f"Topic {topic} does not exist ({detail}).")
    available = sorted(metadata.partitions)
    wanted_text = args.partitions or env.text("KAFKATAIL_PARTITIONS")
    partitions = available
    if wanted_text:
        try:
            partitions = [int(p) for p in wanted_text.split(",") if p.strip()]
        except ValueError:
            raise bad_input("BAD_SETTING", "Partitions must be numbers, e.g. 0,2.") from None
        missing = [p for p in partitions if p not in available]
        if missing:
            raise bad_input(
                "NO_PARTITION",
                f"No partition {missing} in {topic}; it has {available[0]}-{available[-1]}.",
            )
    positions = start_offsets(consumer, topic, partitions, start, timeout)
    tp = need("confluent_kafka").TopicPartition
    consumer.assign([tp(topic, p, first) for p, (first, _) in positions.items()])
    pending = {p for p, (first, high) in positions.items() if first < high}
    report.say(
        f"{topic}: partitions {','.join(map(str, partitions))}, from {start}, "
        f"{sum(h - f for f, h in positions.values()):,} messages behind the end"
    )
    report.say("")

    messages: list[dict[str, Any]] = []
    seen = 0
    group_warned = False
    idle_since = time.monotonic()
    while len(messages) < limit and (pending or args.follow):
        message = consumer.poll(0.5)
        if message is None:
            if not args.follow and time.monotonic() - idle_since > timeout:
                report.warn(f"No message for {timeout:g} s; stopped before the end.")
                break
            continue
        idle_since = time.monotonic()
        if message.error() is not None:
            error = message.error()
            codes = need("confluent_kafka").KafkaError
            if error.code() == codes._PARTITION_EOF:
                continue
            if error.code() == codes.GROUP_AUTHORIZATION_FAILED:
                # librdkafka looks up the group even for assigned partitions; we never use it.
                if not group_warned:
                    report.warn("No rights on consumer groups; reading without one.")
                    group_warned = True
                continue
            raise need("confluent_kafka").KafkaException(error)
        seen += 1
        partition, offset = message.partition(), message.offset()
        if partition in pending and offset + 1 >= positions[partition][1]:
            pending.discard(partition)
        entry = as_entry(message, decoder)
        if matches(entry, args.grep, where):
            messages.append(entry)
            show(entry, report)
    report.result.update(
        {
            "topic": topic,
            "partitions": partitions,
            "from": start,
            "start_offsets": {str(p): first for p, (first, _) in positions.items()},
            "read": seen,
            "messages": messages,
        }
    )
    if not messages:
        report.warn(
            "No message matched."
            if seen
            else "No message to read; try --from beginning or --follow."
        )
    report.say(f"{len(messages):,} shown of {seen:,} read")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("topic", nargs="?", help="the topic (KAFKATAIL_TOPIC)")
    parser.add_argument(
        "--from",
        dest="start",
        help="beginning, end, end-N, an offset, an ISO time or an age like 15m (default end-10)",
    )
    parser.add_argument("--partitions", help="partitions to read, e.g. 0,2 (default all)")
    parser.add_argument("--max", type=int, help="messages to print at most (default 100)")
    parser.add_argument("--grep", help="keep messages whose key or value contains this text")
    parser.add_argument(
        "--where", action="append", help="keep messages whose JSON/Avro field equals a value"
    )
    parser.add_argument("--follow", action="store_true", help="keep waiting for new messages")


def check_offline(report: Report) -> None:
    kafka = need("confluent_kafka")
    need("fastavro")
    report.say(f"confluent-kafka {kafka.version()[0]}, librdkafka {kafka.libversion()[0]}: ok")


def main(argv: list[str] | None = None, environ: MutableMapping[str, str] | None = None) -> int:
    return run(
        "Kafka tail: print a topic's messages from an offset, a time or the end.",
        work,
        argv=argv,
        environ=environ,
        shape="check",
        add_arguments=add_arguments,
        self_check=check_offline,
        rules=KAFKA_RULES,
    )


if __name__ == "__main__":
    sys.exit(main())
