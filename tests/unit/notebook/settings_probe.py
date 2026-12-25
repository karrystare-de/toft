"""Offline: what JupyterLab's server makes of a start's command line, as `python -m
jupyterlab` reads it, listening nowhere: the command line (argv[2:]) on a ServerApp started
with JupyterLab's extension, the server extensions it then finds in config, then JupyterLab's
own config files pushed into it, as a server extension's are. argv[1] is a
folder put first on the virtual environment's config path, where an installed package's
config lives. Prints, as JSON, the settings that guard the server and the config files read;
the token only as its SHA-256."""

from __future__ import annotations

import hashlib
import json
import sys

from jupyter_core import paths

paths.ENV_CONFIG_PATH.insert(0, sys.argv[1])

from jupyter_core.application import JupyterApp  # noqa: E402
from jupyter_server.serverapp import ServerApp  # noqa: E402
from jupyter_server.services.kernels.kernelmanager import AsyncMappingKernelManager  # noqa: E402
from jupyterlab.labapp import LabApp  # noqa: E402

GUARDS = (
    "ip",
    "allow_remote_access",
    "local_hostnames",
    "allow_origin",
    "allow_origin_pat",
    "disable_check_xsrf",
    "allow_root",
    "terminals_enabled",
    "open_browser",
    "root_dir",
    "max_body_size",
)
CLASSES = ("identity_provider_class", "authorizer_class", "contents_manager_class")

server = ServerApp(jpserver_extensions={"jupyterlab": True})  # as LabApp starts it
JupyterApp.initialize(server, sys.argv[2:])
server.find_server_extensions()
lab = LabApp()
lab.serverapp = server
lab.load_config_file()
lab.update_config(server.config)
lab.parse_command_line(server.extra_args)
server.update_config(lab.config)

settings = {name: getattr(server, name) for name in GUARDS}
for name in CLASSES:
    cls = getattr(server, name)
    settings[name] = f"{cls.__module__}.{cls.__qualname__}"
kernels = AsyncMappingKernelManager(config=server.config)  # what a server without a gateway has
settings["kernel_manager_class"] = kernels.kernel_manager_class
identity = server.identity_provider_class(config=server.config)  # the config, parsed
token = identity.token
settings |= {
    "hashed_password": getattr(identity, "hashed_password", None),
    "allow_password_change": getattr(identity, "allow_password_change", None),
    "extension_manager": lab.extension_manager,
    "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
    "extensions": sorted(name for name, on in server.jpserver_extensions.items() if on),
    "config_paths": server.config_file_paths,
    "loaded": [*server.loaded_config_files, *lab.loaded_config_files],
}
print(json.dumps(settings))
