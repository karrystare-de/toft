"""The artifacts commands in the CLI: `--json` on each, tables, and artifact names and types
completed in the shell (ticket 13, criterion 10)."""

from __future__ import annotations

import json

import pytest

from toft.cli import main
from toft.session import Session, operations

from .conftest import as_, ok, reg


@pytest.fixture
def made(home) -> dict[str, str]:
    """acme with two reports linked, and a scope: the ids by name, and the link's."""
    with Session("acme") as s:
        a, b = reg(s, "first report"), reg(s, "second")
        link = ok(s.dispatch("artifacts.link", source=a, type="supports", target=b))["link_id"]
        ok(s.dispatch("storage.create", scope="work"))
        return {"a": a, "b": b, "link": link}


def commands() -> list[str]:
    return sorted(
        o.name.partition(".")[2]
        for o in operations()
        if o.module == "artifacts" and not o.hidden and not o.child_only
    )


def test_the_commands_a_person_runs():
    assert commands() == [
        "archive_many", "counts", "describe", "doctor", "find", "get", "graph", "link", "recent",
        "related", "search", "set_stage", "set_status", "sort", "tag", "tag_many", "types",
        "undo", "unlink", "untag", "untag_many", "views",
    ]  # fmt: skip


def test_a_search_that_finds_nothing_says_where_else_to_look(made, capsys):
    """Two documents had the words in their text, and nothing led to the search of those."""
    assert main(["--tenant", "acme", "artifacts", "search", "ORA-01555"]) == 0
    out, err = capsys.readouterr()
    assert out == "(no artifacts)\n"
    assert err.startswith("hint: ") and "toft docs search WORDS" in err
    assert main(["--tenant", "acme", "artifacts", "search", "ORA-01555", "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["report"] == {"artifacts": []} and err == ""
    assert main(["--tenant", "acme", "artifacts", "search", "report"]) == 0
    assert "hint" not in "".join(capsys.readouterr())


def test_every_artifacts_command_takes_json(made, capsys):
    a, link = made["a"], made["link"]
    with Session("acme") as s:
        tagged = s.dispatch("artifacts.tag", id=a, tags=["draft"]).run_id
    words = {
        "archive_many": [made["b"], "--dry-run"],
        "counts": ["--level", "all"],
        "describe": [a, "Q3 numbers"],
        "doctor": [],
        "find": ["--name", "report"],
        "get": [a],
        "graph": [a, "--depth", "2"],
        "link": [a, "explains", made["b"]],
        "recent": [],
        "related": [a],
        "search": ["report", "--type", "report", "--stage", "designed"],
        "set_stage": [a, "designed"],
        "set_status": [made["b"], "archived"],
        "sort": [a],
        "tag": [a, "q3", "finance"],
        "tag_many": [a, made["b"], "--tags", "q3"],
        "types": [],
        "undo": [tagged],
        "unlink": [link],
        "untag": [a, "q3"],
        "untag_many": [a, made["b"], "--tags", "q3"],
        "views": ["pin", "--id", a],
    }
    assert sorted(words) == commands()
    for command, rest in words.items():
        code = main(["--tenant", "acme", "artifacts", command, *rest, "--json"])
        out = capsys.readouterr().out
        assert code == 0, (command, out)
        assert json.loads(out)["status"] == "success", command


def test_find_prints_a_table(made, capsys):
    assert main(["--tenant", "acme", "artifacts", "find"]) == 0
    out = capsys.readouterr().out
    assert "first report" in out and "scope" in out and "{" not in out


def test_tab_offers_artifact_names_types_and_at_last(made, capsys):
    def complete(*words: str) -> list[str]:
        assert main(["_complete", "--tenant", "acme", *words]) == 0
        return capsys.readouterr().out.split("\n")

    words = complete("artifacts", "get", "")
    assert {"first report", "second", "work", "@last"} <= set(words)
    assert "@last-run" not in words
    for command in ("find", "search", "graph"):
        assert {"report", "note", "scope", "project", "lake"} <= set(
            complete("artifacts", command, "--type", "")
        )
    for command in ("search", "graph"):
        assert {"captured", "designed", "in_use"} <= set(
            complete("artifacts", command, "--stage", "")
        )
        assert {"tenant", "personal"} <= set(complete("artifacts", command, "--level", ""))
    assert {"derived_from", "mentions"} <= set(complete("artifacts", "link", made["a"], ""))
    # a graph's filters: what each artifact here is called, and the types there are of a link
    with Session("acme") as s:
        reg(s, "plan", "document", who="writer", kind="design")
    kinds = complete("artifacts", "graph", "--kinds", "")
    assert {"design", "report", "scope"} <= set(kinds) and "document" not in kinds
    assert complete("artifacts", "graph", "--link-types", "der") == ["derived_from", ""]
    assert "@last" in complete("storage", "show", "")


def test_search_prints_a_table_with_its_snippets(made, capsys):
    with Session("acme") as s:
        ok(s.dispatch("artifacts.describe", id=made["b"], text="the second report's figures"))
    assert main(["--tenant", "acme", "artifacts", "search", "report"]) == 0
    out = capsys.readouterr().out
    assert "first report" in out and "**report**" in out and "{" not in out
    assert main(["--tenant", "acme", "artifacts", "search", ""]) == 2
    assert "toft --tenant acme artifacts search" in capsys.readouterr().err


def test_graph_prints_its_nodes_and_links_as_tables(made, capsys):
    assert main(["--tenant", "acme", "artifacts", "graph", made["a"]]) == 0
    out = capsys.readouterr().out
    assert "nodes:" in out and "links:" in out and "supports" in out and "{" not in out


def test_types_lists_each_module_s_types(made):
    with Session("acme") as s:
        types = {(r["type"], r["module"]) for r in ok(s.dispatch("artifacts.types"))["types"]}
    assert {("scope", "storage"), ("project", "storage"), ("lake", "storage")} <= types
    assert {("report", "maker"), ("note", "maker"), ("report", "other")} <= types


def test_doctor_prints_each_finding_with_its_fix(made, capsys):
    with Session("acme") as s:
        ok(as_(s, "maker", "artifacts.remove", id=made["b"]))
    assert main(["--tenant", "acme", "artifacts", "doctor"]) == 0
    out = capsys.readouterr()
    said = out.out + out.err
    assert "ARTIFACT_LINKS_BROKEN" in said and f"artifacts unlink {made['link']}" in said
