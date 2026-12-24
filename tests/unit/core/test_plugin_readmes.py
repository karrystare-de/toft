"""scripts/gen_plugin_readmes.py: each plugin's README, generated from its own files."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
SCRIPT = ROOT / "scripts" / "gen_plugin_readmes.py"
_spec = importlib.util.spec_from_file_location("gen_plugin_readmes", SCRIPT)
gen = importlib.util.module_from_spec(_spec)
sys.modules["gen_plugin_readmes"] = gen  # its dataclasses look their module up there
_spec.loader.exec_module(gen)


# echo's summary, as its pyproject.toml gives it
SUMMARY = (
    "Test fixture for runtime calls: routing, answers, deferred writes, refusals, child runs "
    "and secrets."
)


def _copy_echo(tmp_path: Path, readme: bool = False) -> Path:
    """`plugins/echo/` under tmp_path: its pyproject.toml (and README when asked). The
    operations come from the installed toft_echo."""
    plugins = tmp_path / "plugins"
    folder = plugins / "echo"
    folder.mkdir(parents=True)
    shutil.copy(ROOT / "plugins" / "echo" / "pyproject.toml", folder / "pyproject.toml")
    if readme:
        shutil.copy(ROOT / "plugins" / "echo" / "README.md", folder / "README.md")
    return plugins


def test_the_operations_a_plugin_makes_for_each_kit_are_one_row():
    """A row for each would go stale with every kit's summary, and a list of them is
    `toft toolkit list`."""
    rows = gen.operation_rows("toolkit", {"name": "<kit>", "help": "One | each."})
    (made,) = [r for r in rows if "<kit>" in r]
    assert made == "| `toolkit.<kit>` | main or runtime | S0 or S1 | One \\| each. |"
    assert rows[-1] == made and "| `toolkit.list` | main | S0 |" in rows[4]
    assert len(rows) == len([h for h in rows if h.startswith("| `toolkit.")]) < 12
    assert len(gen.operation_rows("toolkit")) > 180  # nothing says what to call them


def test_what_an_operation_does_is_a_whole_sentence():
    """The README, `--help` and the console show the first line of a handler's docstring."""
    rows = [
        row
        for folder in sorted((ROOT / "plugins").iterdir())
        if (folder / "pyproject.toml").is_file() and folder.name != "toolkit"
        for row in gen.operation_rows(folder.name)
        if row.startswith(f"| `{folder.name}.")
    ]
    assert len(rows) > 100
    assert [row for row in rows if not re.search(r"[.!?)] \|$", row)] == []


def _run(plugins: Path, *args: str, monkeypatch, capsys) -> tuple[int, str, str]:
    monkeypatch.setattr(gen, "PLUGINS", plugins)
    code = gen.main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_the_readmes_of_this_checkout_are_current():
    assert gen.sync(ROOT / "plugins", check=True) == []
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_the_readme_is_written_from_tool_toft_and_the_modules_operations(tmp_path):
    plugins = _copy_echo(tmp_path)
    assert gen.sync(plugins, check=False) == ["echo"]
    text = (plugins / "echo" / "README.md").read_text(encoding="utf-8")
    assert text.startswith(f"# Echo\n\n{SUMMARY}\n\n<!-- Generated")
    assert "Plugin `toft-echo` (import `toft_echo`), module `echo`." in text
    assert "**Tags:** test." in text
    assert "**Internal:**" in text
    assert (
        "| Operation | Runs in | Tier | Help |\n"
        "|---|---|---|---|\n"
        "| `echo.ask_path` | runtime | S0 | Report main's storage.path answer for a scope (a "
        "fixture for answered reads). |\n"
    ) in text
    assert (
        "| `echo.say` | runtime | S0 | Say the text back (a fixture for runtime routing). |\n"
        in (text)
    )
    assert "## Features" not in text  # echo lists none
    assert text.endswith(f"{gen.NOTES_BEGIN}\n- (none yet)\n{gen.NOTES_END}\n")
    assert b"\r" not in (plugins / "echo" / "README.md").read_bytes()


def test_a_plugin_with_no_operations_yet_says_so_instead_of_an_empty_table(tmp_path, monkeypatch):
    """A plugin whose MODULE has its config and no operation yet, as a new one starts."""
    folder = tmp_path / "plugins" / "nothing"
    (folder / "src" / "toft_nothing").mkdir(parents=True)
    echo = (ROOT / "plugins" / "echo" / "pyproject.toml").read_text(encoding="utf-8")
    (folder / "pyproject.toml").write_text(echo.replace("echo", "nothing"), encoding="utf-8")
    (folder / "src" / "toft_nothing" / "__init__.py").write_text(
        "from toft.core.config import ModuleConfig\n"
        "from toft.dispatch import ModuleSpec\n"
        "MODULE = ModuleSpec('nothing', ModuleConfig, ())\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(folder / "src"))
    try:
        gen.sync(tmp_path / "plugins", check=False)
    finally:
        sys.modules.pop("toft_nothing", None)
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert "## Operations\n\nNone yet.\n\n## " in readme
    assert "| Operation |" not in readme


def test_the_features_get_a_table(tmp_path):
    plugins = _copy_echo(tmp_path)
    toml = plugins / "echo" / "pyproject.toml"
    features = (
        '\n[tool.toft.features]\nrun = "nothing more"\noracle = "installs oracledb: Oracle | '
        'any version"\n'
    )
    text = toml.read_text(encoding="utf-8").replace(
        "\n[build-system]", features + "\n[build-system]"
    )
    toml.write_text(text, encoding="utf-8")
    gen.sync(plugins, check=False)
    readme = (plugins / "echo" / "README.md").read_text(encoding="utf-8")
    assert (  # by the feature's name: the base `echo` (its `run` extra), then `echo[oracle]`
        "## Features\n\n| Feature | What it adds |\n|---|---|\n"
        "| `echo` | nothing more |\n"
        "| `echo[oracle]` | installs oracledb: Oracle \\| any version |\n"
    ) in readme


def test_check_names_the_plugin_whose_readme_is_out_of_date(tmp_path, monkeypatch, capsys):
    plugins = _copy_echo(tmp_path, readme=True)
    assert _run(plugins, "--check", monkeypatch=monkeypatch, capsys=capsys) == (0, "", "")
    readme = plugins / "echo" / "README.md"
    edited = readme.read_text(encoding="utf-8").replace("| runtime | S0 |", "| main | S0 |")
    readme.write_text(edited, encoding="utf-8")

    code, out, _ = _run(plugins, "--check", monkeypatch=monkeypatch, capsys=capsys)

    assert code == 1
    assert out.splitlines() == [
        "plugins/echo/README.md: differs",
        "fix: run `uv run python scripts/gen_plugin_readmes.py` and commit the result",
    ]
    assert readme.read_text(encoding="utf-8") == edited  # --check writes nothing
    code, out, _ = _run(plugins, monkeypatch=monkeypatch, capsys=capsys)
    assert (code, out) == (0, "plugins/echo/README.md: updated\n")
    assert "| `echo.say` | runtime | S0 |" in readme.read_text(encoding="utf-8")


def test_a_missing_readme_is_out_of_date_and_check_writes_none(tmp_path):
    plugins = _copy_echo(tmp_path)
    assert gen.sync(plugins, check=True) == ["echo"]
    assert not (plugins / "echo" / "README.md").exists()


def test_the_hand_written_notes_are_kept(tmp_path):
    plugins = _copy_echo(tmp_path)
    gen.sync(plugins, check=False)
    readme = plugins / "echo" / "README.md"
    text = readme.read_text(encoding="utf-8")
    readme.write_text(text.replace("- (none yet)", "- my note\n\n  more"), encoding="utf-8")
    assert gen.sync(plugins, check=True) == []
    readme.write_text(readme.read_text(encoding="utf-8").replace("# Echo", "# Old"), "utf-8")
    assert gen.sync(plugins, check=False) == ["echo"]
    text = readme.read_text(encoding="utf-8")
    assert text.startswith("# Echo\n") and "- my note\n\n  more\n" in text


def test_a_readme_without_notes_markers_is_never_overwritten(tmp_path, monkeypatch, capsys):
    plugins = _copy_echo(tmp_path)
    readme = plugins / "echo" / "README.md"
    readme.write_text("# Echo\n\nHand-written text with no markers.\n", encoding="utf-8")
    assert gen.sync(plugins, check=True) == ["echo"]
    with pytest.raises(gen.ReadmeError) as e:
        gen.sync(plugins, check=False)
    assert "plugins/echo/README.md" in e.value.message and "notes markers" in e.value.message
    assert gen.NOTES_BEGIN in e.value.hint and gen.NOTES_END in e.value.hint
    assert readme.read_text(encoding="utf-8").endswith("with no markers.\n")  # kept
    code, _, err = _run(plugins, monkeypatch=monkeypatch, capsys=capsys)
    assert code == 2
    assert "error: plugins/echo/README.md" in err and f"fix: {e.value.hint}" in err
    # with the markers added, the text between them is kept as the notes
    readme.write_text(f"{gen.NOTES_BEGIN}\n- my note\n{gen.NOTES_END}\n", encoding="utf-8")
    assert gen.sync(plugins, check=False) == ["echo"]
    assert "- my note" in readme.read_text(encoding="utf-8")


def test_a_plugin_without_a_tool_toft_table_is_a_hinted_error(tmp_path, monkeypatch, capsys):
    plugins = _copy_echo(tmp_path)
    toml = plugins / "echo" / "pyproject.toml"
    text = toml.read_text(encoding="utf-8")
    start, end = text.index("[tool.toft]"), text.index("[build-system]")
    toml.write_text(text[:start] + text[end:], encoding="utf-8")
    for check in (True, False):
        with pytest.raises(gen.ReadmeError) as e:
            gen.sync(plugins, check=check)
        assert "[tool.toft]" in e.value.message and "plugins/echo" in e.value.message
        assert "title" in e.value.hint and "plugins/README.md" in e.value.hint
    assert not (plugins / "echo" / "README.md").exists()
    toml.write_text(text.replace('title = "Echo"\n', ""), encoding="utf-8")
    with pytest.raises(gen.ReadmeError) as e:
        gen.sync(plugins, check=True)
    assert "has no title" in e.value.message
    code, _, err = _run(plugins, "--check", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 2 and "fix:" in err


def test_a_plugin_that_is_not_installed_says_how_to_install_it(tmp_path):
    plugins = _copy_echo(tmp_path)
    folder = plugins / "echo"
    folder.rename(plugins / "nosuch")
    with pytest.raises(gen.ReadmeError) as e:
        gen.sync(plugins, check=True)
    assert "toft_nosuch" in e.value.message
    assert "uv sync --all-packages --extra all" in e.value.hint


def test_the_plugins_pyproject_is_read_into_plugin_info():
    info = gen.read_plugin(ROOT / "plugins" / "echo")
    assert info == gen.PluginInfo(
        package="toft-echo",
        title="Echo",
        summary=SUMMARY,
        module="echo",
        tags=("test",),
        features={},
        internal=True,
    )


def test_a_pyproject_with_a_byte_order_mark_is_read(tmp_path):
    plugins = _copy_echo(tmp_path, readme=True)
    toml = plugins / "echo" / "pyproject.toml"
    toml.write_bytes(b"\xef\xbb\xbf" + toml.read_bytes())
    assert gen.sync(plugins, check=True) == []


def test_a_pyproject_that_is_not_toml_is_a_hinted_error(tmp_path, monkeypatch, capsys):
    plugins = _copy_echo(tmp_path)
    toml = plugins / "echo" / "pyproject.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + "\n[tool.toft\n", encoding="utf-8")
    with pytest.raises(gen.ReadmeError) as e:
        gen.sync(plugins, check=True)
    assert e.value.message.startswith("plugins/echo/pyproject.toml is not valid TOML")
    assert "line" in e.value.message and "plugins/echo/pyproject.toml" in e.value.hint
    code, out, err = _run(plugins, "--check", monkeypatch=monkeypatch, capsys=capsys)
    assert (code, out) == (2, "")
    assert "error: plugins/echo/pyproject.toml is not valid TOML" in err and "fix:" in err
