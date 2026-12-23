"""What the docs operations start from: the documents a call reaches, and the module's config."""

from __future__ import annotations

from toft.dispatch import Handler
from toft_docs.configs import DocsConfig
from toft_docs.documents import Documents


class DocsHandler(Handler):
    module = "docs"

    @property
    def documents(self) -> Documents:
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
    safety_tier = "S1"
