"""What is said of a level that the global view could not read whole: which modules, the codes that
say why, and what helps. All of it is toft's own words: of the level there is its name alone."""

from __future__ import annotations

from collections.abc import Mapping

from toft.contracts import Issue

NOT_COUNTED = "LEVEL_NOT_COUNTED"
LEFT_OUT = "ENTRIES_LEFT_OUT"

_DOCTOR = "toft --tenant {level} doctor"
# a module that has no doctor: this opens its catalog, which brings that up to date
_OPENED_BY = {"pipeline": "toft --tenant {level} pipeline list"}
# What helps, by the reason. A command that opens a level makes what is missing of it, so none is
# named for one that is not there: it would begin an empty level in its place, told as 0.
_WAYS = {
    "LEVEL_MISSING": "Put its folder back where it was (toft tenant show {level} says where), and "
    "open nothing in {level} before that: toft would begin an empty level in its place.",
    "LEVEL_BEING_RESTORED": "Look again when the restore has ended. One that was cut short, the "
    f"next command there ends: {_DOCTOR}",
    "CATALOG_TOO_NEW": "A newer toft wrote it: upgrade toft to read it.",
    "CATALOG_BUSY": "Another program holds it now: look again in a moment.",
    "CATALOG_OUTDATED": "An older toft wrote it. This brings it up to date: {opened_by}",
    "SCOPE_FOLDER_MISSING": "Put back the folder that is not there: toft --tenant {level} storage "
    "list names the scopes, and toft --tenant {level} storage show SCOPE --size says of each "
    "whether its folder is there, and where it belongs.",
    "FOLDER_UNREADABLE": "Take back the right to read it: toft --tenant {level} storage show SCOPE "
    "--size says of each scope how many of its folders can't be read, and where they are.",
}
_ELSE = f"See what is wrong there: {_DOCTOR}"


def warnings(level: str, unread: Mapping[str | None, str]) -> list[Issue]:
    """What is said for the codes in `unread`, by module (None: the whole level): one warning for
    the modules that the same helps."""
    together: dict[str, dict[str | None, str]] = {}
    for module, code in unread.items():
        together.setdefault(_way(level, module, code), {})[module] = code
    return [Issue(NOT_COUNTED, _said(level, codes), hint) for hint, codes in together.items()]


def left_out(level: str, many: int) -> Issue:
    """What is said of the entries that nobody can say the time of."""
    said = "1 entry" if many == 1 else f"{many} entries"
    what = f"{said} of {level} left out of the week: nobody can say when they are"
    return Issue(NOT_COUNTED, what, _way(level, "schedule", LEFT_OUT))


def _said(level: str, codes: Mapping[str | None, str]) -> str:
    if (code := codes.get(None)) is not None:
        return f"{level} could not be read ({code})"
    parts = ", ".join(f"{module} ({code})" for module, code in codes.items())
    return f"not all of {level} could be read: {parts}"


def _way(level: str, module: str | None, code: str) -> str:
    opened_by = _OPENED_BY.get(module or "", _DOCTOR).format(level=level)
    return _WAYS.get(code, _ELSE).format(level=level, opened_by=opened_by)
