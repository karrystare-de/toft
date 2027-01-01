"""A kit's `Params` as toft's: what a kit declares is what the CLI, a notebook and completion
take, its files named as every file toft reads and writes is."""

from __future__ import annotations

import dataclasses
import sys

import pytest

from toft.core.errors import HandlerError
from toft.testing import tenant_cli
from toft_toolkit.kits import kits_of
from toft_toolkit.params import Shape, shape_of

from .toolkit_helpers import error, folder, make_kit, ok, put, tree, with_kits

MANY = """
@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True, "help": "the table"})
    key: str = field(metadata={"flags": ("-k", "--key"), "help": "the key; see --out"})
    name: str = field(default="n", metadata={"help": "a name, as --force replaces it"})
    width: int = field(default=3, metadata={"range": (1, 9), "help": "how wide"})
    wait: float = field(default=1.0, metadata={"seconds": True})
    mode: Literal["a", "b"] = field(default="a", metadata={"choices": False})
    tags: tuple[str, ...] = ()
    size: int | None = None
    guess: int = field(metadata={"by_hand": lambda given: given["width"] * 2})
    out: Path = field(metadata={"file": "output", "flags": ("-o", "--out"), "help": "the copy"})
    force: bool = False


def process(config, params):
    params.out.write_text("x", encoding="utf-8")
    return {"name": params.name, "guess": params.guess, "mode": params.mode, "tags": params.tags}
"""


def shape(kits, script: str = MANY, interface: str = "writes = true") -> Shape:
    make_kit(kits, "many", script, interface=interface)
    return shape_of(kits_of(kits).by_name["many"])


def fields(made: Shape) -> dict[str, dataclasses.Field]:
    return {f.name: f for f in dataclasses.fields(made.params_cls)}


def test_a_kits_fields_are_toft_fields(kits):
    made = shape(kits)
    found = fields(made)

    assert list(found)[:4] == ["scope", "dir", "name", "outside"]  # the file it reads
    assert {"to_scope", "to_dir", "to_name", "if_exists", "dry_run"} < found.keys()
    assert "file" not in found and "out" not in found and "force" not in found
    assert found["kit_name"].default == "n"  # `name` is the file's
    assert found["to_scope"].default is dataclasses.MISSING is found["to_name"].default
    assert found["width"].metadata["help"] == "How wide."  # its range is a .env file's
    # the kit's own flags are said as toft spells them
    assert found["key"].metadata["help"] == "The key; see --to-scope SCOPE --to-name NAME."
    assert found["kit_name"].metadata["help"] == "A name, as --if-exists overwrite replaces it."


def test_a_field_named_as_one_of_tofts_is_given_to_the_kit_by_its_own_name(kits, start):
    make_kit(kits, "many", MANY, interface="writes = true")
    s = start()
    put(s, "a.txt", "a")
    asked = {"scope": "raw", "name": "a.txt", "to_scope": "work", "to_name": "o", "key": "k"}
    report = ok(s.dispatch("toolkit.many", kit_name="mine", mode="zz", tags=["x"], **asked)).report
    assert (report["name"], report["mode"], report["tags"]) == ("mine", "zz", ["x"])
    assert report["guess"] == 6  # worked out as the kit does by hand


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"width": "ten"}, "`width`"),
        ({"wide": 3}, "`wide`"),
        ({"key": None}, "`key`"),
        ({"to_scope": None}, "`to_scope`"),
    ],
)
def test_what_a_kit_does_not_take_is_invalid_params(kits, start, given, said):
    make_kit(kits, "many", MANY, interface="writes = true")
    s = start()
    put(s, "a.txt", "a")
    asked = {"scope": "raw", "name": "a.txt", "to_scope": "work", "to_name": "o", "key": "k"}
    assert said in error(s.dispatch("toolkit.many", **{**asked, **given}), "INVALID_PARAMS").message


def test_a_range_is_a_env_files_and_does_not_bind_an_argument(kits, start):
    """As on the kit's own command line: `process` says what it can't do."""
    make_kit(kits, "many", MANY, interface="writes = true")
    s = start()
    put(s, "a.txt", "a")
    asked = {"scope": "raw", "name": "a.txt", "to_scope": "work", "to_name": "o", "key": "k"}
    res = ok(s.dispatch("toolkit.many", width=6000, wait=0.0, **asked))
    assert res.report["guess"] == 12000


BOTH = """
@dataclass(frozen=True, kw_only=True)
class Params:
    action: str = field(metadata={"positional": True})
    output: Path | None = field(
        default=None, metadata={"file": "output", "flags": ("-o", "--output"), "help": "a file"})
    folder: Path | None = field(default=None, metadata={"file": "output_dir"})


def process(config, params):
    if params.action == "split" and params.folder is None:
        raise UtilError("BAD", 2, "split needs --output.")
    if params.action == "join" and params.output is None:
        raise UtilError("BAD", 2, "join needs --output.")
    out = params.folder / "part.txt" if params.action == "split" else params.output
    out.write_text("x", encoding="utf-8")
    return {}
"""


def test_a_kit_that_writes_a_file_or_a_folder_says_which_flags_do_which(kits, start):
    """Each action's own words, followed: a name makes it one file, a scope alone a folder."""
    make_kit(kits, "both", BOTH, interface="writes = true")
    s = start()
    join = s.dispatch("toolkit.both", action="join", to_scope="work")
    error(join, "BAD")
    needs = "needs --to-scope SCOPE (add --to-name NAME for one file)."
    assert join.report["said"] == f"join {needs}"
    ok(s.dispatch("toolkit.both", action="join", to_scope="work", to_name="one.txt"))
    split = s.dispatch("toolkit.both", action="split", to_scope="work", to_name="one")
    error(split, "BAD")
    assert split.report["said"] == f"split {needs}"
    ok(s.dispatch("toolkit.both", action="split", to_scope="work"))
    assert sorted(tree(folder(s, "work"))) == ["one.txt", "part.txt"]


@pytest.mark.parametrize(
    ("change", "interface", "code"),
    [
        (("key: str", "key: dict"), "writes = true", "KIT_BROKEN"),
        (("key: str", "key: Nowhere"), "writes = true", "KIT_BROKEN"),
        (("out: Path", "out: str"), "writes = true", "KIT_BROKEN"),
        (("file: Path", "file: str"), "writes = true", "KIT_BROKEN"),
        (('"file": "output"', '"file": "elsewhere"'), "writes = true", "KIT_BROKEN"),
        (("", ""), "writes = false", "KIT_BROKEN"),  # it has an output
        (("", ""), 'writes = "key"', "KIT_BROKEN"),  # no yes or no
        (("key: str = field(metadata={", 'key: Path = field(metadata={"file": "output", '),
         "writes = true", "KIT_NOT_READY"),
    ],
)  # fmt: skip
def test_an_interface_toft_cannot_serve_is_that_kits_problem(kits, change, interface, code):
    with pytest.raises(HandlerError) as caught:
        shape(kits, MANY.replace(*change) if change[0] else MANY, interface)
    assert caught.value.code == code and "many" in caught.value.message and caught.value.hint


def test_the_cli_takes_a_kits_params_and_says_what_was(kits, tmp_path, capsys, monkeypatch):
    make_kit(kits, "many", MANY, interface="writes = true")
    cli = tenant_cli(capsys, monkeypatch, specs=with_kits(kits))
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    assert cli("storage", "create", "raw")[0] == 0 == cli("storage", "create", "work")[0]
    assert cli("storage", "copy-in", "raw", str(tmp_path / "a.txt"))[0] == 0
    with pytest.raises(SystemExit) as left:
        cli("toolkit", "many", "--help")
    out = capsys.readouterr().out
    assert left.value.code == 0 and "--width" in out and "--to-scope" in out

    line = ("--key", "k", "--tags", "x", "--tags", "y", "--to-scope", "work", "--to-name", "{stem}")
    code, out, err = cli("toolkit", "many", "raw", "a.txt", *line, "--json")
    assert code == 0, err
    code, _, err = cli("toolkit", "many", "raw", "a.txt", "--key", "k", "--to-scope", "work",
                       "--to-name", "o", "--force")  # fmt: skip
    assert code == 2 and "--if-exists overwrite" in err


@pytest.mark.filterwarnings("error")  # what Python advises about a script would be on stderr
def test_the_doctor_names_a_script_that_is_no_python_and_runs_none(kits, start, tmp_path):
    ran = tmp_path / "ran"
    make_kit(kits, "slip", "x = 'hunter2'\ndef process(:")
    make_kit(kits, "outside", "return 1")  # it can be parsed, and not compiled
    make_kit(kits, "zero", "x = '\0'")
    make_kit(kits, "fine", f"open({str(ran)!r}, 'w').close()\nx = '\\d'")  # a SyntaxWarning too
    gone = make_kit(kits, "gone", "")
    (gone / "gone.py").unlink()
    make_kit(kits, "later", "def process(:", interface=None)  # toft doesn't run it
    s = start()

    res = ok(s.dispatch("toolkit.doctor"))
    found = {w.message.split(":")[0]: w for w in res.warnings if w.code == "KIT_BROKEN"}
    assert sorted(found) == ["kit gone", "kit outside", "kit slip", "kit zero"]
    assert (
        "toolkit/utils/slip/slip.py can't be loaded (SyntaxError, line "
        in found["kit slip"].message
    )
    assert "hunter2" not in str(found) and "git checkout -- " in found["kit slip"].hint
    assert res.report["ready"] == 1 and not ran.exists()
    assert error(s.dispatch("toolkit.slip"), "KIT_BROKEN").message == found["kit slip"].message


def test_a_scripts_own_faults_break_its_operation_alone(kits, start):
    make_kit(kits, "many", MANY, interface="writes = true")
    make_kit(kits, "fine", "@dataclass\nclass Params: pass\n\ndef process(c, p): return {'a': 1}")
    make_kit(kits, "raises", "raise ValueError('hunter2')")
    make_kit(kits, "leaves", "raise SystemExit(3)")
    make_kit(kits, "slip", "def process(:")
    make_kit(kits, "empty", "")
    gone = make_kit(kits, "gone", "")
    (gone / "gone.py").unlink()
    make_kit(kits, "later", interface=None)
    make_kit(kits, "torn", text="[project\n")
    s = start()

    assert ok(s.dispatch("toolkit.fine")).report["a"] == 1
    for name in ("raises", "leaves", "slip", "empty"):
        e = error(s.dispatch(f"toolkit.{name}"), "KIT_BROKEN")
        assert f"kit {name}: toolkit/utils/{name}/{name}.py" in e.message
        assert "hunter2" not in f"{e.message}{e.hint}"
        # nothing half loaded is left for another import to find
        assert f"toft_kit_{name}" not in sys.modules or name == "empty"
    assert "line " in error(s.dispatch("toolkit.raises"), "KIT_BROKEN").message
    assert "gone" in s.dispatch("toolkit.gone").errors[0].message
    later = error(s.dispatch("toolkit.later"), "KIT_NOT_READY")
    assert later.hint.startswith("Run it standalone: uv run --project ")
    error(s.dispatch("toolkit.torn"), "BAD_PROCESSOR")


def test_a_script_that_prints_as_it_loads_leaves_stdout_alone(kits, start, capsys):
    """stdout is the caller's `--json` document's; a CLI loads the script to read its flags."""
    good = "@dataclass\nclass Params: pass\n\ndef process(c, p): return {'a': 1}"
    make_kit(kits, "loud", f"print('loading')\n{good}")
    s = start()
    assert ok(s.dispatch("toolkit.loud")).report["a"] == 1
    out, err = capsys.readouterr()
    assert (out, err) == ("", "loading\n")


WORKED = """
def worked(given):
    if given["n"] == 1:
        raise UtilError("TOO_FEW", 2, f"{given['n']} is too few")
    if given["n"] == 2:
        raise KeyError("hunter2")
    print("worked it out")
    return Path("a.txt")


ERRORS = (("TOO_FEW", 2, "There are too few.", "Give more of them."),)


@dataclass(frozen=True, kw_only=True)
class Params:
    n: int = 3
    out: Path = field(metadata={"file": "output", "by_hand": worked})


def process(config, params):
    params.out.write_text("x", encoding="utf-8")
    return {}
"""


@pytest.mark.parametrize("needs", [[], ["segno>=1.6,<2"]], ids=["main", "job"])
@pytest.mark.parametrize("dry_run", [False, True], ids=["call", "dry run"])
def test_what_a_kit_works_out_fails_as_the_kit_does(kits, start, capsys, needs, dry_run):
    """`by_hand` is the kit's code: its error keeps its code, and any other is KIT_FAILED."""
    make_kit(kits, "work", WORKED, dependencies=needs, interface="writes = true")
    s = start()
    asked = {"to_scope": "work", "dry_run": dry_run}
    e = error(s.dispatch("toolkit.work", n=1, **asked), "TOO_FEW")
    assert e.message == "kit work: There are too few" and "Give more of them" in e.hint
    e = error(s.dispatch("toolkit.work", n=2, **asked), "KIT_FAILED")
    assert "KeyError, line " in e.message and "hunter2" not in f"{e.message}{e.hint}"
    ok(s.dispatch("toolkit.work", n=3, **asked))
    assert capsys.readouterr().out == ""


def test_a_script_that_was_fixed_loads_the_next_time(kits, start):
    folder = make_kit(kits, "slip", "def process(:")
    s = start()
    error(s.dispatch("toolkit.slip"), "KIT_BROKEN")
    script = folder / "slip.py"
    good = "@dataclass\nclass Params: pass\n\ndef process(c, p): return {'a': 1}"
    text = script.read_text(encoding="utf-8").replace("def process(:", good)
    script.write_text(text, encoding="utf-8")
    assert ok(s.dispatch("toolkit.slip")).report["a"] == 1
