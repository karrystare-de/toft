"""The envelope of a parcel with a password (`toft_parcel.sealed`): what each part of it protects
against, each tried. The design's table ("The file") names the tests by what they try."""

from __future__ import annotations

import io
import os
import struct
import tracemalloc
import unicodedata

import pytest

from toft.core.errors import HandlerError
from toft.dispatch import sealing
from toft_parcel import sealed
from toft_parcel.sealed import FRAME, HEADER, TAG, open_sealed, sealing_into

PASSWORD = "correct horse battery"
WHOLE = FRAME + TAG  # a frame that is not the last one, as the file has it


@pytest.fixture(autouse=True)
def _quick_keys(monkeypatch) -> None:
    monkeypatch.setattr(sealing, "LOG2_N", min(sealing.LOG2_N_ACCEPTED))


def made(content: bytes, password: str = PASSWORD) -> bytes:
    out = io.BytesIO()
    with sealing_into(out, password) as sink:
        for at in range(0, len(content), 700_001):  # pieces that fit no frame
            sink.write(content[at : at + 700_001])
    return out.getvalue()


def read(data: bytes, password: str = PASSWORD) -> bytes:
    with open_sealed(io.BytesIO(data), password) as opened:
        return opened.read()


def refused(data: bytes, password: str = PASSWORD) -> HandlerError:
    with pytest.raises(HandlerError) as caught:
        read(data, password)
    assert caught.value.hint
    return caught.value


CONTENT = os.urandom(3 * FRAME + 12_345)


@pytest.mark.parametrize(
    "size", [1, FRAME - 1, FRAME, FRAME + 1, 2 * FRAME, 3 * FRAME + 12_345], ids=str
)
def test_what_goes_in_comes_out(size):
    data = made(CONTENT[:size])

    assert read(data) == CONTENT[:size]
    assert CONTENT[: min(size, 64)] not in data or size < 8
    frames = -(-size // FRAME)
    assert len(data) == HEADER.size + size + frames * TAG


def test_it_is_read_from_any_place_without_the_rest():
    """A zip is read from its end, and a head from its start: each costs the frames it lies in."""
    source = io.BytesIO(made(CONTENT))
    with open_sealed(source, PASSWORD) as opened:
        assert opened.seek(-10, os.SEEK_END) == len(CONTENT) - 10
        assert opened.read() == CONTENT[-10:]
        before = source.tell()
        assert opened.seek(2 * FRAME - 5) == opened.tell() == 2 * FRAME - 5
        assert opened.read(10) == CONTENT[2 * FRAME - 5 : 2 * FRAME + 5]
        assert opened.seek(3, os.SEEK_CUR) == 2 * FRAME + 8
        assert opened.read(0) == b""
        assert opened.seek(len(CONTENT) + 7) == len(CONTENT) + 7
        assert opened.read(5) == b""
        assert before == len(source.getvalue())


def test_each_file_has_a_key_and_nonces_of_its_own():
    one, two = made(CONTENT), made(CONTENT)

    headers = [HEADER.unpack(data[: HEADER.size]) for data in (one, two)]
    salts, prefixes = ({h[i] for h in headers} for i in (5, 6))
    assert len(salts) == len(prefixes) == 2
    assert one[HEADER.size :] != two[HEADER.size :]


def test_no_nonce_is_used_twice_in_a_file():
    """Two frames that hold the same are two: a nonce is its place, and whether it is the last."""
    data = made(b"\0" * (4 * FRAME))
    frames = [data[at : at + WHOLE] for at in range(HEADER.size, len(data), WHOLE)]

    assert len(frames) == len(set(frames)) == 4


def test_one_bit_changed_anywhere_is_refused():
    data = made(CONTENT)
    last = HEADER.size + 3 * WHOLE
    places = {
        "the magic": 0,
        "the format": 9,
        "log2 N": 10,
        "the salt": 13,
        "the nonce": 29,
        "the test of the password": 36,
        "which toft": 52,
        "the last byte of the head": HEADER.size - 1,
        "the first frame": HEADER.size,
        "its tag": HEADER.size + FRAME + 3,
        "a frame in the middle": HEADER.size + WHOLE + 77,
        "the last frame": last + 5,
        "the last tag": len(data) - 1,
    }
    for what, at in places.items():
        for bit in (0, 7):
            changed = bytearray(data)
            changed[at] ^= 1 << bit
            error = refused(bytes(changed))
            assert error.code in {
                "PARCEL_DAMAGED", "PARCEL_NOT_OPENED", "PARCEL_TOO_NEW", "NOT_A_PARCEL",
            }, what  # fmt: skip


def frames_of(data: bytes) -> tuple[bytes, list[bytes]]:
    body = data[HEADER.size :]
    return data[: HEADER.size], [body[at : at + WHOLE] for at in range(0, len(body), WHOLE)]


@pytest.mark.parametrize(
    ("what", "change"),
    [
        ("moved", lambda f: [f[1], f[0], *f[2:]]),
        ("doubled", lambda f: [f[0], f[0], *f[1:]]),
        ("doubled in the place of the next", lambda f: [f[0], f[0], *f[2:]]),
        ("left out", lambda f: [f[0], *f[2:]]),
        ("cut off at a frame's end", lambda f: f[:-1]),
        ("only the last", lambda f: f[-1:]),
        ("one more after the last", lambda f: [*f, f[-1]]),
        ("one more byte", lambda f: [*f, b"\0"]),
        ("a frame's bytes after the last", lambda f: [*f[:-1], f[-1] + b"\0" * (WHOLE - 1)]),
        ("no frame at all", lambda f: []),
    ],
    ids=lambda given: given if isinstance(given, str) else "",
)
def test_frames_out_of_their_place_are_refused(what, change):
    head, frames = frames_of(made(CONTENT))

    assert refused(head + b"".join(change(frames))).code == "PARCEL_DAMAGED"


@pytest.mark.parametrize("left", [1, TAG, TAG + 1, FRAME, WHOLE - 1, 2 * WHOLE, 3 * WHOLE + 5])
def test_one_that_is_cut_off_is_refused_as_it_is_opened(left):
    """Before anything of it is read: a zip without its end would say so only then."""
    data = made(CONTENT)[: HEADER.size + left]

    with pytest.raises(HandlerError) as caught, open_sealed(io.BytesIO(data), PASSWORD):
        raise AssertionError("it was opened")
    assert caught.value.code == "PARCEL_DAMAGED"


def test_a_frame_of_another_parcel_is_refused():
    """The other has the same password, and the frame its own place."""
    (head, mine), (other, theirs) = frames_of(made(CONTENT)), frames_of(made(CONTENT))

    assert refused(head + mine[0] + theirs[1] + b"".join(mine[2:])).code == "PARCEL_DAMAGED"
    assert refused(head + b"".join(theirs)).code == "PARCEL_DAMAGED"
    assert refused(other + b"".join(mine)).code == "PARCEL_DAMAGED"


def test_a_part_that_is_not_read_stops_nobody_who_reads_the_others():
    data = bytearray(made(CONTENT))
    data[HEADER.size + WHOLE + 9] ^= 1  # the second frame

    with open_sealed(io.BytesIO(bytes(data)), PASSWORD) as opened:
        assert opened.read(FRAME) == CONTENT[:FRAME]
        with pytest.raises(HandlerError) as caught:
            opened.read(1)
        assert "1.0 MiB of 3.0 MiB" in caught.value.message
        opened.seek(2 * FRAME)
        assert opened.read(5) == CONTENT[2 * FRAME : 2 * FRAME + 5]


def test_a_wrong_password_is_told_from_damage():
    data = made(CONTENT)

    wrong = refused(data, "correct horse batterz")
    assert wrong.code == "PARCEL_NOT_OPENED"
    assert "Capital letters count" in (wrong.hint or "")
    changed = bytearray(data)
    changed[-1] ^= 1
    assert refused(bytes(changed)).code == "PARCEL_DAMAGED"
    # a changed salt makes another key: it can't be told from another password, and it says both
    salted = bytearray(data)
    salted[13] ^= 1
    error = refused(bytes(salted))
    assert error.code == "PARCEL_NOT_OPENED"
    assert "first bytes" in (error.hint or "")


def test_a_password_is_the_same_however_its_letters_are_written():
    accented = "Gr\u00fc\u00dfe aus K\u00f6ln"
    data = made(b"x" * 100, unicodedata.normalize("NFD", accented))

    assert read(data, unicodedata.normalize("NFC", accented)) == b"x" * 100


@pytest.mark.parametrize(
    ("log2_n", "r", "p"),
    [(30, 8, 1), (255, 8, 1), (21, 8, 1), (13, 8, 1), (17, 255, 1), (17, 8, 2)],
)
def test_what_a_file_may_ask_of_scrypt_is_bounded(log2_n, r, p, monkeypatch):
    """A hostile file may ask for 64 GiB: it is refused, and no key is derived at all."""
    data = bytearray(made(b"x"))
    data[10:13] = bytes((log2_n, r, p))
    asked = list[tuple[object, ...]]()
    monkeypatch.setattr(sealing, "derive", lambda *given: asked.append(given))

    error = refused(bytes(data))

    assert error.code == "PARCEL_DAMAGED" and "password" in error.message
    assert asked == []


def test_what_toft_asks_of_scrypt_is_asked_once_to_open_one(monkeypatch):
    """So the stand-in above is where a key is made."""
    data, asked, real = made(b"x"), list[tuple[object, ...]](), sealing.derive
    monkeypatch.setattr(sealing, "derive", lambda *given: asked.append(given[2:5]) or real(*given))

    assert read(data) == b"x"
    assert asked == [(sealing.LOG2_N, sealing.R, sealing.P)]


def test_a_newer_one_is_refused_before_its_password():
    data = bytearray(made(b"x"))
    struct.pack_into(">H", data, 8, sealed.FORMAT + 1)

    for password in (PASSWORD, "another password"):
        error = refused(bytes(data), password)
        assert error.code == "PARCEL_TOO_NEW"
        assert "Nothing was copied" in error.message
        assert "Update toft here" in (error.hint or "")


def test_no_memory_is_taken_for_what_is_not_read():
    """A GiB goes in and out through a MiB or two."""

    class Counted(io.RawIOBase):
        size = 0

        def write(self, data) -> int:
            self.size += len(data)
            return len(data)

    out, piece = Counted(), b"\0" * FRAME
    tracemalloc.start()
    with sealing_into(out, PASSWORD) as sink:
        for _ in range(128):
            sink.write(piece)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    assert out.size == HEADER.size + 128 * WHOLE
    assert peak < 8 * 2**20


def test_a_password_is_in_no_word_of_a_refusal():
    data = made(CONTENT, "MARKER-open-sesame")

    for changed in (data, data[:-5], data[: HEADER.size + 1], b"MARKER" + data):
        error = refused(changed, "MARKER-wrong-one")
        assert "MARKER" not in f"{error.message} {error.hint}"


def test_a_file_of_something_else_is_no_parcel():
    for other in (b"", b"PK", b"%PDF-1.7" + b"x" * 200, b"KITFC\x01" + b"\0" * 200):
        assert refused(other).code == "NOT_A_PARCEL"
    assert (
        refused(b"TFTPARCL").code == refused(b"TFTPARCL\0\1" + b"\0" * 9).code == "PARCEL_DAMAGED"
    )


def test_what_is_stopped_half_way_has_no_end():
    """The last frame is written once all went well, so half a parcel never opens."""
    out = io.BytesIO()
    with pytest.raises(KeyboardInterrupt), sealing_into(out, PASSWORD) as sink:
        sink.write(CONTENT[: 2 * FRAME])
        raise KeyboardInterrupt

    assert refused(out.getvalue()).code == "PARCEL_DAMAGED"
