from __future__ import annotations

from pathlib import Path

import pytest

from toft_kit.catalog import KitSource, find_source, get_kit, list_kits
from toft_kit.envfile import read_env
from toft_kit.errors import InvalidInput
from toft_kit.kinds import Kind

TOOLKIT_DIR = Path(__file__).resolve().parents[1]


def test_list_kits_reads_tool_kit_metadata(make_kit, tmp_path):
    make_kit(
        kit={"title": "Demo", "summary": "S", "engine": "demo", "script": "demo.py", "tags": ["x"]}
    )
    kits = list_kits(KitSource(tmp_path / "tools", "override"))
    assert [(kit.name, kit.title, kit.script, kit.tags) for kit in kits] == [
        ("demo", "Demo", "demo.py", ("x",))
    ]


def test_get_kit_unknown_raises_invalid_input(tmp_path):
    with pytest.raises(InvalidInput) as e:
        get_kit(KitSource(tmp_path, "override"), "nope")
    assert e.value.code == "UNKNOWN_KIT" and e.value.exit_code == 2


def test_kit_with_extra_file_is_rejected(make_kit, tmp_path):
    make_kit(files={"notes.txt": "x"})
    with pytest.raises(InvalidInput) as e:
        list_kits(KitSource(tmp_path / "tools", "override"))
    assert e.value.code == "BAD_KIT" and "notes.txt" in e.value.message


def test_ignored_dirs_do_not_count(make_kit, tmp_path):
    p = make_kit()
    (p / "__pycache__").mkdir()
    (p / ".venv").mkdir()
    assert len(list_kits(KitSource(tmp_path / "tools", "override"))) == 1


def test_find_source_prefers_override_then_checkout(tmp_path):
    repo = tmp_path / "repo"
    (repo / "toolkit" / "tools").mkdir(parents=True)
    (repo / "toolkit" / "pyproject.toml").write_text(
        '[project]\nname = "toft-kit"\n', encoding="utf-8"
    )
    assert find_source(cwd=repo / "toolkit" / "tools").origin == "checkout"
    assert find_source(override=tmp_path, cwd=repo).origin == "override"


def test_find_source_falls_back_to_installed(tmp_path):
    src = find_source(cwd=tmp_path)
    # An editable install finds the kits next to its sources: this toolkit's folders.
    assert src.origin == "installed" and src.path == TOOLKIT_DIR / "tools"
    assert src.utils == TOOLKIT_DIR / "utils"


def test_find_source_in_this_checkout():
    src = find_source(cwd=TOOLKIT_DIR / "template")
    assert (src.origin, src.path, src.utils) == (
        "checkout",
        TOOLKIT_DIR / "tools",
        TOOLKIT_DIR / "utils",
    )


def test_a_folder_named_toolkit_that_is_another_project_is_not_a_checkout(tmp_path):
    (tmp_path / "toolkit" / "tools").mkdir(parents=True)
    (tmp_path / "toolkit" / "pyproject.toml").write_text(
        '[project]\nname = "other"\n', encoding="utf-8"
    )
    assert find_source(cwd=tmp_path).origin == "installed"


def test_committed_kits_have_placeholder_env_only():
    src = find_source(cwd=Path(__file__).parent)
    for kit in list_kits(src):
        bad = read_env(kit.path / ".env").filled
        assert bad == [], f"{kit.name}: real values in .env for {bad}"


def test_kit_run_in_place_still_lists(make_kit, tmp_path):
    p = make_kit()
    (p / "uv.lock").write_text("version = 1\n", encoding="utf-8")  # `uv run` in place creates it
    assert [kit.name for kit in list_kits(KitSource(tmp_path / "tools", "override"))] == ["demo"]


def test_one_bad_kit_does_not_hide_the_others(make_kit, tmp_path):
    make_kit(name="good")
    make_kit(name="bad", files={"notes.txt": "x"})
    problems: list = []
    kits = list_kits(KitSource(tmp_path / "tools", "override"), problems=problems)
    assert [kit.name for kit in kits] == ["good"]
    assert [p.code for p in problems] == ["BAD_KIT"] and "notes.txt" in problems[0].message


def test_glibc_floor_is_read_and_checked(make_kit, tmp_path):
    from toft_kit.catalog import KitSource, get_kit
    from toft_kit.errors import InvalidInput

    make_kit(name="kafka", kit={"glibc": "2.28"})
    kit = get_kit(KitSource(tmp_path / "tools", "override"), "kafka")
    assert kit.glibc == "2.28"
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / ".env").write_text("", encoding="utf-8")
    (folder / "bad.py").write_text("", encoding="utf-8")
    (folder / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[tool.kit]\nscript = "bad.py"\nglibc = "2.x"\n', encoding="utf-8"
    )
    with pytest.raises(InvalidInput):
        get_kit(KitSource(tmp_path, "override"), "bad")


def _make_util(root: Path, name: str, *, shape: str | None = "oneshot", kind="utility") -> Path:
    path = root / name
    path.mkdir(parents=True)
    extra = f'shape = "{shape}"\n' if shape else ""
    (path / "pyproject.toml").write_text(
        f'[project]\nname = "kit-{name}"\n[tool.kit]\ntitle = "U"\nsummary = "S"\n'
        f'engine = "dev"\nscript = "{name}.py"\nkind = "{kind}"\n{extra}',
        encoding="utf-8",
    )
    (path / ".env").write_text("", encoding="utf-8")
    (path / f"{name}.py").write_text("", encoding="utf-8")
    return path


def test_utils_folder_is_listed_with_kind_and_shape(make_kit, tmp_path):
    make_kit()
    _make_util(tmp_path / "utils", "uuidulid")
    src = KitSource(tmp_path / "tools", "checkout", tmp_path / "utils")
    kits = {kit.name: kit for kit in list_kits(src)}
    assert (kits["demo"].kind, kits["demo"].shape) == (Kind.TOOL, None)
    assert (kits["uuidulid"].kind, kits["uuidulid"].shape) == (Kind.UTILITY, "oneshot")
    assert get_kit(src, "uuidulid").path == tmp_path / "utils" / "uuidulid"


def test_duplicate_name_across_tools_and_utils_is_a_problem(make_kit, tmp_path):
    make_kit(name="same")
    _make_util(tmp_path / "utils", "same")
    src = KitSource(tmp_path / "tools", "checkout", tmp_path / "utils")
    problems: list = []
    assert [kit.name for kit in list_kits(src, problems=problems)] == ["same"]
    assert problems[0].code == "BAD_KIT" and "tools/ and utils/" in problems[0].message
    with pytest.raises(InvalidInput) as e:
        get_kit(src, "same")
    assert e.value.code == "BAD_KIT"


def test_utility_in_tools_folder_is_rejected(tmp_path):
    _make_util(tmp_path / "tools", "stray")
    src = KitSource(tmp_path / "tools", "checkout", tmp_path / "utils")
    with pytest.raises(InvalidInput) as e:
        list_kits(src)
    assert "cannot live in tools/" in e.value.message


@pytest.mark.parametrize("shape", [None, "daemon"])
def test_bad_shape_is_rejected(tmp_path, shape):
    _make_util(tmp_path / "utils", "u", shape=shape)
    with pytest.raises(InvalidInput) as e:
        list_kits(KitSource(tmp_path / "utils", "override"))
    assert "shape" in e.value.message


def test_override_reads_kind_from_pyproject(make_kit, tmp_path):
    _make_util(tmp_path / "tools", "u")
    make_kit()
    kinds = {kit.name: kit.kind for kit in list_kits(KitSource(tmp_path / "tools", "override"))}
    assert kinds == {"demo": "tool", "u": "utility"}


def test_checkout_source_includes_utils(tmp_path):
    repo = tmp_path / "repo"
    (repo / "toolkit" / "tools").mkdir(parents=True)
    (repo / "toolkit" / "pyproject.toml").write_text(
        '[project]\nname = "toft-kit"\n', encoding="utf-8"
    )
    assert find_source(cwd=repo).utils == repo / "toolkit" / "utils"


def test_declared_data_file_is_accepted_and_listed(make_kit, tmp_path):
    make_kit(files={"rules.toml": "x = 1\n", "README.md": "# r\n"}, kit={"data": ["rules.toml"]})
    (kit,) = list_kits(KitSource(tmp_path / "tools", "override"))
    assert kit.other_files == ("README.md", "rules.toml")


def test_declared_data_file_that_is_missing_is_rejected(make_kit, tmp_path):
    make_kit(kit={"data": ["rules.toml"]})
    with pytest.raises(InvalidInput) as e:
        list_kits(KitSource(tmp_path / "tools", "override"))
    assert e.value.code == "BAD_KIT" and "rules.toml" in e.value.message


@pytest.mark.parametrize("name", ["sub/rules.toml", "..", ".env", "demo.py", "pyproject.toml"])
def test_data_file_names_are_checked(make_kit, tmp_path, name):
    make_kit(kit={"data": [name]})
    with pytest.raises(InvalidInput) as e:
        list_kits(KitSource(tmp_path / "tools", "override"))
    assert e.value.code == "BAD_KIT"


# -- added in toft: the folder contract, word for word ---------------------------------


@pytest.mark.parametrize(("extra", "named"), [("notes.txt", "notes.txt"), ("data/", "data")])
def test_anything_else_in_a_kit_folder_is_unexpected(make_kit, tmp_path, extra, named):
    path = make_kit()
    if extra.endswith("/"):
        (path / extra).mkdir()
    else:
        (path / extra).write_text("x", encoding="utf-8")
    with pytest.raises(InvalidInput) as e:
        list_kits(KitSource(tmp_path / "tools", "override"))
    assert e.value.code == "BAD_KIT" and f"(unexpected: {named})" in e.value.message


def test_a_kit_without_its_env_is_missing_it(make_kit, tmp_path):
    (make_kit() / ".env").unlink()
    with pytest.raises(InvalidInput) as e:
        list_kits(KitSource(tmp_path / "tools", "override"))
    assert "(missing: .env)" in e.value.message


def test_a_kits_tests_folder_is_allowed_and_not_one_of_its_files(make_kit, tmp_path):
    path = make_kit(files={"README.md": "# Demo\n"})
    (path / "tests").mkdir()
    (path / "tests" / "test_demo.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    (kit,) = list_kits(KitSource(tmp_path / "tools", "override"))
    assert kit.other_files == ("README.md",)


@pytest.mark.parametrize(
    ("asked", "hint"),
    [
        ("postgress", "Did you mean `postgres`?"),
        ("mysq", "Did you mean `mysql`?"),
        ("p0stgres", "Did you mean `postgres`?"),
        ("zzz", "Run `kit list` to see the kits."),
        ("../postgres", "Run `kit list` to see the kits."),
    ],
)
def test_an_unknown_kit_suggests_close_names(make_kit, tmp_path, asked, hint):
    for name in ("postgres", "mysql", "oracle"):
        make_kit(name=name)
    with pytest.raises(InvalidInput) as err:
        get_kit(KitSource(tmp_path / "tools", "override"), asked)
    assert (err.value.code, err.value.message, err.value.hint) == (
        "UNKNOWN_KIT",
        f"no kit named {asked!r}",
        hint,
    )
