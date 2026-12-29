"""What the root README shows runs as it stands there, in its order and on a new home: its commands,
its Python and what they print. What needs the network (git, winget and uv's sync) is not run: the
sync is the one that `run.bat` and `run.sh` name."""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

import pytest

from toft.cli import main
from toft.cli.commands import TOP_COMMANDS
from toft.core.tenant import toft_home
from toft.testing import inline_commands, inline_session, run_cli
from toft.vault.configs import VaultConfig

ROOT = Path(__file__).parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
BLOCKS = re.findall(r"(?s)```(\w+)\n(.*?)```", README)
TREE = "TOFT_HOME/\n"  # how the drawing of the home begins
NEW_TENANT = 5  # what `toft doctor` ends with: there is no backup yet
SERVES = {"toft console"}  # it goes on until it is stopped: that it is a command is looked at alone


def test_the_readme_is_one_page_to_begin_with():
    assert len(README.splitlines()) < 250


def test_what_the_readme_shows_runs_and_prints_what_it_says(monkeypatch, capsys):
    store = inline_commands(monkeypatch)
    vault = VaultConfig(secret_store=store)
    monkeypatch.setattr(  # `toft.init` opens one whose runtime calls run here
        sys.modules["toft.session"],
        "Session",
        lambda tenant, *_, **__: inline_session(tenant, vault=vault),
    )
    names: dict[str, object] = {}
    printed, ran = "", list[str]()
    for language, block in BLOCKS:
        if language == "python":
            exec(compile(block, "README.md", "exec"), names)
            printed = capsys.readouterr().out
        elif language == "text" and not block.startswith(TREE):
            assert printed == block
        elif language in ("sh", "powershell"):
            for line in (one for one in block.splitlines() if one.startswith("toft ")):
                ran.append(line)
                if line in SERVES:
                    assert line.split()[1] in {c.name for c in TOP_COMMANDS}
                    continue
                if line.endswith(" --help"):
                    with pytest.raises(SystemExit, match="^0$"):
                        main(shlex.split(line)[1:])
                    assert capsys.readouterr().out.startswith("usage: toft db")
                    continue
                code, printed, said = run_cli(shlex.split(line)[1:], capsys, monkeypatch)
                assert code == (NEW_TENANT if line == "toft doctor" else 0), (line, said)
                if line == "toft doctor":
                    assert "acme has no backup" in printed and "1 with findings" in printed
    assert {"toft doctor", "toft pipeline run totals", *SERVES} < set(ran)
    for kept in ("storage list", "pipeline list", "vault list"):  # the example is cleared away
        code, printed, _ = run_cli(kept.split(), capsys, monkeypatch)
        assert code == 0 and not re.search(r"\b(sales|totals|shop)\b", printed)
    assert drawn() - {"console.json"} <= {p.name for p in toft_home().rglob("*")}


def drawn() -> set[str]:
    """What the README's drawing of the home has in it, by name."""
    (tree,) = [block for _, block in BLOCKS if block.startswith(TREE)]
    return {line.split()[0].rstrip("/").rpartition("/")[2] for line in tree.splitlines()[1:]}


def test_the_readme_installs_as_toft_s_starters_say():
    (sync,) = re.findall(r"(?m)^uv sync .*$", README)
    for starter in ("run.bat", "run.sh"):
        assert sync in (ROOT / starter).read_text(encoding="utf-8")
