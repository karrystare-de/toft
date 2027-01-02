"""Parcels that nobody should take in, each made by hand as somebody would who wants to do harm, or
as a disk makes one that fails. `HOSTILE` has each with the code it is refused with; `test_zipped`
opens them, and `test_hostile` asks `parcel.look` and `parcel.take` to."""

from __future__ import annotations

import hashlib
import io
import json
import random
import struct
import zipfile
from collections.abc import Callable
from typing import Any

from toft_parcel.zipped import CONTENTS, HEAD, LINKS, MEMBERS

ID = "01KBXH5T3M8C1R9YQ2VZ7WEAFD"
OTHER_ID = "01KBXH5T3M8C1R9YQ2VZ7WEAFE"
DOCUMENT = f"things/document/{ID}.json"
TEXTS = f"things/document/{ID}/texts.jsonl"
AT = "2026-12-14T11:00:00.000+00:00"
LINE = {"type": "document", "id": ID, "name": "Kafka naming", "kind": "note", "bytes": 5,
        "personal": False}  # fmt: skip
GOOD_HEAD = {
    "format": 1, "parcel": "01KBXH5T3M8C1R9YQ2VZ7WEAFG", "made_by": "2027.1", "made_at": AT,
    "for_someone": False, "level": "crm", "schemas": {"document": 1}, "things": [LINE],
}  # fmt: skip
GOOD_DOCUMENT = {
    "name": "Kafka naming", "kind": "note", "description": None, "tags": [], "classification": None,
    "archived": False, "stage": None, "prior_stage": None, "unsorted": False, "created_at": AT,
    "updated_at": AT, "edit": 1, "fields": {}, "own_fields": {}, "still_right": None, "day": None,
    "answered": False, "draft": None, "design": None,
    "versions": [{"version": 1, "name": None, "saved_at": AT, "bytes": 2, "added": 1,
                  "removed": 0}],
}  # fmt: skip
type Files = dict[str, bytes]


def packed(value: Any) -> bytes:
    return json.dumps(value).encode()


def good() -> Files:
    return {HEAD: packed(GOOD_HEAD), DOCUMENT: packed(GOOD_DOCUMENT), TEXTS: b'"Hi"\n',
            LINKS: b"[]"}  # fmt: skip


def listed(files: Files) -> bytes:
    return packed(
        [
            {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for path, data in files.items()
        ]
    )


def zipped(
    files: Files,
    more: Callable[[zipfile.ZipFile], None] = lambda _: None,
    packs: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    """A zip of `files`, and `more` in it, with a list that has every file."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", packs) as opened:
        for path, data in files.items():
            opened.writestr(path, data)
        more(opened)
        opened.writestr(CONTENTS, listed(files))
    return out.getvalue()


def but(**changes: Any) -> bytes:
    """A good one with other fields in its head."""
    return zipped(good() | {HEAD: packed(GOOD_HEAD | changes)})


def beside(name: str, data: bytes = b"x") -> bytes:
    """A good one with one file more, that its list has too."""
    info = zipfile.ZipInfo("x")
    info.filename = info.orig_filename = name
    files = good()

    def more(opened: zipfile.ZipFile) -> None:
        opened.writestr(info, data)

    return zipped(files, more)


def link() -> bytes:
    def more(opened: zipfile.ZipFile) -> None:
        info = zipfile.ZipInfo(f"things/document/{ID}/a")
        info.create_system, info.external_attr = 3, 0o120777 << 16
        opened.writestr(info, "/etc/passwd")

    return zipped(good(), more)


def packed_by(way: int) -> Callable[[], bytes]:
    """Packed as toft never does. LZMA says itself how much memory it wants to be unpacked with: up
    to 4 GiB, whatever the size."""
    return lambda: zipped(good(), packs=way)


def crowded() -> bytes:
    """A head of five million empty lists: 15 MB that take 300 in Python. They are not packed, so
    the file is no bomb by its size."""
    head = packed(GOOD_HEAD)[:-1] + b', "more": [' + b"[]," * 5_000_000 + b"[]]}"
    return zipped(good() | {HEAD: head}, packs=zipfile.ZIP_STORED)


def with_password_inside() -> bytes:
    data = bytearray(zipped(good()))
    for sign, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        where = data.find(sign) + at
        data[where] |= 1
    return bytes(data)


def bomb() -> bytes:
    """200 MiB of zeros in 200 KB."""
    zeros = bytes(200 * 2**20)
    return zipped(good(), lambda opened: opened.writestr(f"things/document/{ID}/z", zeros))


def lying_bomb() -> bytes:
    """A text that unpacks to far more than the zip says of it."""
    files = good()
    data = bytearray(zipped(files | {TEXTS: b"0" * 50_000_000}))
    told = struct.pack("<L", 50_000_000)
    while (at := data.find(told)) >= 0:
        data[at : at + 4] = struct.pack("<L", 5)
    return bytes(data)


def overlapping() -> bytes:
    """Fifield's: many names in the list for the same bytes of the file. They don't unpack to
    more than they are, so it is no bomb by its size."""
    data = random.Random(161).randbytes(2**20)
    whole = zipped(good(), lambda opened: opened.writestr("k", data))
    begins = whole.find(b"PK\x01\x02")
    ends = whole.rfind(b"PK\x05\x06")
    entries, at = [], begins
    while whole.startswith(b"PK\x01\x02", at):
        name, extra, comment = struct.unpack_from("<HHH", whole, at + 28)
        entries.append(whole[at : at + 46 + name + extra + comment])
        at += len(entries[-1])
    kernel = next(one for one in entries if one[46:47] == b"k")
    for n in range(50):
        one = bytearray(kernel[:46] + b"k%03d" % n)
        struct.pack_into("<H", one, 28, 4)
        entries.append(bytes(one))
    listing = b"".join(entries)
    end = bytearray(whole[ends:])
    struct.pack_into("<HHLL", end, 8, len(entries), len(entries), len(listing), begins)
    return whole[:begins] + listing + bytes(end)


def crowd() -> bytes:
    """More files than a parcel has, which zipfile would make an object of each."""
    entry = struct.pack("<4s4B4HL2L5H2L", b"PK\x01\x02", 20, 0, 20, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0,
                        0, 0, 0, 0)  # fmt: skip
    listing = (entry + b"a") * (MEMBERS + 1)
    begins = 30
    end = struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 0xFFFF, 0xFFFF, len(listing), begins, 0)
    return b"PK\x03\x04" + bytes(begins - 4) + listing + end


def changed(place: int) -> bytes:
    """One bit changed in the bytes of a text."""
    files = good() | {TEXTS: packed("Hi" * 1000 + str(place))}
    data = bytearray(zipped(files))
    at = data.find(TEXTS.encode()) + len(TEXTS) + place
    data[at] ^= 1
    return bytes(data)


def swapped(path: str, was: bytes, now: bytes) -> bytes:
    """Other words, as long, in the place of those in the list, their checksum put right."""
    files, out = good(), io.BytesIO()
    assert was in files[path] and len(was) == len(now)
    with zipfile.ZipFile(out, "w") as opened:
        for name, data in files.items():
            opened.writestr(name, data.replace(was, now) if name == path else data)
        opened.writestr(CONTENTS, listed(good()))
    return out.getvalue()


def without(path: str) -> bytes:
    files = good()
    del files[path]
    return zipped(files)


DEEP = "/".join(["d"] * 150)
UNSAFE, DAMAGED = "PARCEL_UNSAFE", "PARCEL_DAMAGED"
# each is made when it is asked for: some are large
HOSTILE: dict[str, tuple[Callable[[], bytes], str]] = {
    "a path that leaves": (lambda: beside("things/../../../evil"), UNSAFE),
    "an absolute path": (lambda: beside("/etc/cron.d/evil"), UNSAFE),
    "a drive": (lambda: beside("C:/Windows/evil"), UNSAFE),
    "a backslash": (lambda: beside("things\\..\\..\\evil"), UNSAFE),
    "a name of Windows": (lambda: beside(f"things/document/{ID}/CON.txt"), UNSAFE),
    "a stream of NTFS": (lambda: beside(f"things/document/{ID}/a:b"), UNSAFE),
    "a name that ends in a dot": (lambda: beside(f"things/document/{ID}/a."), UNSAFE),
    "two names in case alone": (lambda: beside(TEXTS.upper()), UNSAFE),
    "two of one name": (lambda: beside(TEXTS), UNSAFE),
    "a file that is a folder": (lambda: beside(f"{TEXTS}/a"), UNSAFE),
    "a path with a dot": (lambda: beside(f"things/./document/{ID}/a"), UNSAFE),
    "150 folders deep": (lambda: beside(DEEP), UNSAFE),
    "a link": (link, UNSAFE),
    "packed by LZMA": (packed_by(zipfile.ZIP_LZMA), UNSAFE),
    "packed by bzip2": (packed_by(zipfile.ZIP_BZIP2), UNSAFE),
    "a file with a password": (with_password_inside, UNSAFE),
    "200 MiB in 200 KB": (bomb, UNSAFE),
    "more than it says": (lying_bomb, DAMAGED),
    "files over each other": (overlapping, UNSAFE),
    "too many files": (crowd, UNSAFE),
    "a list that is too large": (
        lambda: zipped(good() | {LINKS: packed(["x" * 1000] * 17_000)}),
        UNSAFE,
    ),
    "a file that no list names": (lambda: beside(f"things/document/{ID}/more"), DAMAGED),
    "a file of another thing": (
        lambda: zipped(good() | {f"things/document/{OTHER_ID}/a": b"x"}),
        DAMAGED,
    ),
    "a thing that is missing": (lambda: without(DOCUMENT), DAMAGED),
    "no links": (lambda: without(LINKS), DAMAGED),
    "a changed bit": (lambda: changed(3), DAMAGED),
    "another text": (lambda: swapped(TEXTS, b"Hi", b"Ho"), DAMAGED),
    "another document": (lambda: swapped(DOCUMENT, b'"note"', b'"idea"'), DAMAGED),
    "another name in its head": (lambda: swapped(HEAD, b"Kafka", b"Kafko"), DAMAGED),
    "cut off": (lambda: zipped(good())[:-40], DAMAGED),
    "only its beginning": (lambda: zipped(good())[:100], DAMAGED),
    "millions of lists": (crowded, UNSAFE),
    "a list in a list": (lambda: zipped(good() | {HEAD: b"[" * 200_000}), DAMAGED),
    "a head that is none": (lambda: zipped(good() | {HEAD: b"[1]"}), DAMAGED),
    "a head of no things": (lambda: but(things=[]), DAMAGED),
    "one thing twice": (lambda: but(things=[LINE, LINE]), DAMAGED),
    "a type that is a path": (lambda: but(things=[LINE | {"type": "../x"}]), DAMAGED),
    "an id that is a path": (lambda: but(things=[LINE | {"id": "../../x"}]), DAMAGED),
    "a size below nothing": (lambda: but(things=[LINE | {"bytes": -1}]), DAMAGED),
    "a number that is none": (
        lambda: zipped(good() | {HEAD: packed(GOOD_HEAD).replace(b'"bytes": 5', b'"bytes": NaN')}),
        DAMAGED,
    ),
    "another zip": (lambda: zipped({"a.txt": b"x"}), "NOT_A_PARCEL"),
    "a picture": (lambda: b"\x89PNG\r\n\x1a\n" + bytes(1000), "NOT_A_PARCEL"),
    "nothing": (lambda: b"", "NOT_A_PARCEL"),
    "a newer format": (lambda: but(format=2, things="all new"), "PARCEL_TOO_NEW"),
}
