"""What a program that a project runs prints, on its way to the terminal and the run's log: real
programs, read by `projects.spawn`. Every letter arrives, and no line of a secret does."""

from __future__ import annotations

import locale
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from toft.storage import projects

KEY = "\n".join(
    [
        "-----BEGIN PRIVATE KEY-----",
        "MIIEvQIBADANBgkqhkiG9w0Kq3",
        "BAQEFAASCBKcwggSjAgEAAoXx7",
        "-----END PRIVATE KEY-----",
        "",
    ]
)
SECRETS = {
    "an emoji": "Fuchs-🦊-Größe-77",
    "umlauts": "Größenwahn-Käfer-77",
    "a sign": "Pfennigfuchs€991",
    "Vietnamese": "Mật-khẩu-của-tôi-77",
    "a key": KEY,
    "two lines": "first-Quibblefen 6\nsecond-Quibblefen 7",
}
TOLD = ("wahn", "fer-77", "fuchs", "991", "Fuchs-", "của", "tôi", "MIIE", "BAQE", "Quibble")
PRINTS = {
    "printed": "print('it is', secret)",
    "by its lines": "[print('  |', line) for line in secret.splitlines()]",
    "in a list": "print([secret])",
    "as an error": "raise SystemExit(secret)",
}


def says(folder: Path, code: str, *, hide: Sequence[str] = (), **variables: str) -> str:
    """What the terminal shows of `code`, run as a project's program is."""
    said: list[str] = []
    env = {**projects.clean_variables(folder), **variables}
    argv = [sys.executable, "-c", code]
    projects.spawn(argv, cwd=folder, env=env, hide=hide, show=said.append)
    return "".join(said)


@pytest.mark.parametrize("secret", SECRETS.values(), ids=SECRETS.keys())
def test_no_line_of_a_secret_is_shown(tmp_path, secret):
    code = "import os; secret = os.environ['API_SECRET']\n"
    for how, prints in PRINTS.items():
        said = says(tmp_path, code + prints, hide=[secret], API_SECRET=secret)
        assert "<redacted>" in said, how
        assert [part for part in TOLD if part in said] == [], how


@pytest.mark.parametrize("name", ["umlauts", "a sign", "Vietnamese", "an emoji"])
@pytest.mark.parametrize("page", sorted({locale.getencoding(), "cp1252", "cp437", "utf-16-le"}))
def test_nor_is_one_that_a_program_writes_in_a_page_of_its_own(tmp_path, name, page):
    """What is no Python writes as Windows does, or its console, whatever toft would like."""
    code = "import os, sys; secret = os.environ['API_SECRET']\n"
    code += f"sys.stdout.buffer.write(('it is ' + secret).encode({page!r}, 'replace'))"
    said = says(tmp_path, code, hide=[SECRETS[name]], API_SECRET=SECRETS[name])
    assert said.replace("\0", "") == "it is <redacted>"


ASKS = """import os, subprocess, sys
child = [sys.executable, "-c", "import os; print('login', os.environ['API_SECRET'])"]
"""
READS_BY_ITSELF = {
    "a program's text": "print(subprocess.run(child, capture_output=True, text=True).stdout)",
    "a program's bytes": "print(subprocess.run(child, capture_output=True).stdout)",
    "a shell's bytes": "print(subprocess.run('echo ' + {echoed!r}, shell=True, "
    "capture_output=True).stdout)",
    "an error": "raise ValueError(subprocess.run(child, capture_output=True).stdout)",
    "a file": "open('dot.env', 'w', encoding='utf-8').write('it is ' + os.environ['API_SECRET'])\n"
    "print(open('dot.env').read())",
    "a file's bytes": "open('dot.env', 'w', encoding='utf-8').write(os.environ['API_SECRET'])\n"
    "raise SystemExit([open('dot.env', 'rb').read()])",
}


@pytest.mark.parametrize("name", ["umlauts", "a sign", "Vietnamese", "an emoji", "a key"])
@pytest.mark.parametrize("how", READS_BY_ITSELF.values(), ids=READS_BY_ITSELF.keys())
def test_nor_is_one_that_a_task_read_by_itself(tmp_path, monkeypatch, name, how):
    """And names no encoding: Python reads UTF-8 in Windows' own page then (`GrÃ¶ÃŸe`), and bytes
    are shown as what they are (`Gr\\xc3\\xb6`)."""
    monkeypatch.chdir(tmp_path)
    echoed = "%API_SECRET%" if os.name == "nt" else '"$API_SECRET"'
    code = ASKS + how.replace("{echoed!r}", repr(echoed))
    said = says(tmp_path, code, hide=[SECRETS[name]], API_SECRET=SECRETS[name])
    assert "<redacted>" in said
    assert [part for part in TOLD if part in said] == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
@pytest.mark.parametrize("name", ["umlauts", "a sign", "Vietnamese", "an emoji"])
def test_nor_is_one_that_windows_powershell_reads_of_a_file(tmp_path, name):
    """`Get-Content .env` in a task: it reads UTF-8 in Windows' own page and writes what it read in
    its console's, so `ö` is `A` and a mark by then."""
    (tmp_path / "dot.env").write_text(f"it is {SECRETS[name]}\n", encoding="utf-8")
    said: list[str] = []
    env = {**projects.clean_variables(tmp_path), "PATH": os.environ["PATH"]}
    argv = ["powershell", "-NoProfile", "-Command", "Get-Content dot.env"]
    projects.spawn(argv, cwd=tmp_path, env=env, hide=[SECRETS[name]], show=said.append)
    assert said == ["it is <redacted>\n"]


@pytest.mark.skipif(sys.platform != "win32", reason="a console has a page on Windows alone")
def test_nor_is_one_in_a_page_that_a_script_picks_while_it_runs(tmp_path):
    """toft in a console of its own, with no window, and a script of `cmd` there that changes its
    page: what it starts writes in the new one, and `cmd` goes on in the one before."""
    batch = tmp_path / "picks.cmd"
    writes = "import os, sys; sys.stdout.buffer.write(os.environ['API_SECRET'].encode('cp852'))"
    batch.write_text(
        f'@chcp 852 >nul\r\n@"{sys.executable}" -c "{writes}"\r\n@echo  or %API_SECRET%\r\n',
        encoding="ascii",
    )
    secret = "Zażółć-Wałbrzych-99"
    code = f"""
import ctypes, sys
from pathlib import Path
from toft.storage import projects
ctypes.windll.kernel32.SetConsoleOutputCP(1250)
env = {{**projects.clean_variables(Path({str(tmp_path)!r})), "API_SECRET": {secret!r}}}
argv = ["cmd", "/d", "/c", {str(batch)!r}]
projects.spawn(argv, cwd=Path({str(tmp_path)!r}), env=env, hide=[{secret!r}])
"""
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert done.stderr.split() == [b"<redacted>", b"or", b"<redacted>"]


@pytest.mark.parametrize("begins", ["\n", " ", "\t", "\r\n"])
def test_a_servers_line_arrives_whatever_a_secret_begins_with(tmp_path, begins):
    """A key in triple quotes begins as every line ends: that line's end was held until another
    came, and where the server serves was not said before it ended."""
    code = "import time; print('Serving on http://127.0.0.1:8000', flush=True); time.sleep(1.5)"
    came: list[float] = []
    show = lambda line: came.append(time.monotonic())  # noqa: E731
    env = projects.clean_variables(tmp_path)
    projects.spawn(
        [sys.executable, "-c", code], cwd=tmp_path, env=env, hide=[f"{begins}{KEY}"], show=show
    )
    assert len(came) == 1 and time.monotonic() - came[0] > 1.0


def test_a_line_arrives_as_soon_as_it_is_whole(tmp_path):
    """Also one that ends as a secret begins, and one of a program that counts on one line."""
    code = "import sys, time\nfor text in ('Gr', '1 %\\r', '2 %\\r', 'done\\n'):\n"
    code += "    sys.stdout.write(text); sys.stdout.flush(); time.sleep(0.5)"
    came: list[tuple[str, float]] = []
    env = projects.clean_variables(tmp_path)
    show = lambda line: came.append((line, time.monotonic()))  # noqa: E731
    projects.spawn(
        [sys.executable, "-c", code], cwd=tmp_path, env=env, hide=[SECRETS["umlauts"]], show=show
    )
    assert [line for line, _ in came] == ["Gr1 %\n", "2 %\n", "done\n"]
    assert came[2][1] - came[0][1] > 0.3  # the first did not wait for the last


@pytest.mark.parametrize("text", ["Größe: 5 €", "Xin chào, tiếng Việt", "→ ✓ 漢字"])
def test_a_program_prints_any_letter_as_it_does_in_a_terminal(tmp_path, text):
    """Python writes a pipe in Windows' own encoding, which has few letters: a task ended with a
    UnicodeEncodeError that ran well in a terminal, and umlauts came out as `\ufffd`."""
    assert says(tmp_path, f"print({text!r})") == f"{text}\n"


@pytest.mark.skipif(os.name != "nt", reason="only Windows has an encoding of its own")
def test_what_a_program_writes_in_the_encoding_of_windows_is_read_as_that(tmp_path):
    code = "import sys; sys.stdout.buffer.write('Größe'.encode({!r}) + 'Größe'.encode())"
    assert says(tmp_path, code.format(locale.getencoding())) == "GrößeGröße"


def test_what_is_text_in_no_encoding_is_shown_all_the_same(tmp_path):
    said = says(tmp_path, r"import sys; sys.stdout.buffer.write(b'a \x81\xff b\r\nc\rd')")
    assert said.startswith("a ") and said.endswith(" b\nc\nd")
