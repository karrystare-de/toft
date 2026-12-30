"""uv for the environment operations (the design, "Environment operations"): `EnvUv`, one
operation's uv, and what a failure means (`failure`).

Every uv call goes through `toft.storage.uv.run_uv`, the one runner of toft's uv calls: the
proxy and index values in its variables are hidden from its output, the call's log and run
history; uv's reason is redacted; and `pyproject.toml` and `uv.lock` are put back if uv wrote
a login into them (`UV_WROTE_SECRET`). On top, a runtime's uv runs with the store's own uv
cache, so no tenant installs from another's, and reads no config file: `UV_NO_CONFIG=1`, and
`PIP_CONFIG_FILE` names the null device for the pip a download runs."""

from __future__ import annotations

import os
import re
import sys
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO
from urllib.parse import quote, urlsplit

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import download_command, fetch_hint
from toft.core.paths import LONG_PATHS_HINT, SHORTER_HOME, home_hidden, path_too_long
from toft.storage import uv

TOO_LONG = re.compile(
    r"(?i)\(os error 206\)|filename or extension is too long|file name too long|path too long"
)
# with it, the path is a program's
NOT_STARTED = re.compile(r"(?i)failed to (?:spawn|start|execute)")
UNAVAILABLE = re.compile(
    r"(?i)not found in the provided package locations|not found in the cache|"
    r"not found in the package registry|network was disabled|there is no version of|"
    r"there are no versions of|"
    r"failed to fetch|failed to download|error sending request|request failed after|"
    r"dns error|tcp connect error|connection refused|timed out|could not connect|"
    r"no matching distribution|could not find a version that satisfies|proxyerror|"
    r"certificate verify failed|ssl error"
)
CONFLICT = re.compile(r"(?i)no solution found|unsatisfiable|are incompatible|conflicting")
# pip's refusal of a download (`THESE PACKAGES DO NOT MATCH THE HASHES ...`) and uv's of a
# wheel the store's index lists with another hash (`Hash mismatch for ...`)
HASHES = re.compile(r"(?i)do not match the hashes|hash mismatch for")
# pip reads the index and its certificate from its own variables; the other indexes uv
# searches (UV_INDEX's, then UV_EXTRA_INDEX_URL's) are pip's extra indexes
PIP_FROM_UV = (
    ("PIP_INDEX_URL", ("UV_DEFAULT_INDEX", "UV_INDEX_URL")),
    ("PIP_CERT", ("SSL_CERT_FILE",)),
)
EXTRA_FROM_UV = ("UV_INDEX", "UV_EXTRA_INDEX_URL")


# The oldest uv that builds a runtime: 0.12.0 reads no page of links (the store's index.html), and
# what a later 0.12 says of a failure toft reads wrongly. `[tool.uv] required-version` in toft's own
# pyproject.toml says the same to uv itself.
NEEDED = (0, 13)
VERSION = re.compile(r"^uv (\d+)\.(\d+)\S*")
# what uv refuses while it works out what goes in, before it touches the venv
UNTOUCHED = frozenset({"ENV_CONFLICT", "HASH_MISMATCH", "PACKAGES_UNAVAILABLE"})
_new_enough: set[tuple[str, int, int]] = set()  # the uv programs asked: each path, time and size


def refuse_an_old_uv(program: str, ask: Callable[[], str]) -> None:
    """UV_TOO_OLD when uv `program` can't build a runtime, by what it says of its version (`ask`,
    once for each program). One that doesn't say it goes on: what it does then is told."""
    try:
        found = os.stat(program)
    except OSError:
        return
    seen = (program, found.st_mtime_ns, found.st_size)
    if seen in _new_enough:
        return
    version = VERSION.match(ask())
    if version is not None and (int(version[1]), int(version[2])) < NEEDED:
        needed = ".".join(map(str, NEEDED))
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "UV_TOO_OLD",
            f"{version[0]} is too old to build a runtime: toft needs uv {needed} or newer",
            "Update it: uv self update. Or, when a package manager installed it, with that one: "
            "winget upgrade --id astral-sh.uv, brew upgrade uv, pipx upgrade uv.",
        )
    _new_enough.add(seen)


def short(scope: str) -> str:
    """A runtime's name, as the runtimes commands take it: runtimes/dev -> dev."""
    return scope.rsplit("/", 1)[-1]


def hash_hint(features: Sequence[str], packages: Sequence[str] = ()) -> str:
    """HASH_MISMATCH's hint for a download: what changes a download, and how to fetch again."""
    return (
        "A proxy or package mirror changed the download, or the index serves another file "
        "than the lock names. Check HTTPS_PROXY / UV_INDEX_URL, then run: "
        f"{download_command(features, packages)}"
    )


@dataclass(frozen=True)
class Ran:
    """How a uv run ended: its exit code, uv's reason (redacted) and the end of its output
    (each line scrubbed as it was shown)."""

    code: int
    why: str
    text: str


class _Exited(Exception):
    """uv exited with an error: `run_uv` raises it, `EnvUv.run` gives it back as a `Ran`."""

    def __init__(self, code: int, why: str) -> None:
        super().__init__(code, why)
        self.code, self.why = code, why


class _Kept:
    """The runner `run_uv` starts uv with, keeping the end of what uv said (`text`), which
    tells what a failure means; a path too long to start it is PATH_TOO_LONG."""

    def __init__(self, runner: uv.Runner, show: uv.Show | None = None) -> None:
        self.runner, self.show = runner, show
        self.text = ""

    def spawn_in(
        self,
        root: Path,
        argv: Sequence[str],
        env: Mapping[str, str],
        *,
        tail: deque[str] | None = None,
        stdout: IO[bytes] | None = None,
        keeps: str | None = None,
        show: uv.Show | None = None,
    ) -> int:
        try:
            code = self.runner.spawn_in(
                root, argv, env, tail=tail, stdout=stdout, keeps=keeps, show=self.show
            )
        except OSError as exc:
            if path_too_long(exc):
                raise too_long("uv can't start") from None
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "UV_FAILED",
                f"uv could not start ({type(exc).__name__})",
                "Check that uv works (uv --version), then run it again.",
            ) from None
        self.text = "".join(tail or ())
        return code


class EnvUv:
    """uv for one environment operation: `project` is where it acts (a runtime, or the store
    for a download without one), with the clean variables it runs with (`ENV_ALLOW`, no
    `TOFT_*`, TEMP in the tenant's `temp/envs/`, the store's own `UV_CACHE_DIR`), and
    `index` the store's `index.html`, where every offline step finds wheels: the ones
    store.toml records, each with its hash, which uv checks as it installs."""

    def __init__(self, runner: uv.Runner, project: uv.Project, index: Path) -> None:
        self.runner, self.project, self.index = runner, project, index

    @property
    def offline(self) -> list[str]:
        return ["--offline", "--no-index", "--find-links", str(self.index)]

    @property
    def python(self) -> list[str]:
        """Main's Python 3.12 (uv takes the interpreter it was made from): no download."""
        return ["--python", sys.executable, "--no-python-downloads"]

    def run(
        self,
        words: Sequence[str],
        *,
        cwd: Path,
        index: bool = False,
        pip: bool = False,
        quiet: bool = False,
    ) -> Ran:
        """uv `words` in folder `cwd`; main's index variables only with `index` (a step that
        may go online), and pip's own variables too with `pip` (a download through pip). It
        reads no config file (`UV_NO_CONFIG=1`, from the clean variables): a user's uv.toml
        (prereleases, lowest versions, exclude-newer, an index) would move a runtime away
        from the lock. A project's own `[tool.uv]` still applies. `quiet`: uv's words are not
        shown, for a try that may well fail and has another after it."""
        project = self.project
        if pip:
            project = replace(project, env={**project.env, **pip_variables(project.env, index)})
        kept = _Kept(self.runner, (lambda _: None) if quiet else None)
        try:
            code = uv.run_uv(kept, project, list(words), _Exited, index=index, cwd=cwd)
        except _Exited as exc:  # uv names files by their whole path: no user's name in it
            return Ran(exc.code, home_hidden(exc.why), kept.text)
        return Ran(code, "", kept.text)

    def install(self, words: Sequence[str], root: Path) -> Ran:
        """`uv add|remove|sync` for the runtime's project in `root`, offline from the store."""
        return self.run([*words, *self.offline, *self.python, "--project", str(root)], cwd=root)


def pip_variables(env: Mapping[str, str], index: bool) -> dict[str, str]:
    """What the pip a download runs reads: the indexes and certificate main's variables give
    uv (with `index`), a named index with the login uv reads for it
    (`UV_INDEX_<NAME>_USERNAME` / `_PASSWORD`), no config file of its own, and no question.
    The logins go in these variables only, never in an argument; the runner hides them."""
    given = {k.upper(): v for k, v in {**env, **(uv.index_variables() if index else {})}.items()}
    found = {
        pip: value
        for pip, names in PIP_FROM_UV
        if (value := next((given[n] for n in names if given.get(n)), None))
    }
    extra = [
        _with_login(entry, given)
        for name in EXTRA_FROM_UV
        for entry in uv.INDEX_SEPARATOR.split(given.get(name, ""))
        if entry
    ]
    if extra:
        found["PIP_EXTRA_INDEX_URL"] = " ".join(extra)
    found.update(
        {"PIP_CONFIG_FILE": os.devnull, "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"}
    )
    return found


def _with_login(entry: str, given: Mapping[str, str]) -> str:
    """A `UV_INDEX` entry's URL (`name=URL`, or a URL alone), with the login uv reads for a
    named index put in its user part, as pip takes it."""
    name, _, url = entry.partition("=") if uv.INDEX_NAME.match(entry) else ("", "", entry)
    key = re.sub(r"[^A-Z0-9]", "_", name.upper())
    user = given.get(f"UV_INDEX_{key}_USERNAME") if name else None
    password = given.get(f"UV_INDEX_{key}_PASSWORD") if name else None
    if user is None and password is None:
        return url
    parts = urlsplit(url)
    login = quote(user or "", safe="") + (f":{quote(password, safe='')}" if password else "")
    return parts._replace(netloc=f"{login}@{parts.netloc.rpartition('@')[2]}").geturl()


def too_long(what: str, *, program: bool = True) -> HandlerError:
    """PATH_TOO_LONG for a `program` that does not start, or for a file."""
    return HandlerError(
        ErrorCategory.RESOURCE,
        "PATH_TOO_LONG",
        f"{what}: a path is longer than the system allows",
        SHORTER_HOME if program else LONG_PATHS_HINT,
    )


def failure(
    ran: Ran,
    *,
    what: str,
    features: Sequence[str] = (),
    packages: Sequence[str] = (),
    runtime: str | None = None,
) -> HandlerError:
    """The error a failed uv run means. `what` names the step (`add`, `sync`, ...), the
    features and packages are the ones being installed."""
    where = f" in runtime {short(runtime)}" if runtime else ""
    why = ran.why or f"exit code {ran.code}"
    if TOO_LONG.search(ran.text):
        return too_long(f"uv {what}{where}", program=NOT_STARTED.search(ran.text) is not None)
    if HASHES.search(ran.text):
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "HASH_MISMATCH",
            f"a package{where} does not match its hash ({what}), so none was kept: {why}",
            hash_hint(features, packages),
        )
    if UNAVAILABLE.search(ran.text):
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "PACKAGES_UNAVAILABLE",
            f"the packages{where} could not be found or downloaded ({what}): {why}",
            fetch_hint(features, packages),
        )
    if CONFLICT.search(ran.text):
        named = ", ".join([*features, *packages]) or "the runtime's features"
        return HandlerError(
            ErrorCategory.CONFLICT,
            "ENV_CONFLICT",
            f"{named} can't be installed together{where}: {why}",
            "Install them in separate runtimes: toft runtimes create NAME, then toft "
            "runtimes install NAME FEATURE. A call that needs them together gets its own "
            "auto-* runtime.",
        )
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "UV_FAILED",
        f"uv {what} failed{where} (exit code {ran.code}): {why}",
        "Check that uv works (uv --version), then "
        + (
            f"rebuild the runtime: toft runtimes reset {short(runtime)}."
            if runtime
            else "run it again."
        ),
    )
