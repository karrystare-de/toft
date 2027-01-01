"""Time zones by the names IANA gives them (`Europe/Oslo`): the one of this computer, and what a
calendar file calls one.

An entry keeps the name of its zone, so its times stay right when a country changes its summer
time. Linux and macOS know their own zone by that name. Windows has names of its own, which
Outlook writes in calendar files too: `WINDOWS` gives the zone of each, as Unicode's CLDR has them
(windowsZones, the territory 001)."""

from __future__ import annotations

import sys
import time
from datetime import UTC, datetime, timedelta
from functools import cache, lru_cache
from zoneinfo import ZoneInfo, available_timezones

from toft.core import ages
from toft.core.ages import zone_names
from toft.core.errors import ErrorCategory, HandlerError

type Offsets = tuple[timedelta | None, ...]

_KEY = r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation"
# of the zones that have one time, the one that most people live in
LIKELY = (
    "Etc/UTC", "Europe/Berlin", "Europe/Kyiv", "Europe/Moscow", "Africa/Johannesburg", "Asia/Dubai",
    "Asia/Karachi", "Asia/Kolkata", "Asia/Dhaka", "Asia/Bangkok", "Asia/Shanghai", "Asia/Tokyo",
    "Australia/Brisbane", "Australia/Sydney", "America/Sao_Paulo", "America/Caracas",
    "America/New_York", "America/Bogota", "America/Mexico_City", "America/Phoenix",
    "America/Los_Angeles",
)  # fmt: skip


def this_zone() -> ZoneInfo:
    """This computer's zone, read anew at each call: a console stays open while its owner travels.
    ZONE_UNKNOWN when the computer doesn't say one that toft knows: a time in a wrong zone would
    look right."""
    if sys.platform != "win32":
        time.tzset()  # else a program's clock keeps for good the zone it had when it was first read
    name, fixed = _said()
    if fixed is not None:
        return _always(fixed)
    zone = None if name is None else named(name)
    year = ages.now().year
    if zone is None or (sys.platform != "win32" and _offsets(zone, year) != _clock(year)):
        zone = _like(_clock(year), year)
    if zone is None:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "ZONE_UNKNOWN",
            "this computer doesn't say which time zone it is in",
            "Set its time zone in the system's settings, or name it to toft in the variable TZ: "
            "TZ=Europe/Oslo. A Linux with no zones of its own needs the package tzdata.",
        )
    return zone


def named(name: str) -> ZoneInfo | None:
    """The zone IANA calls `name`; None when it has none of that name."""
    known = _known().get(name.casefold())
    return None if known is None else _zone(known)


def names() -> list[str]:
    """The zones there are, by IANA's names."""
    return sorted(_known().values())


def of_file(name: str) -> ZoneInfo | None:
    """The zone a calendar file calls `name`: by IANA's name, also at the end of a longer one
    (`/citadel.org/20210210_1/Europe/Oslo`), or by Windows'. None: only the file knows it."""
    name = name.strip().strip('"')
    whole = named(name) or named(WINDOWS_FOLDED.get(name.casefold(), ""))
    if whole is not None or not name.startswith("/"):
        return whole
    parts = name.split("/")
    ends = ("/".join(parts[-n:]) for n in (3, 2, 1))
    return next((zone for end in ends if (zone := named(end)) is not None), None)


@lru_cache(maxsize=1)
def _known() -> dict[str, str]:
    return {name.casefold(): name for name in available_timezones()}


@cache
def _zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


# -- what this computer says -------------------------------------------------------------------


def _said() -> tuple[str | None, timedelta | None]:
    """The name of its zone as the computer has it, by IANA's or not; and the one offset it keeps
    all year, on a Windows whose summer time is switched off."""
    if sys.platform != "win32":
        return next(iter(zone_names()), None), None
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _KEY) as key:
        name = str(winreg.QueryValueEx(key, "TimeZoneKeyName")[0]).split("\0")[0]
        try:
            off = bool(winreg.QueryValueEx(key, "DynamicDaylightTimeDisabled")[0])
        except FileNotFoundError:
            off = False
        bias = int(winreg.QueryValueEx(key, "Bias")[0])
    if off:  # the minutes from here to UTC, as a number of 32 bits with a sign
        return None, timedelta(minutes=-(bias - 2**32 if bias >= 2**31 else bias))
    return WINDOWS_FOLDED.get(name.casefold()), None


def _moments(year: int) -> list[datetime]:
    return [datetime(y, m, d, 12, tzinfo=UTC) for y in (year, year + 1) for m in range(1, 13)
            for d in (1, 15)]  # fmt: skip


def _clock(year: int) -> Offsets:
    """How far the computer's clock is from UTC, through that year and the next: what it is now,
    so nothing keeps it."""
    return tuple(at.astimezone().utcoffset() for at in _moments(year))


@lru_cache(maxsize=1024)
def _offsets(zone: ZoneInfo, year: int) -> Offsets:
    return tuple(at.astimezone(zone).utcoffset() for at in _moments(year))


def alike(one: ZoneInfo, other: ZoneInfo, year: int) -> bool:
    """Whether two zones have one time all through a year, whatever they are called."""
    return one.key == other.key or _offsets(one, year) == _offsets(other, year)


def steady(zone: ZoneInfo, year: int) -> bool:
    """Whether the clocks of a zone stay as they are, through that year and the next."""
    return len(set(_offsets(zone, year))) == 1


@lru_cache(maxsize=32)
def _like(offsets: Offsets, year: int) -> ZoneInfo | None:
    """A zone with that time, for a computer whose name for its own says none: always the same, as
    an entry keeps it, and one that many people live in before one that few do."""
    known = set(_known().values())
    names = (*LIKELY, *sorted({*WINDOWS.values()}), *sorted(known, key=lambda n: ("/" not in n, n)))
    return next(
        (
            zone
            for name in names
            if name in known and _offsets(zone := _zone(name), year) == offsets
        ),
        None,
    )


def _always(offset: timedelta) -> ZoneInfo:
    """The zone that is always so far from UTC."""
    for name in sorted(_known().values(), key=lambda name: (not name.startswith("Etc/"), name)):
        zone = _zone(name)
        if all(at.astimezone(zone).utcoffset() == offset for at in _moments(2020)) and all(
            at.astimezone(zone).utcoffset() == offset for at in _moments(ages.now().year)
        ):
            return zone
    raise HandlerError(
        ErrorCategory.RESOURCE,
        "ZONE_UNKNOWN",
        "this computer keeps a time that no time zone has",
        "Switch on the setting that adjusts the clock for daylight saving time, in the date and "
        "time settings of Windows.",
    )


WINDOWS = {
    "AUS Central Standard Time": "Australia/Darwin",
    "AUS Eastern Standard Time": "Australia/Sydney",
    "Afghanistan Standard Time": "Asia/Kabul",
    "Alaskan Standard Time": "America/Anchorage",
    "Alberta Standard Time": "America/Edmonton",
    "Aleutian Standard Time": "America/Adak",
    "Altai Standard Time": "Asia/Barnaul",
    "Arab Standard Time": "Asia/Riyadh",
    "Arabian Standard Time": "Asia/Dubai",
    "Arabic Standard Time": "Asia/Baghdad",
    "Argentina Standard Time": "America/Argentina/Buenos_Aires",
    "Astrakhan Standard Time": "Europe/Astrakhan",
    "Atlantic Standard Time": "America/Halifax",
    "Aus Central W. Standard Time": "Australia/Eucla",
    "Azerbaijan Standard Time": "Asia/Baku",
    "Azores Standard Time": "Atlantic/Azores",
    "Bahia Standard Time": "America/Bahia",
    "Bangladesh Standard Time": "Asia/Dhaka",
    "Belarus Standard Time": "Europe/Minsk",
    "Bougainville Standard Time": "Pacific/Bougainville",
    "British Columbia Standard Time": "America/Vancouver",
    "Canada Central Standard Time": "America/Regina",
    "Cape Verde Standard Time": "Atlantic/Cape_Verde",
    "Caucasus Standard Time": "Asia/Yerevan",
    "Cen. Australia Standard Time": "Australia/Adelaide",
    "Central America Standard Time": "America/Guatemala",
    "Central Asia Standard Time": "Asia/Bishkek",
    "Central Brazilian Standard Time": "America/Cuiaba",
    "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw",
    "Central Pacific Standard Time": "Pacific/Guadalcanal",
    "Central Standard Time": "America/Chicago",
    "Central Standard Time (Mexico)": "America/Mexico_City",
    "Chatham Islands Standard Time": "Pacific/Chatham",
    "China Standard Time": "Asia/Shanghai",
    "Cuba Standard Time": "America/Havana",
    "Dateline Standard Time": "Etc/GMT+12",
    "E. Africa Standard Time": "Africa/Nairobi",
    "E. Australia Standard Time": "Australia/Brisbane",
    "E. Europe Standard Time": "Europe/Chisinau",
    "E. South America Standard Time": "America/Sao_Paulo",
    "Easter Island Standard Time": "Pacific/Easter",
    "Eastern Standard Time": "America/New_York",
    "Eastern Standard Time (Mexico)": "America/Cancun",
    "Egypt Standard Time": "Africa/Cairo",
    "Ekaterinburg Standard Time": "Asia/Yekaterinburg",
    "FLE Standard Time": "Europe/Kyiv",
    "Fiji Standard Time": "Pacific/Fiji",
    "GMT Standard Time": "Europe/London",
    "GTB Standard Time": "Europe/Bucharest",
    "Georgian Standard Time": "Asia/Tbilisi",
    "Greenland Standard Time": "America/Nuuk",
    "Greenwich Standard Time": "Atlantic/Reykjavik",
    "Haiti Standard Time": "America/Port-au-Prince",
    "Hawaiian Standard Time": "Pacific/Honolulu",
    "India Standard Time": "Asia/Kolkata",
    "Iran Standard Time": "Asia/Tehran",
    "Israel Standard Time": "Asia/Jerusalem",
    "Jordan Standard Time": "Asia/Amman",
    "Kaliningrad Standard Time": "Europe/Kaliningrad",
    "Korea Standard Time": "Asia/Seoul",
    "Libya Standard Time": "Africa/Tripoli",
    "Line Islands Standard Time": "Pacific/Kiritimati",
    "Lord Howe Standard Time": "Australia/Lord_Howe",
    "Magadan Standard Time": "Asia/Magadan",
    "Magallanes Standard Time": "America/Punta_Arenas",
    "Manitoba Standard Time": "America/Winnipeg",
    "Marquesas Standard Time": "Pacific/Marquesas",
    "Mauritius Standard Time": "Indian/Mauritius",
    "Middle East Standard Time": "Asia/Beirut",
    "Montevideo Standard Time": "America/Montevideo",
    "Morocco Standard Time": "Africa/Casablanca",
    "Mountain Standard Time": "America/Denver",
    "Mountain Standard Time (Mexico)": "America/Mazatlan",
    "Myanmar Standard Time": "Asia/Yangon",
    "N. Central Asia Standard Time": "Asia/Novosibirsk",
    "Namibia Standard Time": "Africa/Windhoek",
    "Nepal Standard Time": "Asia/Kathmandu",
    "New Zealand Standard Time": "Pacific/Auckland",
    "Newfoundland Standard Time": "America/St_Johns",
    "Norfolk Standard Time": "Pacific/Norfolk",
    "North Asia East Standard Time": "Asia/Irkutsk",
    "North Asia Standard Time": "Asia/Krasnoyarsk",
    "North Korea Standard Time": "Asia/Pyongyang",
    "Omsk Standard Time": "Asia/Omsk",
    "Pacific SA Standard Time": "America/Santiago",
    "Pacific Standard Time": "America/Los_Angeles",
    "Pacific Standard Time (Mexico)": "America/Tijuana",
    "Pakistan Standard Time": "Asia/Karachi",
    "Paraguay Standard Time": "America/Asuncion",
    "Qyzylorda Standard Time": "Asia/Qyzylorda",
    "Romance Standard Time": "Europe/Paris",
    "Russia Time Zone 10": "Asia/Srednekolymsk",
    "Russia Time Zone 11": "Asia/Kamchatka",
    "Russia Time Zone 3": "Europe/Samara",
    "Russian Standard Time": "Europe/Moscow",
    "SA Eastern Standard Time": "America/Cayenne",
    "SA Pacific Standard Time": "America/Bogota",
    "SA Western Standard Time": "America/La_Paz",
    "SE Asia Standard Time": "Asia/Bangkok",
    "Saint Pierre Standard Time": "America/Miquelon",
    "Sakhalin Standard Time": "Asia/Sakhalin",
    "Samoa Standard Time": "Pacific/Apia",
    "Sao Tome Standard Time": "Africa/Sao_Tome",
    "Saratov Standard Time": "Europe/Saratov",
    "Singapore Standard Time": "Asia/Singapore",
    "South Africa Standard Time": "Africa/Johannesburg",
    "South Sudan Standard Time": "Africa/Juba",
    "Sri Lanka Standard Time": "Asia/Colombo",
    "Sudan Standard Time": "Africa/Khartoum",
    "Syria Standard Time": "Asia/Damascus",
    "Taipei Standard Time": "Asia/Taipei",
    "Tasmania Standard Time": "Australia/Hobart",
    "Tocantins Standard Time": "America/Araguaina",
    "Tokyo Standard Time": "Asia/Tokyo",
    "Tomsk Standard Time": "Asia/Tomsk",
    "Tonga Standard Time": "Pacific/Tongatapu",
    "Transbaikal Standard Time": "Asia/Chita",
    "Turkey Standard Time": "Europe/Istanbul",
    "Turks And Caicos Standard Time": "America/Grand_Turk",
    "US Eastern Standard Time": "America/Indiana/Indianapolis",
    "US Mountain Standard Time": "America/Phoenix",
    "UTC": "Etc/UTC",
    "UTC+12": "Etc/GMT-12",
    "UTC+13": "Etc/GMT-13",
    "UTC-02": "Etc/GMT+2",
    "UTC-08": "Etc/GMT+8",
    "UTC-09": "Etc/GMT+9",
    "UTC-11": "Etc/GMT+11",
    "Ulaanbaatar Standard Time": "Asia/Ulaanbaatar",
    "Venezuela Standard Time": "America/Caracas",
    "Vladivostok Standard Time": "Asia/Vladivostok",
    "Volgograd Standard Time": "Europe/Volgograd",
    "W. Australia Standard Time": "Australia/Perth",
    "W. Central Africa Standard Time": "Africa/Lagos",
    "W. Europe Standard Time": "Europe/Berlin",
    "W. Mongolia Standard Time": "Asia/Hovd",
    "West Asia Standard Time": "Asia/Tashkent",
    "West Bank Standard Time": "Asia/Hebron",
    "West Pacific Standard Time": "Pacific/Port_Moresby",
    "Yakutsk Standard Time": "Asia/Yakutsk",
    "Yukon Standard Time": "America/Whitehorse",
    "Kamchatka Standard Time": "Asia/Kamchatka",  # an old name, not in CLDR's list any more
}
WINDOWS_FOLDED = {name.casefold(): zone for name, zone in WINDOWS.items()}
