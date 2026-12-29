"""`run.bat` and `run.sh`: from any folder, in any folder, and what the console tells an owner
who started it with one: a command that works as it is typed there."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from toft.console import run_script
from toft.console.run_script import as_typed
from toft.core.errors import HandlerError
from toft.testing import act_as_looked_up

from .conftest import START_S

ROOT = Path(__file__).parents[3]
WINDOWS = sys.platform == "win32"
ODD = "toft (new) & co ^ 100% wow! é"  # each a mark that cmd or a shell reads as its own


def _git_sh() -> str | None:
    """The shell of Git for Windows, where owners run `run.sh`. (Windows' own `bash` is Linux.)"""
    git = shutil.which("git")
    around = Path(git).resolve().parents if git else ()  # git.exe is in cmd/ or mingw64/bin/
    return next((str(p / "bin/sh.exe") for p in around if (p / "bin/sh.exe").is_file()), None)


SH = _git_sh() if WINDOWS else shutil.which("sh")
SCRIPTS = [
    pytest.param("run.bat", marks=pytest.mark.skipif(not WINDOWS, reason="Windows' own")),
    pytest.param("run.sh", marks=pytest.mark.skipif(SH is None, reason="no shell here")),
]


def _link(at: Path, to: Path) -> None:
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(to), str(at))  # a symbolic link needs a right owners lack
    else:
        at.symlink_to(to)


@pytest.fixture
def checkout(tmp_path) -> Iterator[Callable[..., Path]]:
    """`checkout(name)`: a folder of that name with the run scripts, and this checkout's .venv
    (`installed=False`: none)."""
    links: list[Path] = []

    def make(name: str, installed: bool = True) -> Path:
        folder = tmp_path / name
        folder.mkdir()
        for script in ("run.bat", "run.sh"):
            shutil.copy2(ROOT / script, folder)
        if installed:
            links.append(folder / ".venv")
            _link(links[-1], ROOT / ".venv")
        return folder

    yield make
    for link in links:  # only the link: never what it leads to
        os.rmdir(link) if WINDOWS else link.unlink()
    assert (ROOT / ".venv" / "pyvenv.cfg").is_file()


def run(script: Path, *args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """The script run as an owner types it: by cmd, or by the shell."""
    env = {k: v for k, v in os.environ.items() if k != "TOFT_HOME"} | {"PYTHONUTF8": "1"}
    if script.suffix == ".bat":
        argv: str | list[str] = f'cmd /d /s /c ""{script}" {subprocess.list2cmdline(args)}"'
    else:
        assert SH is not None
        argv = [SH, script.as_posix(), *args]
    return subprocess.run(
        argv, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", stdin=subprocess.DEVNULL, timeout=START_S * 2, check=False,
    )  # fmt: skip


@pytest.mark.parametrize("script", SCRIPTS)
def test_it_runs_from_a_folder_of_any_name_in_one_of_any_name(checkout, tmp_path, script):
    here = checkout(ODD)
    work = tmp_path / f"work {ODD}"
    work.mkdir()
    done = run(here / script, "--help", cwd=work)
    assert done.returncode == 0 and "--no-browser" in done.stdout, done.stderr
    # any toft command, with this folder as toft's home
    made = run(here / script, "--", "tenant", "create", "acme", cwd=work)
    assert made.returncode == 0, made.stderr
    assert (work / "tenants" / "acme").is_dir()
    assert not (here / "tenants").exists()


@pytest.mark.parametrize("script", SCRIPTS)
def test_no_command_takes_the_checkout_as_toft_s_home(script):
    """State never goes into the repository."""
    done = run(ROOT / script, "--", "tenant", "list", cwd=ROOT / "docs")
    assert done.returncode == 2 and "HOME_IN_CHECKOUT" in done.stderr
    assert "your work folder" in done.stderr


@pytest.mark.parametrize("script", SCRIPTS)
@pytest.mark.parametrize("name", ["toft (new)", "a & b", "x^y", "100%", "wow!", "é"])
def test_without_its_venv_it_says_what_to_run(checkout, tmp_path, script, name):
    here = checkout(name, installed=False)
    done = run(here / script, "acme", cwd=tmp_path)
    assert done.returncode == 2 and done.stdout == ""
    assert "toft is not installed in" in done.stderr
    assert "uv sync --all-packages --extra all" in done.stderr
    if name.isascii():  # cmd writes the letters of its own code page
        assert name in done.stderr


@pytest.mark.parametrize("script", SCRIPTS)
def test_the_first_tenant_is_made_with_the_command_it_gives(checkout, tmp_path, script):
    """The folder is new: the command in the hint works there as it is typed, and makes the
    tenant in that folder, not in the home of a plain `toft`."""
    here = checkout("my toft (new)")
    work = tmp_path / "work folder"
    work.mkdir()
    refused = run(here / script, "acme", cwd=work)
    assert refused.returncode != 0 and "TENANT_NOT_FOUND" in refused.stderr
    (line,) = [x for x in refused.stderr.splitlines() if "tenant create" in x]
    command = line.partition("Run: ")[2].replace("NAME", "acme")
    shell = f'cmd /d /s /c "{command}"' if script == "run.bat" else [SH, "-c", command]
    typed = subprocess.run(shell, cwd=work, capture_output=True, text=True, timeout=START_S * 2)
    assert typed.returncode == 0, (command, typed.stderr)
    assert (work / "tenants" / "acme").is_dir()


@pytest.mark.parametrize("script", SCRIPTS)
@pytest.mark.parametrize("purpose", ["a=b,c;d", "", "50% & more ^ (all) !"])
def test_each_word_of_a_command_comes_as_it_was_given(checkout, tmp_path, script, purpose):
    """cmd takes `=`, `,` and `;` for blanks between a script's words, and an empty word for the
    end of them."""
    here = checkout("my toft (new)")
    assert run(here / script, "--", "tenant", "create", "acme", cwd=tmp_path).returncode == 0
    words = (
        "--json",
        "storage",
        "create",
        "work",
        "--purpose",
        purpose,
        "--classification",
        "internal",
    )
    done = run(here / script, "--", *words, cwd=tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads(done.stdout)["report"]
    assert (report["purpose"] or "", report["classification"]) == (purpose, "internal")


@pytest.mark.skipif(not WINDOWS, reason="Windows' own")
@pytest.mark.parametrize("ends", [2, 0, 130], ids=["no toft", "well", "by Ctrl-C"])
def test_a_window_of_its_own_waits_when_something_failed(checkout, tmp_path, ends):
    """A double click on it: its window would close before anybody could read why. Explorer starts
    it so, with a blank at the end; what a person typed, or a program started, waits for nobody. Who
    pressed Ctrl-C wants it to close."""
    here = checkout("my toft (new)", installed=ends != 2)
    say = here / "run.bat"
    if ends != 2:  # a console would stay open: one that ends so at once
        text = say.read_text(encoding="utf-8")
        assert '"%TOFT%" console%REST%' in text
        console = '"%TOFT%" --version' if ends == 0 else f"cmd /d /c exit {ends}"
        say.write_text(text.replace('"%TOFT%" console%REST%', console), "utf-8")
    env = {k: v for k, v in os.environ.items() if k != "TOFT_HOME"}
    how = {"cwd": tmp_path, "env": env, "capture_output": True, "timeout": START_S * 2}
    quick = {"stdin": subprocess.DEVNULL, "creationflags": subprocess.CREATE_NO_WINDOW}
    clicked = subprocess.run(f'cmd.exe /c ""{say}" "', **how, **quick)
    typed = subprocess.run(f'cmd.exe /c ""{say}""', **how, **quick)
    assert clicked.returncode == typed.returncode == ends
    assert clicked.stderr == typed.stderr
    asks = clicked.stdout.removeprefix(typed.stdout)  # "Press any key", in Windows' language
    assert bool(asks.strip()) is (ends == 2)


@pytest.mark.skipif(not WINDOWS, reason="PowerShell is Windows' own")
def test_the_command_works_in_powershell_too(checkout, tmp_path):
    """One spelling for cmd and PowerShell, whose ways to quote a program differ."""
    here = checkout("my toft (new)")
    work = tmp_path / "work folder"
    work.mkdir()
    command = f"{as_typed(str(here / 'run.bat'))} -- tenant create acme"
    argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
    done = subprocess.run(argv, cwd=work, capture_output=True, text=True, timeout=START_S * 2)
    assert done.returncode == 0, done.stderr
    assert (work / "tenants" / "acme").is_dir()


def test_a_path_is_typed_plain_when_it_can_be():
    if WINDOWS:
        assert as_typed("D:\\Proj\\toft\\run.bat") == "D:\\Proj\\toft\\run.bat"
        assert as_typed("D:\\my toft\\run.bat") == 'D:\\"my toft"\\run.bat'
        assert as_typed("/d/my toft/run.sh") == '/d/"my toft"/run.sh'  # Git Bash
    else:
        assert as_typed("/opt/toft/run.sh") == "/opt/toft/run.sh"
        assert as_typed("/opt/my $toft/run.sh") == "'/opt/my $toft/run.sh'"


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_home_in_the_checkout_is_refused_though_it_changes_meanwhile(
    tmp_path, monkeypatch, after
):
    root = tmp_path / "toft"
    home = root / "work"
    home.mkdir(parents=True)
    monkeypatch.setattr(run_script, "checkout", lambda: root)
    act_as_looked_up(monkeypatch, home, lambda: home.rename(tmp_path / "gone"), after=after)
    with pytest.raises(HandlerError) as e:
        run_script.refuse_checkout(home)
    assert e.value.code == "HOME_IN_CHECKOUT" and not home.exists()
    run_script.refuse_checkout(tmp_path / "gone")  # beside it, not in it
