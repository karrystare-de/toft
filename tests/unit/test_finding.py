"""One rule for finding words (`toft.core.search`): each operation that takes some to find things by
finds `Đối soát đơn hàng` by `hang DOI`. The page's own filters are in
`console/tests/finding.test.ts`."""

from __future__ import annotations

import dataclasses
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.core.tenant import TenantContext
from toft.dispatch import RunLog
from toft.modules import MODULES
from toft.runs import RunHistory, RunsConfig
from toft.session import Session
from toft.testing import inline_session

SAID = "Đối soát đơn hàng"
# each param that takes words to find things by -> what else its call needs
FINDS: dict[str, dict[str, Any]] = {
    "artifacts.counts.name": {},
    "artifacts.counts.text": {},
    "artifacts.find.name": {},
    "artifacts.find.text": {},
    "artifacts.linkable.text": {},
    "artifacts.pages.text": {},
    "artifacts.search.text": {},
    "docs.design_list.title": {},
    "docs.library_list.title": {},
    "docs.list.title": {},
    "docs.search.text": {},
    "lookups.search.text": {},
    "query.search.text": {},
    "runs.counts.find": {"operation": "lookups.set"},
    "runs.list.find": {"operation": "lookups.set"},
    "runs.log_find.text": {},  # `run_id`: of the run that `filled` gives a log
    "schedule.list.title": {"when": "fri"},
    "schedule.names.typed": {},
    "storage.browse.name": {"scope": "work/files"},
    "storage.search.name": {"scope": "work/files"},
    "storage.search.text": {"scope": "work/files"},
    "work.initiative_names.typed": {},
    "work.initiatives.name": {},
    "work.list.title": {},
    "work.names.typed": {},
    "work.search.text": {},
}
# where more than one thing is called so
MANY = {"artifacts.counts": 6, "artifacts.find": 6, "artifacts.linkable": 6, "artifacts.search": 6,
        "docs.list": 2}  # fmt: skip
# and each that only looks as if it did: the name of one thing, or a pattern of names that another
# system keeps, which has its own rule
OTHERS = {
    "artifacts.get.name", "artifacts.views.name", "pipeline.dates.name", "pipeline.uses.query",
    "runs.kept.name", "runtimes.doctor.name", "runtimes.overview.name",
    "pipeline.new_look.name", "pipeline.new_look.query",  # an answer to say what is wrong with
    "tenant.overview.name",
    "tenant.personal_things.typed",  # of names that have small letters and digits alone
    "artifacts.views.title", "artifacts.visit.title",  # what a page of the console calls itself
    "storage.entries.typed",  # the start of a path, for the shell to complete
    "db.object_names.typed",  # the start of a name that a database keeps, for the shell too
    "db.list.pattern", "db.sqlite.pattern", "files.fetch_all.name", "files.fetch_many.name",
    "files.fetch_one.name", "mail.fetch_all.query", "mail.fetch_many.query",
    "mail.fetch_one.query", "mail.list.query", "transfer.list.name",
    "inbox.read.text",  # what is typed to be captured
    "docs.template_show.title",  # of a document that is not made yet
    "vault.asks.name",  # of a profile that is not made yet
}  # fmt: skip
WORDS = {"text", "title", "find", "typed", "words", "query", "pattern"}


def takes_words() -> Iterator[str]:
    """The params of every operation that may take words to find things by: they are called so, or
    are a name that needs not be given. A kit's are its script's own."""
    for spec in MODULES:
        for handler in spec.handlers:
            if handler.safety_tier != "S0" or handler.name.startswith("toolkit."):
                continue
            for param in dataclasses.fields(handler.params_cls):
                if param.name in WORDS or (param.name == "name" and param.default is None):
                    yield f"{handler.name}.{param.name}"


def test_each_param_that_finds_by_words_is_one_of_these():
    """A new one goes into FINDS, and finds without marks; or into OTHERS, with why it does not."""
    assert set(takes_words()) == FINDS.keys() | OTHERS


@pytest.fixture(scope="module")
def filled(tmp_path_factory) -> Iterator[tuple[Path, Session]]:
    """A level with one thing of each kind that is called, or says, `SAID`, and one that is not."""
    folder = tmp_path_factory.mktemp("finding")
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("TOFT_HOME", str(folder / "toft_home"))
        with inline_session() as s:
            created = s.dispatch("storage.create", scope="work/files", kind="folder")
            FINDS["runs.log_find.text"]["run_id"] = created.raise_for_error().run_id
            log = RunLog(f"kho\n{SAID}\n", len(SAID) + 5, 0)
            home = TenantContext.at(folder / "toft_home", "t")
            RunHistory(home, RunsConfig()).cancelled(created.run_id, "KeyboardInterrupt", log=log)
            for name, said in (("said", SAID), ("other", "Kho hàng")):
                _made(s, folder, name, said)
            yield folder, s


def _made(s: Session, folder: Path, name: str, said: str) -> None:
    file = folder / f"{said}.txt"
    file.write_text(said, encoding="utf-8")
    calls: tuple[tuple[str, dict[str, Any]], ...] = (
        ("docs.new", {"title": said, "text": said}),
        ("docs.new", {"title": f"{said} 2", "kind": "design", "text": "none of it"}),
        ("docs.library_add", {"file": str(file), "title": f"{said} 3"}),
        ("lookups.set", {"name": name, "data": 1, "description": said}),
        ("query.save", {"name": name, "sql": f"SELECT 1 -- {said}", "engine": "sqlite"}),
        ("schedule.create", {"title": said, "day": "fri", "at": "9:00"}),
        ("work.add", {"line": said}),
        ("work.initiative_create", {"name": f"{said} 4", "goal": "none of it"}),
    )
    for operation, params in calls:
        s.dispatch(operation, **params).raise_for_error()
    page = {"said": "lakes", "other": "vault"}[name]  # a screen is called what it says of itself
    s.dispatch("artifacts.visit", page=page, title=said).raise_for_error()
    scope = s.dispatch("storage.path", scope="work/files").raise_for_error().report["path"]
    shutil.copy(file, scope)


@pytest.mark.parametrize("param", FINDS)
def test_words_are_found_without_their_marks_in_any_order(filled, monkeypatch, param):
    folder, s = filled
    monkeypatch.setenv("TOFT_HOME", str(folder / "toft_home"))
    operation, _, name = param.rpartition(".")

    def found(typed: str) -> int:
        report = s.dispatch(operation, **FINDS[param], **{name: typed}).raise_for_error().report
        if operation == "artifacts.counts":
            return sum(row["artifacts"] for row in report["counts"] if row["filter"] == "status")
        if operation == "runs.counts":
            return next(row["runs"] for row in report["counts"] if row["filter"] == "total")
        if operation == "runs.log_find":
            return int(report["found"] is not None)
        if operation == "artifacts.pages":
            return len(report["recent"])
        return len(next(value for value in report.values() if isinstance(value, list)))

    typed = ["hang DOI", "Đo\u0302\u0301i  soa\u0301t", "đồi – hàng", "doi xe"]
    if param == "storage.search.text":  # one text, not words
        typed = ["i SOAT d", "Đo\u0302\u0301i soa\u0301t", "đồi soạt", "soat doi"]
    each = MANY.get(operation, 1)
    assert [found(one) for one in typed] == [each, each, each, 0]
