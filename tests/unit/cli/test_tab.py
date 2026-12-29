"""The Tab scripts, run in the shells themselves, with none of the owner's profile: a name with
spaces, quotes or `$` reaches toft as the one word it is."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from toft.cli.scripts import SCRIPTS

BREAKS = " \t\n\"'@><=;|&(:"  # bash's own COMP_WORDBREAKS
NAMES = [
    "Reply to the DBA team",
    "Pay $5 & `more`",
    "it's $HOME",
    'Say "hi" to\u2019em',
    "(draft) #2; or <not>",
    "-5 degrees",
    "#1",
    "~ish",
    "@last",
    "\u0645\u0647\u0645\u0629 \u062c\u062f\u064a\u062f\u0629",
    "Fix: a=b, a|b",
    "Do it!now",
    "a*b [c] {d,e}?",
    "back\\slash %PATH%",
    "ends in \\",
    "ends\\",
    "plain",
]
# toft's own `_complete`, which offers `$TOFT_NAMES`; and for any other command, the words it got
TOFT = """
import json, os, sys
if sys.argv[1:2] != ["_complete"]:
    print("GOT " + json.dumps(sys.argv[1:]))
    sys.exit()
import toft.cli
main = sys.modules["toft.cli.main"]
names = json.loads(os.environ["TOFT_NAMES"])
main.complete = lambda words, ops, specs: {n: "" for n in names if n.startswith(words[-1])}
sys.exit(main.main())
"""


def posix_bash() -> str | None:
    """A POSIX bash: on Windows, Git's (`bash` in System32 is the WSL launcher)."""
    found = shutil.which("bash")
    if sys.platform != "win32":
        return found
    if found and "system32" not in found.lower():
        return found
    git = shutil.which("git")
    for root in Path(git).parents if git else ():
        for bash in (root / "bin" / "bash.exe", root / "usr" / "bin" / "bash.exe"):
            if bash.is_file():
                return str(bash)
    return None


BASH, ZSH = posix_bash(), shutil.which("zsh")
POWERSHELLS = [shell for shell in ("pwsh", "powershell") if shutil.which(shell)]
needs_bash = pytest.mark.skipif(BASH is None, reason="needs a POSIX bash (Git's, on Windows)")


def shell(argv: list[str], typed: str, tmp_path: Path, names: list[str] = NAMES) -> list[str]:
    """The lines a shell prints for what is typed into it, where `$TOFT_PY $TOFT_CLI` is toft."""
    cli = tmp_path / "toft_cli.py"
    cli.write_text(TOFT, encoding="utf-8")
    env = os.environ | {
        "TOFT_PY": Path(sys.executable).as_posix(),
        "TOFT_CLI": cli.as_posix(),
        "TOFT_NAMES": json.dumps(names),
        "HOME": str(tmp_path),
        "TERM": "dumb",
        "PYTHONIOENCODING": "",
    }
    done = subprocess.run(argv, input=typed.encode(), capture_output=True, env=env, timeout=120)
    return done.stdout.decode("utf-8", "replace").splitlines()


def got(lines: list[str]) -> list[list[str]]:
    """The words toft got, a list for each command."""
    return [json.loads(line.partition("GOT ")[2]) for line in lines if "GOT " in line]


@pytest.fixture
def bash(tmp_path):
    """What toft gets for each line typed into a bash; a tab in it is a press of Tab."""

    def typed(*lines: str, names: list[str] = NAMES) -> list[list[str]]:
        rc = tmp_path / "rc.sh"
        toft = 'toft() { "$TOFT_PY" "$TOFT_CLI" "$@"; }\n'
        rc.write_text(SCRIPTS["bash"] + toft, encoding="utf-8", newline="\n")
        argv = [str(BASH), "--noprofile", "--rcfile", str(rc), "-i"]
        return got(shell(argv, "".join(f"{line}\n" for line in lines), tmp_path, names))

    return typed


@needs_bash
def test_a_name_that_tab_wrote_in_bash_is_one_word(bash):
    lines = ["toft \u0645\t", 'toft "Pa\t', "toft 'it\t", "toft Fix:\\ \t", "toft @\t"]
    assert bash(*lines) == [[NAMES[9]], [NAMES[1]], [NAMES[2]], [NAMES[10]], ["@last"]]


@needs_bash
def test_tab_runs_nothing_of_a_line(bash, tmp_path):
    ran = tmp_path / "ran"
    away = "\x15"  # Ctrl-U: the line itself is not run either
    assert bash(f'toft "$(touch {ran.as_posix()})" pl\t{away}toft x') == [["x"]]
    assert not ran.exists()


@needs_bash
def test_no_space_follows_a_name_that_a_value_follows_in_bash(bash):
    """`since= 2026` would be two words."""
    if subprocess.run([str(BASH), "-c", "type compopt"], capture_output=True).returncode:
        pytest.skip("bash 3.2, as macOS has it, can't leave the space out: it has no compopt")
    names = ["since=", "until"]
    assert bash("toft si\t2026", "toft un\t2026", names=names) == [
        ["since=2026"], ["until", "2026"],
    ]  # fmt: skip


@needs_bash
def test_where_toft_has_no_names_bash_completes_a_path(bash, tmp_path, monkeypatch):
    (tmp_path / "some-folder").mkdir()
    monkeypatch.chdir(tmp_path)
    assert bash("toft some-f\t") == [["some-folder/"]]


@pytest.mark.parametrize("before", ["", "'", '"', "--title=", "a\\ b:"])
def test_each_name_goes_on_from_what_is_typed(before, tmp_path):
    """`_complete --bash` answers with what bash puts in the place of the word's last part: read
    by bash, the whole line gives the name again."""
    from toft.cli.bash_line import read_line

    start = {"--title=": "--title=", "a\\ b:": "a b:"}.get(before, "")
    typed = read_line(f"toft x {before}", BREAKS)
    assert typed.words == ["x", start]
    ends = before if before in ("'", '"') else ""
    lines = [
        before + typed.goes_on(start + name) + ends for name in NAMES if name.isascii() or not ends
    ]
    assert BASH is not None
    printed = shell([BASH], f"printf '%s\\n' {' '.join(lines)}\n", tmp_path)
    assert printed == [start + name for name in NAMES if name.isascii() or not ends]


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("toft ", [""]),
        ("toft work show", ["work", "show"]),
        ("toft  \"a b\"  'c d' e\\ f ", ["a b", "c d", "e f", ""]),
        ("toft \"it's \\$5 \\x", ["it's $5 \\x"]),
        ("toft '' \"", ["", ""]),
        ("toft a\\", ["a"]),
        ("toft $(rm x) `y`", ["$(rm", "x)", "`y`"]),  # as it is typed: nothing is run
    ],
)
def test_a_line_s_words_are_read_as_bash_reads_them(line, words):
    from toft.cli.bash_line import read_line

    assert read_line(line, BREAKS).words == words


@pytest.mark.parametrize(
    ("line", "takes"),
    [("toft x Fix", True), ("toft x 'Fix: a", True), ("toft x ", True), ("toft x Fix:\\ a", False)],
)
def test_an_id_takes_the_place_of_the_start_of_a_title_where_bash_did_not_cut_it(line, takes):
    from toft.cli.bash_line import read_line

    typed = read_line(line, BREAKS)
    assert typed.takes("01AB") is takes and typed.takes("Fix: a, and more")


@pytest.mark.parametrize("name", POWERSHELLS)
def test_a_name_that_tab_wrote_in_powershell_is_one_word(name, tmp_path, monkeypatch):
    """Every name after nothing is typed, and one after its first letters, or a quote and those."""
    script = tmp_path / "tab.ps1"
    script.write_text(
        SCRIPTS["powershell"]
        + """
function toft { & $env:TOFT_PY $env:TOFT_CLI @args }
function Get-Line($word, $count) {  # as Tab leaves it, the names after one another
    $line = "toft 'a b' $word"
    $tab = TabExpansion2 $line $line.Length
    $names = @($tab.CompletionMatches | Select-Object -First $count | ForEach-Object CompletionText)
    $line.Remove($tab.ReplacementIndex, $tab.ReplacementLength).Insert(
        $tab.ReplacementIndex, ($names -join ' '))
}
Invoke-Expression (Get-Line '' 100)
foreach ($word in ($env:TOFT_WORDS | ConvertFrom-Json)) { Invoke-Expression (Get-Line $word 1) }
""",
        encoding="utf-8-sig",
    )
    monkeypatch.setenv("TOFT_WORDS", json.dumps(["Rep", "'it", '"Pa', "'\u0645"]))
    argv = [name, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
    assert got(shell([*argv, str(script)], "", tmp_path)) == [
        ["a b", *NAMES], *(["a b", NAMES[at]] for at in (0, 2, 1, 9)),
    ]  # fmt: skip


@pytest.mark.parametrize("name", POWERSHELLS)
def test_an_id_shows_what_it_is_of_in_powershell(name, tmp_path):
    script = tmp_path / "tab.ps1"
    script.write_text(
        SCRIPTS["powershell"]
        + """
function toft { "01AB`tSmith, John's"; "Note 01" }
$found = (TabExpansion2 'toft docs restore ' 18).CompletionMatches
ConvertTo-Json -Compress @($found | ForEach-Object {
    , @($_.CompletionText, $_.ListItemText, $_.ToolTip) })
""",
        encoding="utf-8-sig",
    )
    argv = [name, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
    assert json.loads(shell([*argv, str(script)], "", tmp_path)[-1]) == [
        ["01AB", "Smith, John's (01AB)", "Smith, John's"],
        ["'Note 01'", "Note 01", "Note 01"],
    ]


@pytest.mark.skipif(ZSH is None, reason="needs zsh")
def test_zsh_is_given_each_name_and_told_what_is_typed_as_it_is_meant(tmp_path):
    """`compadd` writes the quotes a name needs; the words toft reads have none."""
    probe = (
        'compdef() { :; }\ncompadd() { print -r -- "compadd ${(j:|:)@} ${(j:|:)c}"; }\n'
        + SCRIPTS["zsh"]
        + 'toft() { print -r -- "[${(j:|:)@}]"; print -r -- "it\'s \\$5"; print since; }\n'
        + "words=(toft \"'a b'\" 'c\\ d' '\"Rep to')\nCURRENT=4 PREFIX='Rep to'\n_toft\n"
    )
    assert ZSH is not None
    done = subprocess.run([ZSH, "-f", "-c", probe], capture_output=True, text=True, timeout=60)
    assert done.stdout.splitlines() == ["compadd -a|c [_complete|a b|c d|Rep to]|it's $5|since"]
