"""The runtimes module: the managed places jobs run in, kept in a catalog and made through
storage's runtime operations, and the executor that runs every runtime call in one of them
(see README.md)."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft.runtimes import doctor, explain, handlers, jobs, maintenance, prepare, whereabouts
from toft.runtimes.catalog import RuntimeCatalog
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.executor import RuntimeExecutor
from toft.runtimes.names import ARTIFACT_TYPE, MODULE_NAME
from toft.runtimes.tally import TALLIED, TallyRuntimes

# runtime names come from the artifacts (a runtime is an artifact of type `runtime`), so a Tab
# press never walks the runtimes' folders; features, plugins and kits from the checkout's
# catalog (a plugin's tests can run in a runtime that installed an internal one)
NAMES = {
    "runtime": NameSource(
        "artifacts.find", key="artifacts", params={"type": ARTIFACT_TYPE, "limit": 10_000}
    ),
    "feature": NameSource(
        "runtimes.plugins", key="features", field="feature", params={"kind": "plugin"}
    ),
    "plugin": NameSource(
        "runtimes.plugins",
        key="features",
        field="name",
        params={"kind": "plugin", "internal": True},
    ),
    "kit": NameSource("runtimes.plugins", key="features", field="name", params={"kind": "kit"}),
}

MODULE = ModuleSpec(
    MODULE_NAME,
    RuntimesConfig,
    (
        *handlers.HANDLERS,
        *jobs.HANDLERS,
        *maintenance.HANDLERS,
        *doctor.HANDLERS,
        *explain.HANDLERS,
        *prepare.HANDLERS,
        *whereabouts.HANDLERS,
        TallyRuntimes,
    ),
    artifact_types=(ARTIFACT_TYPE,),
    whereabouts={ARTIFACT_TYPE: whereabouts.WhereIs.name},
    catalog=RuntimeCatalog,
    tally=TALLIED,
    names=NAMES,
    executor=RuntimeExecutor,
)

__all__ = ["MODULE"]
