"""`ModuleSpec.catalog`: every module names the class of the catalog it keeps, so a restore can
migrate and settle the backup's copy of each one."""

from __future__ import annotations

import re
from pathlib import Path

from toft.modules import MODULES

ROOT = Path(__file__).parents[2]
NAMED = re.compile(r'^    NAME = "([a-z]+)"$', re.MULTILINE)


def test_every_catalog_is_named_by_its_module():
    places = [*(ROOT / "src/toft").glob("*/catalog.py"), *ROOT.glob("plugins/*/src/*/catalog.py")]
    kept = {n for p in places for n in NAMED.findall(p.read_text(encoding="utf-8"))}
    named = {m.name: m.catalog.NAME for m in MODULES if m.catalog is not None}
    assert named == {name: name for name in kept}
    assert {"artifacts", "runs", "sessions", "storage", "vault", "lookups"} <= kept
