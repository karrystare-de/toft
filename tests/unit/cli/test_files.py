"""A file on the command line: one `DIR/NAME` argument is split at its last `/` into `dir`
and `name`, the `json` option block is `--json-opts` (`--json` stays the global flag), and
any other param named like a global flag is refused when its module registers. A test
source, `files`, reads `FileSource` params inline and gives back what it was given."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field

import pyarrow as pa
import pytest

from toft import modules
from toft.artifacts import MODULE as ARTIFACTS
from toft.cli.main import main
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    FetchConfig,
    FetchHandler,
    FileSource,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Planner,
    Request,
)
from toft.testing import INLINE_RUNTIMES, without_runtimes

from .conftest import MANAGING

OTHERS = without_runtimes(MANAGING)  # INLINE_RUNTIMES replaces it


class Given(FetchHandler):
    """One row: the file the call named and its options, as the source got them."""

    module = "files"
    source_cls = FileSource

    @classmethod
    def plan(cls, params: FileSource, planner: Planner) -> None:
        planner.resolve_source(params)
        super().plan(params, planner)

    def batches(self, params: FileSource, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        options = params.options()
        row = {
            "scope": [params.scope],
            "dir": [params.dir],
            "name": [params.name],
            "options": [json.dumps(getattr(options, "__dict__", None), default=list)],
        }
        yield pa.RecordBatch.from_pydict(row)


FILES = ModuleSpec("files", FetchConfig, Given.verbs())


@dataclass(frozen=True, kw_only=True)
class OnServer(Params):
    profile: str = field(metadata={"positional": True})
    name: str = field(metadata={"positional": True})
    dir: str = ""


class Named(Handler):
    """The file on a server the call named."""

    name = "remote.named"
    module = "remote"
    params_cls = OnServer
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"dir": request.params.dir, "name": request.params.name})


REMOTE = ModuleSpec("remote", ModuleConfig, (Named,))


@pytest.fixture(autouse=True)
def files(demo, monkeypatch, acme, run) -> None:
    """toft's modules (artifacts too: a scope is one), the files source and an inline
    runtime, and a scope `landing`."""
    monkeypatch.setattr(modules, "MODULES", (*OTHERS, ARTIFACTS, FILES, REMOTE, INLINE_RUNTIMES))
    assert run("storage", "create", "landing")[0] == 0


def given(run, *argv: str) -> dict:
    """What the source got, from `toft files fetch-all ARGV --json`."""
    code, out, err = run("files", "fetch-all", *argv, "--json")
    assert code == 0, out + err
    (row,) = json.loads(out)["value"]
    return row


def test_one_dir_name_argument_is_split_at_its_last_slash(run):
    row = given(run, "landing", "2026/12/orders.csv")
    assert (row["scope"], row["dir"], row["name"]) == ("landing", "2026/12", "orders.csv")


def test_a_bare_name_has_no_folder(run):
    row = given(run, "landing", "orders.csv")
    assert (row["dir"], row["name"]) == ("", "orders.csv")


def test_a_pattern_is_split_too(run):
    row = given(run, "landing", "2026/orders_*.csv")
    assert (row["dir"], row["name"]) == ("2026", "orders_*.csv")


def test_a_name_given_with_dir_is_not_split(run):
    row = given(run, "landing", "orders.csv", "--dir", "2026/12")
    assert (row["dir"], row["name"]) == ("2026/12", "orders.csv")
    code, out, _ = run("files", "fetch-all", "landing", "a/b.csv", "--dir", "2026", "--json")
    error = json.loads(out)["errors"][0]
    assert code != 0 and error["code"] == "INVALID_PARAMS" and "dir=" in error["hint"]


@pytest.mark.parametrize("bad", ["2026/", "/orders.csv", "2026//"])
def test_a_dir_name_with_no_folder_or_no_name_is_invalid_args(run, bad):
    code, out, _ = run("files", "fetch-all", "landing", bad, "--json")
    error = json.loads(out)["errors"][0]
    assert code != 0 and error["code"] == "INVALID_ARGS"
    assert "2026/12/orders.csv" in error["hint"] and bad not in error["message"]


@pytest.mark.parametrize(
    ("typed", "folder", "name"),
    [
        ("out/daily/a_*.csv", "out/daily", "a_*.csv"),
        ("/srv/out/a.csv", "/srv/out", "a.csv"),
        ("/a.csv", "/", "a.csv"),  # a server has a top folder, which a scope does not name
        ("a.csv", "", "a.csv"),
    ],
)
def test_a_file_on_a_profile_s_server_is_split_the_same_way(run, typed, folder, name):
    code, out, err = run("remote", "named", "bank", typed, "--json")
    assert code == 0, out + err
    assert json.loads(out)["report"] == {"dir": folder, "name": name}


def test_a_folder_alone_is_no_file_on_a_server_either(run):
    code, out, _ = run("remote", "named", "bank", "out/", "--json")
    error = json.loads(out)["errors"][0]
    assert code != 0 and error["code"] == "INVALID_ARGS" and "file name" in error["message"]


def test_the_json_block_is_json_opts_and_json_stays_the_global_flag(run):
    row = given(run, "landing", "in/a.json", "--json-opts", '{"records": "data.items"}')
    assert json.loads(row["options"]) == {
        "records": "data.items",
        "flatten": "dotted",
        "types": {},
        "sample_rows": 10_000,
    }


def test_an_option_block_takes_json_and_a_list_for_a_tuple(run):
    row = given(run, "landing", "a.csv", "--csv", '{"delimiter": ";", "null_values": ["", "NA"]}')
    options = json.loads(row["options"])
    assert options["delimiter"] == ";" and options["null_values"] == ["", "NA"]


def test_the_help_names_the_file_params_and_json_opts(capsys):
    with pytest.raises(SystemExit) as e:
        main(["files", "fetch-all", "--help"])
    assert e.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    for word in ("SCOPE", "NAME", "DIR/NAME", "--dir", "--outside", "--csv", "--json-opts"):
        assert word in out, word
    assert 'JSON options, as JSON, e.g. {"records": "data.items"}' in out


def test_an_option_block_for_another_format_is_invalid_params(run):
    code, out, _ = run(
        "files", "fetch-all", "landing", "a.csv", "--excel", '{"sheet": "Q1"}', "--json"
    )
    error = json.loads(out)["errors"][0]
    assert code != 0 and error["code"] == "INVALID_PARAMS" and "csv={...}" in error["hint"]


# -- a param named like a global flag --------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Loud(Params):
    json: bool = field(default=False, metadata={"help": "Not an option block."})


class Shout(Handler):
    name = "loud.shout"
    module = "loud"
    params_cls = Loud
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


def test_any_other_param_named_like_a_global_flag_is_param_name_reserved(run, monkeypatch):
    loud = ModuleSpec("loud", ModuleConfig, (Shout,))
    monkeypatch.setattr(modules, "MODULES", (*OTHERS, ARTIFACTS, FILES, INLINE_RUNTIMES, loud))
    code, out, err = run("storage", "list", "--json")
    assert code != 0
    assert "PARAM_NAME_RESERVED" in out + err and "loud.shout" in out + err
