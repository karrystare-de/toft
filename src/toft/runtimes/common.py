"""What the runtimes module's operations share: the params every runtime operation takes, the
processor catalog of main's checkout, and how a runtime is said to a person (a row's summary, a
failure's code, the command that finishes a change)."""

from __future__ import annotations

import difflib
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, NamedTuple

from toft.core import ages
from toft.core.checkout import LOCK, checkout, not_a_checkout
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import toft_version
from toft.core.params import Params
from toft.core.shell import word
from toft.runtimes.catalog import RuntimeRow
from toft.runtimes.names import ARTIFACT_TYPE, usable
from toft.runtimes.processors import Processors, processors_in

# the code a remove marks a runtime's row with (broken) before its folder goes: only remove
# and gc act on such a runtime, until the remove is finished
REMOVING = "REMOVING"
RUNTIME_ARG = {"help": "The runtime's name.", "positional": True, "complete": ARTIFACT_TYPE}
FEATURES_HELP = "Features to install, e.g. db[oracle] dataset (see toft runtimes plugins)."
DRY_RUN_HELP = "Only say what would change; change nothing."


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata=RUNTIME_ARG)


def timestamp() -> str:
    """Now, as the catalog records it."""
    return ages.now().isoformat(timespec="seconds")


def progress(name: str, what: str) -> None:
    """One line on stderr saying what is done to runtime `name`, and why, or what it waits
    for: `runtime default: installing db[oracle] (first use)`. A notebook shows it in the
    cell's output, where a kernel sends stderr."""
    print(f"runtime {name}: {what}", file=sys.stderr, flush=True)


def failure_code(exc: BaseException) -> str:
    """The code a runtime's row records for a change that failed with `exc`: the error's own
    code, the one its run records for a bug (UNEXPECTED_ERROR), or INTERRUPTED (Ctrl-C)."""
    if isinstance(exc, HandlerError):
        return exc.code
    return "UNEXPECTED_ERROR" if isinstance(exc, Exception) else "INTERRUPTED"


def not_found(names: Iterable[str], name: str) -> HandlerError:
    """RUNTIME_NOT_FOUND, with the closest of the runtimes' `names` (`DEV` finds `dev`). The name
    given is repeated only when it follows the name rule, so it holds nothing but its
    characters."""
    near = difflib.get_close_matches(name.strip().lower(), list(names), n=1)
    make = f"toft runtimes create {name if usable(name) else 'NAME'}"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "RUNTIME_NOT_FOUND",
        f"no runtime is named {name!r}" if usable(name) else "no runtime has that name",
        (f"Did you mean {near[0]}? " if near else "")
        + f"Make it: {make}; see them all: toft runtimes list",
    )


def not_being_removed(row: RuntimeRow) -> RuntimeRow:
    """`row`, unless a remove of it is running or stopped part-way (REMOVING):
    RUNTIME_BEING_REMOVED. Rebuilding one would fail once its folder is in the trash (and
    lose the mark), or bring back one its owner asked to remove; its row is left as it is."""
    if row.last_error_code != REMOVING:
        return row
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "RUNTIME_BEING_REMOVED",
        f"runtime {row.name} is being removed, or a remove of it stopped part-way",
        "If a remove is running, wait for it; otherwise finish it: "
        f"toft runtimes remove {row.name} (or: toft runtimes gc, which finishes it too)",
    )


def of_pipeline(row: RuntimeRow, what: str) -> HandlerError:
    """RUNTIME_OF_PIPELINE: runtime `row` is a pipeline's own, so `what`."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "RUNTIME_OF_PIPELINE",
        f"runtime {row.name} is a pipeline's own: its runs set what it holds, so {what}",
        "Make one by hand: toft runtimes create NAME --features FEATURE. A pipeline runs in it "
        "when its document says so: p.runtime = 'NAME', then p.save(). To have this one made "
        f"anew by its next run: toft runtimes remove {row.name}.",
    )


def is_draft(made_for: str | None) -> bool:
    """Whether a runtime was made for a pipeline that was never saved, only dry run: `made_for` is
    `draft:NAME` then, and `pipeline:ID` for a saved one."""
    return made_for is not None and made_for.startswith("draft:")


def aware(stamp: str) -> datetime:
    """The catalog's time `stamp`, as a time in UTC when it names no zone."""
    at = datetime.fromisoformat(stamp)
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def summary(row: RuntimeRow) -> dict[str, Any]:
    """What a change's report says about runtime `row`."""
    keep = ("name", "scope", "status", "features", "packages", "built_at", "expires_at")
    return {k: v for k, v in row.to_dict().items() if k in keep}


def install_command(name: str, features: Sequence[str], days: int | None = None) -> str:
    """The command that installs `features` into runtime `name`, as a shell parses it, with
    the expiry `days` when one is given."""
    words = ["toft runtimes install", name, *map(word, features)]
    return " ".join(words + ([f"--expires-after {days}"] if days is not None else []))


def checkout_processors(*, internal: bool = True) -> Processors:
    """The processors of the checkout main runs from; by default internal ones too: a runtime
    may install any of them. NOT_A_CHECKOUT when main runs from none."""
    root = checkout()
    if root is None:
        raise not_a_checkout()
    return processors_in(root, internal=internal)


class Behind(NamedTuple):
    """Why a runtime must be rebuilt, else why it must be synced ("" for neither), and whether it
    `works` as it is until then: only the versions that the checkout's lock gives it changed."""

    rebuild: str = ""
    sync: str = ""
    works: bool = False


def behind(row: RuntimeRow, status: Mapping[str, Any], *, archived: bool) -> Behind:
    """What a ready runtime, unexpired, needs before its next call, from its row and its
    `storage.env_status`. In an `archived` tenant nothing in it can be changed, so there one that
    works as it is needs nothing."""
    stale = status["stale"]
    if "source" in stale:
        return Behind("it was built from another checkout")
    why = []
    if row.toft_version != (main := toft_version()):
        why.append(f"it was built for toft {row.toft_version} (main: {main})")
    if lock := stale.get(LOCK):
        why.append(
            f"{LOCK} gives it other versions now"
            if lock["runtime"]
            else f"toft did not keep yet which versions of {LOCK} it has"
        )
    files = sorted(k for k in stale if k not in ("source", LOCK))  # plugins/<name>/pyproject.toml
    if changed := [k for k in files if stale[k]["main"] is not None]:
        why.append(f"{', '.join(changed)} changed")
    if gone := [k.rpartition("/")[0] for k in files if stale[k]["main"] is None]:
        why.append(f"{', '.join(gone)} is gone from the checkout, so it is left out from then on")
    if not status["built"]:
        why.append("its venv is missing")
    works = lock is not None and len(why) == 1
    return Behind() if archived and works else Behind(sync="; ".join(why), works=works)
