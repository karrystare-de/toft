"""Engines: the only code that imports the dataset plugin's drivers."""

from __future__ import annotations

from typing import NamedTuple

from toft.core.checkout import INSTALL

# how main and a runtime get a driver main runs as well (deltalake, duckdb: ADR 0004)
IN_MAIN_OR_A_RUNTIME = (
    f"{INSTALL}. A runtime gets it with the `dataset` feature: "
    "toft runtimes install RUNTIME dataset"
)


class Needed(NamedTuple):
    """Why a driver is needed, for NOT_INSTALLED: what cannot run without it (`cannot`) and
    how to get it (`hint`)."""

    cannot: str
    hint: str
