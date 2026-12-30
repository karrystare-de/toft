"""The lakes' health: `dataset.doctor`, in main, and `dataset.inspect_tables`, which opens a
lake's tables in a runtime when the doctor is asked to (`deep=True`) (light: no driver).

The doctor makes every test that needs no driver in main, so `toft doctor`, which runs it
with no params, stays offline and starts nothing:
- a lake's folder: an entry that is no Delta table, a link among them (STRAY_ENTRY), a Delta
  table whose name is no table name (BAD_TABLE_NAME), a lake whose folder is missing
  (LAKE_FOLDER_MISSING) or can't be read, whole or in part (LAKE_UNREADABLE); until either is
  put right, nothing of that lake is repaired. `lake.toml` (storage's, which tests it), what
  file browsers leave, and `toft.locks` (`locking.py`) are known; what stands in there where
  toft can make no lock is LOCKS_BLOCKED. Folders are never repaired.
- the dataset catalog: a note or contract whose table is gone (CONTRACT_ORPHAN), a dropped
  table's whose trash item is gone (ENTRY_TRASH_GONE), a contract whose relationship rule
  names a table that is not there (CONTRACT_TARGET_GONE), a contract that can't be read
  (CONTRACT_UNREADABLE), one with a rule that is the same for each row, from before a new one was
  refused (CONTRACT_RULE_CONSTANT). Contracts are never repaired: the user sets them.
- lake_table artifacts: an archived one whose trash item is gone (ARTIFACT_TRASH_GONE), or whose
  table is there again without one (ARTIFACT_STILL_ARCHIVED: a restore was cut short), and an
  active one named after an alias no lake has (ALIAS_ORPHAN, or ALIAS_ORPHAN_AMBIGUOUS when two
  lakes could be its own: never repaired).
One bad entry, table or lake is its own finding, and the doctor goes on with the rest. A lake
that is no longer listed is in the trash while `storage.trash_list` holds its scope id. Its restore
brings its tables back to what is kept of them, so nothing is wrong, and nothing of it is repaired:
what a repair would change of it is one note, LAKE_IN_TRASH, until the trash is emptied.
`deep=True` opens each table with deltalake in a runtime (BAD_TABLE, or DAY_OUT_OF_RANGE for one
with a day that no calendar has); a runtime that can't start is INSPECT_SKIPPED for the lakes
left, any other failure that lake's INSPECT_FAILED.
Every finding is a warning; the plain run lists what `repair=True` would do, and the repair
says what it did.
"""

from __future__ import annotations

from toft.dispatch import Handler
from toft_dataset.doctor.operations import Doctor, InspectTables

HANDLERS: tuple[type[Handler], ...] = (Doctor, InspectTables)
