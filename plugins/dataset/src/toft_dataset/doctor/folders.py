"""What the doctor finds in a lake's folder that is no table of the lake (light: no driver)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.paths import LAKE_TOML, OS_LITTER
from toft_dataset import locking, refs
from toft_dataset.doctor import wording
from toft_dataset.doctor.lakes import Finding, ReadLake, Seen

_SHOWN = 20  # how many entries of one lake's folder a code lists; the rest are a count
_KNOWN = frozenset({LAKE_TOML, locking.LOCKS, *OS_LITTER})
_LINKED = frozenset({"PATH_OUTSIDE_SCOPE", "TABLE_IS_LINK"})  # what a link in a lake raises


def in_folder(lake: ReadLake) -> tuple[int, list[Finding]]:
    """How many tables the lake holds (well-named folders with a Delta log), and what else is
    in its folder, each entry judged on its own: STRAY_ENTRY, BAD_TABLE_NAME, one
    LOCKS_BLOCKED for what stands in its tables' locks' way, and one LAKE_UNREADABLE for those
    toft can't look into. A folder that is missing or can't be listed holds nothing the doctor
    can tell: LAKE_FOLDER_MISSING, LAKE_UNREADABLE (by the error's code or type only). It
    fills in `lake.listed`."""
    mine = frozenset({lake.lake_id})
    if lake.root is None:
        assert lake.unserved is not None  # why it has no root
        return 0, [Finding(wording.folder_unreadable(lake, lake.unserved.code), mine)]
    try:
        entries = [entry for entry in refs.entries(lake.root) if entry.name not in _KNOWN]
    except FileNotFoundError:
        return 0, [Finding(wording.folder_missing(lake), mine)]
    except OSError as exc:
        return 0, [Finding(wording.folder_unreadable(lake, type(exc).__name__), mine)]
    except HandlerError as exc:
        return 0, [Finding(wording.folder_unreadable(lake, exc.code), mine)]
    tables = 0
    stray: list[Issue] = []
    misnamed: list[Issue] = []
    unread: list[tuple[str, str]] = []
    for entry in entries:
        # quoted: a name in the folder is whatever its maker typed (a newline, a space)
        where = repr(f"{lake.scope}/{entry.name}")
        seen = Seen.TABLE if entry.table else Seen.NONE
        try:
            if entry.error is not None:
                raise entry.error
            if entry.table and refs.is_table_name(entry.name):
                tables += 1
            elif entry.table:
                misnamed.append(wording.bad_name(where))
            else:
                stray.append(wording.stray(where, lake.scope))
        except HandlerError as exc:
            seen = Seen.UNCLEAR
            stray.append(wording.stray(where, lake.scope, link=exc.code in _LINKED))
        except OSError as exc:
            seen = Seen.UNCLEAR
            unread.append((where, type(exc).__name__))
        lake.listed[entry.name] = seen
    found = [*_few(stray, partial(wording.more_stray, lake.scope))]
    found += _few(misnamed, partial(wording.more_misnamed, lake.scope))
    try:
        blocked = locking.in_the_way(lake.root)
    except OSError as exc:
        unread.append((repr(f"{lake.scope}/{locking.LOCKS}"), type(exc).__name__))
    else:
        found += [wording.locks_blocked(lake, blocked)] if blocked else []
    if unread:
        found.append(wording.folder_unreadable(lake, unread[0][1], unread[0][0], len(unread) - 1))
    return tables, [Finding(issue, mine) for issue in found]


def _few(issues: Sequence[Issue], more: Callable[[int], Issue]) -> list[Issue]:
    """The first _SHOWN of `issues`, then one that counts the rest: a folder of many thousand
    files that are no tables is one mistake, not as many findings."""
    left = len(issues) - _SHOWN
    return [*issues] if left <= 0 else [*issues[:_SHOWN], more(left)]
