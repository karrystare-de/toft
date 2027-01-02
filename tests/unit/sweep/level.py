"""The level that the sweep looks at every operation in: tenant acme with one thing at least of
each kind that a param names, and the stand-ins for every server and program that an operation
reaches. It is made once for a test worker, and is put back after each call."""

from __future__ import annotations

import contextlib
import functools
import importlib
import importlib.util
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from toft.cli import spell
from toft.cli.main import build_parser as _build_parser
from toft.contracts import ExecutionResult
from toft.core import ages, jupyter
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore, OperationInfo, sealing
from toft.session import Session, TenantCommands, operations, reset_process
from toft.sessions import MODULE as SESSIONS
from toft.storage import MODULE as STORAGE
from toft.storage import projects
from toft.testing import (
    FakeServer,
    MemoryClipboard,
    MemorySecrets,
    http_answer,
    inline_session,
    run_cli,
)
from toft.vault.configs import VaultConfig

from ..conftest import ProcessWatch, job_starter
from ..storage.test_env_ops import FakeUv as RuntimesUv
from ..storage.test_env_ops import fake_checkout
from ..storage.test_project_uv import FakeUv, venv_python
from ..test_reads_only import filling
from .calls import BEFORE, PASSPHRASE, PLANTED, VALUES, call_of, fill

ROOT = Path(__file__).parents[3]
WORD = "Zqtitle"  # in each title of the level that a person gave
USED = timedelta(minutes=30)  # how long a worker's tests go on with a level, and more


def plugin_tests(plugin: str, name: str) -> ModuleType:
    """A helper that a plugin's own tests have: its fake server, say."""
    full = f"plugins.{plugin}.tests.{name}"
    if full in sys.modules:
        return sys.modules[full]
    path = ROOT / "plugins" / plugin / "tests" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(full, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//test//EN
BEGIN:VEVENT
UID:one@test
DTSTART:20270111T090000Z
DTEND:20270111T100000Z
SUMMARY:Planning
END:VEVENT
END:VCALENDAR
"""


@dataclass(frozen=True)
class Typed:
    """What a command answered: its exit code, what it printed, and the result that it printed."""

    code: int
    out: str
    err: str
    result: ExecutionResult
    value: Any  # the rows of a fetch


type Mark = tuple[int, int]  # a file's size and when it was changed


class Level:
    """The level in `folder`, `ids` of what is in it for the calls to name, and `secrets`, its
    vault's. What a call changed is put back from `kept` (`as_it_was`): that takes a tenth of
    the time of a copy for each call. An empty level has no `ids`. `behind`: how far its clock is
    behind the computer's (`stand_ins`)."""

    def __init__(
        self, folder: Path, ids: dict[str, Any], secrets: MemorySecrets, behind: timedelta
    ) -> None:
        self.folder, self.ids, self.secrets = folder, ids, dict(secrets.entries)
        self.behind = behind
        self._kept = folder.with_name(folder.name + "-kept")
        shutil.copytree(folder, self._kept, symlinks=True)
        self._made, self._folders = self._holds()
        self.has_runtime = False

    def _holds(self) -> tuple[dict[str, Mark], set[str]]:
        """Each file and each folder. A folder's own list of its files says when each was changed,
        which takes a tenth of the time of asking for each. A link is itself, whatever it is to: on
        Linux a project's temp folder has one to uv."""
        files, folders, left = {}, set(), [str(self.folder)]
        while left:
            with os.scandir(left.pop()) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        folders.add(entry.path)
                        left.append(entry.path)
                    else:
                        files[entry.path] = _mark(entry.stat(follow_symlinks=False))
        return files, folders

    def changed(self) -> list[Path]:
        """The files that are new or not as they were."""
        return [Path(f) for f, mark in self._holds()[0].items() if self._made.get(f) != mark]

    def as_it_was(self) -> None:
        files, folders = self._holds()
        for name in files.keys() - {f for f, mark in self._made.items() if files.get(f) == mark}:
            if not os.path.islink(name):
                os.chmod(name, stat.S_IWRITE)  # Git's objects and a template's README: read-only
            os.unlink(name)
        for name in sorted(folders - self._folders, key=len, reverse=True):
            os.rmdir(name)
        for name in sorted(self._folders - folders):
            os.mkdir(name)
        for name in [f for f, mark in self._made.items() if files.get(f) != mark]:
            kept = self._kept / Path(name).relative_to(self.folder)
            shutil.copy2(kept, name, follow_symlinks=False)
            self._made[name] = _mark(os.lstat(name))
        self.has_runtime = False


def _mark(seen: os.stat_result) -> Mark:
    return seen.st_size, seen.st_mtime_ns


def behind_now() -> timedelta:
    """How far the clock of a level that is made now is put back: nothing, but shortly before
    midnight. What is in a level is of the day it was made, such as the day's log, and a call says
    "today": over midnight that would be another day."""
    now = ages.now().astimezone()
    return USED if (now + USED).date() > now.date() else timedelta()


@contextlib.contextmanager
def _put_back(behind: timedelta) -> Iterator[None]:
    computer_s = ages.use_clock(lambda: computer_s() - behind)
    try:
        yield
    finally:
        ages.use_clock(computer_s)


@contextlib.contextmanager
def stand_ins(monkeypatch: pytest.MonkeyPatch, folder: Path, behind: timedelta) -> Iterator[None]:
    """No server, no uv and no editor is the real one: httpapi, mail and transfer have their
    plugins' fake servers, uv does nothing and says that all went well, and an editor writes a
    line. JupyterLab, VS Code and a browser are `notebook_machine`'s (`tests/unit/conftest.py`).
    The clock is the level's: the computer's, `behind` put back."""
    api = FakeServer()
    api.on("/v1/orders", http_answer([{"id": 1, "note": "a"}, {"id": 2, "note": "b"}]))
    api.on("/", http_answer({"ok": True}))
    world, graph = plugin_tests("mail", "world"), plugin_tests("mail", "graph_server")
    post = graph.GraphServer(PLANTED)
    post.world.add(world.Mail("Orders of May", [world.File("orders.csv", b"id\n1\n2\n")]))
    fakes = plugin_tests("transfer", "fakes")
    files = {"/home/ann/out/orders.csv": b"id\n1\n2\n"}
    sftp = fakes.FakeServer(password=PLANTED, files=files, folders={"/home/ann/out"})
    monkeypatch.setattr("toft_httpapi.engines.open_transport", lambda: api)
    monkeypatch.setattr("toft_mail.engines.open_transport", lambda: post)
    monkeypatch.setattr("toft_transfer.engines.open_ssh", lambda timeout_s: sftp)
    uv = folder / ("uv.exe" if sys.platform == "win32" else "uv")
    if not uv.exists():  # a touch would change a file of the level
        uv.touch()
    monkeypatch.setattr(projects, "find_uv", lambda: str(uv))
    uv_run = FakeUv()
    uv_run.writes["pip list"] = b"[]"
    monkeypatch.setattr(projects, "spawn", uv_run)
    monkeypatch.setattr(jupyter, "find_code", lambda: "code")
    monkeypatch.setattr(jupyter, "launch", lambda argv, *, cwd, env=None: 0)

    def edits(command: list[str], file: str, folder: str | Path, meanwhile: Any) -> int:
        (Path(folder) / file).write_text("An edit.\n", "utf-8")
        return 0

    monkeypatch.setattr("toft_docs.editing.find_editor", lambda: ["editor"])
    monkeypatch.setattr("toft_docs.editing.run_editor", edits)
    with _put_back(behind):
        yield


def filled_level(folder: Path) -> Level:
    """Tenant acme as `test_reads_only` fills it, with what the operations that change something
    are run on besides. A test of it works in `folder`, on a copy of `Level.home`."""
    folder.mkdir()
    secrets, behind = MemorySecrets(), behind_now()
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("TOFT_HOME", str(folder / "toft_home"))
        patched.setenv("TOFT_BACKUP_DIR", str(folder / "toft_backups"))
        patched.setattr(sealing, "LOG2_N", min(sealing.LOG2_N_ACCEPTED))  # a quick export
        with stand_ins(patched, folder, behind):
            with filling(folder, lambda s: SimpleNamespace(run_id="")) as ids:
                pass
            reset_process()
            ids["sent"] = _sent(patched, folder)
            with a_session("personal", secrets) as mine, a_session("acme", secrets) as s:
                ids |= _personal(mine)
                ids |= _more(s, folder, ids)
            with TenantCommands() as commands:
                for name in ("beta", "put_away"):
                    commands.dispatch("tenant.create", name=name).raise_for_error()
                commands.dispatch("tenant.archive", name="put_away").raise_for_error()
            ids["gone_session"] = _gone_session()
        reset_process()
    return Level(
        folder, ids, secrets, behind
    )  # nothing is replaced any more: other tests run beside it


def empty_level(folder: Path) -> Level:
    """Tenant acme with nothing in it, for what is said before anything is looked up."""
    folder.mkdir()
    secrets, behind = MemorySecrets(), behind_now()
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("TOFT_HOME", str(folder / "toft_home"))
        patched.setenv("TOFT_BACKUP_DIR", str(folder / "toft_backups"))
        with stand_ins(patched, folder, behind), a_session("acme", secrets):
            pass
        reset_process()
    return Level(folder, {}, secrets, behind)


def a_session(level: str, secrets: MemorySecrets) -> Session:
    vault = VaultConfig(secret_store=secrets, clipboard=MemoryClipboard())
    return inline_session(level, vault=vault)


def _personal(s: Session) -> dict[str, str]:
    """What a tenant takes of personal's."""
    s.dispatch("lookups.set", name="regions", data={"HN": "Ha Noi"}).raise_for_error()
    s.dispatch("query.save", name="mine", sql="SELECT 1", engine="sqlite").raise_for_error()
    note = s.dispatch("docs.new", title=f"{WORD} of mine", text="x").raise_for_error()
    return {"personal_document": note.artifacts[0]}


def _more(s: Session, folder: Path, there: dict[str, str]) -> dict[str, Any]:
    def do(operation: str, *value: Any, **params: Any) -> Any:
        return s.dispatch(operation, *value, **params).raise_for_error()

    def made(operation: str, **params: Any) -> str:
        return do(operation, **params).artifacts[0]

    with closing(sqlite3.connect(folder / "app.db")) as db, db:
        db.executescript("CREATE TABLE orders (id INTEGER PRIMARY KEY, note TEXT)")
        db.executemany("INSERT INTO orders VALUES (?, ?)", [(1, "a"), (2, "b")])
    ids: dict[str, Any] = {"folder": str(folder)}
    tenant = plugin_tests("mail", "graph_server").TENANT
    for profile, platform, settings in (
        ("crm", "http", {"base_url": "https://api.test", "login": "bearer"}),
        ("ann", "owa", {"mailbox": "ann@example.com", "tenant_id": tenant, "client_id": "app-1"}),
        ("bank", "sftp", {"host": "sftp.test", "user": "ann",
                          "fingerprint": plugin_tests("transfer", "fakes").KEY.fingerprint}),
    ):  # fmt: skip
        do("vault.add", name=profile, platform=platform, settings=settings, secret=PLANTED)
    do("vault.add", name="old_profile", platform="sqlite", settings={"path": "old.db"})
    do("vault.archive", name="old_profile")
    do("vault.add", name="far", platform="sqlite", settings={"path": "far.db"}, tag="prod")
    do("artifacts.views", action="save", name="mine", filter={"type": "document"})
    ids["table"] = do("db.names", profile="app").report["tables"][0]["number"]
    raw = Path(do("storage.path", scope="raw").report["path"])
    (raw / "orders.csv").write_text("id,note\n1,a\n2,b\n", "utf-8")
    (raw / "in").mkdir()
    (raw / "in" / "more.csv").write_text("id\n3\n", "utf-8")
    venv_python(Path(do("storage.path", scope="work/fx").report["path"]))
    do("storage.create", scope="exports", kind="folder", classification="restricted")
    do("files.pack", scope="raw", names=["orders.csv"], to_scope="raw", to_name="all.zip")
    do("lookups.set", name="sizes", data={"S": 1, "M": 2}, tags=["shop"], description="Sizes.")
    do("query.save", name="shop", sql="SELECT id, note FROM orders", engine="sqlite")
    step = {"op": "lake", "args": {"table": "sales.orders"}}
    kept = {"op": "write", "inputs": ["s1"], "args": {"table": "sales.kept", "mode": "overwrite"}}
    document = {"schema_version": 1, "name": "copied", "steps": [step, kept]}
    do("pipeline.save", document=document)
    do("dataset.fetch_all", table="sales.orders", to="sales.gone")
    do("dataset.fetch_all", table="sales.orders", to="sales.old")
    ids["dropped"] = do("dataset.drop", table="sales.gone").report["trash_id"]
    ids["archived_document"] = made("docs.new", title=f"{WORD} archived")
    do("docs.archive", doc=ids["archived_document"])
    ids["deleted_document"] = made("docs.new", title=f"{WORD} deleted")
    do("docs.delete", doc=ids["deleted_document"])
    for name in ("deleted", "missing"):
        file = folder / f"{name}.txt"
        file.write_text(name, "utf-8")
        ids[f"{name}_file"] = made("docs.library_add", file=str(file))
    do("docs.library_delete", file=ids["deleted_file"])
    Path(do("docs.library_show", file=ids["missing_file"]).report["path"]).unlink()
    ids["waiting"] = made("inbox.capture", text=f"{WORD} waits")
    ids["captures"] = [c["id"] for c in do("inbox.list").report["captures"]]
    ids["ticked"] = made("docs.new", title=f"{WORD} plan", text="- [ ] one\n- [ ] two\n")
    ids["ticked_edit"] = do("docs.show", doc=ids["ticked"]).report["edit"]
    ids["decision"] = made("docs.new", title=f"{WORD} why", kind="decision", text="## Why\n")
    question = "## Open questions\n\n- [ ] Is it late?\n"
    ids["asked"] = made("docs.new", title=f"{WORD} asked", text=question)
    ids["question"] = do("docs.review").report["questions"][0]["line"]
    log = do("docs.daily_show").report
    do("docs.save", doc=log["id"], text=log["text"].replace("## Plan", "## Plan\n\n- [ ] Load"))
    ids["plan_line"] = do("docs.daily_lines").report["plan"][0]["line"]
    ids["own_line"] = do("docs.design_add_line", doc=there["design"], text="Mine?").report["line"]
    linked = do("artifacts.link", source=ids["decision"], type="related_to", target=ids["ticked"])
    ids["link"] = linked.report["link_id"]
    ids["todo"] = made("work.create", title=f"{WORD} todo")
    ids["meeting"] = made("schedule.create", title=f"{WORD} meeting", day="2027-01-08", at="9:00")
    ids["zip"] = do("toolkit.zip", name="csvdoctor", size="slim").report["file"]
    ids["failed"] = s.dispatch("dataset.show", table="sales.none").run_id
    ids["listed"] = do("storage.list").run_id
    (folder / "days.ics").write_text(ICS, "utf-8", newline="\r\n")
    (folder / "new.txt").write_text("new", "utf-8")
    zipped = do("toolkit.bundle", names=["csvdoctor"], to_scope="exports").report
    ids["bundle"] = f"exports:{zipped['files'][0]['to_name']}"
    ids["backup"] = do("backup.create", passphrase=PASSPHRASE).report["name"]
    do("vault.export", path=str(folder / "v.tftvault"), passphrase=PASSPHRASE)
    return ids


def _sent(patched: pytest.MonkeyPatch, folder: Path) -> str:
    """A parcel from another computer, whose things are not in the level."""
    home, parcel = os.environ["TOFT_HOME"], folder / "parcels"
    with tempfile.TemporaryDirectory(dir=folder.parent, ignore_cleanup_errors=True) as other:
        patched.setenv("TOFT_HOME", other)
        with a_session("acme", MemorySecrets()) as s:
            more = s.dispatch("docs.new", title=f"{WORD} also sent", text="x").raise_for_error()
            text = f"[[{WORD} also sent]]"
            sent = s.dispatch("docs.new", title=f"{WORD} sent", text=text).raise_for_error()
            going = {"things": [*sent.artifacts, *more.artifacts], "for_whom": "me"}
            made = s.dispatch("parcel.export", **going, to=str(parcel), name="sent")
        reset_process()
    patched.setenv("TOFT_HOME", home)
    return str(made.raise_for_error().report["file"])


def _gone_session() -> str:
    """The token of a session whose process went without closing it."""
    acme = TenantContext.at(toft_home(), "acme")
    with Dispatcher(acme, {}, NullRunStore(), session_id=new_id()) as d:
        for spec in (SESSIONS, STORAGE):
            d.register(spec)
        d.session_call("sessions.open").raise_for_error()
        return str(d.session_id)


_PARSERS: dict[int, Any] = {}


def _parser(ops: list[OperationInfo]) -> Any:
    """`toft.cli.main.build_parser`, once for all commands of this process: it reads nothing but
    the operations, and takes longer than most calls."""
    if len(ops) not in _PARSERS:
        _PARSERS[len(ops)] = _build_parser(ops)
    return _PARSERS[len(ops)]


class Place:
    """The level for one call and what comes after it, with the call's own params; `closed` puts
    the level back."""

    def __init__(
        self,
        level: Level,
        operation: str,
        monkeypatch: pytest.MonkeyPatch,
        watch: Callable[[int], ProcessWatch],
    ) -> None:
        self.level, self.operation, self.patch = level, operation, monkeypatch
        self.folder = level.folder
        monkeypatch.setenv("TOFT_HOME", str(self.folder / "toft_home"))
        monkeypatch.setenv("TOFT_BACKUP_DIR", str(self.folder / "toft_backups"))
        self.secrets = MemorySecrets()
        self.secrets.entries.update(level.secrets)
        self.ids = dict(level.ids)
        self.info = next(o for o in operations() if o.name == operation)
        if not self.ids:
            return
        if operation.startswith("runtimes."):
            self._has_runtime()
        if "{job}" in str(call_of(operation)):
            with self.session() as s:
                self.ids["job"] = job_starter(self.folder, watch)(s).run_id
        for first, given in BEFORE.get(operation, ()):
            self.ids["before"] = self.call(first, **fill(given, self.ids)).raise_for_error().run_id

    @functools.cached_property
    def params(self) -> dict[str, Any]:
        return fill(call_of(self.operation), self.ids)

    def _has_runtime(self) -> None:
        """A runtime `dev` with the plugin echo, by a uv and from a checkout that are made up."""
        if self.level.has_runtime:  # and what it is patched with, until the level is put back
            return
        self.level.has_runtime = True
        fake_checkout(self.folder, self.patch)
        self.patch.setattr(projects, "find_uv", lambda: sys.executable)  # never run
        self.patch.setattr(projects, "spawn", RuntimesUv(sys.executable))
        self.call("runtimes.create", name="dev", features=["echo"]).raise_for_error()

    def session(self, level: str = "acme") -> Session:
        # `inline_session` has a stand-in for the runtimes, which has no list of the kits
        if self.operation.startswith(("runtimes.", "toolkit.")):
            vault = VaultConfig(secret_store=self.secrets, clipboard=MemoryClipboard())
            return Session(level, configs={"vault": vault})
        return a_session(level, self.secrets)

    def call(self, operation: str, value: Any = None, /, **params: Any) -> ExecutionResult:
        info = next(o for o in operations() if o.name == operation)
        if not info.needs_tenant:
            with TenantCommands() as commands:
                return commands.dispatch(operation, **params)
        with self.session() as s:
            return s.dispatch(operation, value, **params)

    def run(self, **more: Any) -> ExecutionResult:
        """The operation's own call."""
        return self.call(self.operation, VALUES.get(self.operation), **{**self.params, **more})

    def words(self, **more: Any) -> list[str]:
        """The operation's own call, as it is typed."""
        kept: list[str] = []
        with self.patch.context() as patched:
            patched.setattr(spell, "command_line", lambda words, hard="": kept.extend(words) or "")
            spell.command(self.info, {**self.params, **more}, tenant=self.tenant)
        return kept

    @property
    def tenant(self) -> str | None:
        return "acme" if self.info.needs_tenant else None

    def typed(self, *words: str, capsys: Any, tty: bool = False) -> Typed:
        main = importlib.import_module("toft.cli.main")  # the module, not its function
        printed: list[tuple[ExecutionResult, Any]] = []
        real = main.render

        def render(result: ExecutionResult, **how: Any) -> int:
            printed.append((result, how.get("value")))
            return real(result, **how)

        with self.patch.context() as patched:
            patched.setattr(main, "render", render)
            code, out, err = self.toft(*words, capsys=capsys, tty=tty)
        return Typed(code, out, err, *printed[-1])

    def toft(self, *words: str, capsys: Any, tty: bool = False) -> tuple[int, str, str]:
        """`toft WORDS...`: its exit code, and what it prints."""
        main = importlib.import_module("toft.cli.main")

        def runner(needs_tenant: bool, args: Any, specs: Any) -> Any:
            if needs_tenant:
                return self.session(args.tenant or "acme")
            return TenantCommands(specs=specs)

        with self.patch.context() as patched:
            for module in (main, importlib.import_module("toft.cli.doctor")):
                patched.setattr(module, "runner_for", runner)
            patched.setattr(main, "build_parser", _parser)
            return run_cli(words, capsys, patched, tty=tty)

    def closed(self) -> None:
        reset_process()
        self.level.as_it_was()
