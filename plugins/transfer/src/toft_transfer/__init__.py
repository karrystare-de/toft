"""toft-transfer: files on SFTP servers. A profile's server is tested (`probe`), its folders
listed, and its files downloaded into a scope or read as rows, through toft; every call that
connects runs as a job in a runtime."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_transfer.configs import SFTP, SftpConfig, TransferConfig
from toft_transfer.handlers import HANDLERS

MODULE = ModuleSpec(
    "transfer",
    TransferConfig,
    HANDLERS,
    connector_configs={SFTP: SftpConfig},
    loads=("toft_transfer.types.sftp",),
)

__all__ = ["MODULE"]
