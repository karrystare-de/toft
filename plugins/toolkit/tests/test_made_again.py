"""A kit's call made again (`toft runs rerun`, a preset): its params are its script's own, which
may have changed since the run, and what the script marks as data is asked for again."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from toft import modules
from toft.session import Session
from toft.testing import inline_session
from toft_toolkit.module import module_of

from .toolkit_helpers import as_json, error, make_kit, ok, put

SAMPLE = "SAMPLE-MARKER 12"
COUNTS = '''
@dataclass(frozen=True, kw_only=True)
class Params:
    """What to count."""
    file: Path = field(metadata={{"file": "input", "help": "the file"}})
    {fields}


def process(config, params):
    text = params.file.read_text(encoding="utf-8")
    return {{"letters": len(text), "given": {given}}}
'''
WORD = 'word: str = field(default="a", metadata={"help": "a word"})'
TIMES = 'times: int = field(metadata={"help": "how often"})'
CHOSEN = 'word: Literal["x", "y"] = field(default="x", metadata={"help": "one of two"})'


def test_the_sample_lines_of_a_run_are_asked_for_again():
    with inline_session() as s:
        first = ok(s.dispatch("toolkit.regextest", pattern="([0-9]+)", lines=[SAMPLE])).run_id
        missing = error(s.dispatch("runs.rerun", run_id=first), "MISSING_PARAMS")
        assert "`lines` (run history keeps only its size)" in missing.message
        assert "lines=..." in missing.hint and SAMPLE not in as_json(missing)
        again = ok(s.dispatch("runs.rerun", run_id=first, params={"lines": [SAMPLE, "x"]}))
        assert again.report["lines"] == 2 and again.report["ran"] == "toolkit.regextest"

        saved = ok(s.dispatch("runs.preset_save", name="digits", operation="toolkit.regextest",
                              params={"pattern": "[0-9]+", "lines": [SAMPLE]}))  # fmt: skip
        assert saved.report["asks_for"] == ["lines"] and SAMPLE not in as_json(saved)
        error(s.dispatch("runs.preset_run", name="digits"), "MISSING_PARAMS")
        ran = ok(s.dispatch("runs.preset_run", name="digits", params={"lines": ["a 1"]}))
        assert ran.report["preset"] == "digits"


def test_a_kits_run_is_made_again_in_a_terminal_by_its_own_flags(cli):
    assert cli("toolkit", "regextest", "[0-9]+", SAMPLE)[0] == 0
    code, out, err = cli("runs", "rerun", "@last-run", "--ignore-case")
    assert code == 2 and "`--lines`" in err and SAMPLE not in out + err
    code, out, err = cli("runs", "rerun", "@last-run", "--ignore-case", "--lines", "b 2")
    assert code == 0, err
    assert "toolkit.regextest" in out


@pytest.fixture
def opened(tmp_path, monkeypatch) -> Callable[..., Session]:
    """A session whose toolkit has the one kit `counts`, its script with these params, in a
    checkout of its own: the kit as it was, or as it is now."""

    def open_(*fields: str, given: str = "None", kit: str = "counts") -> Session:
        root = tmp_path / f"checkout{len(list(tmp_path.glob('checkout*')))}"
        root.mkdir()
        make_kit(root, kit, COUNTS.format(fields="\n    ".join(fields), given=given))
        others = tuple(m for m in modules.MODULES if m.name != "toolkit")
        monkeypatch.setattr(modules, "MODULES", (*others, module_of(root)), raising=False)
        return inline_session()

    return open_


@pytest.fixture
def first(opened) -> str:
    """The run of the kit as it was: it took a word."""
    with opened(WORD, given="params.word") as s:
        ok(s.dispatch("storage.create", scope="raw"))
        put(s, "a.txt", "abc")
        done = ok(s.dispatch("toolkit.counts", scope="raw", name="a.txt", word="b"))
        ok(s.dispatch("runs.preset_save", name="abc", operation="toolkit.counts",
                      params={"scope": "raw", "name": "a.txt", "word": "b"}))  # fmt: skip
        return done.run_id


def calls(first: str) -> list[tuple[str, dict[str, str]]]:
    return [("runs.rerun", {"run_id": first}), ("runs.preset_run", {"name": "abc"})]


def test_a_kit_that_has_not_changed_does_the_same_again(opened, first):
    with opened(WORD, given="params.word") as s:
        for operation, of in calls(first):
            report = ok(s.dispatch(operation, **of)).report
            assert (report["letters"], report["given"]) == (3, "b")


def test_a_kit_that_no_longer_takes_a_param_is_refused(opened, first):
    with opened() as s:
        for operation, of in calls(first):
            refused = error(s.dispatch(operation, **of), "PARAMS_CHANGED")
            assert "`word`" in refused.message


def test_a_kit_that_needs_a_new_param_asks_for_it(opened, first):
    with opened(TIMES, WORD, given="params.times") as s:
        for operation, of in calls(first):
            missing = error(s.dispatch(operation, **of), "MISSING_PARAMS")
            assert "`times` (the operation needs it now, and did not then)" in missing.message
            assert ok(s.dispatch(operation, **of, params={"times": 2})).report["given"] == 2


def test_a_kit_with_a_new_default_says_that_it_is_used(opened, first):
    extra = 'more: int = field(default=7, metadata={"help": "more"})'
    with opened(WORD, extra, given="params.more") as s:
        for operation, of in calls(first):
            done = ok(s.dispatch(operation, **of))
            assert done.report["given"] == 7
            assert [w.code for w in done.warnings] == ["PARAMS_ADDED"]


def test_a_kit_that_takes_other_values_refuses_the_one_of_then(opened, first):
    with opened(CHOSEN, given="params.word") as s:
        for operation, of in calls(first):
            assert "`word`" in error(s.dispatch(operation, **of), "INVALID_PARAMS").message
            assert ok(s.dispatch(operation, **of, params={"word": "y"})).report["given"] == "y"


def test_a_kit_that_is_gone_is_refused_with_its_name(opened, first):
    with opened(kit="count") as s:
        for operation, of in calls(first):
            gone = error(s.dispatch(operation, **of), "UNKNOWN_OPERATION")
            assert "toolkit.counts" in gone.message and "toolkit.count" in gone.hint


def test_a_kit_toft_cannot_run_any_more_says_so(opened, first, tmp_path):
    with opened(WORD) as s:
        script = max(tmp_path.glob("checkout*")) / "toolkit/utils/counts/counts.py"
        script.write_text("import nothing_of_this_name\n" + script.read_text("utf-8"), "utf-8")
        for operation, of in calls(first):
            res = s.dispatch(operation, **of)
            assert res.errors[0].code.startswith("KIT_") and res.errors[0].hint
        shown = s.dispatch("runs.preset_show", name="abc")
        assert shown.report["params"]["word"] == "b"
        assert shown.warnings[0].code.startswith("KIT_")
        assert s.dispatch("runs.presets").report["presets"][0]["operation"] == "toolkit.counts"
