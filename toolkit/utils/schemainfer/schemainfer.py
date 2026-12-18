"""Schema infer.

Writes the CREATE TABLE for a data file, so loading a partner's CSV starts with a table that
fits it: column types from the data (integers, decimals with their precision and scale, dates,
timestamps, booleans, text), text lengths rounded up to sensible sizes, and NOT NULL only where
no empty value was seen. Oracle, PostgreSQL, SQL Server, MySQL and Spark (Delta/Hive) dialects;
names that need it are quoted the way each database wants.

Run it with::

    uv run schemainfer.py customers.csv --dialect oracle
    uv run schemainfer.py 'exports/*.parquet' --dialect all --table stg_orders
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

import codecs  # noqa: E402
import csv  # noqa: E402
import gzip  # noqa: E402
import shutil  # noqa: E402
import unicodedata  # noqa: E402

# --- data reader block: begin (from template/blocks/data_reader.py; do not edit) ---
# Reads CSV, Parquet, JSON and Excel into DuckDB the same way in every data utility.
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *READER_ERRORS).
READER_ERRORS = (
    ("FILE_NOT_FOUND", EXIT_INPUT, "The input (or glob) matches nothing.",
     "Check the path; quote globs."),
    ("UNREADABLE", EXIT_INPUT, "The input could not be parsed.",
     "Try --format, --encoding or --delimiter."),
    ("UNSUPPORTED_FORMAT", EXIT_INPUT, "Avro, ORC and .xls inputs are not read.",
     "Convert the file first."),
    ("NO_SHEET", EXIT_INPUT, "The workbook has no sheet with that name.",
     "The message lists its sheets."),
)  # fmt: skip
CSV_SUFFIXES = (".csv", ".tsv", ".txt", ".psv", ".dat")
JSON_SUFFIXES = (".json", ".jsonl", ".ndjson")
EXCEL_SUFFIXES = (".xlsx", ".xlsm")
PARQUET_SUFFIXES = (".parquet", ".pq")
FORMATS = ("csv", "parquet", "json", "excel")


def kind_of(path: str, forced: str | None = None) -> str:
    if forced:
        return forced
    name = path.lower().removesuffix(".gz").removesuffix(".zst")
    suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if suffix in PARQUET_SUFFIXES:
        return "parquet"
    if suffix in JSON_SUFFIXES:
        return "json"
    if suffix in EXCEL_SUFFIXES:
        return "excel"
    if suffix in (".avro", ".orc", ".xls"):
        raise bad_input("UNSUPPORTED_FORMAT", f"{suffix} files are not read; convert them first.")
    return "csv"


def scratch(ctx: Ctx) -> Path:
    folder = Path(tempfile.mkdtemp(prefix=f"{SCRIPT_NAME}-"))
    ctx.stack.callback(shutil.rmtree, folder, True)
    return folder


def excel_to_csv(
    path: Path, sheet: str | None, folder: Path, seen: dict[str, Any] | None = None
) -> Path:
    """One sheet of a workbook as a UTF-8 CSV in ``folder``; ``seen`` gets the sheet read and
    every sheet's name."""
    openpyxl = need("openpyxl")
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        chosen = sheet or book.sheetnames[0]
        if chosen not in book.sheetnames:
            raise bad_input(
                "NO_SHEET", f"No sheet {chosen!r}; it has {', '.join(book.sheetnames)}."
            )
        if seen is not None:
            seen.update(sheet=chosen, sheets=list(book.sheetnames))
        target = folder / f"{path.stem}.csv"
        with target.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            width = 0
            for row in book[chosen].iter_rows(values_only=True):
                width = width or len(row)  # read-only mode drops empty trailing cells: pad back
                cells = ["" if v is None else v for v in row]
                writer.writerow(cells + [""] * (width - len(cells)))
        return target
    finally:
        book.close()


def to_utf8(path: Path, encoding: str, folder: Path) -> Path:
    """DuckDB reads UTF-8 CSV; Python knows every codec (cp1258, latin-1, utf-16...)."""
    try:
        codecs.lookup(encoding)
    except LookupError:
        raise bad_input("BAD_SETTING", f"Unknown encoding {encoding!r}.") from None
    target = folder / path.name.removesuffix(".gz")
    opener = gzip.open if path.suffix == ".gz" else open
    with (
        opener(path, "rt", encoding=encoding, errors="replace", newline="") as src,
        target.open("w", encoding="utf-8", newline="") as dst,
    ):
        for line in src:  # cp1258 keeps tones as combining marks: compose them (NFC)
            dst.write(unicodedata.normalize("NFC", line))
    return target


def open_source(
    ctx: Ctx,
    con: Any,
    target: str,
    *,
    fmt: str | None = None,
    sheet: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    seen: dict[str, Any] | None = None,
) -> Any:
    """A DuckDB relation over a file or a quoted glob. ``seen``, when given, gets what was
    read: the file DuckDB read (``source``, a UTF-8 copy for another encoding), or a
    workbook's sheet and sheet names."""
    path = Path(target).expanduser()
    is_glob = any(ch in target for ch in "*?[")
    if not is_glob and not path.is_file():
        raise bad_input("FILE_NOT_FOUND", f"{target} does not exist or is not a file.")
    kind = kind_of(target, fmt)
    source = str(path)
    try:
        if kind == "excel":
            sheet_csv = excel_to_csv(path, sheet, scratch(ctx), seen)
            return con.read_csv(str(sheet_csv), delimiter=",", header=True, quotechar='"')
        if kind == "parquet":
            return con.read_parquet(source)
        if kind == "json":
            return con.read_json(source)
        if encoding and encoding.lower().replace("-", "").replace("_", "") not in (
            "utf8",
            "utf8sig",
        ):
            if is_glob:
                raise bad_input("BAD_SETTING", "--encoding works on one file, not a glob.")
            source = str(to_utf8(path, encoding, scratch(ctx)))
        if seen is not None:
            seen["source"] = source
        options = {"delimiter": delimiter} if delimiter else {}
        return con.read_csv(source, **options)
    except UtilError:
        raise
    except Exception as exc:  # noqa: BLE001 - DuckDB errors become one clear message
        first = clip(str(exc), (), 300) or type(exc).__name__
        if "No files found" in first:
            raise bad_input("FILE_NOT_FOUND", f"{target} matches no file.") from None
        raise bad_input(
            "UNREADABLE",
            f"Could not read {target} as {kind}: {first}",
            "Check the extension or --format; for old CSV exports try --encoding cp1258.",
        ) from None


def query(con: Any, sql: str, params: list[Any] | None = None) -> list[tuple]:
    """Run on its own cursor and read every row (DuckDB 2 refuses unfinished results)."""
    cursor = con.cursor()
    try:
        return cursor.execute(sql, params or []).fetchall()
    finally:
        cursor.close()


def quote_name(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def write_excel(con: Any, table: str, staging: Path, sheet: str) -> None:
    """Stream ``table`` into one sheet of a new workbook (write-only, so rows never pile up)."""
    openpyxl = need("openpyxl")
    book = openpyxl.Workbook(write_only=True)
    page = book.create_sheet(sheet)
    cursor = con.cursor()
    try:
        cursor.execute(f"SELECT * FROM {quote_name(table)}")
        page.append([d[0] for d in cursor.description])
        while rows := cursor.fetchmany(10_000):
            for row in rows:
                page.append(list(row))
    finally:
        cursor.close()
    book.save(str(staging))


def add_reader_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--format", choices=FORMATS, help="override the file extension")
    parser.add_argument("--sheet", help="Excel sheet (default the first)")
    parser.add_argument("--encoding", help="CSV encoding, e.g. cp1258, latin-1, utf-16")
    parser.add_argument("--delimiter", help="CSV delimiter when the guess is wrong, e.g. ';'")


def source_from_args(ctx: Ctx, con: Any, target: str) -> Any:
    a = ctx.args
    return open_source(ctx, con, target, fmt=a.format, sheet=a.sheet, encoding=a.encoding,
                       delimiter=a.delimiter)  # fmt: skip


# --- data reader block: end ---


DIALECTS = ("postgres", "oracle", "mssql", "mysql", "spark")
SIZES = (10, 20, 50, 100, 255, 500, 1000, 2000, 4000)
TEXT_LIMIT = {"oracle": 4000, "postgres": 10_485_760, "mssql": 4000, "mysql": 16_383, "spark": 0}
DECIMAL_TEXT = re.compile(r"^[+-]?(\d*)(?:\.(\d+))?$")
SIMPLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
RESERVED = set(
    [
        "user",
        "order",
        "group",
        "date",
        "level",
        "number",
        "comment",
        "size",
        "table",
        "select",
        "from",
        "where",
        "desc",
        "key",
        "value",
        "type",
        "index",
        "uid",
        "role",
    ]
)

EXAMPLES = (
    ("uv run schemainfer.py customers.csv", "PostgreSQL DDL"),
    ("uv run schemainfer.py customers.csv --dialect oracle", "Oracle DDL"),
    ("uv run schemainfer.py data.parquet --dialect all --table stg_orders", "every dialect"),
    ("uv run schemainfer.py big.csv --sample 100000", "infer from the first 100,000 rows"),
)

ERRORS = (
    (
        "MISSING_INPUT",
        2,
        "No file given.",
        "uv run schemainfer.py <file>, or set SCHEMAINFER_FILE.",
    ),
    *READER_ERRORS,
    (
        "BAD_SETTING",
        2,
        "A setting cannot be used.",
        "Check SCHEMAINFER_DIALECT (--dialect), SCHEMAINFER_TABLE (--table) and SCHEMAINFER_SAMPLE "
        "(--sample).",
    ),
)


@dataclass
class Column:
    name: str
    kind: str  # boolean, int16/32/64, float, decimal, date, timestamp(tz), time, text, binary...
    nullable: bool
    length: int = 0
    precision: int = 0
    scale: int = 0


def size_for(length: int) -> int:
    return next((s for s in SIZES if s >= length), length)


def classify(duck_type: str) -> str:
    base = duck_type.upper().split("(")[0]
    if base == "BOOLEAN":
        return "boolean"
    if base in ("TINYINT", "UTINYINT", "SMALLINT"):
        return "int16"
    if base in ("USMALLINT", "INTEGER"):
        return "int32"
    if base in ("UINTEGER", "BIGINT", "UBIGINT", "HUGEINT"):
        return "int64"
    if base in ("FLOAT", "DOUBLE", "REAL"):
        return "float"
    if base == "DECIMAL":
        return "decimal"
    if base == "DATE":
        return "date"
    if base in ("TIMESTAMP WITH TIME ZONE", "TIMESTAMPTZ"):
        return "timestamptz"
    if base.startswith("TIMESTAMP"):
        return "timestamp"
    if base == "TIME":
        return "time"
    if base in ("BLOB", "BYTEA"):
        return "binary"
    if base == "VARCHAR" and not duck_type.endswith("]"):
        return "text"
    return "nested"


def infer(con: Any, rel: Any, raw: Any | None) -> list[Column]:
    columns = []
    for name, duck in zip(rel.columns, [str(t) for t in rel.types], strict=True):
        c = quote_name(name)
        kind = classify(duck)
        nulls, longest = query(
            con,
            f"SELECT count(*) - count({c}), "
            f"coalesce(max(length(CAST({c} AS VARCHAR))), 0) FROM src",
        )[0]
        col = Column(name, kind, nulls > 0, length=int(longest))
        if kind == "decimal":
            match = re.search(r"\((\d+),\s*(\d+)\)", duck)
            col.precision, col.scale = (
                (int(match.group(1)), int(match.group(2))) if match else (38, 9)
            )
        elif kind == "float" and raw is not None:
            digits = decimal_digits(con, name)
            if digits:
                col.kind, (col.precision, col.scale) = "decimal", digits
        if kind == "text" and nulls == query(con, "SELECT count(*) FROM src")[0][0]:
            col.length = 0
        columns.append(col)
    return columns


def decimal_digits(con: Any, name: str) -> tuple[int, int] | None:
    """Precision and scale from the original text of a CSV column, when every value is a
    plain decimal (no exponent); None means keep it a floating type."""
    values = [v for (v,) in query(con, f"SELECT DISTINCT {quote_name(name)} FROM raw") if v]
    whole = scale = 0
    for value in values:
        match = DECIMAL_TEXT.match(value.strip())
        if not match:
            return None
        whole = max(whole, len(match.group(1).lstrip("0")) or 1)
        scale = max(scale, len(match.group(2) or ""))
    if not values or whole + scale > 38:
        return None
    return whole + scale, scale


def ident(name: str, dialect: str) -> str:
    if SIMPLE_NAME.match(name) and name.lower() not in RESERVED:
        return name
    if dialect == "mssql":
        return "[" + name.replace("]", "]]") + "]"
    if dialect in ("mysql", "spark"):
        return "`" + name.replace("`", "``") + "`"
    return '"' + name.replace('"', '""') + '"'


def text_type(length: int, dialect: str) -> str:
    size = size_for(max(length, 1)) if length else 255
    limit = TEXT_LIMIT[dialect]
    if dialect == "spark":
        return "STRING"
    if length > limit:
        return {"oracle": "CLOB", "postgres": "text", "mssql": "NVARCHAR(MAX)", "mysql": "TEXT"}[
            dialect
        ]
    size = min(size, limit)
    sized = {
        "oracle": f"VARCHAR2({size} CHAR)",
        "postgres": f"varchar({size})",
        "mssql": f"NVARCHAR({size})",
        "mysql": f"VARCHAR({size})",
    }
    return sized[dialect]


# kind: (oracle, postgres, mssql, mysql, spark)
TYPE_ROWS = {
    "boolean": ("NUMBER(1)", "boolean", "BIT", "BOOLEAN", "BOOLEAN"),
    "int16": ("NUMBER(5)", "smallint", "SMALLINT", "SMALLINT", "SMALLINT"),
    "int32": ("NUMBER(10)", "integer", "INT", "INT", "INT"),
    "int64": ("NUMBER(19)", "bigint", "BIGINT", "BIGINT", "BIGINT"),
    "float": ("BINARY_DOUBLE", "double precision", "FLOAT", "DOUBLE", "DOUBLE"),
    "date": ("DATE", "date", "DATE", "DATE", "DATE"),
    "timestamp": ("TIMESTAMP", "timestamp", "DATETIME2", "DATETIME(6)", "TIMESTAMP"),
    "timestamptz": (
        "TIMESTAMP WITH TIME ZONE", "timestamptz", "DATETIMEOFFSET", "DATETIME(6)", "TIMESTAMP"
    ),
    "time": ("VARCHAR2(15 CHAR)", "time", "TIME", "TIME", "STRING"),
    "binary": ("BLOB", "bytea", "VARBINARY(MAX)", "LONGBLOB", "BINARY"),
    "nested": ("CLOB", "jsonb", "NVARCHAR(MAX)", "JSON", "STRING"),
}  # fmt: skip
ORDER = ("oracle", "postgres", "mssql", "mysql", "spark")
TYPES = {kind: dict(zip(ORDER, row, strict=True)) for kind, row in TYPE_ROWS.items()}


def column_type(col: Column, dialect: str) -> str:
    if col.kind == "text":
        return text_type(col.length, dialect)
    if col.kind == "decimal":
        p, s = max(col.precision, 1), col.scale
        name = {"oracle": "NUMBER", "postgres": "numeric"}.get(dialect, "DECIMAL")
        return f"{name}({p},{s})"
    return TYPES[col.kind][dialect]


def ddl(table: str, columns: list[Column], dialect: str) -> str:
    width = max(len(ident(c.name, dialect)) for c in columns)
    lines = []
    for col in columns:
        null = "" if col.nullable or dialect == "spark" else " NOT NULL"
        lines.append(f"    {ident(col.name, dialect):<{width}}  {column_type(col, dialect)}{null}")
    tail = "\nUSING DELTA" if dialect == "spark" else ""
    return f"CREATE TABLE {ident(table, dialect)} (\n" + ",\n".join(lines) + f"\n){tail};"


def table_name(target: str) -> str:
    stem = Path(target).name.split(".")[0]
    name = re.sub(r"[^0-9A-Za-z]+", "_", stem).strip("_").lower() or "imported"
    return name if not name[0].isdigit() else "t_" + name


def work(ctx: Ctx) -> None:
    env, args, report = ctx.env, ctx.args, ctx.report
    target = args.file or env.text("SCHEMAINFER_FILE")
    if not target:
        raise bad_input("MISSING_INPUT", "Name a file.",
                        "uv run schemainfer.py <file>, or set SCHEMAINFER_FILE.")  # fmt: skip
    dialect = args.dialect or env.choice("SCHEMAINFER_DIALECT", (*DIALECTS, "all"), "postgres")
    table = args.table or env.text("SCHEMAINFER_TABLE") or table_name(target)
    sample = (
        args.sample if args.sample is not None else env.integer("SCHEMAINFER_SAMPLE", 0, 0, 10**9)
    )
    duckdb = need("duckdb")
    con = duckdb.connect()
    ctx.stack.callback(con.close)
    rel = source_from_args(ctx, con, target)
    limit = f" LIMIT {int(sample)}" if sample else ""
    rel.create_view("source_view")
    con.execute(f"CREATE TABLE src AS SELECT * FROM source_view{limit}")
    raw = None
    if kind_of(target, args.format) == "csv" and not any(ch in target for ch in "*?["):
        source = str(Path(target).expanduser())
        if args.encoding and args.encoding.lower().replace("-", "") not in ("utf8", "utf8sig"):
            source = str(to_utf8(Path(source), args.encoding, scratch(ctx)))
        options = {"delimiter": args.delimiter} if args.delimiter else {}
        raw = con.read_csv(source, all_varchar=True, **options)
        raw.create_view("raw_view")
        con.execute(f"CREATE TABLE raw AS SELECT * FROM raw_view{limit}")
    rows = query(con, "SELECT count(*) FROM src")[0][0]
    columns = infer(con, rel, raw)
    empty = [c.name for c in columns if c.kind == "text" and c.length == 0]
    if empty:
        report.warn(f"Only empty values in {', '.join(empty)}: typed as text, nullable.")
    chosen = DIALECTS if dialect == "all" else (dialect,)
    out = {d: ddl(table, columns, d) for d in chosen}
    report.result.update({"file": target, "rows_sampled": rows, "table": table,
                          "columns": [vars(c) for c in columns], "ddl": out})  # fmt: skip
    report.say(f"-- {target}: {rows:,} rows read")
    for d, text in out.items():
        report.say("")
        report.say(f"-- {d}")
        report.say(text)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("file", nargs="?", help="the file or a quoted glob (SCHEMAINFER_FILE)")
    parser.add_argument("--dialect", choices=(*DIALECTS, "all"), help="default postgres")
    parser.add_argument("--table", help="table name (default from the file name)")
    parser.add_argument("--sample", type=int, help="only read this many rows")
    add_reader_arguments(parser)


def check_offline(report: Report) -> None:
    duckdb = need("duckdb")
    need("openpyxl")
    col = Column("amount", "decimal", True, precision=12, scale=2)
    assert column_type(col, "oracle") == "NUMBER(12,2)"
    assert query(duckdb.connect(), "SELECT 42") == [(42,)]
    report.say(f"duckdb {duckdb.__version__}: ok")


def main(argv: list[str] | None = None, environ: MutableMapping[str, str] | None = None) -> int:
    return run(
        "Schema infer: CREATE TABLE from a sample file.",
        work,
        argv=argv,
        environ=environ,
        shape="oneshot",
        add_arguments=add_arguments,
        self_check=check_offline,
    )


if __name__ == "__main__":
    sys.exit(main())
