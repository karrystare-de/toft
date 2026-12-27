"""The files a kit reads stay as they were: one it changed fails the call, and so does one
that can't be read just now."""

from __future__ import annotations

import os
import sys

import pytest

from toft.core.errors import HandlerError
from toft_toolkit import inputs

from .toolkit_helpers import (
    error,
    folder,
    history,
    left_nothing,
    log_of,
    make_kit,
    ok,
    put,
    temp_scopes,
    tree,
)

PLACES = pytest.mark.parametrize("needs", [[], ["segno>=1.6,<2"]], ids=["main", "job"])
WRITES = "writes = true"


def reader(body: str) -> str:
    """A kit that reads `file` and the `more` files, and does what `body` says to `src`."""
    lines = "\n".join("    " + line for line in body.splitlines())
    return f"""
@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={{"file": "input", "positional": True}})
    more: tuple[Path, ...] = field(default=(), metadata={{"file": "input"}})
    out: Path = field(metadata={{"file": "output_dir"}})


def process(config, params):
    out, src = params.out, str(params.file)
    (out / "o.txt").write_text("1", encoding="utf-8")
{lines}
    return {{}}
"""


CHANGES = {
    "append": "open(src, 'a').write('hunter2')",
    "same size": "old = os.stat(src); open(src, 'r+').write('HUNTER2')\n"
    "os.utime(src, ns=(old.st_atime_ns, old.st_mtime_ns))",
    "replace": "(out / 't').write_text('hunter2'); os.replace(out / 't', src)",
    "delete": "os.unlink(src)",
    "and fail": "open(src, 'a').write('x')\nraise UtilError('BAD', 1, 'bad', result={'n': 1})",
    "and crash": "open(src, 'a').write('x')\nraise ValueError('hunter2')",
}


@PLACES
def test_a_kit_that_changed_its_input_fails_with_nothing_placed(kits, start, needs):
    for number, body in enumerate(CHANGES.values()):
        make_kit(kits, f"reader{number}", reader(body), dependencies=needs, interface=WRITES)
    s = start()
    for number, how in enumerate(CHANGES):
        put(s, "in/a.csv", "one,two")
        asked = {"scope": "raw", "dir": "in", "name": "a.csv", "to_scope": "work"}
        res = s.dispatch(f"toolkit.reader{number}", **asked)
        assert [e.code for e in res.errors] == ["KIT_CHANGED_INPUT"], how
        (e,) = res.errors
        assert "raw:in/a.csv" in e.message and "another program" in e.hint, how
        assert tree(folder(s, "work")) == {} and temp_scopes(s) == [], how
    left_nothing(s, "hunter2")


def test_a_large_input_changed_within_a_step_of_its_disk_s_clock_is_told(tmp_path, coarse_disk):
    """It has the size and the time it had, on a disk that keeps times in whole seconds; and only
    a small one is compared by its content."""
    paths = [tmp_path / name for name in ("a", "b")]
    for path in paths:
        coarse_disk.save(path, b"x" * (inputs.SMALL + 1))
    given, level = inputs.Given("file", "name"), inputs.DEFAULT_LEVEL
    files = [inputs.File(given, path, f"raw:{path.name}", path.name, level) for path in paths]
    with pytest.raises(HandlerError) as told, inputs.kept(files, "reader"):
        coarse_disk.save(paths[1], b"y" * (inputs.SMALL + 1))
    assert told.value.code == "KIT_CHANGED_INPUT" and "raw:b changed" in told.value.message
    assert coarse_disk.waited == [1.5]


@PLACES
def test_the_changed_one_of_several_is_named(kits, start, needs, tmp_path):
    body = "open(str(params.more[1]), 'a').write('x')"
    make_kit(kits, "reader", reader(body), dependencies=needs, interface=WRITES)
    s = start()
    for name in ("a", "b"):
        put(s, name, name)
    mine = tmp_path / "c.txt"
    mine.write_text("c", encoding="utf-8")
    asked = {"scope": "raw", "name": "a", "more": ["raw:b", str(mine)], "to_scope": "work"}
    e = error(s.dispatch("toolkit.reader", **asked), "KIT_CHANGED_INPUT")
    assert "c.txt" in e.message and "raw:b" not in e.message


@PLACES
def test_a_kit_that_only_reads_them_is_fine_whatever_their_size(kits, start, needs):
    make_kit(kits, "reader", reader("open(src, 'rb').read()"), dependencies=needs, interface=WRITES)
    s = start()
    put(s, "big", "x" * (3 << 20))
    ok(s.dispatch("toolkit.reader", scope="raw", name="big", to_scope="work"))


windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows' sharing modes")
HOLD = """import _winapi
held = _winapi.CreateFile({path}, _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
"""


@windows
@PLACES
def test_an_input_another_program_holds_is_busy(kits, start, needs):
    make_kit(kits, "reader", reader("print('it ran')"), dependencies=needs, interface=WRITES)
    s = start()
    path = put(s, "a.csv", "1")
    names: dict = {}
    exec(HOLD.format(path=repr(str(path))), names)
    try:
        res = s.dispatch("toolkit.reader", scope="raw", name="a.csv", to_scope="work")
    finally:
        names["_winapi"].CloseHandle(names["held"])
    e = error(res, "RESOURCE_BUSY")
    assert e.message == "raw:a.csv is open in another program" and "Close" in e.hint
    assert "it ran" not in log_of(s, res.run_id) and temp_scopes(s) == []


@windows
@PLACES
@pytest.mark.parametrize(
    ("held", "said"), [("src", "raw:a.csv"), ("str(out / 'hunter2')", "a file the kit uses")]
)
def test_a_file_held_while_the_kit_runs_is_busy_too(kits, start, needs, held, said):
    body = f"global held\n(out / 'hunter2').write_text('x')\n{HOLD.format(path=held)}"
    script = reader(f"{body}open({held}, 'rb')")
    make_kit(kits, "reader", script, dependencies=needs, interface=WRITES)
    s = start()
    put(s, "a.csv", "1")
    try:
        res = s.dispatch("toolkit.reader", scope="raw", name="a.csv", to_scope="work")
    finally:
        sys.modules["_winapi"].CloseHandle(sys.modules["toft_kit_reader"].held)
    e = error(res, "RESOURCE_BUSY")
    assert e.message == f"{said} is open in another program"
    assert "hunter2" not in history(s)


@pytest.mark.skipif(sys.platform == "win32" or getattr(os, "geteuid", int)() == 0, reason="POSIX")
@PLACES
def test_an_input_you_may_not_read_is_said(kits, start, needs):
    make_kit(kits, "reader", reader("pass"), dependencies=needs, interface=WRITES)
    s = start()
    put(s, "a.csv", "1").chmod(0)
    res = s.dispatch("toolkit.reader", scope="raw", name="a.csv", to_scope="work")
    assert "raw:a.csv" in error(res, "SOURCE_NOT_READABLE").message
