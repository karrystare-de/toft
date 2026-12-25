"""Screen 27, Runtimes (ticket 50): the level's runtimes with what the doctor finds and how to fix
it, what they and the package store take, which is counted beside the page, and one runtime."""

from __future__ import annotations

from typing import Any

from toft.contracts import Issue, Status

from .conftest import result, until

SIZED = {"bytes": 40, "unread": 0}
ACME = "/api/levels/acme/"
LARGE = 2 * 1024**3


def runtime(name: str, status: str = "ready", **more: Any) -> dict[str, Any]:
    return {"name": name, "scope": f"runtimes/{name}", "status": status, "findings": []} | more


STALE = {
    "runtime": "dev",
    "code": "RUNTIME_STALE",
    "why": "it no longer matches the checkout",
    "fix": "Rebuild it: toft runtimes reset dev",
}


def overview(*runtimes: dict[str, Any]) -> dict[str, Any]:
    return {"runtimes.overview": {"runtimes": list(runtimes), "store_large_at": LARGE}}


def test_the_list_has_each_finding_with_a_fix_that_runs_here(start):
    up = start(overview(runtime("default"), runtime("dev", findings=[STALE])))
    got = up.browser.get(f"{ACME}runtimes").json()
    assert got["store_large_at"] == LARGE
    default, dev = got["runtimes"]
    assert default["findings"] == []
    (finding,) = dev["findings"]
    assert (finding["code"], finding["message"]) == (STALE["code"], STALE["why"])
    (fix,) = finding["fixes"]
    assert (fix["operation"], fix["values"]) == ("runtimes.reset", {"name": "dev"})
    assert fix["command"] == "toft --tenant acme runtimes reset dev"
    assert [(how, op) for how, op, _ in up.calls] == [("read", "runtimes.overview")]


def test_sizes_are_counted_beside_the_page(start):
    kinds = {
        "runtime": [{"id": "S1", "name": "runtimes/dev", "kind": "runtime"}],
        "store": [{"id": "S2", "name": "runtimes/store", "kind": "store"}],
    }

    def listed(session: Any, kind: str | None = None, **_: Any) -> dict[str, Any]:
        return {"scopes": kinds.get(kind or "", [])}

    up = start({"storage.list": listed, "storage.show": SIZED})

    def counted() -> dict[str, Any] | None:
        got = up.browser.get(f"{ACME}runtimes/sizes").json()
        return got if got["left"] == 0 else None

    got = until(counted)
    assert set(got["runtimes"]) == {"runtimes/dev"} and got["runtimes"]["runtimes/dev"]["bytes"]
    assert got["store"]["bytes"] and got["store"]["scope"] == "runtimes/store"


def test_a_level_without_a_store_says_so(start):
    got = start({"storage.list": {"scopes": []}}).browser.get(f"{ACME}runtimes/sizes").json()
    assert got == {"runtimes": {}, "store": None, "left": 0, "warnings": []}


def test_global_gets_how_many_there_are_and_what_they_take_and_no_name(start):
    def listed(session: Any, kind: str | None = None, **_: Any) -> dict[str, Any]:
        rows = {"runtime": [("S1", "runtimes/default"), ("S2", "runtimes/dev")]}
        store = [("S3", "runtimes/store")]
        return {"scopes": [{"id": i, "name": n} for i, n in rows.get(kind or "", store)]}

    (known,) = overview(runtime("default"), runtime("dev", findings=[STALE])).values()
    told = result("runtimes.overview", known, status=Status.SUCCESS,
                  warnings=(Issue("RUNTIME_BROKEN", "dev has no folder", "Reset it"),))  # fmt: skip
    up = start({"storage.list": listed, "storage.show": SIZED, "runtimes.overview": told})

    def counted() -> Any:
        reply = up.browser.get(f"{ACME}runtimes/count")
        return reply if reply.json()["left"] == 0 else None

    reply = until(counted)
    assert reply.json() == {"runtimes": 2, "found": 1, "bytes": 120, "left": 0, "warnings": []}
    assert "dev" not in reply.text


def test_a_runtimes_page_is_what_show_says_and_what_the_doctor_finds(start):
    shown = {"name": "dev", "scope": "runtimes/dev", "definition": "x = 1", "installed": []}
    up = start({"runtimes.show": shown, **overview(runtime("dev", findings=[STALE]))})
    got = up.browser.get(f"{ACME}runtimes/runtime/dev").json()
    assert got["definition"] == "x = 1" and got["findings"][0]["code"] == "RUNTIME_STALE"
    asked = {op: params for _, op, params in up.calls}
    assert asked["runtimes.overview"] == {"name": "dev"} == asked["runtimes.show"]
    stale = Issue("RUNTIME_STALE", "runtime dev does not match the checkout", "Rebuild it")
    other = Issue("LOCK_UNREADABLE", "its uv.lock is no TOML", "Rebuild it")
    said = result("runtimes.show", shown, status=Status.SUCCESS, warnings=(stale, other))
    up = start({"runtimes.show": said, **overview(runtime("dev", findings=[STALE]))})
    got = up.browser.get(f"{ACME}runtimes/runtime/dev").json()
    assert [w["code"] for w in got["warnings"]] == ["LOCK_UNREADABLE"]  # what is no finding
    assert {how for how, _, _ in up.calls} == {"read"}
