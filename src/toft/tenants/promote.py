"""Promote: copies of what the owner wrote in a tenant, for personal, after a scan.

One call does it all: it reads each thing, puts the owner's changes in the copies, scans them,
and says what it found. With `confirm`, and only when no finding is open, it makes the copies.
It is the same reading and the same scan each time, so a copy is made of just what was scanned
in that call, whatever an earlier one saw.

**The owner's changes** are to the copies alone: another name (`rename`), a text put in place of
another in all of them (`replace`), or a part's whole text (`copies`). They come with the call,
which keeps none. A part whose text is given is that text, whatever the original says by now.

**The copies are made one after the other**, each by personal's own operations, which are asked
first whether they would. The first that fails stops the rest, and the call says which are made. A
name personal has is refused, so the same call again never makes a second copy.

The steps are `picked` (which things), `changed` (what the owner changed), `copies` (read and
scanned), `naming` (names in personal), `making` (asked and made) and `reported`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import HandlerError
from toft.core.personal import PREFIX
from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext, Outcome
from toft.tenants import settings
from toft.tenants.changed import changes, refuse_unknown_parts
from toft.tenants.copies import Changes, Copy, read, refuse_too_much, scan
from toft.tenants.making import ask, make
from toft.tenants.naming import look_at_names, names_of, note_links, note_named
from toft.tenants.picked import Picked
from toft.tenants.reported import not_yet, report
from toft.tenants.scan import Scanner
from toft.tenants.written import KINDS


class Promote:
    """One call of `tenant.promote`."""

    def __init__(self, context: HandlerContext) -> None:
        assert context.tenant is not None  # the operation needs one
        self.context, self.tenant = context, context.tenant.name
        self.archived = context.tenant.archived
        kept = settings.show(toft_home(), self.tenant)
        own = dict.fromkeys(filter(None, (self.tenant, kept["display_name"])))
        self.scanner = Scanner(list(own), kept["promote_words"])
        self.word_count = len(kept["promote_words"])
        self.warnings: list[Issue] = []
        self.picked = Picked(context, self.tenant, self.warnings)

    def run(
        self,
        items: Sequence[str],
        *,
        rename: Mapping[str, str],
        replace: Mapping[str, str],
        copies: Mapping[str, Any],
        texts: bool,
        confirm: bool,
    ) -> Outcome:
        found = self.picked.found(items)
        changed = changes(items, found, rename, copies)
        going = [
            Copy(line, KINDS[line["type"]], changed.get(line["id"], Changes()))
            for line in {line["id"]: line for line in found}.values()
        ]
        for one in going:
            read(self.context, one)
        refuse_unknown_parts(going)
        refuse_too_much(going)
        self.warnings += scan(self.scanner, going, replace)
        live = [one for one in going if not one.changes.out]
        theirs = names_of(self.picked.artifacts(name=PREFIX, status="active"))
        look_at_names(live, theirs)
        for one in live:
            note_named(self.context, one, live, theirs)
        unreached = self._ask(live)
        note_links(self.context, live)
        self._say_what_is_not_looked_for()
        errors: tuple[Issue, ...] = ()
        if confirm:
            errors = not_yet(live) or unreached or make(self.context, live, self.warnings)
        else:
            self.warnings += unreached
        copied = sum(one.made is not None for one in live)
        status = Status.SUCCESS
        if errors:
            status = Status.PARTIAL if copied else Status.FAILED
        return Outcome(
            status=status,
            report=report(going, copied, texts=texts),
            warnings=tuple(self.warnings),
            errors=errors,
        )

    def _ask(self, live: list[Copy]) -> tuple[Issue, ...]:
        """Have personal say what it would refuse; why not, when this process can't reach it."""
        try:
            ask(self.context, live)
        except HandlerError as exc:
            return (Issue.from_error(exc),)
        return ()

    def _say_what_is_not_looked_for(self) -> None:
        if not self.word_count:
            self.warnings.append(
                Issue(
                    "NO_PROMOTE_WORDS",
                    f"{self.tenant} has no words to look for yet: only its own name is",
                    f"Give it its companies, systems, hosts and codes: {self._add_words()}",
                )
            )
        if self.scanner.short:
            self.warnings.append(
                Issue(
                    "SHORT_TENANT_NAME",
                    f"the name {', '.join(self.scanner.short)} is so short that it is looked for "
                    "only as a word of its own, not inside longer ones",
                    "Read each copy once for a longer word that holds it, or add those words to "
                    f"the list: {self._add_words()}",
                )
            )

    def _add_words(self) -> str:
        """The command that has promote look for more."""
        add = f"toft tenant set-promote-words {self.tenant} WORD --add"
        # an archived tenant's settings stay as they are
        return f"toft tenant unarchive {self.tenant}, then {add}" if self.archived else add
