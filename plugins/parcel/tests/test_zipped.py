"""The zip of a parcel: what is written comes out equal, and what nobody should read is refused
(`toft_parcel.zipped`)."""

from __future__ import annotations

import hashlib
import io
import json
import tracemalloc
import zipfile
from typing import Any

import pytest

from toft.core.errors import HandlerError
from toft.dispatch.carried import Carry, Thing
from toft_parcel.zipped import CONTENTS, HEAD, Head, ParcelReader, ParcelWriter, line_of

from .hostile import AT, HOSTILE, ID, OTHER_ID, good, zipped

TEXT = b"Names of topics.\n" * 20
PICTURE = b"\x89PNG" + bytes(range(256)) * 9000  # 2.3 MB


def carry(data: bytes, *, compressed: bool = False) -> Carry:
    def parts():
        for at in range(0, len(data), 100_000):
            yield data[at : at + 100_000]

    return Carry(parts, len(data), compressed)


def thing(id_: str = ID, **files: Carry) -> Thing[Carry]:
    return Thing("document", id_, "Kafka naming", {"name": "Kafka naming", "n": [1, None]}, files)


def head(*things: Thing[Carry], **fields: Any) -> Head:
    given = {"parcel": OTHER_ID, "made_by": "2027.1", "made_at": AT, "for_someone": False,
             "level": "crm", "schemas": {"document": 1}}  # fmt: skip
    lines = [line_of(one.id, one.type, one.name, "note", 5) for one in things]
    return Head(**given | fields, things=lines)


def made(*things: Thing[Carry], links=(), wrote=lambda _: None) -> bytes:
    out = io.BytesIO()
    its = head(*things)
    with ParcelWriter(out, its, wrote) as writer:
        for line, one in zip(its.things, things, strict=True):
            writer.thing(line, one)
        writer.end(list(links))
    return out.getvalue()


def read(data: bytes) -> tuple[Head, dict[str, Any]]:
    """All that is in one, as a take asks for it."""
    with ParcelReader(io.BytesIO(data)) as parcel:
        found: dict[str, Any] = {"links": parcel.links()}
        for line in parcel.head.things:
            files = {}
            for name in parcel.files(line):
                out = io.BytesIO()
                content = parcel.copy(line, name, out, lambda _: None)
                assert content.sha256 == hashlib.sha256(out.getvalue()).hexdigest()
                files[name] = out.getvalue()
            found[line.id] = (parcel.document(line), files)
        return parcel.head, found


def refused(data: bytes) -> HandlerError:
    with pytest.raises(HandlerError) as caught:
        read(data)
    assert caught.value.hint
    return caught.value


def test_what_goes_in_comes_out_and_the_head_says_what_it_is():
    one = thing(**{"texts.jsonl": carry(TEXT)})
    two = thing(f"personal:{OTHER_ID}", **{"a b.png": carry(PICTURE, compressed=True)})
    links = [{"source": ID, "type": "mentions", "target": OTHER_ID}]

    data = made(one, two, links=links)
    its, found = read(data)

    assert its == head(one, two)
    assert [line.personal for line in its.things] == [False, True]
    assert found == {
        "links": links,
        ID: (one.document, {"texts.jsonl": TEXT}),
        OTHER_ID: (two.document, {"a b.png": PICTURE}),
    }


def test_anyone_can_look_into_it_with_their_own_program():
    with zipfile.ZipFile(io.BytesIO(made(thing(a=carry(TEXT))))) as opened:
        assert opened.testzip() is None
        names = opened.namelist()
        assert names == [HEAD, f"things/document/{ID}.json", f"things/document/{ID}/a",
                         "links.json", CONTENTS]  # fmt: skip
        assert json.loads(opened.read(HEAD))["things"][0]["name"] == "Kafka naming"


def test_it_says_how_many_bytes_it_read_as_it_goes():
    told: list[int] = []
    made(thing(a=carry(PICTURE)), wrote=told.append)
    assert sum(told) > len(PICTURE) and max(told) <= 100_000


@pytest.mark.parametrize(
    ("size", "count"), [(5_000_000, 1), (900_000, 40), (4_000, 2_000)], ids=str
)
def test_what_packs_down_to_nothing_is_no_bomb_when_toft_wrote_it(size, count):
    """Else a parcel that an export said is well could not be taken in."""
    files = {f"f{n}": carry(b"x" * size) for n in range(count)}

    _, found = read(made(thing(**files)))

    assert {len(data) for data in found[ID][1].values()} == {size}


@pytest.mark.parametrize("what", HOSTILE)
def test_what_nobody_should_take_in_is_refused_for_little_work_and_memory(what, monkeypatch):
    make, code = HOSTILE[what]
    data, unpacked, real = make(), list[int](), zipfile.ZipExtFile.read

    def counted(member, n=-1):
        part = real(member, n)
        unpacked.append(len(part))
        return part

    monkeypatch.setattr(zipfile.ZipExtFile, "read", counted)
    tracemalloc.start()
    try:
        error = refused(data)
        most = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert error.code == code
    assert sum(unpacked) < 64 * 2**20 and most < 100 * 2**20, (sum(unpacked), most)
    assert "evil" not in f"{error.message} {error.hint}"  # its names are a stranger's words


def test_the_one_they_are_all_made_from_is_well():
    its, found = read(zipped(good()))
    assert its.things[0].id == ID and found[ID][1] == {"texts.jsonl": b'"Hi"\n'}


def test_a_field_that_this_toft_does_not_know_is_left():
    files = good()
    said = json.loads(files[HEAD])
    said["new"] = said["things"][0]["new"] = {"any": "thing"}
    its, _ = read(zipped(files | {HEAD: json.dumps(said).encode()}))
    assert its.level == "crm"


def test_the_head_is_read_without_the_rest():
    big = made(thing(a=carry(PICTURE, compressed=True)))

    class Counted(io.BytesIO):
        taken = 0

        def read(self, size=-1, /):
            data = super().read(size)
            Counted.taken += len(data)
            return data

    with ParcelReader(Counted(big)) as parcel:
        assert parcel.head.things[0].id == ID
    assert Counted.taken < 300_000 < len(big)


def test_more_files_than_a_parcel_holds_are_refused_as_it_is_made(monkeypatch):
    monkeypatch.setattr("toft_parcel.zipped.MEMBERS", 5)
    with pytest.raises(HandlerError) as caught:
        made(thing(**{f"f{n}": carry(b"x") for n in range(6)}))
    assert caught.value.code == "PARCEL_TOO_LARGE" and "5 files" in caught.value.message
    assert "two parcels" in caught.value.hint


@pytest.mark.parametrize(("limit", "most"), [("JSON_MOST", 2000), ("PARTS_MOST", 400)])
def test_one_thing_that_no_parcel_holds_is_named_and_two_parcels_are_no_help(
    monkeypatch, limit, most
):
    monkeypatch.setattr(f"toft_parcel.zipped.{limit}", most)
    large = Thing("document", OTHER_ID, "My title", {"n": [1] * 1500}, {})

    with pytest.raises(HandlerError) as caught:
        made(thing(), large)

    error = caught.value
    assert error.code == "PARCEL_TOO_LARGE" and f"a document ({OTHER_ID})" in error.message
    assert "files" not in error.message and "My title" not in f"{error.message} {error.hint}"
    assert "without it" in error.hint and "two parcels" not in error.hint


def test_more_links_than_a_parcel_holds_are_said_to_be_that(monkeypatch):
    monkeypatch.setattr("toft_parcel.zipped.JSON_MOST", 2000)

    with pytest.raises(HandlerError) as caught:
        made(thing(), links=[{"source": ID, "target": OTHER_ID}] * 60)

    assert caught.value.code == "PARCEL_TOO_LARGE" and "links" in caught.value.message
    assert "two parcels" in caught.value.hint
