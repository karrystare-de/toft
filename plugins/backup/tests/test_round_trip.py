"""A level backed up, changed and restored: it is as it was, its secrets too."""

from __future__ import annotations

from .conftest import PASSPHRASE, SECRET, back_up, level, ok, restore, tree, write


def test_the_level_is_as_it_was_its_secrets_back(filled, secrets):
    before, kept = tree(level() / "files"), dict(secrets.entries)
    profile = ok(filled.dispatch("vault.show", name="erp"))
    name = back_up(filled)
    # a catalog changed, a secret deleted, files made, changed and gone
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    ok(filled.dispatch("vault.archive", name="erp"))
    write("files/raw/one.txt", b"changed")
    write("files/raw/new.txt", b"new")
    (level() / "files/raw/deep/two.txt").unlink()
    assert secrets.entries == {}
    report = ok(restore(filled, name))
    assert (report["name"], report["secrets"], report["catalogs"] > 3) == (name, 1, True)
    assert tree(level() / "files") == before
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    assert ok(filled.dispatch("vault.show", name="erp")) == profile  # its ids too
    assert secrets.entries == kept and SECRET in kept.values()


def test_the_level_as_it_was_before_is_kept_and_restores_too(filled, secrets):
    name = back_up(filled)
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    write("files/raw/new.txt", b"made since")
    aside = ok(restore(filled, name))["replaced_level"]
    listed = {b["name"]: b for b in ok(filled.dispatch("backup.list"))["backups"]}
    assert set(listed) == {name, aside}
    assert (listed[aside]["replaced"], listed[name]["replaced"]) == (True, False)
    secrets.entries.clear()
    ok(restore(filled, aside, PASSPHRASE))  # the secrets of that level have this passphrase
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "USD"
    assert (level() / "files/raw/new.txt").read_bytes() == b"made since"
    assert SECRET in secrets.entries.values()


def test_a_restore_is_in_the_history_it_brings_back(filled):
    name = back_up(filled)
    done = restore(filled, name)
    ok(done)
    runs = ok(filled.dispatch("runs.list", limit=50))["runs"]
    by_id = {r["run_id"]: r for r in runs}
    assert by_id[done.run_id]["status"] == "success"
    made = [r for r in runs if r["operation"] == "backup.create"]
    assert [r["status"] for r in made] == ["interrupted"]  # the backup caught itself running
