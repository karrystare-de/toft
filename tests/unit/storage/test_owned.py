"""Module scopes and lakes: a module's scope is made on its first use and only its module
writes inside it; a lake is the dataset module's to write, with an alias and a lake.toml.
Reads are open to everyone."""

from __future__ import annotations

import os
import shutil
import tomllib

import pytest

from toft.core.errors import HandlerError

from .conftest import as_, err, ok

# -- module scopes ----------------------------------------------------------------------------


def test_a_modules_scope_is_made_on_its_first_write_and_owned_by_it(d, files):
    result = as_(d, "notes", "storage.path", scope="notes", relative="a.md", write=True)
    assert ok(result)["kind"] == "folder" and (files / "notes").is_dir()
    shown = ok(d.dispatch("storage.show", scope="notes"))
    assert (shown["owner"], shown["kind"], shown["status"]) == ("notes", "folder", "open")


def test_reading_a_modules_scope_before_its_first_write_makes_nothing(d, home, files):
    for result in (
        as_(d, "notes", "storage.path", scope="notes", relative="a.md"),  # its own module
        d.dispatch("storage.path", scope="notes"),  # the user
    ):
        e = err(result, "SCOPE_NOT_FOUND")
        assert "notes module" in e.hint and "first write" in e.hint
    assert not (files / "notes").exists()
    assert ok(d.dispatch("storage.list"))["scopes"] == []


def test_only_its_module_writes_inside_it(d, files):
    ok(d.dispatch("notes.write", scope="notes", relative="today.md", text="mine"))
    assert (files / "notes/today.md").read_text(encoding="utf-8") == "mine"
    for result in (
        d.dispatch("storage.path", scope="notes", relative="x.md", write=True),  # the user
        as_(d, "dataset", "storage.path", scope="notes", relative="x.md", write=True),
        d.dispatch("dataset.write", scope="notes", relative="x.md"),
        d.dispatch("storage.trash", scope="notes", path="today.md"),
    ):
        e = err(result, "SCOPE_OWNED")
        assert "notes module" in e.hint and "notes.call, notes.write" in e.hint
        assert "--help" not in e.hint  # its operations by name, not a pointer to them
    assert sorted(p.name for p in (files / "notes").iterdir()) == ["today.md"]


def test_a_module_reads_another_modules_scope_but_never_gets_its_write_form(d, files):
    ok(d.dispatch("notes.write", scope="notes", relative="today.md", text="mine"))
    path = as_(d, "dataset", "storage.path", scope="notes", relative="today.md").value
    assert path.os_path_to_read().read_text(encoding="utf-8") == "mine"
    for route in (
        lambda: open(path.os_path_to_write(), "w"),  # noqa: SIM115
        lambda: os.remove(path.os_path_to_write()),
        lambda: os.mkdir(path.parent.os_path_to_write() / "made"),
    ):
        with pytest.raises(HandlerError) as caught:
            route()
        assert caught.value.code == "PATH_READ_ONLY" and caught.value.hint
    assert sorted(p.name for p in (files / "notes").iterdir()) == ["today.md"]


def test_anyone_reads_a_modules_scope(d):
    ok(d.dispatch("notes.write", scope="notes", relative="today.md", text="mine"))
    assert d.dispatch("storage.path", scope="notes", relative="today.md").value.read_text() == (
        "mine"
    )
    read = as_(d, "dataset", "storage.path", scope="notes", relative="today.md")
    assert read.value.read_text() == "mine"


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("storage.rename", {"new": "jottings"}),
        ("storage.move", {"under": "old"}),
        ("storage.trash", {}),
    ],
)
def test_the_user_cannot_rename_move_or_trash_a_modules_scope(d, files, op, args):
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    e = err(d.dispatch(op, scope="notes", **args), "SCOPE_OWNED")
    assert "notes.call, notes.write" in e.hint and "--help" not in e.hint
    assert ok(d.dispatch("storage.show", scope="notes"))["owner"] == "notes"
    assert (files / "notes/today.md").exists()


def test_the_user_marks_a_modules_scope(d):
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    marked = ok(d.dispatch("storage.mark", scope="notes", status="done", purpose="Jottings"))
    assert (marked["status"], marked["purpose"], marked["owner"]) == ("done", "Jottings", "notes")


def test_nor_change_its_kind(d):
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    err(d.dispatch("storage.mark", scope="notes", kind="lake"), "KIND_FIXED")


def test_a_modules_scope_name_is_reserved_for_it(d):
    e = err(d.dispatch("storage.create", scope="notes"), "SCOPE_RESERVED")
    assert "notes-2" in e.hint
    err(d.dispatch("storage.create", scope="notes/mine"), "SCOPE_RESERVED")
    ok(d.dispatch("storage.create", scope="work"))
    err(d.dispatch("storage.rename", scope="work", new="notes"), "SCOPE_RESERVED")


def test_a_users_scope_left_at_a_modules_name_is_named_in_the_error(d, home):
    from toft.artifacts import MODULE as ARTIFACTS
    from toft.core.tenant import TenantContext
    from toft.dispatch import Dispatcher, NullRunStore
    from toft.storage import MODULE

    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as before:
        before.register(MODULE)  # notes is not installed yet
        before.register(ARTIFACTS)
        ok(before.dispatch("storage.create", scope="notes"))
    e = err(as_(d, "notes", "storage.path", scope="notes", write=True), "SCOPE_EXISTS")
    assert "toft storage rename notes notes-2" in e.hint


# -- lakes ------------------------------------------------------------------------------------


def lake_toml(files, name: str) -> dict:
    return tomllib.loads((files / name / "lake.toml").read_text(encoding="utf-8"))


def test_a_lake_is_owned_by_dataset_with_an_alias_and_a_lake_toml(d, files):
    report = ok(d.dispatch("storage.create", scope="sales/2026.q3", kind="lake", purpose="Q3"))
    assert (report["owner"], report["alias"]) == ("dataset", "2026_q3")
    assert lake_toml(files, "sales/2026.q3") == {"alias": "2026_q3", "purpose": "Q3"}
    named = ok(d.dispatch("storage.create", scope="erp", kind="lake", alias="erp_main",
                          classification="restricted"))  # fmt: skip
    assert named["alias"] == "erp_main"
    assert lake_toml(files, "erp") == {"alias": "erp_main", "classification": "restricted"}
    assert sorted(p.name for p in (files / "erp").iterdir()) == ["lake.toml"]  # no staged file


def test_lake_toml_is_rewritten_when_what_it_says_changes(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("storage.mark", scope="erp", alias="erp2", classification="internal",
                  purpose="The ERP's tables"))  # fmt: skip
    assert lake_toml(files, "erp") == {
        "alias": "erp2",
        "classification": "internal",
        "purpose": "The ERP's tables",
    }
    ok(d.dispatch("storage.mark", scope="erp", purpose=""))
    assert "purpose" not in lake_toml(files, "erp")


def test_a_lake_whose_folder_is_gone_is_marked_and_the_folder_is_not_made(d, files):
    """What a lake that was deleted by hand wants most is to be archived."""
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    shutil.rmtree(files / "erp")
    result = d.dispatch("storage.mark", scope="erp", status="archived", alias="old_erp")
    report = ok(result)
    assert (report["status"], report["alias"]) == ("archived", "old_erp")
    assert [one.code for one in result.warnings] == ["SCOPE_FOLDER_MISSING"]
    assert "toft storage trash erp" in result.warnings[0].hint
    assert not (files / "erp").exists()  # making it again would hide where it went


def test_a_folder_scope_whose_folder_is_gone_is_marked_without_a_word(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    shutil.rmtree(files / "work")
    result = d.dispatch("storage.mark", scope="work", status="done")
    assert ok(result)["status"] == "done" and not result.warnings  # nothing was to be written


def test_a_lakes_alias_is_unique(d):
    ok(d.dispatch("storage.create", scope="a/erp", kind="lake"))
    e = err(d.dispatch("storage.create", scope="b/erp", kind="lake"), "ALIAS_TAKEN")
    assert "erp-2" in e.hint
    ok(d.dispatch("storage.create", scope="b/erp", kind="lake", alias="erp_b"))
    err(d.dispatch("storage.mark", scope="b/erp", alias="erp"), "ALIAS_TAKEN")
    ok(d.dispatch("storage.mark", scope="b/erp", alias="erp_b"))  # its own alias


@pytest.mark.parametrize("alias", ["Erp", "erp.x", "main", "information_schema", "_x", "x" * 101])
def test_an_alias_that_is_no_valid_lake_name_is_invalid_alias(d, alias):
    e = err(d.dispatch("storage.create", scope="erp", kind="lake", alias=alias), "INVALID_ALIAS")
    assert len(alias) < 5 or alias not in e.message


def test_only_a_lake_has_an_alias(d):
    err(d.dispatch("storage.create", scope="work", alias="w"), "INVALID_PARAMS")
    ok(d.dispatch("storage.create", scope="work"))
    err(d.dispatch("storage.mark", scope="work", alias="w"), "NOT_A_LAKE")


def test_a_lake_is_made_only_in_an_empty_folder(d, files):
    (files / "erp").mkdir()
    (files / "erp/a.csv").write_bytes(b"x")
    err(d.dispatch("storage.create", scope="erp", kind="lake"), "LAKE_FOLDER_NOT_EMPTY")


def test_every_storage_write_inside_a_lake_is_lake_read_only(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    for result in (
        d.dispatch("storage.path", scope="erp", relative="orders", write=True),
        as_(d, "notes", "storage.path", scope="erp", relative="orders", write=True),
        d.dispatch("storage.trash", scope="erp", path="lake.toml"),
    ):
        e = err(result, "LAKE_READ_ONLY")
        assert "toft dataset write" in e.hint
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    assert (files / "erp/orders/part-0.parquet").exists()


def test_the_user_renames_moves_and_trashes_a_whole_lake(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    renamed = ok(d.dispatch("storage.rename", scope="erp", new="erp-old"))
    assert "keeps its alias 'erp'" in renamed["note"]
    ok(d.dispatch("storage.move", scope="erp-old", under="archive"))
    assert ok(d.dispatch("storage.trash", scope="archive/erp-old"))["kind"] == "scope"
    assert not (files / "archive/erp-old").exists()
