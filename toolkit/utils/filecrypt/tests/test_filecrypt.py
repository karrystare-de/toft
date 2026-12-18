from __future__ import annotations

import json
import os

import pytest

from tool_harness import load_util, run_util

fc = load_util("filecrypt")

PASS = "correct horse battery staple"


@pytest.fixture(autouse=True)
def _fast(monkeypatch, tmp_path):
    monkeypatch.setattr(fc, "DEFAULT_ENV", tmp_path / "none")
    monkeypatch.setattr(fc, "SCRYPT_LOG_N", 10)  # fast tests; real files use 2**17
    monkeypatch.setattr(fc, "SEGMENT", 64)  # several segments from a small file


ENV = {"FILECRYPT_PASSPHRASE": PASS}


@pytest.mark.parametrize("size", [0, 10, 64, 200])
def test_round_trip(tmp_path, size, capsys):
    data = os.urandom(size)
    plain = tmp_path / "report.xlsx"
    plain.write_bytes(data)
    code, enc, err = run_util(fc, ["encrypt", str(plain)], ENV, capsys)
    assert code == 0, err
    sealed = tmp_path / "report.xlsx.kfc"
    assert sealed.read_bytes()[:6] == fc.MAGIC
    assert size == 0 or data not in sealed.read_bytes()
    plain.unlink()
    code, dec, err = run_util(fc, ["decrypt", str(sealed)], ENV, capsys)
    assert code == 0, err
    assert plain.read_bytes() == data
    assert PASS not in json.dumps([enc, dec]) + err


def seal(tmp_path, capsys, size=200):
    plain = tmp_path / "data.bin"
    plain.write_bytes(os.urandom(size))
    assert run_util(fc, ["encrypt", str(plain)], ENV, capsys)[0] == 0
    return tmp_path / "data.bin.kfc"


def test_wrong_passphrase_exits_3_and_leaves_nothing(tmp_path, capsys):
    sealed = seal(tmp_path, capsys)
    out = tmp_path / "out.bin"
    code, data, _ = run_util(
        fc,
        ["decrypt", str(sealed), "--out", str(out)],
        {"FILECRYPT_PASSPHRASE": "nope-nope"},
        capsys,
    )
    assert code == 3 and data["error"]["code"] == "BAD_PASSPHRASE"
    assert not out.exists() and not list(tmp_path.glob(".filecrypt-*"))


@pytest.mark.parametrize("damage", ["truncate", "flip", "reorder", "drop_last"])
def test_damaged_files_are_refused(tmp_path, damage, capsys):
    sealed = seal(tmp_path, capsys)
    raw = bytearray(sealed.read_bytes())
    head, body = raw[: fc.HEADER.size], raw[fc.HEADER.size :]
    size = fc.SEGMENT + fc.TAG
    segments = [body[i : i + size] for i in range(0, len(body), size)]
    if damage == "truncate":
        body = body[:-5]
    elif damage == "flip":
        body[70] ^= 0x01
    elif damage == "reorder":
        segments[0], segments[1] = segments[1], segments[0]
        body = b"".join(segments)
    else:
        body = b"".join(segments[:-1])
    sealed.write_bytes(bytes(head) + bytes(body))
    out = tmp_path / "out.bin"
    code, data, _ = run_util(fc, ["decrypt", str(sealed), "--out", str(out)], ENV, capsys)
    assert code == 1 and data["error"]["code"] == "DAMAGED"
    assert not out.exists()


def test_no_overwrite_without_force(tmp_path, capsys):
    sealed = seal(tmp_path, capsys)
    code, data, _ = run_util(fc, ["decrypt", str(sealed)], ENV, capsys)
    assert code == 2 and data["error"]["code"] == "OUTPUT_EXISTS"
    assert run_util(fc, ["decrypt", str(sealed), "--force"], ENV, capsys)[0] == 0


def test_not_a_filecrypt_file(tmp_path, capsys):
    other = tmp_path / "x.kfc"
    other.write_bytes(b"PK\x03\x04 a zip")
    code, data, _ = run_util(fc, ["decrypt", str(other)], ENV, capsys)
    assert code == 2 and data["error"]["code"] == "NOT_ENCRYPTED"


def test_short_passphrase_is_refused(tmp_path, capsys):
    plain = tmp_path / "a.txt"
    plain.write_text("x", encoding="utf-8")
    code, data, _ = run_util(fc, ["encrypt", str(plain)], {"FILECRYPT_PASSPHRASE": "short"}, capsys)
    assert code == 2 and data["error"]["code"] == "WEAK_PASSPHRASE"
    assert not (tmp_path / "a.txt.kfc").exists()


def test_no_passphrase_without_a_terminal(tmp_path, monkeypatch, capsys):
    plain = tmp_path / "a.txt"
    plain.write_text("x", encoding="utf-8")
    monkeypatch.setattr(fc.sys.stdin, "isatty", lambda: False, raising=False)
    code, data, _ = run_util(fc, ["encrypt", str(plain)], {}, capsys)
    assert code == 2 and data["error"]["code"] == "NO_PASSPHRASE"


def test_no_mode_exits_2(capsys):
    code, data, _ = run_util(fc, [], {}, capsys)
    assert code == 2 and data["error"]["code"] == "MISSING_INPUT"


def test_a_missing_file_exits_2(tmp_path, capsys):
    code, data, err = run_util(fc, ["encrypt", str(tmp_path / "none.txt")], ENV, capsys)
    assert (code, data["error"]["code"]) == (2, "PATH_NOT_FOUND")
    assert not list(tmp_path.iterdir())


def test_process_called_directly(tmp_path, capsys):
    """The importable interface: the passphrase comes in Config and the caller names the
    output; nothing is asked or printed."""
    plain = tmp_path / "a.bin"
    plain.write_bytes(b"payload")
    sealed = tmp_path / "out" / "a.kfc"
    config = fc.Config(passphrase=PASS)
    found = fc.process(config, fc.Params(mode="encrypt", file=plain, out=sealed))
    assert found["output"] == str(sealed) and found["segments"] == 1 and found["warnings"] == []
    back = tmp_path / "back.bin"
    fc.process(config, fc.Params(mode="decrypt", file=sealed, out=back))
    assert back.read_bytes() == b"payload"
    for given, params, code in [
        (fc.Config(), fc.Params(mode="decrypt", file=sealed, out=tmp_path / "x"), "NO_PASSPHRASE"),
        (config, fc.Params(mode="decrypt", file=sealed, out=back), "OUTPUT_EXISTS"),
    ]:
        with pytest.raises(fc.UtilError) as failed:
            fc.process(given, params)
        assert failed.value.code == code
    assert failed.value.hint == "Add `force` (--force) or use `out` (--out)."
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("argv", [[], ["encrypt"]])
def test_a_missing_mode_or_file_says_what_it_always_said(capsys, argv):
    assert fc.main(argv, {}) == 2
    assert capsys.readouterr().err == (
        "error: MISSING_INPUT: Say encrypt or decrypt, and the file.\n"
        "hint: uv run filecrypt.py encrypt <file>\n"
    )


def test_the_paths_are_refused_before_the_passphrase_is_asked(tmp_path, monkeypatch, capsys):
    """One place checks them, before the prompt as before, and again when process runs."""
    monkeypatch.setattr(fc.sys.stdin, "isatty", lambda: True, raising=False)
    asked = []
    monkeypatch.setattr(fc.getpass, "getpass", lambda prompt: asked.append(prompt) or PASS)
    plain = tmp_path / "p.txt"
    plain.write_bytes(b"x")
    (tmp_path / "p.txt.kfc").write_bytes(b"keep")
    code, data, _ = run_util(fc, ["encrypt", str(plain)], {}, capsys)
    assert (code, data["error"]["code"], asked) == (2, "OUTPUT_EXISTS", [])
    code, data, _ = run_util(fc, ["encrypt", str(tmp_path / "none.txt")], {}, capsys)
    assert (code, data["error"]["code"], asked) == (2, "PATH_NOT_FOUND", [])
