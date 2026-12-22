"""What the README shows runs as it is written."""

from __future__ import annotations

import re
from pathlib import Path

import toft
from toft.testing import python_examples
from toft_mail.configs import MailConfig

from .world import File, Mail

README = Path(__file__).parents[1] / "README.md"


def test_the_python_in_the_readme_runs(s, server, ann, raw):
    server.world.add(Mail("Your invoice", [File("invoice.pdf"), File("terms.txt")]))
    download, init = python_examples(README)
    assert eval(download, {"s": s}).matched == 1
    with eval(init, {"toft": toft, "MailConfig": MailConfig}) as session:
        assert "mail" in session.groups


def test_the_profiles_in_the_readme_are_added_as_typed(cli):
    text = README.read_text(encoding="utf-8")
    typed = re.findall(r"^  toft (vault add .*?)--secret -$", text, re.M | re.S)
    assert len(typed) == 2
    for command in typed:
        words = command.replace("\\\n", " ").replace("'", "").split()
        code, out, err = cli(*words, "--secret", "x")
        assert code == 0, out + err


def test_the_hints_name_a_section_the_readme_has():
    from toft_mail.errors import sign_in_required

    hint = sign_in_required("me").hint
    assert "`Sign in once`" in hint and "**Sign in once**" in README.read_text(encoding="utf-8")
