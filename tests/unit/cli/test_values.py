"""Several values from the CLI: a tuple or list param takes positional words, a repeated flag
or one JSON list; a mapping param with text keys takes repeated KEY=VALUE flags or one JSON
object."""

from __future__ import annotations

import json

import pytest

from toft.cli import main


def report(run, *argv: str) -> dict:
    code, out, err = run(*argv, "--json")
    assert code == 0, out + err
    return json.loads(out)["report"]


def test_a_list_param_takes_positional_words_and_a_repeated_flag(acme, run):
    got = report(
        run,
        "demo", "install", "default", "db[oracle]", "dataset",
        "--kit", "fixedwidth", "--kit", "activemq", "--package", "requests",
    )  # fmt: skip
    assert got == {
        "features": ["db[oracle]", "dataset"],
        "kit": ["fixedwidth", "activemq"],  # none dropped
        "package": ["requests"],
    }
    assert report(run, "demo", "install", "dev", "--kit", "a")["features"] == []


def test_a_json_list_still_gives_several_values(acme, run):
    got = report(run, "demo", "install", "dev", '["db", "dataset"]', "--kit", '["a", "b"]')
    assert got["features"] == ["db", "dataset"] and got["kit"] == ["a", "b"]


def test_a_mapping_param_takes_repeated_key_value_flags_or_one_json_object(acme, run):
    got = report(run, "demo", "set", "--settings", "host=db1", "--settings", "port=1521")
    assert got["settings"] == {"host": "db1", "port": 1521}
    words = ["--settings", "v=3.10", "--settings", "z=01", "--settings", "t=True"]
    assert report(run, "demo", "set", *words)["settings"] == {"v": "3.10", "z": "01", "t": "True"}
    words = ["--settings", "ok=true", "--settings", "f=2.5"]
    assert report(run, "demo", "set", *words)["settings"] == {"ok": True, "f": 2.5}
    assert report(run, "demo", "set", "--settings", '{"host": "db2"}')["settings"] == {
        "host": "db2"
    }
    assert report(run, "demo", "set")["settings"] == {}


def test_a_word_that_is_no_key_value_is_refused_naming_both_forms(acme, run):
    code, _, err = run("demo", "set", "--settings", "host")
    assert code == 2 and "--settings KEY=VALUE" in err and "--settings '{" in err


def test_help_says_how_several_values_are_given(capsys):
    with pytest.raises(SystemExit):
        main(["demo", "install", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "[FEATURES ...]" in out and "--kit KIT" in out
    assert "(several: one word each)" in out and "(several: repeat the flag)" in out
    assert "(default: ())" not in out
    with pytest.raises(SystemExit):
        main(["demo", "set", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert (
        "--settings KEY=VALUE" in out and "(KEY=VALUE, repeat the flag; or one JSON object)" in out
    )
