"""A command line written once for every shell (`toft.cli.escaped`): Git Bash, Windows
PowerShell and PowerShell 7 each give a program the very words that were written, whatever is
in them. The shells that are here run it, over random words too; a program on Windows gets its
words back from one line, and each shell writes that line its own way."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from toft.cli.escaped import BATCH, ESCAPED, command_line, unescaped
from toft.console.run_script import as_typed
from toft.core.errors import HandlerError

DUMP = "import json, sys; sys.stdout.write(json.dumps(sys.argv[1:]))"
AWKWARD = [
    "a b", "it's", 'say "hi"', "$HOME", "$(whoami)", "`whoami`", "%PATH%", "100%", "a\nb",
    "a\r\nb", "tab\there", "", " ", "  two  ", "-x", "--flag", "a\\", "a b\\", "\\\\srv\\x\\",
    'C:\\a b\\"c"\\', '{"id": "7", "a": [1, null]}', "[1, 2]", "a,b", "a;b", "a&b", "a|b", "a>b",
    "<password>", "!!", "!1", "#x", "@last", "@{a=1}", "~", "~/x", "~\\x", "/etc", "x=/etc/y",
    "/", "https://h/x?a=1&b=2", "‘curly’", "“double”", "‚low‛", "Đặng Tuấn", "日本語", "😀",
    "a\u200bb", "a\u00a0b", "\u202eevil", "*.csv", "a?b", "(x)", "$x'y\"z", "'", '"', "\\", "\\n",
    "\\u0041", "--%", "--escaped", "^caret^", "a=b", "=", "x`ny", "\x1b[31m",
    "-I/foo", "--text=-I/foo", "x=-b/foo", "@-b/foo", "_/foo", "x=_/foo", "a -b/c", "a-b/c",
    "=~/x", "@~/x", "select total/100::numeric from t", "a/b::int", "raw/x:.y", "a/b:c/d",
    ".:.%PATH%", "a\n:.b", "\\:.", "a:.b", ";:..",
    "-a.txt", "-p3.12", "-x:", "-x:y", "--a.b", "--a:b", "-1.50", "-1", "1.50", "10kb", "0x10",
]  # fmt: skip


def shells() -> list[str]:
    """The shells of this machine; on Windows, bash is Git's and never WSL's."""
    found = [name for name in ("pwsh", "powershell") if shutil.which(name)]
    if sys.platform != "win32":
        return [*found, "bash"] if shutil.which("bash") else found
    return [*found, "bash"] if _git_bash() else found


def _git_bash() -> str | None:
    git = shutil.which("git")
    if git is None:
        return None
    for folder in Path(git).resolve().parents:
        if (bash := folder / "bin" / "bash.exe").is_file():
            return str(bash)
    return None


def heard(shell: str, words: list[str], tmp_path: Path) -> list[str]:
    """The words a program gets from `command_line(words)` in `shell`, as toft reads them."""
    dump = tmp_path / "dump.py"
    dump.write_text(DUMP, encoding="utf-8")
    python = f'"{sys.executable}"' if shell == "bash" else f'& "{sys.executable}"'
    got = _run(shell, f'{python} "{dump}" {command_line(words)}\n', tmp_path)
    return unescaped(got[1:]) if got[:1] == [ESCAPED] else got


def _run(shell: str, line: str, tmp_path: Path) -> list[str]:
    """What `line` prints in `shell`, read as JSON."""
    if shell == "bash":
        script = tmp_path / "run.sh"
        script.write_bytes(line.encode("utf-8"))
        run = [(_git_bash() if sys.platform == "win32" else None) or "bash", str(script)]
    else:
        script = tmp_path / "run.ps1"
        script.write_bytes(line.encode("utf-8-sig"))  # Windows PowerShell reads no other UTF-8
        options = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
        run = [shell, *options, str(script)]
    done = subprocess.run(run, capture_output=True, timeout=120)
    assert done.returncode == 0 and done.stdout, done.stderr.decode(errors="replace")
    return json.loads(done.stdout)


ODD = "'\"$`%!\\/ \n\t-=,;&|<>^(){}[]@#~*?:.é日😀’“a1Z_"
FLAGS = "--//aI1_=:.,@~+ é"  # what Git Bash and PowerShell read flags and paths by
LISTS = ':.:.\\\n;%"/a~'  # and lists of paths, where an escape's own backslash counts


def random_words(seed: int, n: int, of: str = ODD) -> list[str]:
    pick = random.Random(seed)
    return ["".join(pick.choices(of, k=pick.randint(0, 12))) for _ in range(n)]


@pytest.mark.parametrize("shell", shells())
def test_each_shell_gives_the_program_the_words_that_were_written(shell, tmp_path):
    assert heard(shell, AWKWARD, tmp_path) == AWKWARD
    for words in (random_words(68, 300), random_words(4, 800, FLAGS), random_words(5, 400, LISTS)):
        assert heard(shell, words, tmp_path) == words


@pytest.mark.parametrize("shell", shells())
def test_words_that_need_no_escape_are_given_whole_too(shell, tmp_path):
    words = [
        w
        for w in [*AWKWARD, *random_words(7, 2000), *random_words(9, 1500, FLAGS)]
        if not command_line([w]).startswith("--e")
    ]
    assert len(words) > 400 and ESCAPED not in command_line(words)
    assert heard(shell, words, tmp_path) == words


def test_a_plain_command_is_written_as_a_person_types_it():
    words = ["storage", "search", "raw", "--limit", "5", "--find", "two words"]
    assert command_line(words) == "storage search raw --limit 5 --find 'two words'"
    assert command_line(["runs", "rerun", "@last-run"]) == "runs rerun '@last-run'"
    assert command_line(["x", "it's"]) == 'x "it\'s"'
    assert command_line(["x", "raw/a-b/c.csv", "a_b/c"]) == "x raw/a-b/c.csv a_b/c"
    assert command_line(["x", "select a/100::int"]) == "x 'select a/100::int'"
    assert command_line(["x", "Đặng Tuấn"]) == "x 'Đặng Tuấn'"


def test_an_escaped_command_is_one_line_that_can_be_read():
    line = command_line(["db", "fetch_all", 'select *\nfrom "Orders"'])
    assert line == f"{ESCAPED} db fetch_all 'select *\\nfrom \\u0022Orders\\u0022'"


def test_a_second_escaped_ends_the_escapes():
    """What a person types in a placeholder's place, a password with a backslash, is itself."""
    words = [r"a\tb", "--password", r"n\new"]
    assert unescaped([words[0], ESCAPED, *words[1:]]) == ["a\tb", "--password", r"n\new"]
    assert unescaped([ESCAPED, r"\q"]) == [r"\q"]


@pytest.mark.parametrize("words", [["a\\q"], ["a\\"], ["\\u12"], ["\\ud800"]])
def test_a_word_that_is_no_escape_is_refused_and_not_shown(words):
    with pytest.raises(HandlerError) as refused:
        unescaped(words)
    assert refused.value.code == "INVALID_ARGS" and words[0] not in refused.value.message


@pytest.mark.skipif(sys.platform != "win32", reason="run.bat is for Windows")
@pytest.mark.parametrize("folder", ["plain", "my toft"])
@pytest.mark.parametrize("shell", shells())
def test_a_batch_file_that_hands_its_words_on_gives_them_whole(shell, folder, tmp_path):
    """run.bat's own lines: cmd reads the words before toft does. In a folder with a space in
    its name, Git Bash gives cmd no word in quotes besides."""
    here = tmp_path / folder
    here.mkdir()
    script = Path(__file__).parents[3].joinpath("run.bat").read_text(encoding="utf-8")
    words = [*AWKWARD, *random_words(5, 60)]
    (here / "dump.py").write_text(DUMP, encoding="utf-8")
    handed = script[script.index(":command\n") : script.index(":over\n")]
    assert '"%TOFT%" ' in handed
    handed = handed.replace('"%TOFT%" ', f'"{sys.executable}" "%HERE%dump.py" ')
    batch = f'@echo off\nset "HERE=%~dp0"\n{handed}'
    (here / "hand.bat").write_bytes(batch.replace("\n", "\r\n").encode())
    start = as_typed(f"{here.as_posix()}/hand.bat")
    hard = BATCH + (" " if '"' in start else "")
    got = _run(shell, f"{start} -- {command_line(words, hard=hard)}\n", tmp_path)
    assert got[0] == ESCAPED and unescaped(got[1:]) == words


def test_toft_reads_an_escaped_command_as_the_command_it_is(acme, run):
    code, out, err = run(
        "--escaped", "demo", "say", "say \\u0022hi\\u0022\\n\\\\", "--color", "red"
    )
    assert code == 0 and 'say "hi"\n\\' in out.replace("\n  ", "\n"), err
    code, out, err = run("--escaped", "--json", "demo", "say", "a\\qb", "--color", "red")
    (error,) = json.loads(out)["errors"]
    assert code == 2 and error["code"] == "INVALID_ARGS" and "a\\qb" not in out + err
    code, _, err = run("demo", "--escaped", "say", "x", "--color", "red")  # the first word only
    assert code == 2
