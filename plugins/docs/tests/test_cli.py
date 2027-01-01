"""`toft docs ...` as it is typed: a missing title is asked for, a text comes from stdin whole,
names complete, and what is printed reads well."""

from __future__ import annotations

import io
import json
import sys

import pytest

from toft.session import TenantCommands
from toft_docs import MODULE

from .conftest import TEXT, refused


@pytest.fixture
def stdin(monkeypatch):
    """`stdin(data)`: what is piped in to the next command, byte for byte."""

    def pipe(data: bytes) -> None:
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="cp1252"))

    return pipe


def report(done) -> dict:
    code, out, err = done
    assert code == 0, err
    return json.loads(out)["report"]


def test_help_lists_the_operations(cli, capsys):
    with pytest.raises(SystemExit):
        cli("docs", "--help")
    out = capsys.readouterr().out
    for name in ("new", "add", "list", "show", "draft", "save", "versions", "diff", "delete",
                 "restore", "archive", "unarchive", "rename", "set-kind", "set-fields", "kinds",
                 "gc", "doctor", "templates", "design-list", "design-show", "design-tick",
                 "design-add-line", "design-remove-line", "design-baseline"):  # fmt: skip
        assert f"\n    {name} " in out or f"({name})\n" in out, name


def test_a_missing_title_is_asked_for_in_a_terminal(cli, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda label: "Asked for" if "title" in label else "")
    code, out, err = cli("docs", "new", tty=True)
    assert code == 0, err
    assert "title: Asked for" in out
    code, _, err = cli("docs", "new")
    assert code == 2 and "TITLE" in err  # off a terminal it says what is missing


def test_a_design_is_worked_on_from_the_command_line_with_json(cli):
    names = [one["name"] for one in report(cli("docs", "templates", "--json"))["templates"]]
    assert {"system", "data pipeline", "api", "data model", "decision record"} <= set(names)
    cli("docs", "new", "Read by SCN", "--kind", "idea")
    made = ("docs", "new", "Orders", "--template", "data pipeline", "--derived-from", "Read by SCN")
    id_ = report(cli(*made, "--json"))["id"]

    def on(name, *more):
        return cli("docs", f"design-{name}", "Orders", *more, "--json")

    assert report(on("tick", "2"))["ticked"] == 1
    assert report(on("tick", "2", "--off"))["ticked"] == 0
    assert report(on("add-line", "Ask Ana", "--topic", "Security"))["line"] == 13
    assert report(on("remove-line", "13"))["lines"] == 12
    assert report(on("baseline"))["baseline"] == 1
    assert [report(on("show"))[name] for name in ("id", "baseline")] == [id_, 1]
    assert report(cli("docs", "design-list", "--json"))["designs"][0]["title"] == "Orders"
    for name, *more in (("tick", "99"), ("remove-line", "1"), ("baseline", "7")):
        code, out, err = on(name, *more)
        [error] = json.loads(out)["errors"]
        assert code != 0 and error["code"] and error["hint"], (name, out, err)


def test_the_last_document_is_at_last_and_its_title_completes(cli):
    cli("docs", "new", "Kafka naming")
    cli("docs", "new", "Orders load", "--kind", "runbook")
    assert report(cli("docs", "show", "@last", "--json"))["title"] == "Orders load"
    cli("docs", "archive", "Kafka naming")
    assert report(cli("docs", "show", "@last", "--json"))["title"] == "Kafka naming"
    cli("docs", "new", "Kafka naming")  # the archived one is still told apart: @last is its id
    cli("docs", "delete", "@last")
    assert report(cli("docs", "show", "@last", "--json"))["status"] == "trashed"
    _, out, _ = cli("_complete", "--tenant", "acme", "docs", "show", "")
    assert {"Orders load", "@last"} <= set(out.splitlines())
    assert "Kafka naming" not in out.splitlines()
    _, out, _ = cli("_complete", "--tenant", "acme", "docs", "new", "X", "--kind", "me")
    assert "meeting notes" in out


@pytest.mark.parametrize("words", [("docs", "list"), ("artifacts", "find", "--wide")])
def test_the_mark_of_a_last_change_is_for_programs(cli, words):
    """A list on a screen says when that was, and an id beside it would tell nobody anything."""
    cli("docs", "new", "Kafka naming")
    cli(
        "artifacts", "tag", "Kafka naming", "kafka"
    )  # its making goes by its own id, which is shown
    said = report(cli(*words, "--json"))
    (line,) = said[words[0] if words[0] == "artifacts" else "documents"]
    at, _, change = line["mark"].partition(" ")
    assert at.startswith(line["updated"].replace(" ", "T")) and change
    _, out, _ = cli(*words)
    assert "updated" in out.splitlines()[0]
    assert "mark" not in out.splitlines()[0] and change not in out


def test_tab_offers_what_is_put_away_by_its_title_and_an_id_where_that_says_too_little(cli):
    def at(*words: str) -> list[str]:
        return cli("_complete", "--tenant", "acme", "docs", *words)[1].splitlines()

    def new(title: str, then: str, *level: str) -> str:
        made = report(cli("docs", "new", title, "--json", *level))["id"]
        assert cli("docs", then, made, *level)[0] == 0
        return made

    new("Mine", "delete", "--tenant", "personal")
    new("My own", "archive", "--tenant", "personal")
    for title in ("Note 01", "Smith, John"):
        new(title, "delete")
    two = [new(title, "delete") for title in ("Note 02", "note 02")]
    again = new("Note 03", "delete")
    cli("docs", "new", "NOTE 03")
    new("Note 04", "archive")
    assert at("restore", "") == [*sorted([again, *two, "Note 01", "Smith, John"]), "@last"]
    assert at("restore", "Note") == [*sorted([again, two[0]]), "Note 01"]  # of what is typed
    assert at("unarchive", "") == ["Note 04", "@last"]  # none of personal's: it is changed there
    assert at("restore", again[:-1]) == [again]
    assert cli("docs", "restore", "Note 01")[0] == 0 and cli("docs", "unarchive", "Note 04")[0] == 0
    assert at("unarchive", "") == ["@last"]
    # PowerShell has a place for what an id is of; in bash a word that it cut takes no other
    _, out, _ = cli("_complete", "--escaped", "docs", "restore", "Note")
    assert out.splitlines() == sorted([f"{again}\tNote 03", f"{two[0]}\tNote 02"])
    for line, offered in (("toft docs restore No", 2), ("toft docs restore Note\\ 0", 2)):
        _, out, _ = cli("_complete", "--bash", line, " \t\n\"'@><=;|&(:")
        assert len(out.splitlines()) == offered, line


def test_a_text_is_read_from_stdin_exactly(cli, stdin):
    data = "# Đà Nẵng \U0001f600\r\n\r\ntwo  \nno end".encode()
    stdin(data)
    id_ = report(cli("docs", "new", "Piped", "--text", "-", "--json"))["id"]
    assert report(cli("docs", "show", id_, "--json"))["text"].encode() == data
    stdin(b"\xef\xbb\xbfwith a mark\n")  # what Windows PowerShell puts before a pipe's text
    assert report(cli("docs", "save", id_, "--text", "-", "--json"))["version"] == 2
    assert report(cli("docs", "show", id_, "--json"))["text"] == "with a mark\n"
    stdin("é".encode("cp1252"))
    code, _, err = cli("docs", "save", id_, "--text", "-")
    assert code == 2 and "UTF-8" in err and "Traceback" not in err


def test_an_empty_stdin_is_an_empty_text(cli, stdin):
    stdin(b"")
    id_ = report(cli("docs", "new", "Empty", "--text", "-", "--json"))["id"]
    assert report(cli("docs", "show", id_, "--json"))["text"] == ""


def test_the_words_for_it_read_well(cli, tmp_path):
    file = tmp_path / "Reload.md"
    file.write_text(TEXT, encoding="utf-8")
    code, out, err = cli("docs", "add", str(file), "--kind", "problem", "--tags", "oracle,scn")
    assert (code, err) == (0, "") and "title: Reload" in out
    file.write_text(TEXT.replace("3 h 40", "4"), encoding="utf-8")
    code, out, _ = cli("docs", "save", "reload", "--file", str(file), "--name", "after the fix")
    assert code == 0 and "version: 2" in out
    code, out, _ = cli("docs", "diff", "reload", "--context", "0")
    assert "-The reload takes 3 h 40 min." in out and "+The reload takes 4 min." in out
    code, out, _ = cli("docs", "list")
    header, line = out.splitlines()
    assert header.split()[:3] == ["title", "kind", "state"]
    assert line.startswith("Reload") and '["oracle","scn"]' in line
    code, _, err = cli("docs", "show", "Relaod")
    assert code == 3 and "Did you mean `Reload`?" in err


def test_the_knowledge_base_is_not_offered_at_the_global_level():
    """The commands that need no tenant run at it (`toft tenant ...`): none of these does."""
    assert all(handler.needs_tenant for handler in MODULE.handlers)
    with TenantCommands() as toplevel:
        e = refused(toplevel.dispatch("docs.list"), "TENANT_REQUIRED")
    assert "Name the tenant" in e.hint
