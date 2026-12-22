"""What the README shows runs as it is written."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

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


def test_no_command_in_the_readmes_ends_in_a_backslash():
    """PowerShell takes none for a line that goes on."""
    for readme in (README, README.parents[1] / "httpapi" / "README.md"):
        assert "\\\n" not in readme.read_text(encoding="utf-8"), readme


# -- the sign-in script ---------------------------------------------------------------------------


SHELLS = [
    pytest.param(name, marks=pytest.mark.skipif(shutil.which(name) is None, reason=f"no {name}"))
    for name in ("pwsh", "powershell")
]


@pytest.fixture
def sign_in(tmp_path) -> Iterator[Callable[..., tuple[str, str, list[str]]]]:
    """`sign_in(shell, *errors)` pastes the README's script into `shell`, whole. The server it
    asks answers with `errors` before it gives a token. Returns what the shell printed, what
    `toft` was given, and the addresses asked."""
    asked: list[str] = []
    errors: list[str] = []

    class Entra(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            asked.append(self.path)
            if self.path.endswith("devicecode"):
                self._say(200, {"device_code": "D-1", "message": "Type ABC", "interval": 0})
            elif errors:
                self._say(400, {"error": errors.pop(0), "error_description": "said-by-entra"})
            else:
                self._say(200, {"access_token": "A-1", "refresh_token": "R-1"})

        def _say(self, status: int, document: dict[str, Any]) -> None:
            body = json.dumps(document).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Entra)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (script,) = re.findall(r"```powershell\n( +& \{\n.*?)```", README.read_text("utf-8"), re.S)
    here = script.replace(
        "https://login.microsoftonline.com", f"http://127.0.0.1:{server.server_port}"
    )
    assert here != script
    given = tmp_path / "given.txt"
    toft = f"function toft {{ @($input) + $args | Set-Content '{given}' }}\n"

    def run(shell: str, *first: str) -> tuple[str, str, list[str]]:
        errors[:] = first
        command = [shell, "-NoProfile", "-Command", "-"]
        done = subprocess.run(
            command, input=f"{toft}{here}\n\n", capture_output=True, text=True, timeout=60
        )
        said = given.read_text(encoding="utf-8-sig").splitlines() if given.exists() else []
        return done.stdout + done.stderr, " ".join(said), asked

    yield run
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("shell", SHELLS)
def test_the_sign_in_script_pasted_whole_waits_for_the_person(sign_in, shell):
    printed, given, asked = sign_in(shell, "authorization_pending", "slow_down")
    assert "Type ABC" in printed and "R-1" not in printed
    assert given == "R-1 vault edit ann --secret -"
    assert [a.rpartition("/")[2] for a in asked] == ["devicecode", *["token"] * 3]


@pytest.mark.parametrize("shell", SHELLS)
def test_a_sign_in_that_is_refused_changes_no_profile(sign_in, shell):
    printed, given, asked = sign_in(shell, "authorization_declined")
    assert given == "" and "authorization_declined" in printed and len(asked) == 2
