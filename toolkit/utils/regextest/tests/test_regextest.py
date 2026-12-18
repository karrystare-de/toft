from __future__ import annotations

import io

import pytest

from tool_harness import load_util, run_util

rt = load_util("regextest")


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(rt, "DEFAULT_ENV", tmp_path / "none")


def test_groups_named_and_numbered(capsys):
    code, data, _ = run_util(rt, [r"(?<year>\d{4})-(\d{2})", "order 2026-12 shipped", "none"],
                             {}, capsys)  # fmt: skip
    assert code == 0, data["error"]
    first, second = data["result"]["results"]
    match = first["matches"][0]
    assert match["match"] == "2026-12" and match["span"] == [6, 13]
    assert match["groups"] == ["2026", "12"] and match["named"] == {"year": "2026"}
    assert second["matches"] == [] and data["result"]["matched"] == 1
    assert any("(?P<name>" in w for w in data["warnings"])


def test_all_sub_and_flags(capsys):
    code, data, _ = run_util(rt, ["a+", "AaA baa", "--all", "-i", "--sub", "_"], {}, capsys)
    entry = data["result"]["results"][0]
    assert [m["match"] for m in entry["matches"]] == ["AaA", "aa"]
    assert entry["replaced"] == "_ b_"


def test_matching_only_and_file(tmp_path, capsys):
    path = tmp_path / "log.txt"
    path.write_text("INFO ok\nERROR E42 boom\nERROR E7 bang\n", encoding="utf-8")
    code, data, _ = run_util(rt, [r"ERROR (?P<code>E\d+)", "--file", str(path), "--matching"],
                             {}, capsys)  # fmt: skip
    assert [r["line"] for r in data["result"]["results"]] == [2, 3]


def test_expect_fails_without_match(capsys):
    code, data, _ = run_util(rt, ["xyz", "abc", "--expect"], {}, capsys)
    assert code == 1 and data["error"]["code"] == "NO_MATCH"


def test_foreign_syntax_warned(capsys):
    code, data, _ = run_util(rt, [r"[[:digit:]]+\h", "1 2"], {}, capsys)
    assert any("POSIX" in w for w in data["warnings"]) and any("\\h" in w for w in data["warnings"])


def test_bad_pattern(capsys):
    code, data, _ = run_util(rt, ["(unclosed", "x"], {}, capsys)
    assert (
        code == 2
        and data["error"]["code"] == "BAD_PATTERN"
        and "position" in data["error"]["message"]
    )


@pytest.mark.parametrize("argv", [[], ["a+"]])
def test_no_pattern_or_no_lines_exits_2(argv, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    code, data, _ = run_util(rt, argv, {}, capsys)
    assert code == 2 and data["error"]["code"] == "BAD_INPUT"


def test_process_called_directly(tmp_path, capsys):
    """The importable interface: the sample lines come as Params, never from stdin, and
    nothing is printed."""
    found = rt.process(rt.Config(), rt.Params(pattern=r"(\d+)", lines=("a 42", "b"), sub="#"))
    assert found["matched"] == 1 and found["results"][0]["replaced"] == "a #"
    with pytest.raises(rt.UtilError) as failed:
        rt.process(rt.Config(), rt.Params(pattern="x"))
    assert failed.value.code == "BAD_INPUT"
    with pytest.raises(rt.UtilError) as failed:
        rt.process(rt.Config(), rt.Params(pattern="x", lines=("y",), expect=True))
    assert failed.value.code == "NO_MATCH" and failed.value.result["lines"] == 1
    assert capsys.readouterr() == ("", "")


# What main printed for the same runs (the review's comparison cases): the kit interface keeps it.
def test_empty_piped_text_is_zero_lines(monkeypatch, capsys):
    monkeypatch.setattr(rt.sys, "stdin", io.StringIO(""))
    assert rt.main([r"\d+"], {}) == 0
    assert capsys.readouterr().out == "0 of 0 lines matched.\n"
    monkeypatch.setattr(rt.sys, "stdin", io.StringIO(""))
    code, data, _ = run_util(rt, [r"\d+"], {}, capsys)
    assert (code, data["result"]["lines"], data["result"]["results"]) == (0, 0, [])


def test_python_warnings_about_the_pattern_are_warnings_of_the_result(capsys):
    found = rt.process(rt.Config(), rt.Params(pattern="[[a]", lines=("a",)))
    assert any("Possible nested set" in w for w in found["warnings"])
    assert capsys.readouterr() == ("", "")


def test_lines_print_as_each_is_tried(capsys):
    said = []
    rt.process(rt.Config(), rt.Params(pattern="b", lines=("a", "b")), progress=said.append)
    assert said == ["✗ 1: a", "✓ 2: b", "    match 0-1: 'b'", "1 of 2 lines matched."]
