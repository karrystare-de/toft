"""Engines: the only code that imports the dataset plugin's drivers."""

from __future__ import annotations

from typing import NamedTuple

# how main and a runtime get a driver main runs as well (deltalake, duckdb: ADR 0004)
IN_MAIN_OR_A_RUNTIME = (
    "Main gets it with the `main` extra: uv sync --extra main (in a checkout: "
    "uv sync --all-packages --all-extras); a runtime with the `dataset` feature "
    "(toft runtimes install RUNTIME dataset)."
)


class Needed(NamedTuple):
    """Why a driver is needed, for NOT_INSTALLED: what cannot run without it (`cannot`) and
    how to get it (`hint`)."""

    cannot: str
    hint: str
