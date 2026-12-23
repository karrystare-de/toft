"""What the docs operations start from: the documents a call reaches, the module's config, and
what follows a change of documents."""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import replace
from functools import cached_property

from toft.dispatch import Handler, Outcome, Request
from toft_docs.configs import DocsConfig
from toft_docs.documents import Documents
from toft_docs.linking import after


class DocsHandler(Handler):
    module = "docs"

    @cached_property
    def documents(self) -> Documents:
        """One for the call: it notes what its changes leave to be done."""
        return Documents(self.context)

    @property
    def settings(self) -> DocsConfig:
        config = self.context.config
        assert isinstance(config, DocsConfig)  # the spec's config_cls
        return config


class DocsRead(DocsHandler):
    """Base of what only reads: it makes no catalog, and is never recorded."""

    safety_tier = "S0"
    reads_only = True
    recorded = False


class DocsChange(DocsHandler):
    """Base of what changes documents. An operation implements `change`; what follows from the
    versions it kept and the titles it gave or took, the links of the texts, is done here as it
    ends, also when it fails halfway or is stopped."""

    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        try:
            done = self.change(request)
        except (Exception, KeyboardInterrupt):
            after(self.documents)  # the call says why it failed, and nothing else
            raise
        return replace(done, warnings=(*done.warnings, *after(self.documents)))

    @abstractmethod
    def change(self, request: Request) -> Outcome:
        """What `on_handle` is of any other operation."""
