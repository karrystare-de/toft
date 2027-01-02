"""template/gen_readmes.py writes each kit's README from the kit's own files and keeps the
hand-written notes; --check catches a README that no longer matches."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from kit_samples import write_sample_toolkit
from tool_harness import TOOLKIT_DIR, load_path

gen = load_path("kit_gen_readmes", TOOLKIT_DIR / "template" / "gen_readmes.py")
TOOL = Path("tools", "demo", "README.md")
UTILITY = Path("utils", "gizmo", "README.md")


def _gen(toolkit: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = toolkit / "template" / "gen_readmes.py"
    return subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, encoding="utf-8"
    )


def _generated(tmp_path) -> Path:
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    assert _gen(toolkit).returncode == 0
    return toolkit


def test_check_fails_until_the_readmes_are_written(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    checked = _gen(toolkit, "--check")
    assert checked.returncode == 1
    assert checked.stdout.splitlines() == ["demo/README.md: differs", "gizmo/README.md: differs"]
    assert not (toolkit / TOOL).exists()  # --check writes nothing
    written = _gen(toolkit)
    assert written.returncode == 0 and "demo/README.md: updated" in written.stdout
    assert (toolkit / TOOL).read_bytes().count(b"\r\n") == 0  # LF on every system
    assert _gen(toolkit, "--check").returncode == 0


def test_a_tool_readme_comes_from_its_files(tmp_path):
    text = (_generated(tmp_path) / TOOL).read_text(encoding="utf-8")
    assert text.startswith("# Demo connection probe\n")
    assert "Logs in to a demo database through the DB-API driver `demodb`" in text  # docstring
    assert "**Probes:** login, `select 1`, user and grants." in text  # toolkit README table
    assert "**Also works with:** Demo Cloud." in text
    assert "| `DEMO_USER` | User to log in as. |" in text  # .env and its comments
    assert "| `AUTH_FAILED` | 3 | The user or password is wrong. |" in text  # RULES
    assert "kit bundle demo --mode package --target windows" in text
    assert "It does not need toft." in text
    # toft's toolkit plugin comes later (ticket 78); a README must not promise it today.
    assert "toft toolkit" not in text
    for heading in ("## How to use it", "## Settings", "## Troubleshooting", "## Common questions"):
        assert heading in text


def test_a_utility_readme_comes_from_its_files(tmp_path):
    text = (_generated(tmp_path) / UTILITY).read_text(encoding="utf-8")
    assert text.startswith("# Gizmo\n")
    assert "**Shape:** oneshot." in text and "`psutil>=6,<8`" in text  # [tool.kit], dependencies
    assert "uv run gizmo.py hello" in text  # EXAMPLES
    assert "| `NO_WORDS` | 2 | No word was given. | Give at least one word. |" in text  # ERRORS
    assert "| `GIZMO_TIMES` | How many times to repeat each word, default 1. |" in text


def test_a_readme_says_what_starts_it_as_it_is_typed_there(tmp_path):
    """PowerShell runs no `run.cmd` of its folder by that name alone."""
    toolkit = _generated(tmp_path)
    tool = (toolkit / TOOL).read_text(encoding="utf-8")
    utility = (toolkit / UTILITY).read_text(encoding="utf-8")
    assert "| box, package | `./run.sh` | `.\\run.cmd` |" in tool
    assert "`./run.sh` (Linux) or `.\\run.cmd` (Windows)" in utility


def test_no_readme_has_a_line_to_type_that_powershell_does_not_find():
    written = [*TOOLKIT_DIR.glob("tools/*/README.md"), *TOOLKIT_DIR.glob("utils/*/README.md")]
    lost = re.compile(r"`run\.cmd` (?:\|$|\(Windows\))|\|\s*run\.cmd -", re.MULTILINE)
    found = [path.parent.name for path in written if lost.search(path.read_text(encoding="utf-8"))]
    assert written and found == []


def test_a_kit_readme_lists_its_interface(tmp_path):
    text = gen.render_utility("filecrypt", "")
    assert "## Use it from Python" in text
    assert "`process(config, params)`" in text
    assert "| `passphrase` | `str` | `''` | `FILECRYPT_PASSPHRASE`, secret |" in text
    assert "| `file` | `Path` | required | `<file>` | input |" in text
    # A field filled in by hand when it is not given says how, from its function's docstring.
    by_hand = "name.kfc next to the input, or its name without .kfc"
    assert f"| `out` | `Path` | {by_hand} | `--out` | output |" in text
    fields = gen.render_utility("csvdoctor", "")
    assert "| `file` | `Path` | required | `<file>`, or `CSVDOCTOR_FILE` | input |" in fields
    assert "| `out` | `Path` | the folder the CSV file is in | `--out` | output_dir |" in fields
    regextest = gen.render_utility("regextest", "")
    assert "`Config` has no fields." in regextest
    assert "`process(config, params, progress=None)`" in regextest
    # A field with no argument of its own says so.
    pdftools = gen.render_utility("pdftools", "")
    assert "| `folder` | `Path \\| None` | `None` | none | output_dir |" in pdftools
    # gizmo has no process: no interface to show.
    assert "## Use it from Python" not in (_generated(tmp_path) / UTILITY).read_text(
        encoding="utf-8"
    )


def test_a_code_listed_twice_shows_each_of_its_rows_once(tmp_path):
    # A carrier and its blocks (*DB_ERRORS) may list one code for different settings: each
    # row's hint names its own, so every distinct row shows, together, and a repeat once.
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    script = toolkit / "utils" / "gizmo" / "gizmo.py"
    one = 'ERRORS = (("NO_WORDS", 2, "No word was given.", "Give at least one word."),)'
    more = (
        ', ("OTHER", 1, "x.", "y."), ("NO_WORDS", 2, "A block row.", "Its hint."),'
        ' ("NO_WORDS", 2, "No word was given.", "Give at least one word."))'
    )
    text = script.read_text(encoding="utf-8")
    assert one in text
    script.write_text(text.replace(one, one.replace(",)", more)), encoding="utf-8")
    assert _gen(toolkit).returncode == 0
    readme = (toolkit / UTILITY).read_text(encoding="utf-8")
    assert readme.count("| `NO_WORDS` |") == 2 and readme.count("Give at least one word.") == 1
    assert readme.index("A block row.") < readme.index("| `OTHER` |")


def test_notes_are_kept_when_regenerated(tmp_path):
    toolkit = _generated(tmp_path)
    readme = toolkit / TOOL
    text = readme.read_text(encoding="utf-8")
    assert f"{gen.NOTES_BEGIN}\n- (none yet)\n{gen.NOTES_END}" in text
    edited = text.replace("- (none yet)", "- Demo Cloud needs `DEMO_PORT=6432`.")
    readme.write_text(edited, encoding="utf-8", newline="\n")
    assert _gen(toolkit, "--check").returncode == 0  # notes are not generated text
    env = toolkit / "tools" / "demo" / ".env"
    env.write_text(
        env.read_text(encoding="utf-8").replace("User to log in as.", "Login user."),
        encoding="utf-8",
        newline="\n",
    )
    assert _gen(toolkit, "--check").stdout == "demo/README.md: differs\n"
    _gen(toolkit)
    text = readme.read_text(encoding="utf-8")
    assert "| `DEMO_USER` | Login user. |" in text and "Demo Cloud needs `DEMO_PORT=6432`" in text


def test_a_new_readme_gets_its_first_notes_from_readme_notes(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    # Its own notes file: the real one names real kits, and "demo" is not one of them.
    (toolkit / "template" / "readme_notes.py").write_text(
        'NOTES: dict[str, list[str]] = {"demo": ["One."]}\nUTIL_NOTES: dict[str, list[str]] = {}\n',
        encoding="utf-8",
        newline="\n",
    )
    _gen(toolkit)
    assert f"{gen.NOTES_BEGIN}\n- One.\n{gen.NOTES_END}" in (toolkit / TOOL).read_text(
        encoding="utf-8"
    )


def test_the_committed_readmes_match_the_generator():
    assert gen.sync(check=True) == [], "run: uv run python template/gen_readmes.py"
