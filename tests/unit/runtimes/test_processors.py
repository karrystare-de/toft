"""The processor catalog: plugins and kits from the checkout, their features, and how a
feature or kit named for a runtime is checked against them (ticket 26, criterion 3)."""

from __future__ import annotations

import shutil

import pytest

from toft.core.checkout import checkout as real_checkout
from toft.core.errors import HandlerError
from toft.runtimes import common as runtimes_common
from toft.runtimes.processors import ProcessorInfo, processors_in, wanted

from .conftest import add_kit, add_plugin, err, make_checkout, ok


def features(d, **params) -> dict[str, dict]:
    return {r["feature"]: r for r in ok(d.dispatch("runtimes.plugins", **params))["features"]}


def test_plugins_lists_features_and_kits(d, storage):
    got = features(d)
    assert list(got) == [
        "dataset",
        "db",
        "db[oracle]",
        "db[postgres]",
        "toolkit",
        "toolkit[activemq]",
        "toolkit[csvdoctor]",
        "toolkit[fixedwidth]",
    ]  # plugins by name, then kits by name; echo is only for tests
    assert got["db[oracle]"] == {
        "feature": "db[oracle]",
        "kind": "plugin",
        "name": "db",
        "title": "Db",
        "help": "Oracle databases (oracledb)",  # [tool.toft.features]
        "tags": "sql",
    }
    assert got["db"]["help"] == "installs pyarrow"  # no help given: what it installs
    assert got["dataset"]["help"] == "installs deltalake"
    assert got["toolkit"]["help"] == "The toolkit's catalog."  # the `run` key is the base's
    assert got["toolkit[activemq]"] == {
        "feature": "toolkit[activemq]",
        "kind": "kit",
        "name": "activemq",
        "title": "Activemq kit",
        "help": "installs stomp-py",
        "tags": "messaging",
    }
    assert got["toolkit[csvdoctor]"]["help"] == "installs nothing beyond toft"
    assert "echo" in features(d, internal=True)
    assert set(features(d, kind="kit")) == {
        "toolkit[activemq]",
        "toolkit[csvdoctor]",
        "toolkit[fixedwidth]",
    }
    assert "toolkit[fixedwidth]" not in features(d, kind="plugin")
    assert storage.calls == []  # read from the checkout alone
    err(d.dispatch("runtimes.plugins", kind="tool"), "INVALID_PARAMS")


def test_catalog_of_the_real_checkout():
    ck = real_checkout()
    found = processors_in(ck)
    plugins = {p.name: p for p in found if p.kind == "plugin"}
    kits = {k.name: k for k in found if k.kind == "kit"}
    assert "echo" not in plugins  # internal
    assert found.broken == {}  # the real checkout has no broken pyproject.toml
    every = {p.name: p for p in processors_in(ck, internal=True).processors}
    assert every["echo"] == ProcessorInfo(
        name="echo",
        kind="plugin",
        title="Echo",
        summary="Test fixture for runtime calls: routing, answers, deferred writes, refusals, "
        "child runs and secrets.",
        # echo[echo]: the `echo` platform's extra, which a profile on it plans
        features={
            "echo": "installs nothing beyond toft",
            "echo[echo]": "installs nothing beyond toft",
        },
        tags=("test",),
    )
    folders = {
        p.name
        for where in ("tools", "utils")
        for p in (ck / "toolkit" / where).iterdir()
        if (p / "pyproject.toml").is_file()
    }
    assert set(kits) == folders and "activemq" in kits
    assert all(list(k.features) == [f"toolkit[{k.name}]"] for k in kits.values())
    assert kits["activemq"].title == "ActiveMQ connection probe"
    assert kits["activemq"].features["toolkit[activemq]"] == "installs stomp-py"
    assert "messaging" in kits["activemq"].tags


def test_hidden_folders_are_skipped_and_a_folder_with_no_pyproject_is_named(tmp_path):
    ck = make_checkout(tmp_path)
    for hidden in ("plugins/.cache", "plugins/_draft", "toolkit/utils/__pycache__"):
        (ck / hidden).mkdir()
        (ck / hidden / "pyproject.toml").write_text("not [ toml", encoding="utf-8")
    (ck / "plugins" / "notes").mkdir()  # no pyproject.toml: uv refuses it, so it is named
    found = processors_in(ck)
    assert [p.name for p in found] == [
        "dataset",
        "db",
        "toolkit",
        "activemq",
        "csvdoctor",
        "fixedwidth",
    ]
    assert list(found.broken) == [("plugin", "notes")]
    (w,) = found.warnings()
    assert w.code == "BAD_PROCESSOR" and "plugins/notes/pyproject.toml is missing" in w.message
    assert processors_in(tmp_path / "empty").processors == ()


def test_a_kit_the_toolkit_plugin_also_names_is_listed_once(d, checkout):
    """The toolkit plugin may declare a kit as its extra too: the kit's row says it."""
    (checkout / "plugins" / "toolkit").rename(checkout / "plugins" / "old")
    add_plugin(checkout, "toolkit", extras={"run": [], "fixedwidth": ["pyarrow>=26,<27"]})
    rows = ok(d.dispatch("runtimes.plugins"))["features"]
    fixed = [r for r in rows if r["feature"] == "toolkit[fixedwidth]"]
    assert [r["kind"] for r in fixed] == ["kit"]


BROKEN = {  # where -> (what its pyproject.toml holds, None: none, what the warning says)
    "plugins/broken": ("not [ toml", "can't be read"),
    "plugins/empty": (None, "is missing"),
    "plugins/nameless": ('[tool.toft]\ntitle = "x"\n', "no [project] table"),
    "plugins/plain": (
        '[project]\nname = "toft-plain"\nversion = "0.1.0"\n',
        "no [tool.toft]",
    ),
    "toolkit/tools/nokit": ('[project]\nname = "kit-nokit"\n', "no [project] table"),
    "toolkit/utils/unread": ("not [ toml", "can't be read"),
}


def _break(checkout, where: str) -> str:
    text, why = BROKEN[where]
    (checkout / where).mkdir(parents=True)
    if text is not None:
        (checkout / where / "pyproject.toml").write_text(text, encoding="utf-8")
    return why


def _ask(where: str) -> dict:
    name = where.rsplit("/", 1)[1]
    return {"kit": [name]} if where.startswith("toolkit") else {"features": [name]}


@pytest.mark.parametrize("where", ["plugins/plain", "toolkit/tools/nokit", "toolkit/utils/unread"])
def test_a_broken_processor_uv_never_reads_blocks_only_itself(d, storage, checkout, where):
    """A kit, or a plugin uv can still read, is left out with a hinted warning, and only
    installing that one fails."""
    why = _break(checkout, where)
    res = d.dispatch("runtimes.plugins")
    assert "db[oracle]" in [r["feature"] for r in ok(res)["features"]]  # the rest is listed
    (w,) = res.warnings
    assert w.code == "BAD_PROCESSOR" and why in w.message and "uv reads" not in w.message
    assert f"{where}/pyproject.toml" in w.message and str(checkout) not in w.message
    assert "plugins/README.md" in w.hint and f"git checkout -- {where}/pyproject.toml" in w.hint
    res = d.dispatch("runtimes.create", name="dev", features=["db"])
    assert ok(res)["features"] == ["db"] and [w.code for w in res.warnings] == ["BAD_PROCESSOR"]
    calls = len(storage.calls)
    res = d.dispatch("runtimes.install", name="dev", features=["dataset"])
    assert [w.code for w in res.warnings] == ["BAD_PROCESSOR"]  # passed on by install too
    assert len(storage.calls) > calls
    calls = len(storage.calls)
    e = err(d.dispatch("runtimes.install", name="dev", **_ask(where)), "BAD_PROCESSOR")
    assert why in e.message and len(storage.calls) == calls


@pytest.mark.parametrize("where", ["plugins/broken", "plugins/empty", "plugins/nameless"])
def test_a_plugin_uv_cant_read_stops_every_change_and_says_so(d, storage, checkout, where):
    """uv reads every plugin's pyproject.toml when it builds any runtime (the runtime installs
    toft from the checkout, a uv workspace), so one it can't read stops every change. It is
    refused before storage is asked, and a ready runtime stays ready."""
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    why = _break(checkout, where)
    res = d.dispatch("runtimes.plugins")
    assert "db[oracle]" in [r["feature"] for r in ok(res)["features"]]  # listing still works
    assert [w.code for w in res.warnings] == ["BAD_PROCESSOR"]
    calls = len(storage.calls)
    for op, params in (
        ("runtimes.create", {"name": "dev2", "features": ["dataset"]}),
        ("runtimes.install", {"name": "dev", "features": ["db[oracle]"]}),
        ("runtimes.install", {"name": "dev", "package": ["requests"], "dry_run": True}),
        ("runtimes.uninstall", {"name": "dev", "features": ["db"]}),
        ("runtimes.reset", {"name": "dev"}),
        ("runtimes.download", {"features": ["db"]}),
    ):
        e = err(d.dispatch(op, **params), "BAD_PROCESSOR")
        assert why in e.message and "uv reads every plugin's pyproject.toml" in e.message
        assert f"git checkout -- {where}/pyproject.toml" in e.hint
    assert len(storage.calls) == calls  # storage was never asked
    rows = {r["name"]: r for r in ok(d.dispatch("runtimes.list"))["runtimes"]}
    assert list(rows) == ["dev"] and rows["dev"]["status"] == "ready"
    ok(d.dispatch("runtimes.show", name="dev"))  # reading still works
    shutil.rmtree(checkout / where)  # fixed: changes work again
    ok(d.dispatch("runtimes.install", name="dev", features=["db[oracle]"]))


def test_kits_need_the_toolkit_plugin(d, storage, tmp_path, monkeypatch):
    bare = make_checkout(tmp_path / "bare", toolkit=False)
    monkeypatch.setattr(runtimes_common, "checkout", lambda: bare)
    assert "toolkit[fixedwidth]" in features(d, kind="kit")  # listed all the same
    ok(d.dispatch("runtimes.create", name="dev"))
    calls = len(storage.calls)
    e = err(d.dispatch("runtimes.install", name="dev", kit=["fixedwidth"]), "KIT_NOT_READY")
    assert "uv run --project toolkit kit show fixedwidth" in e.hint
    err(
        d.dispatch("runtimes.install", name="dev", features=["toolkit[csvdoctor]"]), "KIT_NOT_READY"
    )
    err(d.dispatch("runtimes.create", name="erp", features=["toolkit"]), "KIT_NOT_READY")
    assert len(storage.calls) == calls  # nothing sent to storage


def test_wanted_normalizes_checks_and_drops_repeats(tmp_path):
    ck = make_checkout(tmp_path)
    add_plugin(ck, "files", extras={"run": [], "sftp": ["paramiko>=3,<5"]})
    add_kit(ck, "utils", "sqlfmt", ["sqlglot>=25"])
    cat = processors_in(ck)
    got = wanted(cat, ["Files[SFTP]", "db[run]", "db", " dataset "], ["SqlFmt", "sqlfmt"])
    assert got == ["files[sftp]", "db", "dataset", "toolkit[sqlfmt]"]
    for bad_kit in ("a b", "x[y]", ""):
        with pytest.raises(HandlerError) as caught:
            wanted(cat, [], [bad_kit])
        assert caught.value.code == "INVALID_PARAMS"
        assert bad_kit not in caught.value.message or not bad_kit
    with pytest.raises(HandlerError) as caught:
        wanted(cat, ["files[ftp]"], [])
    assert caught.value.code == "FEATURE_UNKNOWN" and "files[sftp]" in caught.value.hint
    with pytest.raises(HandlerError) as caught:
        wanted(cat, ["echo"], [])  # internal plugins only when the catalog has them
    assert caught.value.code == "FEATURE_UNKNOWN"
    assert wanted(processors_in(ck, internal=True), ["echo"], []) == ["echo"]


def test_a_broken_toolkit_plugin_is_why_kits_fail(tmp_path):
    ck = make_checkout(tmp_path)
    (ck / "plugins" / "toolkit" / "pyproject.toml").write_text("not [ toml", encoding="utf-8")
    cat = processors_in(ck)
    assert [w.code for w in cat.warnings()] == ["BAD_PROCESSOR"]
    assert wanted(cat, ["db"], []) == ["db"]  # the rest still installs
    for feats, kits in ((["toolkit[fixedwidth]"], []), ([], ["fixedwidth"])):
        with pytest.raises(HandlerError) as caught:
            wanted(cat, feats, kits)
        assert caught.value.code == "BAD_PROCESSOR"  # not KIT_NOT_READY: it is there, broken
        assert "toolkit" in caught.value.message and "plugins/README.md" in caught.value.hint


def test_plugins_outside_a_checkout_says_where_to_run_from(d, monkeypatch):
    monkeypatch.setattr(runtimes_common, "checkout", lambda: None)
    e = err(d.dispatch("runtimes.plugins"), "NOT_A_CHECKOUT")
    assert "uv sync --all-packages --all-extras" in e.hint
