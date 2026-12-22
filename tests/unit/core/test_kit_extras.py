"""scripts/gen_kit_extras.py: the toolkit plugin's extra for each kit (its dependencies), and
the kits that clash, written from the kits' own pyproject.toml files."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from toft.core.checkout import (
    as_it_is,
    indexed_kits,
    indexed_plugin_extras,
    kit_projects,
)
from toft.core.packages import normal

ROOT = Path(__file__).parents[3]
SCRIPT = ROOT / "scripts" / "gen_kit_extras.py"
_spec = importlib.util.spec_from_file_location("gen_kit_extras", SCRIPT)
gen = importlib.util.module_from_spec(_spec)
sys.modules["gen_kit_extras"] = gen  # its dataclasses look their module up there
_spec.loader.exec_module(gen)

PLUGIN = f"""\
[project]
name = "toft-toolkit"

[project.optional-dependencies]
run = []  # by hand
{gen.EXTRAS_BEGIN}
{gen.EXTRAS_END}

[tool.toft]
title = "Toolkit"
"""
MAIN = f"""\
[project]
name = "toft"

[project.optional-dependencies]
main = ["cryptography>=44,<52", "toft-toolkit>=0.1"]
all = ["toft[main]"]

[tool.uv]
{gen.CLASHES_BEGIN}
{gen.CLASHES_END}

[tool.uv.workspace]
members = ["plugins/*"]
"""


@pytest.fixture
def repo(tmp_path) -> Path:
    """A checkout with no kit yet."""
    (tmp_path / "plugins" / "toolkit").mkdir(parents=True)
    (tmp_path / "plugins" / "toolkit" / "pyproject.toml").write_text(PLUGIN, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(MAIN, encoding="utf-8")
    return tmp_path


def kit(repo: Path, name: str, *dependencies: str, where: str = "utils", text: str = "") -> None:
    folder = repo / "toolkit" / where / name
    folder.mkdir(parents=True)
    named = ", ".join(f'"{d}"' for d in dependencies)
    text = text or (
        f'[project]\nname = "kit-{name}"\nversion = "0.1.0"\ndependencies = [{named}]\n'
        f'[tool.kit]\nscript = "{name}.py"\n'
    )
    (folder / "pyproject.toml").write_text(text, encoding="utf-8", newline="\n")


def written(repo: Path) -> tuple[dict, list]:
    """The plugin's extras and the root's conflicts, as TOML reads them."""
    plugin = tomllib.loads(
        (repo / "plugins" / "toolkit" / "pyproject.toml").read_text(encoding="utf-8")
    )
    main = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    return plugin["project"]["optional-dependencies"], main["tool"]["uv"]["conflicts"]


def test_the_extras_of_this_checkout_are_current():
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_every_kit_has_an_extra_of_its_own_dependencies():
    """What the generator wrote, read without it: `toolkit[<kit>]` installs what the kit's
    own pyproject.toml asks for, a kit that needs nothing included."""
    extras, _ = written(ROOT)
    kits = {k.name: k.project["dependencies"] for k in kit_projects(ROOT)}
    assert len(kits) > 180 and extras.pop("run") == []
    assert extras == kits


def test_every_kits_dependencies_are_in_the_repositorys_lock():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    (plugin,) = [p for p in lock["package"] if p["name"] == "toft-toolkit"]
    provided = set(plugin["metadata"]["provides-extras"])
    locked = {p["name"] for p in lock["package"]}
    for found in kit_projects(ROOT):
        assert found.name in provided, found.name
        needs = {normal(gen.named(d)) for d in found.project["dependencies"]}
        assert needs <= locked, found.name


def test_each_kit_gets_an_extra_and_what_is_by_hand_is_kept(repo, capsys):
    kit(repo, "qrcode", "segno>=1.6,<2")
    kit(repo, "epoch")
    kit(repo, "ftp", "x>=1,<2; sys_platform == 'win32'", where="tools")

    assert gen.main([], repo) == 0
    extras, conflicts = written(repo)
    assert extras == {
        "run": [],
        "epoch": [],
        "ftp": ["x>=1,<2; sys_platform == 'win32'"],
        "qrcode": ["segno>=1.6,<2"],
    }
    assert conflicts == []
    text = (repo / "plugins" / "toolkit" / "pyproject.toml").read_text(encoding="utf-8")
    assert "run = []  # by hand" in text and text.endswith('title = "Toolkit"\n')
    out = capsys.readouterr().out
    assert "plugins/toolkit/pyproject.toml: updated" in out and "uv lock" in out
    assert gen.main(["--check"], repo) == 0  # a second run finds nothing to do


def test_check_names_the_stale_file_and_writes_nothing(repo, capsys):
    kit(repo, "epoch")
    before = (repo / "plugins" / "toolkit" / "pyproject.toml").read_bytes()

    assert gen.main(["--check"], repo) == 1
    out = capsys.readouterr().out
    assert "plugins/toolkit/pyproject.toml: differs" in out
    assert "uv run --no-project python scripts/gen_kit_extras.py" in out and "uv lock" in out
    assert (repo / "plugins" / "toolkit" / "pyproject.toml").read_bytes() == before


def test_the_index_says_what_toft_needs_of_each_kit_at_start_up(repo, capsys):
    kit(repo, "one", "requests>=2")
    kit(repo, "two", where="tools")
    (repo / "toolkit" / "utils" / "one" / "pyproject.toml").write_text(
        """[project]
name = "kit-one"
version = "0.1.0"
dependencies = ["requests>=2"]
[tool.kit]
title = "TÃªn má»™t"
summary = "Does one."
engine = "data"
tags = ["a", "b"]
script = "one.py"
[tool.kit.interface]
writes = "fix"
platform = "one"
settings = { host = "server" }
""",
        encoding="utf-8",
        newline="\n",
    )
    assert gen.main([], repo) == 0
    assert "toolkit/kits.json: updated" in capsys.readouterr().out
    text = (repo / "toolkit" / "kits.json").read_text(encoding="utf-8")
    assert sum(line.startswith('  "') for line in text.splitlines()) == 2  # a line each, to merge
    assert "TÃªn má»™t" in text and text.endswith("\n")
    one, two = sorted(indexed_kits(repo), key=lambda k: k.name)
    fresh = {k.name: k for k in kit_projects(repo)}
    assert one.tool == {k: v for k, v in fresh["one"].tool.items() if k != "script"}
    assert one.project["dependencies"] == ["requests>=2"] and two.tool == {}
    assert all(as_it_is(repo, k) is k for k in (one, two))


def test_the_index_names_the_other_plugins_extras(repo):
    (repo / "plugins" / "db").mkdir()
    (repo / "plugins" / "db" / "pyproject.toml").write_text(
        '[project]\nname = "toft-db"\n[project.optional-dependencies]\noracle = []\nrun = []\n',
        encoding="utf-8",
    )
    kit(repo, "one")
    assert gen.main([], repo) == 0
    assert indexed_plugin_extras(repo, but="toolkit") == {"oracle", "run"}


def test_check_refuses_an_index_of_a_kit_that_changed_since(repo, capsys):
    kit(repo, "one")
    assert gen.main([], repo) == 0 == gen.main(["--check"], repo)
    file = repo / "toolkit" / "utils" / "one" / "pyproject.toml"
    file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))  # as git may write it on Windows
    assert gen.main(["--check"], repo) == 0
    file.write_text(file.read_text(encoding="utf-8") + "# mine\n", encoding="utf-8")
    capsys.readouterr()
    assert gen.main(["--check"], repo) == 1
    out = capsys.readouterr().out
    assert "toolkit/kits.json: differs" in out and "uv run --no-project python scripts" in out
    assert "uv lock" not in out  # it holds nothing of the index


def test_kits_whose_bounds_share_no_version_are_declared_to_uv(repo):
    """uv locks one version of a package for the workspace, unless it is told which extras
    are never installed together: it then keeps one for each."""
    kit(repo, "oldpdf", "pdf-lib>=1,<2")
    kit(repo, "newpdf", "Pdf_Lib>=2,<3", "other>=1,<9")
    kit(repo, "anypdf", "pdf-lib>=1,<3")

    assert gen.main([], repo) == 0
    assert written(repo)[1] == [
        [
            {"package": "toft-toolkit", "extra": "newpdf"},
            {"package": "toft-toolkit", "extra": "oldpdf"},
        ]
    ]


def test_a_kit_that_clashes_with_mains_own_is_declared_against_each_of_its_extras(repo):
    kit(repo, "oldcrypto", "cryptography>=40,<44")

    assert gen.main([], repo) == 0
    assert written(repo)[1] == [
        [{"package": "toft", "extra": e}, {"package": "toft-toolkit", "extra": "oldcrypto"}]
        for e in ("all", "main")
    ]


def test_a_clash_only_uv_can_see_is_declared_by_hand(repo, monkeypatch):
    kit(repo, "one", "a>=1,<2")
    kit(repo, "two", "b>=1,<2")
    monkeypatch.setattr(gen, "KNOWN_CLASHES", (("two", "one"),))

    assert gen.main([], repo) == 0
    assert written(repo)[1] == [
        [
            {"package": "toft-toolkit", "extra": "one"},
            {"package": "toft-toolkit", "extra": "two"},
        ]
    ]


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("[project\n", "toolkit/utils/bad/pyproject.toml can't be read (TOMLDecodeError)"),
        ("[tool.kit]\n", "toolkit/utils/bad/pyproject.toml has no [project] table"),
    ],
)
def test_a_kit_that_cannot_be_read_stops_it_with_a_fix(repo, capsys, text, said):
    kit(repo, "bad", text=text)
    before = (repo / "plugins" / "toolkit" / "pyproject.toml").read_bytes()

    assert gen.main([], repo) == 2
    err = capsys.readouterr().err
    assert said in err and "fix:" in err
    assert (repo / "plugins" / "toolkit" / "pyproject.toml").read_bytes() == before


def test_a_file_without_the_markers_is_never_rewritten(repo, capsys):
    (repo / "pyproject.toml").write_text("[project]\nname = 'toft'\n", encoding="utf-8")

    assert gen.main([], repo) == 2
    err = capsys.readouterr().err
    assert "pyproject.toml has no" in err and gen.CLASHES_BEGIN in err
