"""The rule for a plain package a person names (`toft storage add SCOPE polars`): a
requirement from the package index. An operation's params refuse anything else, before its
run is recorded, so a URL with a token in it never reaches run history; a refusal names the
package's position, never its value. And how a package that is not installed is said
(`needs`), by whoever imports it only when it is used."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from importlib import metadata

from toft.core.checkout import feature_text, split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # a requirement's name, at its start
TOFT = "toft"


def normal(name: str) -> str:
    """A project name in its one comparable form (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def package_name(spec: str) -> str:
    """The comparable name (`normal`) of requirement `spec`: `Requests>=2` is `requests`."""
    found = NAME.match(spec)
    return normal(found[0] if found else spec)


@contextmanager
def needs(driver: str, cannot: str, hint: str) -> Iterator[None]:
    """Run a driver's lazy import: NOT_INSTALLED when `driver` itself is missing, saying what
    can't be done without it (`cannot`: "a pipeline cannot run") and how to get it. Something
    the driver imports in turn is a real error: it passes through."""
    try:
        yield
    except ModuleNotFoundError as exc:
        if exc.name != driver:
            raise
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "NOT_INSTALLED",
            f"{driver} is not installed, so {cannot}",
            hint,
        ) from None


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
