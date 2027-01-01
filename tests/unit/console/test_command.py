"""`toft console` and the run scripts (ticket 46, criterion 1): the browser is opened at the
link, Ctrl-C stops the console and closes its sessions. No test opens a real browser: `open` is
a stand-in here, and the root conftest refuses the real one."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import selectors
import signal
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

import pytest

import toft.console
from toft import modules
from toft.cli import main
from toft.console import pages
from toft.console.address import take
from toft.console.command import OPENED
from toft.console.listener import listen
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session
from toft.sessions.catalog import SessionsCatalog
from toft.testing import add_profile, make_tenants, refused_imports

from ..runs.shop import SEEN, SHOP
from .conftest import START_S, Browser, until
from .test_commands import begin, ended

ROOT = Path(__file__).parents[3]
GIVEN = (*modules.MANAGING, SHOP)


@pytest.fixture(autouse=True)
def tenants(acme_and_beta, web, monkeypatch):
    """Two tenants, and a built page."""
    monkeypatch.setattr(pages, "WEB", web)


@dataclass
class Visit:
    """The browser `toft console` opens: it enters, asks what the test asks, then stops the
    console as the terminal does."""

    ask: Callable[[Browser], object] = lambda browser: None
    stop: signal.Signals = signal.SIGINT
    opened: list[str] = field(default_factory=list)
    got: list[object] = field(default_factory=list)

    def open(self, link: str) -> bool:
        self.opened.append(link)
        threading.Thread(target=self._visit, args=(link,), daemon=True).start()
        return True

    def _visit(self, link: str) -> None:
        try:
            browser = Browser(_At.of(link))
            assert browser.enter().status == 303
            self.got.append(self.ask(browser))
        except BaseException as exc:
            self.got.append(exc)
        finally:
            signal.raise_signal(self.stop)


@dataclass(frozen=True)
class _At:
    """A console known by its link only, as a browser knows it."""

    link: str
    port: int

    @property
    def host(self) -> str:
        return f"127.0.0.1:{self.port}"

    @property
    def origin(self) -> str:
        return f"http://{self.host}"

    @classmethod
    def of(cls, link: str) -> _At:
        found = re.fullmatch(r"http://127\.0\.0\.1:(\d+)/\?token=[\w-]{43}", link)
        assert found, "the link is not the console's"
        return cls(link, int(found[1]))


@pytest.fixture
def visit(monkeypatch) -> Callable[..., Visit]:
    def make(*argv: str, code: int = 0, specs=None, **fields) -> Visit:
        made = Visit(**fields)
        monkeypatch.setattr(webbrowser, "open", made.open)
        assert main([*argv, "console"], specs) == code
        assert not [g for g in made.got if isinstance(g, BaseException)], made.got
        return made

    return make


def statuses(tenant: str) -> list[str]:
    with SessionsCatalog.for_tenant(TenantContext.at(toft_home(), tenant)) as catalog:
        return [r["status"] for r in catalog.query("SELECT status FROM sessions")]


def test_it_opens_the_browser_at_its_link_and_ctrl_c_closes_its_sessions(visit, capsys):
    def ask(browser: Browser) -> object:
        assert browser.get("/").status == 200
        assert browser.get("/api/levels/acme/runs").status == 200
        assert statuses("acme") == ["open"]
        return browser.get("/api/start").json()["selected"]

    seen = visit(ask=ask)
    assert len(seen.opened) == 1 and seen.got == [None]
    assert statuses("acme") == ["closed"]
    out, err = capsys.readouterr()
    assert OPENED in out and "stopped" in out and err == ""


def test_its_sessions_and_its_screens_have_the_modules_that_the_command_was_given(visit):
    """`shop` is no module of toft's own list, and that list's `dataset` is not in this one. Each
    kind of session that the console opens is asked: a level's own, a reader, one that passes, one
    of a started call, and the tenant commands."""
    SEEN.clear()

    def ask(browser: Browser) -> object:
        level = "/api/levels/acme"
        form = browser.get(f"{level}/commands/shop.order").json()
        unknown = browser.get(f"{level}/commands/dataset.tables").error["code"]
        names = browser.get(f"{level}/commands/runs.preset_show/names?field=name").json()["names"]
        browser.post(f"{level}/storage/doctor", {"once": "1"})
        look = until(lambda: _ended_look(browser.get(f"{level}/storage/doctor").json()))
        begun = begin(browser, "shop.order", name="pens").json()
        said = ended(browser, begun["started"])
        tenants = browser.get("/api/tenants").json()["tenants"]
        doctors = {one["operation"].partition(".")[0] for one in look["doctors"]}
        return form["name"], unknown, names, doctors, said["status"], len(tenants)

    with Session("acme", specs=GIVEN) as s:
        kept = {"name": "pens", "operation": "shop.order", "params": {"name": "pens"}}
        s.dispatch("runs.preset_save", **kept).raise_for_error()
    ((form, unknown, names, doctors, status, tenants),) = visit(ask=ask, specs=GIVEN).got
    assert (form, unknown, names) == ("shop.order", "UNKNOWN_OPERATION", ["pens"])
    assert doctors <= {spec.name for spec in GIVEN} and "runs" in doctors
    assert (status, tenants) == ("success", 3)
    assert [operation for operation, _ in SEEN] == ["shop.order"]


def _ended_look(said: dict) -> dict | None:
    look = said["look"]
    return look if look and not look["going"] else None


def test_the_link_is_not_printed_where_it_would_be_kept(visit, capsys):
    """Standard output here is no terminal but a file, and the browser has the link. Nor is a
    fresh one, once that was used."""
    visit(ask=lambda browser: browser.get("/").status)
    assert "token=" not in capsys.readouterr().out


def test_a_browser_closed_after_the_console_stopped_gets_no_link_printed(monkeypatch, capsys):
    """One that runs in the terminal returns when it is closed. The link works no more then."""
    closed, opens = threading.Event(), []

    def browse(link: str) -> bool:
        opens.append(threading.current_thread())
        signal.raise_signal(signal.SIGINT)
        assert closed.wait(START_S)
        return False

    monkeypatch.setattr(webbrowser, "open", browse)
    assert main(["console"]) == 0
    closed.set()
    opens[0].join(START_S)
    assert capsys.readouterr().out == "The console stopped, and its sessions are closed.\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no SIGTERM to catch")
def test_sigterm_closes_its_sessions_too(visit):
    visit(stop=signal.SIGTERM, code=143, ask=lambda b: b.get("/api/levels/acme/runs").status)
    assert statuses("acme") == ["closed"]


@pytest.fixture
def asleep(monkeypatch) -> threading.Event:
    """Set while the main thread's loop waits with nothing due: only what comes wakes it."""
    # what an asyncio loop waits in: Windows' own, and the others'
    waits = asyncio.IocpProactor if sys.platform == "win32" else selectors.DefaultSelector
    now, select = threading.Event(), waits.select

    def telling(self, timeout=None):
        if timeout is not None or threading.current_thread() is not threading.main_thread():
            return select(self, timeout)
        now.set()
        try:
            return select(self, timeout)
        finally:
            now.clear()

    monkeypatch.setattr(waits, "select", telling)
    return now


def test_a_signal_another_thread_gets_stops_a_console_nobody_uses(asleep, monkeypatch):
    """The system gives a signal to any thread, and only the main one runs what it does: it has
    to be woken, as nothing else comes."""
    ended, looked, late = threading.Event(), threading.Event(), []

    def interrupt(browser: Browser) -> None:
        assert asleep.wait(START_S)
        signal.raise_signal(signal.SIGINT)  # this thread gets it
        if not ended.wait(5):
            late.append("woken")
            with contextlib.suppress(OSError):  # it stops as it answers
                browser.enter()
        looked.set()

    def opened(link: str) -> bool:
        threading.Thread(target=interrupt, args=(Browser(_At.of(link)),), daemon=True).start()
        return True

    monkeypatch.setattr(webbrowser, "open", opened)
    assert main(["console"]) == 0
    ended.set()
    assert looked.wait(START_S) and not late, "only a request woke it"


def test_the_tenant_and_the_environment_named_are_the_ones_it_opens_at(visit):
    def ask(browser: Browser) -> object:
        (own,) = browser.get("/api/levels/beta/sessions").json()["sessions"]
        return browser.get("/api/start").json()["selected"], own["environment"]

    assert visit("--tenant", "beta", "--environment", "dev", ask=ask).got == [("beta", "dev")]


def test_an_environment_told_by_the_variable_is_in_a_copied_command_too(visit, monkeypatch):
    """A command is pasted in another terminal, which may have no TOFT_ENVIRONMENT."""
    monkeypatch.setenv("TOFT_ENVIRONMENT", "prod")

    def ask(browser: Browser) -> object:
        path = "/api/levels/acme/commands/storage.list/command"
        return browser.post(path, {"params": {}}).json()["command"]

    (command,) = visit(ask=ask).got
    assert "--environment prod" in str(command)


@pytest.mark.parametrize("own", [[], ["--environment", "dev"]])
def test_it_asks_of_a_profile_in_the_environment_of_that(visit, tmp_path, own):
    """Whether a query can run in an archived tenant: the vault gives a profile with an
    environment to no session of another, nor of none."""
    with Session("acme") as s:
        for name, environment in (("live", "prod"), ("any", None)):
            settings = {"path": str(tmp_path / "orders.db")}
            add_profile(s, name, "sqlite", settings=settings, environment=environment)

    def ask(browser: Browser) -> object:
        ready = "/api/levels/acme/queries/ready?profile="
        return [browser.get(ready + name).json() for name in ("live", "any")]

    assert visit(*own, ask=ask).got == [[{"refused": None, "warnings": []}] * 2]


def test_a_tenant_that_is_not_there_is_refused_before_anything_starts(monkeypatch, capsys):
    monkeypatch.setattr(webbrowser, "open", pytest.fail)
    assert main(["--tenant", "acne", "console"]) != 0
    err = capsys.readouterr().err
    assert "error TENANT_NOT_FOUND" in err and "acme" in err


def test_a_checkout_without_its_built_page_says_how_to_get_it(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(pages, "WEB", tmp_path / "none")
    assert main(["console", "--no-browser"]) != 0
    assert "error CONSOLE_NOT_BUILT" in capsys.readouterr().err


def test_main_without_its_extra_says_what_to_install(capsys):
    server = sys.modules.pop("toft.console.server", None)
    try:
        with refused_imports(["tornado"]):
            assert main(["console", "--no-browser"]) != 0
    finally:
        if server is not None:
            sys.modules["toft.console.server"] = server
            toft.console.server = server
    err = capsys.readouterr().err
    assert "error CONSOLE_NOT_INSTALLED" in err and "uv sync" in err


def test_its_help_says_what_it_does_and_how_to_stop_it(capsys):
    with pytest.raises(SystemExit):
        main(["console", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    for said in ("127.0.0.1", "same port", "Ctrl-C", "--no-browser", "--tenant", "README"):
        assert said in text


# -- a console of its own --------------------------------------------------------------------------


@contextlib.contextmanager
def _in_time(process: subprocess.Popen[str]) -> Iterator[TextIO]:
    """What a console prints, read; it is ended when that takes too long, so a test that waits
    for a line that never comes fails."""
    late = threading.Timer(START_S, process.kill)
    late.start()
    try:
        assert process.stdout is not None
        yield process.stdout
    finally:
        late.cancel()


def _link(process: subprocess.Popen[str]) -> str:
    """The next link a console prints."""
    with _in_time(process) as printed:
        for line in printed:
            if found := re.search(r"http://127\.0\.0\.1:\d+/\?token=[\w-]+", line):
                return found[0]
    raise AssertionError(f"no link: exit {process.wait(START_S)}")


def test_each_link_works_once_and_a_fresh_one_is_printed_when_it_was_used(launch, tmp_path):
    """So the owner is never locked out: by a browser that closed, or in another one."""
    code = "import sys; from toft.cli import main; sys.exit(main())"
    process = launch([sys.executable, "-c", code, "console", "--no-browser"], tmp_path)
    links = [_link(process)]
    for _ in range(2):
        browser = Browser(_At.of(links[-1]))
        assert browser.enter().status == 303 and browser.get("/").status == 200
        links.append(_link(process))
    assert len(set(links)) == 3
    assert [Browser(_At.of(link)).enter().status for link in links] == [403, 403, 303]
    _stop(process)


def test_it_takes_the_port_it_had_before_and_another_while_that_is_taken(launch, tmp_path):
    """Criterion 4: a console started again is where it was; with one running, the second has an
    address of its own, says so, and the next start tries the first one again."""
    code = "import sys; from toft.cli import main; sys.exit(main())"
    argv = [sys.executable, "-c", code, "console", "--no-browser"]
    first = launch(argv, tmp_path)
    usual = _At.of(_link(first))
    beside = launch([*argv, "--json"], tmp_path)
    said = _json(beside)
    assert said["usual_address"] == f"{usual.origin}/" and said["why"] == "console"
    assert "another console of this home" in str(said["said"])
    assert said["address"] != said["usual_address"]
    browser = Browser(_At.of(str(said["link"])))
    browser.enter()
    assert browser.get("/api/start").json()["address"] == {
        "usual": f"{usual.origin}/", "why": "console", "said": said["said"]
    }  # fmt: skip
    assert _stop(first).count("usual") == 0
    _stop(beside)
    again = launch([*argv, "--json"], tmp_path)
    said = _json(again)
    assert said["address"] == f"{usual.origin}/" and not {"why", "usual_address"} & {*said}
    _stop(again)


def test_an_address_that_another_program_has_is_said_in_the_terminal(visit, capsys):
    """And not to go there: it gets the browser's cookies."""
    kept = take(toft_home())
    kept.socket.close()
    with contextlib.closing(listen(kept.port)):
        (told,) = visit(ask=lambda b: b.get("/api/start").json()["address"]).got
    out = capsys.readouterr().out
    assert told["why"] == "program" and told["said"] in out and OPENED in out
    assert f"http://127.0.0.1:{kept.port}/" in told["said"] and "Don't open" in told["said"]


def test_with_json_each_link_is_a_json_object(launch, tmp_path):
    code = "import sys; from toft.cli import main; sys.exit(main())"
    argv = [sys.executable, "-c", code, "console", "--no-browser", "--json"]
    process = launch(argv, tmp_path)
    first = _json(process)
    assert first["opened"] is False and first["link"].startswith(first["address"])
    Browser(_At.of(first["link"])).enter()
    fresh = _json(process)
    assert fresh["address"] == first["address"] and fresh["link"] != first["link"]
    assert _stop(process) == ""


def _json(process: subprocess.Popen[str]) -> dict[str, object]:
    """The next JSON object a console prints."""
    text = ""
    with _in_time(process) as printed:
        for line in printed:
            text += line
            with contextlib.suppress(ValueError):
                return json.loads(text)
    raise AssertionError(f"no JSON: {text}")


def _stop(process: subprocess.Popen[str]) -> str:
    """Ctrl-C as the terminal sends it (Ctrl-Break on Windows, which a test can send to one
    process group), and what the console still prints."""
    if sys.platform == "win32":
        process.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        os.killpg(process.pid, signal.SIGINT)
    with _in_time(process) as printed:
        return printed.read()


@pytest.fixture
def launch(tmp_path, process_watch):
    """`launch(argv, cwd)`: a process in a group of its own, killed after the test."""

    def start(argv: list[str], cwd: Path, **env: str | None) -> subprocess.Popen[str]:
        merged = {k: v for k, v in {**os.environ, **env}.items() if v is not None}
        kwargs = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if sys.platform == "win32"
            else {"start_new_session": True}
        )
        process = subprocess.Popen(
            argv, cwd=cwd, env=merged, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", **kwargs,
        )  # fmt: skip
        process_watch(process.pid)
        return process

    return start


def test_without_a_browser_it_prints_the_link_and_a_real_ctrl_c_ends_it(launch, tmp_path):
    code = "import sys; from toft.cli import main; sys.exit(main())"
    process = launch([sys.executable, "-c", code, "console", "--no-browser"], tmp_path)
    browser = Browser(_At.of(_link(process)))
    assert browser.enter().status == 303
    assert browser.get("/api/levels/acme/runs").status == 200
    rest = _stop(process)
    assert process.wait(START_S) == 0, rest
    assert "stopped" in rest and "Traceback" not in rest
    assert statuses("acme") == ["closed"]


def test_the_run_script_opens_the_console_at_the_folder_it_is_run_in(launch, tmp_path):
    home = tmp_path / "work folder"  # with a space, as owners have them
    home.mkdir()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TOFT_HOME", str(home))
        make_tenants("gamma")
    script = [str(ROOT / "run.bat")] if sys.platform == "win32" else ["sh", str(ROOT / "run.sh")]
    process = launch([*script, "gamma", "--no-browser"], home, TOFT_HOME=None)
    browser = Browser(_At.of(_link(process)))
    browser.enter()
    start = browser.get("/api/start").json()
    assert start["selected"] == "gamma"
    # not held to it: the switcher still has every level
    assert [level["name"] for level in start["levels"]] == ["personal", "gamma"]
    assert "stopped" in _stop(process)


def test_the_run_script_refuses_toft_s_own_folder(launch):
    """State never goes into the checkout."""
    script = [str(ROOT / "run.bat")] if sys.platform == "win32" else ["sh", str(ROOT / "run.sh")]
    process = launch([*script, "--no-browser"], ROOT, TOFT_HOME=None)
    out, _ = process.communicate(timeout=START_S)
    assert process.returncode == 2 and "your work folder" in out
    assert not (ROOT / "tenants").exists()


def test_no_test_reaches_the_owners_browser():
    with pytest.raises(AssertionError, match="browser"):
        webbrowser.open("http://127.0.0.1/")


def test_a_trash_that_was_not_emptied_is_said_in_the_terminal(launch, tmp_path):
    """And the console answers all the same."""
    broken = TenantContext.at(toft_home(), "acme").root / "catalogs" / "docs.sqlite"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_bytes(b"no catalog at all" * 100)
    code = "import sys; from toft.cli import main; sys.exit(main())"
    process = launch([sys.executable, "-c", code, "console", "--no-browser"], tmp_path)
    said, link = "", None
    with _in_time(process) as printed:
        for line in printed:
            said += line
            link = link or re.search(r"http://127\.0\.0\.1:\d+/\?token=[\w-]+", line)
            if link and "warning: " in line:
                break
    assert "documents of acme" in line and "toft --tenant acme docs gc" in line, said
    assert link and Browser(_At.of(link[0])).enter().status == 303
    said += _stop(process)
    assert process.wait(START_S) == 0 and "Traceback" not in said, said


HELD = """
import io, sys, time
from toft.cli import main

class Held(io.RawIOBase):
    "Standard output that takes its time for a fresh link, as a busy computer's does."
    real = sys.stdout.buffer.raw

    def writable(self):
        return True

    def write(self, data):
        if b"That link was used" in bytes(data):
            self.real.write(b"held\\n")
            time.sleep(1)
        return self.real.write(data)

sys.stdout = io.TextIOWrapper(io.BufferedWriter(Held()), encoding="utf-8")
sys.exit(main())
"""


def test_ctrl_c_while_a_fresh_link_is_printed_waits_for_it(launch, tmp_path):
    """Python ends the process with a fatal error when a thread is in a print as it ends."""
    process = launch([sys.executable, "-c", HELD, "console", "--no-browser"], tmp_path)
    link = _link(process)
    assert Browser(_At.of(link)).enter().status == 303
    with _in_time(process) as printed:
        assert any(line == "held\n" for line in printed)
    rest = _stop(process)
    assert (process.wait(START_S), rest.count("token="), "Fatal" in rest) == (0, 1, False), rest
    assert rest.endswith("The console stopped, and its sessions are closed.\n")
