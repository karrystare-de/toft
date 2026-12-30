"""toft-mail: mailboxes on Exchange, only read. A profile's mailbox is tested (`probe`), its
messages listed, and their attachments downloaded into a scope or read as rows, through toft;
every call that connects runs as a job in a runtime."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_mail.configs import EWS, OWA, EwsConfig, MailConfig, OwaConfig
from toft_mail.handlers import HANDLERS

MODULE = ModuleSpec(
    "mail",
    MailConfig,
    HANDLERS,
    connector_configs={OWA: OwaConfig, EWS: EwsConfig},
    loads=("toft.dispatch.http.stdlib", "toft_mail.types.ews"),
)

__all__ = ["MODULE"]
