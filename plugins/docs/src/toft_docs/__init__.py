"""toft-docs: the owner's documents. Markdown of any kind (a note, a decision, a runbook), kept
in the docs catalog with every version of it, written, compared, archived and deleted in main."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource, Staged, to_undo
from toft_docs.backlinks import HANDLERS as BACKLINKS
from toft_docs.broken import HANDLERS as BROKEN
from toft_docs.carrying import HANDLERS as CARRYING
from toft_docs.catalog import DocsCatalog
from toft_docs.configs import DocsConfig
from toft_docs.daily import HANDLERS as DAILY
from toft_docs.day_lines import HANDLERS as DAY_LINES
from toft_docs.design_list import DesignList
from toft_docs.designs import HANDLERS as DESIGNS
from toft_docs.doctor import Doctor
from toft_docs.editing import Edit
from toft_docs.entries import HANDLERS as ENTRIES
from toft_docs.first_lines import HANDLERS as FIRST_LINES
from toft_docs.handlers import HANDLERS
from toft_docs.kinds import KINDS, STAGE
from toft_docs.kinds_many import HANDLERS as KINDS_MANY
from toft_docs.level_templates import TEMPLATE_TYPE
from toft_docs.library_adding import HANDLERS as LIBRARY_ADDING
from toft_docs.library_handlers import HANDLERS as LIBRARY
from toft_docs.library_params import LIBRARY_FILE, MISSING_FILE, TRASHED_FILE
from toft_docs.library_plan import HANDLERS as LIBRARY_PLAN
from toft_docs.library_reading import HANDLERS as LIBRARY_READING
from toft_docs.library_shown import HANDLERS as LIBRARY_SHOWN
from toft_docs.library_trash import HANDLERS as LIBRARY_TRASH
from toft_docs.library_uses import HANDLERS as LIBRARY_USES
from toft_docs.line_tasks import HANDLERS as LINE_TASKS
from toft_docs.missing import HANDLERS as MISSING
from toft_docs.own_templates import HANDLERS as OWN_TEMPLATES
from toft_docs.params import ARCHIVED_DOCUMENT, DOCUMENT, KIND, TEMPLATE, TRASHED_DOCUMENT
from toft_docs.parcels import CARRIED
from toft_docs.parcels import HANDLERS as PARCELS
from toft_docs.reviewing import HANDLERS as REVIEWING
from toft_docs.search import Search
from toft_docs.start_project import DESIGN_PERSONAL
from toft_docs.start_project import HANDLERS as STARTING
from toft_docs.tally import TALLIED, TallyDocuments
from toft_docs.trash import HANDLERS as TRASH
from toft_docs.undoing import Undo, Undoable, UndoRefused
from toft_docs.unfinished import Unfinished
from toft_docs.unlinked import HANDLERS as UNLINKED
from toft_docs.unsaved import LIBRARY as SCOPE
from toft_docs.whereabouts import WhereIs
from toft_docs.written import HANDLERS as WRITTEN

_LISTED = 1000  # the last changed first: more are found by their title
# what is put away, by its id and with its title beside it, which Tab offers in its place: what
# brings it back offers it
AWAY = {
    TRASHED_DOCUMENT: NameSource(
        "docs.list", key="documents", field="id", params={"status": "trashed", "limit": _LISTED},
        beside="title", titled=(DOCUMENT,), own=True, said="document in the trash",
    ),
    ARCHIVED_DOCUMENT: NameSource(
        "docs.list", key="documents", field="id", params={"status": "archived", "limit": _LISTED},
        beside="title", titled=(DOCUMENT,), own=True,
    ),
    TRASHED_FILE: NameSource(
        "docs.library_list", key="files", field="id",
        params={"status": "trashed", "limit": _LISTED},
        beside="title", titled=(LIBRARY_FILE,), own=True, said="library file in the trash",
    ),
    MISSING_FILE: NameSource(
        "docs.library_list", key="files", field="id", params={"limit": _LISTED},
        where={"missing": True}, beside="title", titled=(), own=True,
        said="library file whose file is gone",
    ),
}  # fmt: skip

MODULE = ModuleSpec(
    "docs",
    DocsConfig,
    (
        *HANDLERS,
        *KINDS_MANY,
        *OWN_TEMPLATES,
        *MISSING,
        *LINE_TASKS,
        *REVIEWING,
        DesignList,
        *DESIGNS,
        *STARTING,
        Search,
        Edit,
        *TRASH,
        *DAILY,
        *CARRYING,
        *ENTRIES,
        *DAY_LINES,
        *WRITTEN,
        *LIBRARY_ADDING,
        *LIBRARY,
        *LIBRARY_PLAN,
        *LIBRARY_READING,
        *LIBRARY_SHOWN,
        *LIBRARY_TRASH,
        *LIBRARY_USES,
        *BACKLINKS,
        *UNLINKED,
        *FIRST_LINES,
        *BROKEN,
        Undo,
        Undoable,
        UndoRefused,
        Unfinished,
        WhereIs,
        TallyDocuments,
        *PARCELS,
        Doctor,
    ),
    owns_scope=True,
    scope=SCOPE,
    artifact_types=(DOCUMENT, LIBRARY_FILE, TEMPLATE_TYPE),
    stages={
        DOCUMENT: Staged(
            kinds=tuple(kind.name for kind in KINDS.values() if kind.field(STAGE) is not None),
            unfinished=Unfinished.name,
        )
    },
    whereabouts={kind: WhereIs.name for kind in (DOCUMENT, LIBRARY_FILE, TEMPLATE_TYPE)},
    carried=CARRIED,
    catalog=DocsCatalog,
    tally=TALLIED,
    names={
        # the titles: the tenant's, then personal:TITLE
        DOCUMENT: NameSource("artifacts.names", key="artifacts", where={"type": DOCUMENT}),
        LIBRARY_FILE: NameSource("artifacts.names", key="artifacts", where={"type": LIBRARY_FILE}),
        **AWAY,
        "docs_change": to_undo("docs"),
        KIND: NameSource("docs.kinds", key="kinds"),
        TEMPLATE: NameSource("docs.templates", key="templates"),
        DESIGN_PERSONAL: NameSource("docs.design_show", key="personal", given=("doc",)),
    },
)

__all__ = ["MODULE", "DocsConfig"]
