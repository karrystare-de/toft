"""`vault.holds_secret`: whether a text has one of the level's secrets in it. The query module asks
it before it keeps what was typed for a saved query's binds: a password that was typed as a value is
no more to be kept than one that is named so.

It says yes or no of each text and nothing else, neither which profile's it is nor where it
stands. The texts are the call's value, so no run has them. A caller that could ask of any text
would find a secret by asking often enough. So the query module alone is answered, and it asks only
of what a page of the console gave it (`query.remember`) and passes no answer on but that a value
may be secret. That prevents mistakes, not hostile code: whatever runs as the owner can read the
keyring itself.

A keyring that would not tell fails the call, and who asked keeps nothing then."""

from __future__ import annotations

from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import Scrubber
from toft.dispatch import Handler, Outcome, Request, refuse_unless_caller
from toft.vault.catalog import VaultCatalog
from toft.vault.handlers import NoParams, VaultHandler


class HoldsSecret(VaultHandler):
    """Say of each text that is the call's value whether one of the level's secrets is in it."""

    name = "vault.holds_secret"
    params_cls = NoParams
    hidden = True
    child_only = True
    reads_only = True
    recorded = False
    history_keys = ()

    def on_handle(self, request: Request) -> Outcome:
        refuse_unless_caller(
            request, self.name, ("query",), "To see the level's own logins: toft vault list."
        )
        texts = _texts(request.value)
        catalog = VaultCatalog.existing(self.tenant)
        rows = []
        if catalog is not None:
            with catalog:
                rows = [row for row in catalog.all() if row.has_secret]
        if rows and (why := self.store.unusable()) is not None:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "SECRET_STORE_UNUSABLE",
                why,
                "toft vault doctor says what to change.",
            )
        secrets = [secret for row in rows if (secret := self.read_secret(row))]
        scrubber = Scrubber(secrets)
        return Outcome(report={"holds": [scrubber.holds(text) for text in texts]})


def _texts(given: Any) -> tuple[str, ...]:
    if isinstance(given, tuple) and all(isinstance(text, str) for text in given):
        return given
    raise HandlerError(
        ErrorCategory.INTERNAL,
        "INVALID_PARAMS",
        "the call's value is not a tuple of texts",
        "This is a bug in toft: the query module gives the texts it would keep.",
    )


HANDLERS: tuple[type[Handler], ...] = (HoldsSecret,)
