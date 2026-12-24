"""What adding files to the library would do, said for a page's form before one is sent: the title
each would have, which is there already, and which is refused. It adds nothing, and is no run.

A file is the same as another when its SHA-256 is. A page that only knows its size is told that
some library file has the same one (`same_size`): it then reads the file, and asks again."""

from __future__ import annotations

from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import human_size
from toft.dispatch import Outcome, Request
from toft_docs.library import LibraryRead, Shelf
from toft_docs.library_incoming import OnDisk, refuse_name, said
from toft_docs.library_params import LibraryLookParams, LibraryPlanParams
from toft_docs.library_titles import LibraryTitles, own_title

FILES_MAX = 200  # of one form

type Said = dict[str, Any]


class LibraryLook(LibraryRead):
    """Look at a file outside toft that is to be added: its name, its size, and what is in it.

    What is in it (its SHA-256) only when the library has a file of that size: it may be the
    same."""

    name = "docs.library_look"
    params_cls = LibraryLookParams
    hidden = True

    def on_handle(self, request: Request[LibraryLookParams]) -> Outcome:
        file = request.params.path
        given = OnDisk(self.context, file, "path")
        same_size = self.library.of_size(given.bytes)
        report = {
            "name": given.name,
            "path": str(file.absolute),
            "source": given.came_from,
            "bytes": given.bytes,
            "size": human_size(given.bytes),
            "sha256": given.look().sha256 if same_size else None,
        }
        return Outcome(report=report)


class LibraryPlan(LibraryRead):
    """Say what adding these files would do, one by one, and add none."""

    name = "docs.library_plan"
    params_cls = LibraryPlanParams
    hidden = True

    def on_handle(self, request: Request[LibraryPlanParams]) -> Outcome:
        files = request.params.files
        if len(files) > FILES_MAX:
            raise wrong(f"`files` has {len(files):,}, and {FILES_MAX} are the most at once")
        limits = self.context.dispatch("storage.copy_limits").report
        Shelf(self.context).refuse_owners()
        titles: set[str] = set()  # those of the files before, casefolded
        return Outcome(
            report={
                "files": [self.planned(one, limits, titles) for one in files],
                "most": limits["most"],
                "asks_above": limits["asks_above"],
            }
        )

    def planned(self, one: Said, limits: Said, titles: set[str]) -> Said:
        """What adding `one` would do. `refused`: why it can't be, and `title_refused` why not
        under that title, with one that is `free`."""
        name, size, sha256, title = checked(one)
        self.library.unsaid(name)
        out: Said = {
            "title": title, "free": None, "there": None, "same_size": False,
            "asks": size > limits["asks_above"], "refused": None, "title_refused": None,
            "takes_over": None,
        }  # fmt: skip
        out["same_size"] = self.library.of_size(size)
        shelf = Shelf(self.context)
        twins = self.library.with_contents(size, sha256) if sha256 and out["same_size"] else []
        for twin in twins:
            if shelf.changed(twin.whole):
                continue
            out["there"] = {
                "id": twin.id,
                "title": twin.title,
                "status": "trashed" if twin.trashed else twin.about["status"],
                "missing": shelf.file(twin.whole.stored) is None,
                "embed": self.library.embed(twin.id, twin.title),
            }
            return out
        limited = self.context.dispatch("storage.copy_limits", check=False, bytes=size)
        if not limited.ok:
            out["refused"] = shown(said(limited.errors[0]))
            return out
        try:
            refuse_name(name)
        except HandlerError as exc:
            out["refused"] = shown(exc)
            return out
        try:
            self.titled(out, name, title, titles)
        except HandlerError as exc:
            out["title_refused"] = shown(exc)
        else:
            titles.add(str(out["title"]).casefold())
        return out

    def titled(self, out: Said, name: str, title: str | None, titles: set[str]) -> None:
        """Give it its title, the file's own name when the page says none, or refuse one that is
        taken: a form shows both, and the owner picks. One by which documents show another file
        is said (`takes_over`), with one that is `free` of that too."""
        own = LibraryTitles(self.library, self.documents)
        title = self.library.new_title(title, self.name) if title is not None else own_title(name)
        out["title"] = title
        out["free"] = own.free(title, titles)
        if title.casefold() in titles:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "LIBRARY_FILE_EXISTS",
                "another file here is to have that title",
                "Two can't share one: ![[TITLE]] in a document shows one of them.",
            )
        own.refuse_taken(title)
        if (other := own.shown_by(title)) is not None:
            out["takes_over"] = {
                "id": other.id, "trashed": other.trashed, "documents": other.documents,
                "by": other.by,
            }  # fmt: skip
        else:
            out["free"] = None


def checked(one: Said) -> tuple[str, int, str | None, str | None]:
    """The name, the size, the SHA-256 and the title a page gives for a file."""
    name, size, sha256, title = (one.get(key) for key in ("name", "bytes", "sha256", "title"))
    whole = isinstance(size, int) and not isinstance(size, bool) and size >= 0
    if (
        not isinstance(name, str)
        or not whole
        or not isinstance(sha256, str | None)
        or not isinstance(title, str | None)
        or set(one) - {"name", "bytes", "sha256", "title"}
    ):
        raise wrong("each of `files` is its `name` and `bytes`, with a `sha256` and a `title`")
    return name, size, sha256, title


def wrong(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        message,
        "Pass files=[{'name': 'slides.pdf', 'bytes': 1024}, ...].",
    )


def shown(error: HandlerError) -> Said:
    return {"code": error.code, "message": error.message, "hint": error.hint}


HANDLERS = (LibraryLook, LibraryPlan)
