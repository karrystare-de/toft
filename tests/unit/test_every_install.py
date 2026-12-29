"""One command installs toft, and each text that says how names that one. uv removes what a command
leaves out: `uv sync --extra main` in a checkout that has everything takes JupyterLab away, and
`uv sync` alone nearly all."""

from __future__ import annotations

import re

import pytest

from toft.core.checkout import SYNC

from .test_every_command import KIT, PLANS, ROOT, files

SAID = re.compile(r"\buv sync(?: --?[a-z-]+(?: [a-z]+)?)*")
STORAGE = "src/toft/storage/README.md"
DRIFT = "src/toft/notebook/drift.py"
FIXES = "src/toft/console/screens/fixes.py"
# (file, how the sentence goes) -> why another `uv sync` is right there
RIGHT = {
    ("AGENTS.md", "from toolkit/"): "the toolkit's own project",
    ("toolkit/README.md", "uv sync --locked"): "the toolkit's own project",
    (STORAGE, "runs `uv sync` offline"): "a runtime's project",
    (STORAGE, "so `uv sync` installs `src/<package>/`"): "a project's",
    (STORAGE, "`uv sync --python VERSION"): "a project's, by toft",
    (STORAGE, "`uv sync --no-install-local`"): "a project's, by toft",
    (STORAGE, "`uv sync --frozen"): "a project's, by toft",
    (STORAGE, "use `toft storage sync`"): "a project's, which is refused",
    (STORAGE, "make or sync the project's venv"): "a project's, by toft",
    ("src/toft/storage/packages.py", "on the project's own Python"): "a project's",
    ("src/toft/storage/uv.py", "on the project's Python"): "a project's",
    ("src/toft/runtimes/README.md", "main's own `uv sync` and `uv run` fail"): "it says what fails",
    ("src/toft/notebook/README.md", "the `uv sync` command that puts main"): "it names the fix",
    # the command of what was installed, which tests/unit/notebook/test_drift.py holds
    (DRIFT, "the `uv sync` command that puts main back"): "it names the fix",
    (DRIFT, "`uv sync` also removes"): "what uv does",
    (DRIFT, "The `uv sync` command that installs"): "it names the fix",
    (FIXES, "commands of toft's checkout (`uv sync`)"): "it reads any",
    (FIXES, "the flags of `uv sync` and `uv lock`"): "it reads any",
}


def texts() -> list[str]:
    """What a person or an agent reads of toft, but its tests, the design and its plans."""
    kinds = ("*.py", "*.md", "*.vue", "*.ts", "*.bat", "*.sh")
    left = ("tests/", "docs/superpowers/", "docs/adr/", "console/tests/", PLANS)
    return [
        f
        for f in files(*kinds)
        if not f.startswith(left) and "/tests/" not in f and not KIT.match(f)
    ]


@pytest.mark.parametrize(
    "name",
    [
        "README.md",
        "AGENTS.md",
        "console/README.md",
        "console/src/App.vue",
        "src/toft/modules.py",
        "run.bat",
        "toolkit/README.md",
        STORAGE,
    ],
)
def test_the_texts_that_are_read_are_those_that_say_how_to_install(name):
    assert name in texts()


def test_each_text_that_says_how_to_install_toft_names_the_one_command():
    other, right = [], set()
    for name in texts():
        text = re.sub(r"\"\s*\n\s*f?\"", "", (ROOT / name).read_text(encoding="utf-8"))
        text = " ".join(text.split())
        for m in SAID.finditer(text):
            around = text[max(0, m.start() - 90) : m.end() + 90]
            why = {key for key in RIGHT if key[0] == name and key[1] in around}
            right |= why
            if m[0] != SYNC and not why:
                other.append(f"{name}: {around}")
    assert other == []
    assert set(RIGHT) == right, "one that is no more"
