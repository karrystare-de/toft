"""Saved views, pins and recent artifacts, kept per level (ticket 13, criterion 6)."""

from __future__ import annotations

from toft.session import Session

from .conftest import err, ok, reg


def views(s, **kw) -> dict:
    return ok(s.dispatch("artifacts.views", **kw))


def test_a_view_is_saved_listed_and_deleted(s):
    assert views(s) == {"views": [], "pins": [], "recent": []}
    saved = views(
        s, action="save", name="weekly", filter={"type": "report", "tags": ["q3"]},
        columns=["name", "stage", "updated_at"], sort="-updated_at",
    )  # fmt: skip
    assert saved["name"] == "weekly"
    (view,) = views(s)["views"]
    assert view["name"] == "weekly"
    assert view["filter"] == {"type": "report", "tags": ["q3"]}
    assert (view["columns"], view["sort"]) == (["name", "stage", "updated_at"], "-updated_at")
    views(s, action="save", name="weekly", filter={"status": "archived"})  # saved again: replaced
    (view,) = views(s)["views"]
    assert view["filter"] == {"status": "archived"} and view["columns"] == []
    views(s, action="delete", name="weekly")
    assert views(s)["views"] == []
    e = err(s.dispatch("artifacts.views", action="delete", name="weekly"), "VIEW_NOT_FOUND")
    assert "toft artifacts views" in e.hint


def test_a_view_is_checked_before_it_is_saved(s):
    e = err(s.dispatch("artifacts.views", action="save", name="v", filter={"tpye": "report"}),
            "INVALID_PARAMS")  # fmt: skip
    assert "Did you mean `type`?" in e.hint
    e = err(s.dispatch("artifacts.views", action="save", name="v", columns=["nmae"]),
            "INVALID_PARAMS")  # fmt: skip
    assert "Did you mean `name`?" in e.hint
    err(s.dispatch("artifacts.views", action="save", name="v", sort="-size"), "INVALID_PARAMS")
    e = err(s.dispatch("artifacts.views", action="save"), "INVALID_PARAMS")
    assert "NAME" in e.hint
    e = err(s.dispatch("artifacts.views", action="pin", filter={"type": "x"}), "INVALID_PARAMS")
    assert "--id" in e.hint
    assert views(s)["views"] == []


def test_pins_and_recent_artifacts_are_kept(s):
    a, b = reg(s, "a"), reg(s, "b")
    views(s, action="pin", id=a)
    views(s, action="pin", id="b")  # by name, kept by id
    views(s, action="pin", id=a)  # pinned again: nothing changes
    assert [p["id"] for p in views(s)["pins"]] == [b, a]  # the newest pin first
    views(s, action="unpin", id=a)
    assert [(p["id"], p["name"]) for p in views(s)["pins"]] == [(b, "b")]
    err(s.dispatch("artifacts.views", action="unpin", id=a), "VIEW_NOT_FOUND")
    for aid in (a, b, a):
        views(s, action="visit", id=aid)
    assert [r["id"] for r in views(s)["recent"]] == [a, b]  # once each, the newest first


def test_recent_artifacts_keep_the_newest_twenty(s):
    made = [reg(s, f"r{n}") for n in range(23)]
    for aid in made:
        views(s, action="visit", id=aid)
    assert [r["id"] for r in views(s)["recent"]] == made[::-1][:20]


def test_views_are_per_level(home):
    with Session("personal") as p:
        ok(p.dispatch("artifacts.views", action="save", name="mine", filter={"type": "note"}))
    with Session("acme") as s:
        assert views(s)["views"] == []  # the tenant's own
        assert [v["name"] for v in views(s.personal)["views"]] == ["mine"]  # read from personal
        e = err(s.personal.dispatch("artifacts.views", action="save", name="x"),
                "PERSONAL_READ_ONLY")  # fmt: skip
        assert "personal session" in e.hint
    with Session("beta") as s:
        assert views(s)["views"] == []
