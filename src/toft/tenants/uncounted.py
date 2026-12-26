"""What is said of a level that the global view could not read whole: the codes that say why, and
what helps. All of it is toft's own words: of the level there is its name alone. Which modules it is
stands in the report (`unread`)."""

from __future__ import annotations

from collections.abc import Mapping

from toft.contracts import Issue

NOT_COUNTED = "LEVEL_NOT_COUNTED"
LEFT_OUT = "ENTRIES_LEFT_OUT"

_DOCTOR = "toft --tenant {level} doctor"
# What helps, by the reason. A command that opens a level makes what is missing of it, so none is
# named for one that is not there: it would begin an empty level in its place, told as 0.
_WAYS = {
    "LEVEL_MISSING": "Put its folder back where it was (toft tenant show {level} says where), and "
    "open nothing in {level} before that: toft would begin an empty level in its place.",
    "LEVEL_BEING_RESTORED": "Look again when the restore has ended. One that was cut short, the "
    f"next command there ends: {_DOCTOR}",
    "CATALOG_TOO_NEW": "A newer toft wrote it: upgrade toft to read it.",
    "CATALOG_BUSY": "Another program holds it now: look again in a moment.",
    # pipelines have no doctor: the list opens their catalog
    "CATALOG_OUTDATED": "An older toft wrote it. These two bring it up to date: "
    f"{_DOCTOR} and toft --tenant {{level}} pipeline list",
    "SCOPE_FOLDER_MISSING": "Put back the folder that is not there: toft --tenant {level} storage "
    "list names the scopes, and toft --tenant {level} storage show SCOPE --size says of each "
    "whether its folder is there, and where it belongs.",
    "FOLDER_UNREADABLE": "Take back the right to read it: toft --tenant {level} storage show SCOPE "
    "--size says of each scope how many of its folders can't be read, and where they are.",
}
# a lake is a scope, whose folder it is that is gone: said once for both
_SAME = {"LAKE_FOLDER_MISSING": "SCOPE_FOLDER_MISSING"}
_ELSE = f"See what is wrong there: {_DOCTOR}"


def warnings(level: str, unread: Mapping[str | None, str]) -> list[Issue]:
    """What is said for the codes in `unread`, by module (None: the whole level): each code once,
    and in the same words whichever modules it is of. So a page that asks about a level twice says
    it once."""
    what = f"{level} could not be read" if None in unread else f"not all of {level} could be read"
    codes = dict.fromkeys(_SAME.get(code, code) for code in unread.values())
    return [Issue(NOT_COUNTED, f"{what} ({code})", _way(level, code)) for code in codes]


def left_out(level: str, many: int) -> Issue:
    """What is said of the entries that nobody can say the time of."""
    said = "1 entry" if many == 1 else f"{many} entries"
    what = f"{said} of {level} left out of the week: nobody can say when they are"
    return Issue(NOT_COUNTED, what, _way(level, LEFT_OUT))


def _way(level: str, code: str) -> str:
    return _WAYS.get(code, _ELSE).format(level=level)
