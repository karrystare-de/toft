"""The rule for a plain package a person names (`toft storage add SCOPE polars`): a
requirement from the package index. An operation's params refuse anything else, before its
run is recorded, so a URL with a token in it never reaches run history; a refusal names the
package's position, never its value. And how a package that is not installed is said
(`needs`, `not_installed`), by whoever imports it only when it is used, and one that is installed
and does not load (`damaged`)."""

from __future__ import annotations

import re
import sys
import traceback
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path
from types import ModuleType

from toft.core.checkout import SYNC, feature_text, normal, split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # a requirement's name, at its start
TOFT = "toft"


def package_name(spec: str) -> str:
    """The comparable name (`normal`) of requirement `spec`: `Requests>=2` is `requests`."""
    found = NAME.match(spec)
    return normal(found[0] if found else spec)


@contextmanager
def needs(driver: str, cannot: str, hint: str) -> Iterator[None]:
    """Run a driver's lazy import: NOT_INSTALLED when `driver` itself is missing, saying what
    can't be done without it (`cannot`: "a pipeline cannot run") and how to get it. Something
    the driver imports in turn passes through: it is damaged (`damaged`), or a real error."""
    try:
        yield
    except ModuleNotFoundError as exc:
        if exc.name != driver:
            raise
        raise not_installed(driver, cannot, hint) from None


def not_installed(driver: str, cannot: str, hint: str) -> HandlerError:
    """NOT_INSTALLED for `driver`, with how to get it (`hint`). A call runs in a runtime that got
    what it needs, so there it was taken away since, and the runtime is made again."""
    if runtime := this_runtime():
        hint = f"Runtime {runtime} had it, and {TAKEN}. {_reset(runtime)}"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NOT_INSTALLED",
        f"{driver} is not installed, so {cannot}",
        hint,
    )


# why a file of an installed package is gone
TAKEN = "something took it away since, such as a virus scanner or a clean-up of the disk"


def _reset(runtime: str) -> str:
    return f"Make the runtime again: toft runtimes reset {runtime}"


def this_runtime() -> str | None:
    """The name of the runtime whose venv this process runs in, as its worker does; None in
    main."""
    at = Path(sys.prefix).parent
    return at.name if (at / "runtime.toml").is_file() else None


def damaged(exc: BaseException) -> HandlerError | None:
    """PACKAGE_DAMAGED for an import that failed as an installed package lacks a file, or a package
    that it needs, or has a part that the system can't load: no bug of toft's. None for every other
    error, such as a module that a plugin forgot to name as its dependency."""
    chain, package, seen = exc, None, set()
    while package is None and chain is not None and id(chain) not in seen:
        seen.add(id(chain))  # an error put back and raised again may be its own cause
        if isinstance(chain, ImportError):
            package = _damaged_package(chain)
        elif isinstance(chain, AttributeError):
            package = _hollow_package(chain.obj)
        chain = chain.__cause__
    if package is None:
        return None
    runtime = this_runtime()
    where = f"runtime {runtime}" if runtime else "toft's own venv"
    again = f"In toft's checkout, run: {SYNC} --reinstall-package {package}"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PACKAGE_DAMAGED",
        f"{package} is installed in {where} but does not load: a file of it is missing or damaged",
        f"It loaded once, so {TAKEN}. {_reset(runtime) if runtime else again}",
    )


def _damaged_package(exc: ImportError) -> str | None:
    """The installed package that `exc`, a failed import, shows to be damaged."""
    if not exc.name:  # written by hand: a package's own word on what it lacks
        return None
    installed = metadata.packages_distributions()
    wanted = exc.name.partition(".")[0]
    here = _importing(exc, installed)
    if here is None:  # toft's own code, or a plugin's, asked for it
        there = installed.get(wanted)
        return None if there is None or wanted.startswith(TOFT) else there[0]
    if not isinstance(exc, ModuleNotFoundError) or wanted == here:
        return installed[here][0]
    own = metadata.distribution(installed[here][0])
    needs_it = {normal(package_name(r)) for r in own.requires or () if "extra ==" not in r}
    listed = (own.read_text("RECORD") or "").splitlines()
    if normal(wanted) in needs_it or any(line.startswith(wanted) for line in listed):
        return installed[here][0]
    return None  # what only an extra of it brings


def _hollow_package(module: object) -> str | None:
    """The installed package whose first file is gone, when `module` is what Python makes of the
    folder that is left: the import works, and gives a module with nothing in it."""
    if not isinstance(module, ModuleType) or getattr(module, "__file__", None):
        return None
    for name in metadata.packages_distributions().get(module.__name__, ()):
        listed = metadata.distribution(name).read_text("RECORD") or ""
        if f"\n{module.__name__}/__init__.py," in f"\n{listed}":
            return name
    return None


def _importing(exc: ImportError, installed: Mapping[str, Sequence[str]]) -> str | None:
    """The installed package whose own file asked for the import that failed; None for toft's."""
    files = [Path(frame.f_code.co_filename) for frame, _ in traceback.walk_tb(exc.__traceback__)]
    asked = next((file for file in reversed(files) if file.is_absolute()), None)
    for top in map(Path, sys.path):
        if asked is not None and asked.is_relative_to(top):
            package = asked.relative_to(top).parts[0].removesuffix(".py")
            if package in installed and not package.startswith(TOFT):
                return package
    return None


NETWORK_VARIABLES_SAID = (
    "Behind a proxy or a package mirror, set HTTPS_PROXY (and SSL_CERT_FILE for its "
    "certificate) and the index uv reads, UV_INDEX_URL, UV_EXTRA_INDEX_URL, UV_INDEX or "
    "UV_DEFAULT_INDEX, in the shell that starts toft."
)


def download_command(features: Sequence[str], packages: Sequence[str] = ()) -> str:
    """The command that fetches `features` and the packages added by hand into the store
    (with none, toft's own wheels): every hint says it alike, whichever list it has. Each
    plugin is named once with all its extras, as a plugin's base feature is in each of them:
    a plan's `db`, `db[oracle]` is `"db[oracle]"`."""
    words = [*map(word, _merged(features)), *(f'--package "{p}"' for p in packages)]
    return " ".join(["toft runtimes download", *words])


def _merged(features: Sequence[str]) -> list[str]:
    """`features`, one per plugin with its extras, in the order each plugin first comes."""
    extras: dict[str, set[str]] = {}
    for text in features:
        plugin, more = split_feature(text)
        extras.setdefault(plugin, set()).update(more)
    return [feature_text(plugin, more) for plugin, more in extras.items()]


def fetch_hint(features: Sequence[str], packages: Sequence[str] = ()) -> str:
    """PACKAGES_UNAVAILABLE's hint: download them while online, and the variables uv reads."""
    return (
        f"Download them while online: {download_command(features, packages)}. "
        f"{NETWORK_VARIABLES_SAID}"
    )


def toft_version() -> str | None:
    """The version of toft main runs, or None when toft is not installed (a bare tree)."""
    try:
        return metadata.version(TOFT)
    except metadata.PackageNotFoundError:
        return None


def plain_packages(specs: Iterable[str], *, flag: str) -> tuple[str, ...]:
    """`specs` as plain requirements from the index, their spaces squeezed: no paths, URLs
    or pip options, and not toft. A refused spec is named by `flag` and its position
    (`--package #2`), never by its value: it may hold a credential
    (`git+https://user:TOKEN@host/repo`)."""
    out = []
    for i, raw in enumerate(specs, 1):
        spec = " ".join(raw.split())
        name = NAME.match(spec)
        option = any(token.startswith("-") for token in spec.split())
        # `$` and `%`: a variable uv would fill in (`${NAME}`, `$NAME`, `%NAME%`)
        if name is None or option or any(c in spec for c in "@/\\$%"):
            raise _invalid(
                f"{flag} #{i} is a URL, a path, an option, a variable or not a requirement at all",
                "Name a package from the index, with an optional version: polars, "
                "'requests>=2.31'. Paths, URLs and options are not taken.",
            )
        named = normal(name[0])
        if named == "toft" or named.startswith("toft-"):
            raise _invalid(
                f"{flag} #{i} is part of toft, not a plain package",
                "toft is never installed as a package: main runs it, a project reaches it "
                "only through main, and a runtime gets a plugin as a feature (toft runtimes "
                "install NAME FEATURE).",
            )
        out.append(spec)
    return tuple(out)


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
