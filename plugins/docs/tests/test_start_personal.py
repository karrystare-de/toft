"""What of personal's goes into the folder of a project that is started from a tenant's design:
nothing that was not picked, no title either, and the same after a kill (`tests/unit/storage/
test_context_personal.py` has what a refresh does)."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import new, ok, refused
from .start_kit import NAME, begin, killed, links, projects, session_in, starts_kept

NOTE, TASK = "Zanzibar salary talk", "Quokka raise"
LEFT = "CONTEXT_PERSONAL_LEFT_OUT"


@pytest.fixture
def mine(s, personal, design) -> tuple[str, str]:
    """A document and a task of personal's that the design is linked to, by their ids here."""
    note = new(personal, NOTE, text="Xylophone words of a document\n")
    task = ok(personal.dispatch("work.create", title=TASK, description="Xylophone words"))["id"]
    ids = f"personal:{note}", f"personal:{task}"
    for one in ids:
        ok(s.dispatch("artifacts.link", source=design, type="references", target=one))
    return ids


def folder(s: Session, name: str = NAME) -> str:
    """Every byte under the project's folder, with the names of its files."""
    top = Path(ok(s.dispatch("storage.show", scope=name))["path"])
    parts = [str(p.relative_to(top)).encode() + p.read_bytes() for p in top.rglob("*")
             if p.is_file()]  # fmt: skip
    return b"\n".join(parts).decode("utf-8", "replace").lower()


def titles(listed: list[dict[str, str]]) -> list[str]:
    return [one["title"] for one in listed]


def test_nothing_of_it_goes_along_unless_it_is_picked_and_that_is_said(s, design, mine):
    done = begin(s, design)
    assert done.ok and [w.code for w in done.warnings] == [LEFT]
    said = done.warnings[0]
    assert NOTE in said.message and TASK in said.message
    assert f'toft storage context {NAME} --bring "{NOTE}"' in said.hint
    assert titles(done.report["personal_left_out"]) == [NOTE, TASK]
    assert done.report["personal"] == []
    held = folder(s)
    assert "the reload takes" in held  # the design is there, as the owner started from it
    assert not [word for word in ("zanzibar", "quokka", "xylophone") if word in held]
    kept = b"".join(p.read_bytes() for p in (toft_home() / "tenants/t").rglob("runs.sqlite*"))
    assert b"Zanzibar" not in kept and b"Quokka" not in kept


def test_what_is_picked_is_copied_and_the_rest_is_not(s, design, mine):
    done = begin(s, design, bring=[NOTE])
    assert titles(done.report["personal"]) == [NOTE]
    assert titles(done.report["personal_left_out"]) == [TASK]
    held = folder(s)
    assert "words of a document" in held and "quokka" not in held
    assert begin(s, design, name="both", bring=list(mine)).report["personal_left_out"] == []
    assert "quokka" in folder(s, "both")
    # it is a copy: neither the project nor its tasks have anything of it otherwise
    assert not [name for _, _, name in links(s, done.report["project_id"]) if NOTE in name]


def test_a_dry_run_says_what_is_left_out_and_how_to_bring_it(s, design, mine):
    said = begin(s, design, bring=[TASK], dry_run=True)
    assert titles(said.report["personal"]) == [TASK]
    assert [w.code for w in said.warnings] == [LEFT]
    assert f'toft docs start-project {design} --bring "{NOTE}"' in said.warnings[0].hint


def test_a_name_that_is_none_is_refused_before_anything_is_made(s, design, mine):
    e = refused(begin(s, design, bring=["Zanzibar salary tolk"]), "PERSONAL_NOT_LINKED")
    assert f"Did you mean `{NOTE}`?" in e.hint
    assert starts_kept() == [] and projects(s) == []


def test_the_designs_page_lists_them(s, design, mine):
    listed = ok(s.dispatch("docs.design_show", doc=design))["personal"]
    assert [(one["id"], one["type"], one["title"]) for one in listed] == [
        (mine[0], "document", NOTE), (mine[1], "task", TASK),
    ]  # fmt: skip


def test_at_personal_itself_it_is_all_its_own(personal):
    own = new(personal, "Mine", kind="design", text="## Context\n")
    note = new(personal, NOTE, text="Xylophone words\n")
    ok(personal.dispatch("artifacts.link", source=own, type="references", target=note))
    assert ok(personal.dispatch("docs.design_show", doc=own))["personal"] == []
    done = begin(personal, own)
    assert done.ok and done.report["personal_left_out"] == []


@pytest.mark.parametrize("by", ["repair", "the same call"])
def test_a_kill_changes_nothing_of_what_was_picked(
    s, personal, design, mine, monkeypatch, tmp_path, by
):
    homes = killed(s, design, monkeypatch, tmp_path, lambda: begin(s, design, bring=[NOTE]))
    (made,) = [home for step, home in homes.items() if step.endswith("storage.create")]
    with session_in(monkeypatch, made) as after:
        done = (
            after.dispatch("docs.doctor", repair=True) if by == "repair" else begin(after, design)
        )
        assert done.ok and LEFT in [w.code for w in done.warnings]
        held = folder(after)
        assert "words of a document" in held and "quokka" not in held


def test_one_that_was_unlinked_after_a_kill_is_left_out_and_said(
    s, personal, design, mine, monkeypatch, tmp_path
):
    homes = killed(s, design, monkeypatch, tmp_path, lambda: begin(s, design, bring=[NOTE]))
    (made,) = [home for step, home in homes.items() if step.endswith("storage.create")]
    with session_in(monkeypatch, made) as after:
        for one in ok(after.dispatch("artifacts.linked", ids=[design]))["links"]:
            if one["id"] == mine[0]:
                ok(after.dispatch("artifacts.unlink", link_id=one["link_id"]))
        done = begin(after, design)
        assert "PERSONAL_NOT_LINKED" in [w.code for w in done.warnings]
        assert done.report["context"] is True and "zanzibar" not in folder(after)
