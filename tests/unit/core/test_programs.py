"""`toft.core.programs`: a script of toft's own that goes on when toft has ended (`start_script`),
and what a program prints, read without the secrets that toft knows (`Printed`)."""

from __future__ import annotations

import codecs
import ctypes
import io
import json
import locale
import os
import subprocess
import sys
import time
import tracemalloc
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft.core import programs
from toft.core.processes import CREATE_BREAKAWAY_FROM_JOB
from toft.core.programs import start_script
from toft.core.redact import Scrubber
from toft.storage import procs

TALKS = """
import json, os, sys, time
said = sys.stdin.buffer.readline().decode().strip()
print(json.dumps({"argv": sys.argv[1:], "said": said, "isolated": sys.flags.isolated,
                  "no_site": sys.flags.no_site, "cwd": os.getcwd()}), flush=True)
if len(sys.argv) > 1:
    time.sleep(1.0)
    with open(sys.argv[1], "w") as f:
        f.write("done")
"""


@pytest.fixture
def script(tmp_path: Path) -> str:
    path = tmp_path / "talks.py"
    path.write_text(TALKS, encoding="utf-8")
    return str(path)


def test_it_talks_over_its_pipes_and_takes_nothing_of_the_folder_it_is_started_in(
    script: str, tmp_path: Path, monkeypatch
):
    here = tmp_path / "somebody's folder"
    here.mkdir()
    (here / "json.py").write_text("raise SystemExit('the folder is in the way')", encoding="utf-8")
    monkeypatch.chdir(here)
    monkeypatch.setenv("PYTHONPATH", str(here))
    process = start_script(script).process
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(b"hello\n")
    process.stdin.close()
    told = json.loads(process.stdout.readline())
    process.stdout.close()
    assert process.wait(timeout=20) == 0
    assert (told["said"], told["argv"]) == ("hello", [])
    assert (told["isolated"], told["no_site"]) == (1, 1)
    # nor does it keep that folder open: Windows can't remove a folder a process works in
    assert Path(told["cwd"]) != here


def test_it_goes_on_when_who_started_it_has_ended(script: str, tmp_path: Path):
    out = tmp_path / "out.txt"
    starts = (
        "import sys; from toft.core.programs import start_script;"
        " p = start_script(*sys.argv[1:]).process;"
        " p.stdin.write(b'hi\\n'); p.stdin.close(); print(p.stdout.readline().decode())"
    )
    began = time.monotonic()
    # its output is caught: a script that held on to it would keep `toft vault copy | cat` waiting
    done = subprocess.run(
        [sys.executable, "-c", starts, script, str(out)], capture_output=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["said"] == "hi"
    assert not out.exists(), "the script ended first: this test shows nothing"
    while not out.exists() and time.monotonic() - began < 30:
        time.sleep(0.05)
    assert out.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' job objects")
def test_it_starts_in_a_job_object_that_lets_none_out(monkeypatch):
    """A terminal or a kernel's manager may run toft in a job object that allows no breakaway:
    the script then starts in it, as nothing else can."""
    tried: list[int] = []

    class Popen:
        def __init__(self, argv: list[str], *, creationflags: int, **_: object) -> None:
            tried.append(creationflags)
            if creationflags & CREATE_BREAKAWAY_FROM_JOB:
                raise PermissionError(13, "Access is denied", None, 5)

    monkeypatch.setattr(programs.subprocess, "Popen", Popen)
    assert start_script("x.py").ends_with_main
    first, second = tried
    assert first == second | CREATE_BREAKAWAY_FROM_JOB
    assert second & subprocess.CREATE_NO_WINDOW


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' job objects")
def test_another_refusal_is_not_taken_for_a_job_objects(monkeypatch):
    """1260: a rule of the machine's (AppLocker) lets the program not run at all."""
    tried: list[int] = []

    def refuses(argv: list[str], *, creationflags: int, **_: object) -> None:
        tried.append(creationflags)
        raise PermissionError(13, "blocked by group policy", None, 1260)

    monkeypatch.setattr(programs.subprocess, "Popen", refuses)
    with pytest.raises(PermissionError, match="group policy"):
        start_script("x.py")
    assert len(tried) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' job objects")
def test_a_script_in_a_real_job_object_that_lets_none_out_ends_with_it(
    script: str, tmp_path: Path, process_watch
):
    """Who starts it is the base interpreter, in a cursor's job object (`toft.storage.procs`), as a
    launcher or an IDE runs a terminal: closing that ends all in it."""
    starts = (
        "import sys, time; from toft.core.programs import start_script;"
        " s = start_script(sys.argv[1]); print(s.process.pid, int(s.ends_with_main), flush=True);"
        " time.sleep(600)"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    base = getattr(sys, "_base_executable", sys.executable)
    main = procs.start([base, "-c", starts, script], cwd=tmp_path, env=env)
    try:
        assert main.stdout is not None
        pid, ends_with_main = main.stdout.readline().split()
        assert ends_with_main == b"1"
        watch = process_watch(int(pid))
        assert not watch.gone_within(0)  # it waits for a line on its stdin
        main.kill()
        assert watch.gone_within(20)
    finally:
        main.kill()
        main.wait(timeout=20)
        main.close_pipes()


def test_one_that_nothing_holds_does_not_end_with_who_started_it(monkeypatch):
    tried: list[dict[str, object]] = []
    monkeypatch.setattr(programs.subprocess, "Popen", lambda argv, **how: tried.append(how))
    assert start_script("x.py").ends_with_main is False
    (how,) = tried
    if sys.platform == "win32":
        assert how["creationflags"] & CREATE_BREAKAWAY_FROM_JOB
    else:
        assert how["start_new_session"] is True


# -- what a program prints -----------------------------------------------------------------------

UMLAUTS, SIGN, VIETNAMESE = "Größenwahn-Käfer-77", "Pfennigfuchs€991", "Mật-khẩu-của-tôi-77"
POLISH = "Zażółć-gęślą-99"  # a Python writes `?` where Windows writes the nearest letter, `z`
FOX = "Fuchs-🦊-Größe-77"  # one letter, and two in UTF-16
PAGES = ("utf-8", "cp1252", "cp437", "cp850", "utf-16-le", "utf-16-be", "ascii")


def written(text: str, page: str) -> bytes:
    """As a program writes it: a letter that the page lacks is a `?`."""
    return text.encode(page, "replace")


def said(*writes: bytes, secrets: Sequence[str]) -> str:
    """What toft makes of a program's writes, without what UTF-16 has between the letters."""
    printed = programs.Printed(lambda: secrets)
    return "".join([*map(printed.feed, writes), printed.finish()]).replace("\0", "")


@pytest.mark.parametrize("page", PAGES[1:])  # UTF-8 is read as it is, and hidden as text
@pytest.mark.parametrize(
    "secret",
    [UMLAUTS, SIGN, VIETNAMESE, POLISH, FOX],
    ids=["umlauts", "sign", "vi", "polish", "emoji"],
)
def test_a_secret_is_hidden_in_whatever_page_a_program_writes_it_and_wherever_a_write_ends(
    secret: str, page: str
):
    data = written(f"it is {secret}, and more\n", page)
    for cut in range(len(data) + 1):
        assert said(data[:cut], data[cut:], secrets=[secret]) == "it is <redacted>, and more\n", cut
    one_by_one = [data[at : at + 1] for at in range(len(data))]
    assert said(*one_by_one, secrets=[secret]) == "it is <redacted>, and more\n"


def test_a_script_that_picks_a_page_of_its_own_is_read_in_it():
    """`chcp 850`, `chcp 1252`; and what a program of another system writes."""
    for page in ("cp1252", "cp437", "cp850"):
        assert page in programs.pages()
    # `ø` and `Ã` are in cp850, and not in cp437
    assert said("it is Søvnløs-São-77".encode("cp850"), secrets=["Søvnløs-São-77"]) == (
        "it is <redacted>"
    )


@pytest.mark.skipif(sys.platform != "win32", reason="a console has a page on Windows alone")
def test_the_page_that_the_console_has_now_is_one_of_them():
    """A console of its own, with no window, whose page is the one of Central Europe."""
    code = (
        "import ctypes; from toft.core.programs import pages; "
        "ctypes.windll.kernel32.SetConsoleOutputCP(852); print(*pages())"
    )
    told = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert "cp852" in told.stdout.split(), told.stderr
    assert "cp852" not in programs.pages()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows alone has pages to ask for")
def test_each_page_that_windows_names_is_one_of_them(monkeypatch):
    """Its own, for a program with windows; the one of its consoles, for a `cmd` that has none; and
    that of the console now, which any may write to. Here none is one of the West's."""
    asked = SimpleNamespace(
        GetACP=lambda: 1250, GetOEMCP=lambda: 852, GetConsoleOutputCP=lambda: 866
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda name: asked)
    assert programs.pages()[:3] == ("cp1250", "cp852", "cp866")
    for secret, page in ((POLISH, "cp1250"), (POLISH, "cp852"), ("Привет-Мир-77", "cp866")):
        assert (
            said(written(f"it is {secret} now", page), secrets=[secret]) == "it is <redacted> now"
        )
    asked.GetConsoleOutputCP = lambda: 0  # it has no console
    assert "cp0" not in programs.pages()


@pytest.mark.parametrize("page", ["cp852", "cp1250", "cp866"])
def test_a_page_that_a_script_picks_while_it_runs_is_known_and_so_is_the_one_before(
    monkeypatch, page: str
):
    """`chcp 852` in a script: what it starts then writes in that page, and `cmd` goes on in the one
    that it began with."""
    monkeypatch.setattr(programs, "ASKS_EVERY_S", -1.0)
    now = ["cp1257", *programs.pages()]
    monkeypatch.setattr(programs, "pages", lambda: tuple(now))
    secrets = {
        "cp852": POLISH,
        "cp1250": POLISH,
        "cp866": "Привет-Мир-77",
        "cp1257": "Šešėlis-Ūkas-9",
    }
    printed = programs.Printed(lambda: secrets.values())
    assert printed.feed(b"it begins\n") == "it begins\n"
    now[0] = page
    for wrote in (page, "cp1257", page):
        assert printed.feed(f"{secrets[wrote]}!\n".encode(wrote)) == "<redacted>!\n", wrote


@pytest.mark.parametrize("page", ["utf-16-le", "utf-16-be"])
def test_a_secret_that_is_all_that_is_written_is_known_in_both_kinds_of_utf_16(page: str):
    """Among other text each kind is found by the other's form, one byte beside."""
    for secret in ("Hollerbusch-4411", UMLAUTS, "first-Quibblefen\nsecond-Quibblefen"):
        assert said(secret.encode(page), secrets=[secret]) == "<redacted>"


def test_a_secret_in_plain_letters_is_hidden_in_utf_16_too():
    data = written("it is Hollerbusch-4411\r\n", "utf-16")
    assert "Hollerbusch" not in said(data, secrets=["Hollerbusch-4411"])
    assert said(b"Hollerbusch-4411", secrets=["Hollerbusch-4411"]) == "Hollerbusch-4411"  # a text


@pytest.mark.parametrize(
    ("secret", "page", "before", "behind"),
    [
        ("Geheimnisß", "cp1252", "\u201e", "\u201c"),  # `ß“` is one letter of UTF-8
        ("Straßenfuß", "cp437", "", "öä"),
        ("Königsweg-é", "cp1252", "", "»«"),
        ("©Königsweg", "cp1252", "Ã", ""),
    ],
)
def test_what_stands_beside_a_secret_does_not_change_how_it_is_known(secret, page, before, behind):
    data = f"{before}{secret}{behind}\n".encode(page)
    shown = said(data, secrets=[secret])
    assert "<redacted>" in shown and secret[1:-1] not in shown
    assert secret[1:-1].encode(page).decode("latin-1") not in shown


@pytest.mark.parametrize(
    ("one", "other", "page"),
    [
        ("Größe-Anfang-Käse", "Käse-Mitte-Süß", "cp437"),
        ("Größe-Anfang-Käse", "Käse-Mitte-Süß", "utf-16-le"),
        ("hunter2-abcdZ", "abcdZQQQQQ", "utf-16-le"),
        ("hunter2-abcdZ", "abcdZQQQQQ", "utf-16-be"),
    ],
)
def test_a_secret_is_whole_where_another_may_begin_in_its_end(one: str, other: str, page: str):
    """A write that ends there: what may be the other one is held, and the first with it."""
    shared = 5 if other.startswith("abcdZ") else 4
    for text, shown in (
        (f"it is {one}{other[shared:]}, and more", "it is <redacted>, and more"),
        (
            f"it is {one}{other[shared:-3]}, and more",
            f"it is <redacted>{other[shared:-3]}, and more",
        ),
    ):
        data = text.encode(page)
        for cut in range(len(data) + 1):
            assert said(data[:cut], data[cut:], secrets=[one, other]) == shown, (cut, text)


def test_a_letter_that_python_writes_as_its_number_hides_the_rest_no_less():
    """What Python does on its stderr with a letter that the page lacks."""
    for page in ("ascii", "cp1252", "cp437"):
        data = f"login {VIETNAMESE} failed".encode(page, "backslashreplace")
        assert said(data, secrets=[VIETNAMESE]) == "login <redacted> failed"


@pytest.mark.parametrize("page", ["cp437", "cp1252", "ascii"])
def test_an_emoji_is_two_marks_to_windows_and_one_to_python(page: str):
    """Windows and .NET count in UTF-16, where it is two."""
    assert FOX.count("🦊") == 1
    for marks in ("?", "??"):
        data = f"it is {FOX.replace('🦊', marks)}!".encode(page, "replace")
        assert said(data, secrets=[FOX]) == "it is <redacted>!"
        assert Scrubber([FOX]).scrub(data.decode(page)) == "it is <redacted>!"


@pytest.mark.skipif(os.name != "nt", reason="only Windows writes the letter that is nearest")
@pytest.mark.parametrize("secret", [SIGN, VIETNAMESE, "Łódź-Żółw-„77“", "K€fer-7", FOX, "a🦊b🦊c1"])
def test_what_windows_own_programs_write_is_known(secret: str):
    """`cmd` and Windows PowerShell: a real one, into a pipe. They write `ł` as `l`."""
    env = {**os.environ, "API_SECRET": secret}
    powershell = [
        "powershell",
        "-NoProfile",
        "-Command",
        "Write-Output ('it is ' + $env:API_SECRET)",
    ]
    for argv in (
        "cmd /d /c echo it is %API_SECRET%",
        "cmd /d /u /c echo it is %API_SECRET%",
        powershell,
    ):
        flags = subprocess.CREATE_NO_WINDOW
        done = subprocess.run(argv, env=env, capture_output=True, creationflags=flags, check=True)
        assert said(done.stdout, secrets=[secret]).strip() == "it is <redacted>", argv


GERMAN = "Die Größe der Straße ändert nichts: Käfer mögen süße Früchte, dafür gäbe es Gründe genug."
PLAIN_VIETNAMESE = (
    "Con đường này rất dài, tôi dưỡng sức và đăng một bức ảnh của trường học ở Đà Nẵng."
)


@pytest.mark.parametrize("page", ["utf-8", "cp1252", "cp437", "cp850", "cp1258", "ascii"])
@pytest.mark.parametrize("text", [GERMAN, PLAIN_VIETNAMESE], ids=["German", "Vietnamese"])
def test_no_other_word_goes_with_a_secret(text: str, page: str):
    """Not one that looks like what is left of a short secret, nor one that has its bytes in another
    page."""
    data = written(text, page) if os.name != "nt" or page == "ascii" else _by_windows(text, page)
    near = [
        "dang",
        "đương",
        "đượng",
        "đẳng",
        "Grüße",
        "Gräte",
        "Käfig",
        "ể",
        "ö",
        "Đà",
        "für",
        "tối",
    ]
    assert said(data, secrets=near) == said(data, secrets=[])


def _by_windows(text: str, page: str) -> bytes:
    if page == "utf-8":
        return text.encode()
    return codecs.code_page_encode(int(page[2:]), text, "replace")[0]


@pytest.mark.parametrize("page", ["cp850", "cp437", "utf-16-le"])
def test_a_secret_that_windows_powershell_read_from_a_file_is_hidden(monkeypatch, page: str):
    """`Get-Content dot.env` takes a file of UTF-8 for Windows' own page, and writes what it read in
    the console's."""
    monkeypatch.setattr(locale, "getencoding", lambda: "cp1252")
    secret = f"Größenwahn-{page}-Käfer"
    read = f"it is {secret}!".encode().decode("cp1252")
    got = said(read.encode(page, "replace"), secrets=[secret]).replace("\0", "")
    assert got == "it is <redacted>!"


def test_what_is_no_beginning_of_a_secret_is_given_at_once():
    printed = programs.Printed(lambda: [UMLAUTS, "Hollerbusch-4411"])
    assert printed.feed(b"50 %\r") == "50 %\r"
    assert printed.feed("Größe".encode()) == "Größe"
    assert printed.feed("half: Größenw".encode("cp437")) == "half: "
    rest = said("Größenw\nmore\n".encode("cp437"), secrets=[])
    assert printed.feed(b"\nmore\n") == rest
    assert printed.finish() == ""


@pytest.mark.parametrize("begins", ["\n", "\r\n", " ", "\t", "\n\n    ", "", "\r\nab", "%0D%0A"])
@pytest.mark.parametrize("page", ["utf-8", "utf-16-le", "utf-16-be"])
def test_a_line_is_given_at_once_whatever_a_secret_begins_with(begins: str, page: str):
    """A key in triple quotes begins with a line end, as the end of every line then does: a server
    that said where it serves, and nothing more, was not heard."""
    ends = "" if begins.endswith("ab") else "-----BEGIN PRIVATE KEY-----\nMIIEvQ\n"
    printed = programs.Printed(lambda: [f"{begins}{ends}"])
    line = "Serving on http://127.0.0.1:8000\r\n"
    assert printed.feed(line.encode(page)).replace("\0", "") == line
    assert "MIIE" not in said(f"it is{begins}{ends}".encode(page), secrets=[f"{begins}{ends}"]) or (
        page == "utf-8"  # which is for the `Scrubber` that has the text next
    )


def test_a_document_that_was_bound_costs_little_and_a_secret_beside_it_is_known_no_less():
    """Each value has some 40 looks in other pages, which took 130 bytes for each of a document's
    characters: 2.6 GB for one of 20 MB. A secret is short, so the shortest are looked for there."""
    document = "Zeile mit Größe und mehr\n" * 200_000
    tracemalloc.start()
    try:
        assert said(f"it is {UMLAUTS}".encode("cp437"), secrets=[document, UMLAUTS]) == (
            "it is <redacted>"
        )
        scrubber = Scrubber([document, UMLAUTS])
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 300_000_000  # it was 650
    assert scrubber.scrub(f"it is {UMLAUTS}".encode().decode("cp1252")) == "it is <redacted>"
    assert scrubber.scrub(f"[{document}]") == "[<redacted>\n]"


def test_the_end_of_a_line_that_has_no_other_is_a_line_feed_too():
    """A program that counts on one line may end there."""
    printed = programs.Printed(lambda: [UMLAUTS])
    assert list(printed.lines(io.BytesIO(b"half\r\n100 %\r"))) == ["half\n", "100 %\n"]


def test_a_secret_that_is_told_while_the_program_runs_counts_from_then_on():
    known: list[str] = []
    printed = programs.Printed(lambda: known)
    assert "nwahn" in printed.feed(UMLAUTS.encode("cp437") + b"\n")
    known.append(UMLAUTS)
    assert printed.feed(UMLAUTS.encode("cp437") + b"\n") == "<redacted>\n"
