"""Calendar files for the tests, made up as the programs that write them do: made-up people, and
addresses that lead nowhere (`.example`)."""

from __future__ import annotations

from pathlib import Path

OSLO = """BEGIN:VTIMEZONE
TZID:Europe/Oslo
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE"""
# what Exchange writes of a clock nobody else has a name for
CUSTOM = """BEGIN:VTIMEZONE
TZID:Customized Time Zone
BEGIN:STANDARD
DTSTART:16010101T020000
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=1SU;BYMONTH=11
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:-0500
TZOFFSETTO:-0400
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=2SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE"""


def event(text: str, uid: str | None = "one@a.example", title: str | None = "Grants review") -> str:
    """An event of these lines, with a name and a title."""
    lines = ["BEGIN:VEVENT", "DTSTAMP:20261201T080000Z"]
    lines += [f"UID:{uid}"] if uid is not None else []
    lines += [f"SUMMARY:{title}"] if title is not None else []
    return "\n".join([*lines, text.strip(), "END:VEVENT"])


def calendar(*parts: str, head: str = "") -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Made up//EN"]
    return "\n".join([*lines, *([head] if head else []), *parts, "END:VCALENDAR", ""])


def saved(folder: Path, text: str | bytes, name: str = "calendar.ics") -> str:
    """The path of a file of that text, with the line ends the standard asks for."""
    file = folder / name
    data = text if isinstance(text, bytes) else text.replace("\n", "\r\n").encode("utf-8")
    file.write_bytes(data)
    return str(file)
