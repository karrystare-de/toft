"""What JupyterLab itself makes of the way `notebook.start` runs it (`settings_probe.py`,
offline, listening nowhere): Jupyter's config from anywhere but toft (the user's folder,
%PROGRAMDATA%, the virtual environment, the variables pointing at more) is not read, and
even where it is read, the settings that guard the server hold, because toft pins them on
the command line, which wins over every file. The start itself is the stand-in's
(conftest.py); that the real server's terminal is refused is tested end to end."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from toft.core import jupyter
from toft.core.tenant import TenantContext
from toft.notebook import handlers

from .conftest import ok

PROBE = Path(__file__).with_name("settings_probe.py")
HOSTILE = {
    "ServerApp": {
        "ip": "0.0.0.0",
        "allow_remote_access": True,
        "local_hostnames": ["evil.example"],
        "allow_origin": "*",
        "allow_origin_pat": ".*",
        "disable_check_xsrf": True,
        "allow_root": True,
        "terminals_enabled": True,
        "open_browser": True,
        "root_dir": str(Path.home().anchor or "/"),
        "max_body_size": 12345,  # guards nothing: shows the file was read
        "jpserver_extensions": {"jupyter_server_terminals": True},
        "identity_provider_class": "jupyter_server.auth.identity.IdentityProvider",
        "authorizer_class": "jupyter_server.auth.authorizer.Authorizer",
        "contents_manager_class": "jupyter_server.services.contents.manager.ContentsManager",
    },
    "IdentityProvider": {"token": ""},
    "PasswordIdentityProvider": {"hashed_password": "argon2:x", "allow_password_change": True},
    "LabApp": {"extension_manager": "pypi"},
    "AsyncMappingKernelManager": {
        "kernel_manager_class": "jupyter_client.ioloop.AsyncIOLoopKernelManager"
    },
}
NAMES = ("jupyter_config.json", "jupyter_server_config.json", "jupyter_lab_config.json")
POINTERS = ("JUPYTER_CONFIG_DIR", "JUPYTER_CONFIG_PATH", "JUPYTER_USE_PROGRAMDATA")


def plant(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        (folder / name).write_text(json.dumps(HOSTILE), encoding="utf-8")
    return folder


@pytest.fixture
def hostile(tmp_path, monkeypatch) -> Path:
    """Hostile Jupyter config in each folder Jupyter reads config from, and the variables
    that point it at more; the folder that stands for the virtual environment's."""
    user = tmp_path / "user"
    plant(user / ".jupyter")
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))
    plant(tmp_path / "programdata/jupyter")
    monkeypatch.setenv("JUPYTER_USE_PROGRAMDATA", "1")
    monkeypatch.setenv("JUPYTER_CONFIG_DIR", str(plant(tmp_path / "config_dir")))
    monkeypatch.setenv("JUPYTER_CONFIG_PATH", str(plant(tmp_path / "config_path")))
    monkeypatch.setenv("JUPYTER_PREFER_ENV_PATH", "1")
    return plant(tmp_path / "venv")


def probes(start: dict, venv: Path, *envs: dict[str, str]) -> list[dict]:
    """What the server makes of `start`'s command line, run with each of `envs`, side by
    side: each probe takes seconds, as it imports JupyterLab."""
    argv = [sys.executable, "-I", str(PROBE), str(venv), *start["argv"][3:]]
    running = [
        subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=start["cwd"],
        )
        for env in envs
    ]
    found = []
    for process in running:
        out, err = process.communicate(timeout=180)
        assert process.returncode == 0, err[-3000:]
        found.append(json.loads(out.strip().splitlines()[-1]))
    return found


GUARDED = {
    "ip": "127.0.0.1",
    "allow_remote_access": False,
    "local_hostnames": ["localhost"],
    "allow_origin": "",
    "allow_origin_pat": "",
    "disable_check_xsrf": False,
    "allow_root": False,
    "terminals_enabled": False,
    "open_browser": False,
    "identity_provider_class": "jupyter_server.auth.identity.PasswordIdentityProvider",
    "authorizer_class": "jupyter_server.auth.authorizer.AllowAllAuthorizer",
    "contents_manager_class": "toft.notebook.types.jupyterlab.contents.InsideContentsManager",
    "kernel_manager_class": "toft.notebook.types.jupyterlab.kernels.JobsGoOnKernelManager",
    "hashed_password": "",
    "allow_password_change": False,
    "extension_manager": "readonly",
    # JupyterLab, its code intelligence and the classic notebook's routes: no terminal, and
    # nothing else found in any config
    "extensions": ["jupyter_lsp", "jupyterlab", "notebook_shim"],
}


def assert_guarded(server: dict, start: dict, scope: Path) -> None:
    assert {name: server[name] for name in GUARDED} == GUARDED
    token = start["config"]["IdentityProvider"]["token"]
    assert server["token_sha256"] == hashlib.sha256(token.encode()).hexdigest()
    assert Path(server["root_dir"]) == scope


def test_jupyter_s_own_config_can_t_weaken_the_server(d, lab, scope, hostile, tmp_path):
    """No Jupyter config but toft's is read. Even as if Jupyter ignored
    `JUPYTER_NO_CONFIG` and kept the variables toft drops, so that it reads the hostile
    files, the settings that guard the server hold."""
    ok(d.dispatch("notebook.start"))
    (start,) = lab.starts
    env = start["env"]
    runtime = Path(env["JUPYTER_RUNTIME_DIR"])
    assert runtime == (Path(os.environ["TOFT_HOME"]) / "tenants/acme/temp/notebook").resolve()
    assert env["JUPYTER_CONFIG_DIR"] == str(runtime / "config")
    assert env["JUPYTER_CONFIG_PATH"] == "" and env["JUPYTER_NO_CONFIG"] == "1"
    assert "JUPYTER_USE_PROGRAMDATA" not in env and env["JUPYTER_PREFER_ENV_PATH"] == "0"
    reading = {k: v for k, v in env.items() if k != "JUPYTER_NO_CONFIG"}
    reading |= {name: os.environ[name] for name in (*POINTERS, "JUPYTER_PREFER_ENV_PATH")}
    clean, read = probes(start, hostile, env, reading)

    (config_word,) = [w for w in start["argv"] if w.startswith("--config=")]
    assert clean["loaded"] == [config_word.removeprefix("--config=")]
    planted = [str(tmp_path / name) for name in ("user", "programdata", "config_", "venv")]
    assert not [p for p in clean["config_paths"] if any(p.startswith(x) for x in planted)]
    assert clean["max_body_size"] != 12345
    assert_guarded(clean, start, scope)

    assert read["max_body_size"] == 12345  # the hostile files were read
    assert len(read["loaded"]) > 2
    assert_guarded(read, start, scope)


def test_the_terminal_switch_on_adds_the_terminal_and_nothing_else(home, lab, scope, hostile):
    """No notebook command turns it on; a module that runs its servers through
    `toft.core.jupyter` can."""
    scope.mkdir(parents=True)
    tenant = TenantContext.at(home, "acme", "dev")
    jupyter.Servers(tenant, handlers.names("acme"), lab).start(
        scope, port=None, foreground=False, terminal=True
    )
    (start,) = lab.starts
    (server,) = probes(start, hostile, start["env"])
    assert server["terminals_enabled"] is True
    assert server["extensions"] == [
        "jupyter_lsp",
        "jupyter_server_terminals",
        "jupyterlab",
        "notebook_shim",
    ]
    assert server["ip"] == "127.0.0.1" and server["allow_origin"] == ""
