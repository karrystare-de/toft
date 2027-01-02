# core: errors, params, configs, catalogs and tenants

For whoever builds toft or a plugin of it; to use toft you need none of this.

`toft.core` is one of the three core packages (with `toft.dispatch` and `toft.contracts`): the
only toft code a module or plugin may import. This README covers the parts every operation
uses to take its input and to fail well, the catalog a module keeps its records in, and the
tenant a call runs in:

| File | What it gives |
|---|---|
| `errors.py` | `HandlerError`, `ErrorCategory`, `Place` (the line and the letter of a call's own text that an error is about), `about` (which param of the call what is refused within is about, for a form to say it there), `add_hint` (what an undo left behind, in the error's hint), `did_you_mean` and `with_names`. |
| `params.py` | `Params`, `parse`, `parse_part` (a call that is kept and not made yet: some required fields may lack), `describe`, `sanitize`, `secret_values`, `global_flag_clashes`, what a method made from them shows (`parameters`, `help_lines`), and how the CLI reads words (`cli_value`, `cli_mismatch`, `list_type`, `pairs_type`). |
| `kept.py` | What run history kept of a call's params, read back to make the call again: `read_back` (the params, and each one that was `Dropped`, with `Why`), `marks` (those that hold the mark history puts in a value's place), `given_again` (the required ones history never keeps whole), `GIVE_EACH_TIME` (such a mark, for a value that a kept call is to be given each time), `other_types` and `as_text` (those that hold a value JSON has no type for, kept as its text), `left_out` (the values of a call that history leaves out), `with_words` (what is given again, with the date words that were kept beside it), `of_no_day` (a call without the day of its run, for a preset). `Why.DAY`: a run whose date words are there without the day they count from. |
| `redact.py` | `redact`, `Scrubber` and `is_secret_name`: text with every secret, bound value and connection string taken out (`Scrubber.holds` says whether text holds one of its values); `BytesScrubber`: the same values in bytes, in the pages that a program may write; `holds_credential`: whether text holds what `redact` hides, for what refuses it; `holds_unmistakable_credential`: whether it holds a credential beyond doubt, for text that may be SQL or a sentence. |
| `descriptions.py` | What a person says a thing is for: `description` (the text an artifact keeps, or its refusal: over 2,000 characters, or `SECRET_IN_TEXT`), so that a module refuses a bad one before it makes anything; `looks_secret` and `refuse_secret`, the rule for any text an artifact keeps; and `shows`, whether every character of a name or a word can be seen. |
| `titles.py` | What the owner calls a document or a task: `checked_title` (one line of 1-200 characters that show, in NFC, that no `personal:` or `@` starts), `closest` (which title may be meant, for a hint) and `of_title` (what artifacts refused of a name, said of a title). |
| `titled.py` | A thing that the owner calls by a title, as a call names it: by the title in any case, by its id, or with `personal:` before either, from a tenant. `Reached` finds one by its id, at the call's level or personal's, and keeps the owner's words out of run history; `Titled`, over it, finds one by its title too, which need not be its own: several tasks or entries may have one, and then it names the one still to do or to come, or is `..._AMBIGUOUS`. It has `..._NOT_FOUND` with the closest title, and what artifacts keep of them (register, rename, marks). An initiative's name is its own among the active ones, so initiatives are over `Titled` with a `titled` of their own. `Words` are what the messages call it; `Held` is one that was found, `HeldRow` one with its row of the module's catalog. What a module has of its own is a method of its class. `Making`, `settle` and `stopped`: a change that is written in the module's catalog and in artifacts', and what becomes of one that stops in between. |
| `undo_store.py` | `UndoStore`, a catalog that keeps what its last changes replaced, for the module's undo (`changing`, the last 100, for an hour), and what a change is about to do in the artifacts catalog (`begin`, `end`, `take_back`), so that a repair can end one that was killed. `UNDO_TABLES`, its two tables; `no_change` and `changed_since`, the two errors of an undo. `marked`, `parts_of` and `is_as_seen`: an artifact's mark, which says when it was changed last and by which change. What a change replaces and how it is put back are the module's own. Work and the schedule are on it; artifacts and docs keep other columns, in stores of their own, and take `changed_since`. |
| `config.py` | `Config`, `ModuleConfig` and `ConnectorConfig`. |
| `ids.py` | `new_id()`: a 26-character ULID that sorts in the order it was made. |
| `names.py` | The name rules: `validate_segment` (a segment of a scope's name), `validate_scope_name` (a whole one; `is_scope_name` and `is_segment` for a name read from a file, which may be anything), `validate_tenant_name` (tenants, environments), `validate_row_name` (a catalog row's name, such as a lookup's: the segment's pattern alone, as it is no file), `is_reserved`, `slug` and `tenant_slug` (the closest name that follows the rule), `kebab` (a title in kebab case). |
| `sizes.py` | `human_size` (`3.4 GiB`), `Progress`, the progress lines of a long copy, or of anything counted, and `watched`, which tells a function how far every copy in its block is (the console shows it). |
| `ages.py` | `now`: the time in UTC, by toft's one clock, and `use_clock`, which puts a test's in the computer's place. `parse_age`: `90s`, `30m`, `1h` or `2d` as a `timedelta`; `parse_moment`: an age back from now, or an ISO time; `stamp`: a moment as UTC ISO text to the millisecond, so stamps compare as text. `zone_names`: what a Linux or a macOS calls its time zone (`Europe/Oslo`), by `TZ` and by its own setting. `days_back`: when the last so many days began, and `LATELY`, how many that are when nobody says. |
| `days.py` | `parse_day`: a day as a person types it (`24 Dec`, `fri`, `tomorrow`, `2026-12-24`), or its refusal; `day_at_end`: the day that ends a line and where it begins there, or None where that is in doubt; `monday`, `day_text`. `date_word`: the date word a text is (`@yesterday`, `@today-7`, `@month`), or None; `day_of_word`: the day one stands for; `almost_date_word`: a slip of one (`@@today` is none: that is how the text is written); `date_words`: all there are, the nearest first; `wrong_word`: the refusal of a word in a place that takes the other kind (`@last` for a day, `@today` for a name). `day_given`: what a value that may be a date word is (its day, as `Dated`; the text that `@@bob` is; or its refusal), for a query's binds and a pipeline alike; `as_own_text`: the other way around; `run_day` and `refuse_today`: the day of a call (`day_words`). Which day today is, its caller says: the computer's own, never UTC's. |
| `repeats.py` | `parse_repeat`: a repeat rule, the part of iCalendar's `RRULE` toft has (every day, week, month or year, with an end or none), or its refusal with what to write; `Repeat` keeps it in one form (`text`), says it (`words`: every Mon, Thu) and gives its dates (`dates`), those of a span however long after its first (`between`), and its last one (`last`). |
| `catalog.py` | `Catalog`: a module's own SQLite file, migrated in numbered steps; `for_tenant` gives a tenant's, `existing` gives it only when the file is there (a read makes nothing), and `in_memory` is one of a file's bytes, for a look into a backup's that changes nothing. A Ctrl-C waits until SQLite is done with a statement: what is raised in a function that SQLite calls (`create_function`) is lost. |
| `level_backup.py` | A level's backups as folders (its catalogs, files, secrets and settings): `Level` finds, makes, stages, prunes and deletes them; `Backup` and its `Manifest`. toft-backup's operations are built on it, since a plugin builds no path. |
| `level_copy.py` | A level copied out and back while others work in it: all catalogs as they were at one moment (`one_moment`), through SQLite's backup API; files gone over again until nothing in them moved (`Copying`), with the SHA-256 of each, a Delta table at one version; what is skipped (`Skips`) and what could not be copied (`LeftOut`); `carry_over`, which hands a restored catalog what it keeps of today's; `caught_running`, how a run ends that a backup caught running. |
| `level_swap.py` | A level's `catalogs/` and `files/` replaced whole or not at all: `Restore`, its journal, and `settle`, which every access to a level passes and which finishes or undoes what a killed restore left. `Unfinished` is one whose settings, or secrets too, were not all back, with the command that puts them back. |
| `search/` | Finding words, by one rule (`words.py`): `folded` (a text with no case and no marks, `đ` as `d`; the console's own is in `console/src/marks.ts`, and both read one table of cases), `folded_words` with `holds_words` (a filter of a list: each word that was typed, in any order), `bare` (a word without the signs it was copied with, `"customer_id",`; the console has it too), `index_text` (the SQL that gives a search index a text so), and `Typed` (the marks that were typed, which only say what comes first). For a search: `search_words` (the words a person typed), `fts_query` (those words as an FTS5 query with no syntax), and what a hit shows (`snippets.py`): `HIGHLIGHT` (the mark around a snippet's matched word), `snippet_of` (a few words around the matches, of a text of any length), `highlighted` (a name, whole, with its matches marked), `narrowed` (a snippet cut to a width around its first match, for a table), `check_limit` (a search's or a list's `limit`). And in `index.py` `IndexedCatalog`, a catalog with a search index (`SearchIndex`) that tells a doctor what is wrong with it (`index_problem`), makes it again (`rebuild_index`; `replace_index` in the migration that `SearchIndex` names as `since`; from the rows, or filled by the caller when the text is in no row), says how far that is (`telling`), and turns a damaged or missing one, or one with a part gone, into `SEARCH_INDEX_STALE` with the repair command. FTS5 says nothing of many a page that was overwritten and finds nothing instead, so a catalog's search gives what it found through `sure`: with nothing found, `pages.py` reads the few pages the words are looked up in (about 25 ms with 100,000 artifacts, where FTS5's own check of the whole index takes 2 s). |
| `mentions.py` | `[[name]]` in a Markdown text, a link to the artifact of that name: `mentions_in` (each link, and whether a rename may change it), `readings` (what one can mean, the longest name first), `reworded` (the same text with other names in its links), and `escaped`, a name as a link writes it. |
| `markdown.py` | `code_in`: which parts of a Markdown text are code, where no link is one. It reads the blocks of a text as the console's editor does; where the two may differ it says that a part is doubtful. `outline_of`: the same reading, with where each point of a list starts and ends, in which column its text is and which point it is under, and each heading with its level and title; what stands in a quote is left out. |
| `diff.py` | `text_diff`: what changed between two texts, line by line, as a unified diff (`TextDiff`), in seconds at most whatever they hold. |
| `editor.py` | The person's own text editor: `find_editor` (what `$VISUAL`, else `$EDITOR`, names; `NO_EDITOR`), and `run_editor`, which runs it on a file in a folder until it ends, and looks at the file meanwhile. |
| `tenant.py` | `toft_home`, `TenantContext`, the tenant list (`TenantCatalog`), `resolve_tenant`, `locked_out`, and `default_environment` (`TOFT_ENVIRONMENT`). `worked_in` and `last_worked`: the level that its owner works in now (`TOFT_HOME/worked.json`), for what has to begin in one and is given none, as the capture window. |
| `paths.py` | `TOFT_HOME`'s layout names, `locate` (where a path lies under `TOFT_HOME`, by file identity), `real_path` and `resolved` (where a path really is, in one spelling) with `is_within`, `really_within` and `same_path` to compare two of them, `place_in` (where a path that nothing looks up lies below a folder), `last_name`, `refuse_other_tenant`, `make_private_folder`, `give_to_its_person` (what an elevated toft on Windows makes is its person's, not the administrators' group's; each Dispatcher sees to it first), `folder_closed` and `is_there` (`FOLDER_CLOSED` for what this person may not look into, with the command that gives it back), `same_name_key` (one key for one name: NFC, then casefolded on Windows and macOS), `path_too_long` / `held_open` for Windows' errors, `while_held` to try again what one of them refuses for a moment (two seconds at most), `when_let_go` (the same for a move or a deletion: whoever renames, replaces or deletes a file of toft's does it in this, as a virus scanner holds each new one for a blink), `one_wait` (one bound for all that a call waits in vain; the Dispatcher opens it for each call, a session for all of its end, and what tidies up after others with 0, for no wait), `disks_of` (the physical disks a folder is on, or None where the system does not tell; no right of an administrator, no program started), and `seen`: a file as it was when a read of it began, which tells whether a later write shows, surely did not come, or can be told by the content alone (a file saved twice within a tick of its disk's clock has one time); and `at_rest`, which first waits until a later write will show, for what is too large to be read twice: 20 ms at most for a file written a moment ago, 2 s on a disk that keeps times in whole seconds, once for many files. |
| `scoped_paths.py` | The three kinds of path a handler holds (`ScopedPath`, `OutsidePath`, `ReadOnlyPath`) and `relative_parts`. |
| `packages.py` | `check_packages`: the rule for a plain package a person names (a requirement from the index: no path, URL, option or toft itself, refused by position, never by value), and `normal`, a package name's comparable form. `needs` runs a package's lazy import: `NOT_INSTALLED`, saying what can't run without it and how to get it, when it is missing. |
| `personal.py` | `PERSONAL`, the personal level's name; `PREFIX` (`personal:`), `personal_part`, `own_part` and `from_tenant`, how a call from a tenant names one of personal's things; `level_name`, the name a call gives (a lookup's, a pipeline's) held to the row name rule, with whether it is personal's; `personal_read_only` and `refuse_change`, the error a tenant session gets for changing one; and `personal_catalog`, personal's catalog opened read-only from a tenant, `CATALOG_OUTDATED` with the command that brings it up to date when it is older than this toft, `LEVEL_MISSING` when personal's folder is gone; `level_catalog`, the call's own catalog or personal's; `read_levels`, the catalogs a list reads, the call's own then personal's, a personal that can't be read for either (`NOT_READ`) left out with why; and what the owner picks of personal's to copy into a tenant: `linked_personal`, `picked`, and `not_copied`, what is said of the rest. |
| `processes.py` | A process named once only (`ProcessIdentity`: its pid and start time, and on Windows its job object's name), so any process tells whether it still runs (`liveness`, never fooled by a reused pid) and ends it with what it started (`end`): a job's worker, which outlives the kernel that started it. `started_by` (POSIX) names what a process started, for `storage.procs`, which ends a project's program with that. `own_start` is this process's own start, which run history keeps with each run. |
| `programs.py` | `Printed`: what a program prints, as text, with no secret in it, whatever page it wrote it in. Read each program's output with it. `find_program`: a program on main's own `PATH` (uv, git, `code`); never `shutil.which`, which looks in the current folder first on Windows (a test sees to it). `find_on_path` and `find_in`: which file a program's name stands for, on `PATH` or in a folder. Use it where the name comes from a person or a project: `shutil.which` looks in main's own current folder first on Windows, which may hold a program of that name. `start_script`: a script of toft's own, started with the standard library alone, that goes on when toft has ended (the vault's clipboard). It says when it can't: in a Windows job object that lets no process out, the script ends with toft's (`Started.ends_with_main`). |
| `jupyter.py` | A tenant's JupyterLab servers (`Servers`: start, find, wait for, stop, the page that opens one logged in), named by the caller (`Names`: its runtime folder, failure codes, list command and contents manager) and run through `Processes` (`LOCAL`, or a fake). A server reads no Jupyter config but toft's (`jupyter_variables`, its temporary files in its runtime folder too), its guarding settings and server extensions are pinned on its command line (`PINNED`, `EXTENSIONS`, the terminal's only when the caller turns it on), its kernels start from toft's spec (`kernel_spec`), `within_root` tells a contents manager what lies in its root, `kernel_variables` is what its kernels get, and `find_code` / `launch` run VS Code's `code` command. The notebook module runs both through it. |
| `checkout.py` | toft's own checkout, when main is installed from one (`checkout`), its `uv.lock` (`lock`), its plugins' and kits' `pyproject.toml` read for a module (`described`: each folder's `[project]` and `[tool.<table>]` tables, or why they can't be read), what it declares can't be installed together (`declared_conflicts`, `conflicting`: its `[tool.uv] conflicts`), and a feature's parts (`split_feature`, `feature_text`: `db[oracle]`). |
| `private_keys.py` | How a private key's text looks: `key_in` (the key in a secret and its passphrase, None for a password, `NotAPrivateKey` for part of a key or another kind), and which line of a paste begins and ends one. It reads no key. |
| `terminal.py` | Whether a person is at a terminal to be asked (`interactive`, `ask`, `hidden_lines`), and whether anybody sees it (`is_seen`: by its window alone, whoever opened it, so not a service's nor a hidden task's, but winpty's; `is_read`: whether a person typed a command and reads what it says of its errors, so not in a window that Task Scheduler opened either); `unattended()` around what runs for somebody who is elsewhere (the console's calls), so nothing asks in the terminal it was started in; `letters_of_pipe` (the code page for a pipe on Windows, where a person's own terminal is at its other end) and `leads_nowhere` (whether what read a pipe has gone). |
| `shell.py` | `word` and `quoted`: a value inside a command a hint shows, quoted so the command pastes into bash, zsh, cmd.exe and PowerShell (`toft runtimes install dev "db[oracle]"`). |
| `locks.py` | OS file locks that the OS drops when the process dies (msvcrt on Windows, flock on POSIX): `try_lock`, `wait_for`, `unlock`, `drop`, and `lock_or_say`, which tells a lock that someone holds from a folder where no file can be locked. In a call, a Ctrl-C as one is taken or given back leaves it free. Storage holds each session's lock with them, so a sweep in another process can tell an open session from one that is gone. `LockFolder` is a folder of them a module keeps in the tenant's temp folder, `<area>/<name>/` (the runtimes module's, one per runtime): a gate, `change.lock`, and a `use-<id>.lock` per use; its methods touch the files, so the module never does. |
| `interrupts.py` | What Ctrl-C (and SIGTERM) waits for: a function that `finishes` reaches its end first, from the moment it is called, but what it calls that is `interruptible` stops at once; one that is `unbroken` reaches its end with all it calls (a few rows that say what was done). A block that puts something on and takes it off again is made with `surrounds`, in place of `contextlib.contextmanager`: a press waits for both, and stops what runs between them. A call that was stopped says on the exception what it had committed (`say_committed`, read with `committed`). Work that no stop takes back any more says that it is done (`is_done()`, or `too_late(stop)` when it learns of the press late): the press then waits for the end of its call, `CLEAN_UP_S` at most, and that ends as it would have. `one_call` marks such a call, and `last` a caller whose own work ends with the one it calls. While that cleans up, further presses wait, for 10 s at most (`CLEAN_UP_S`). The Dispatcher records a run with them, so none is left `running`. The main thread waits for another one with an `UnbrokenEvent`, in short steps, and starts one with `start_thread`: a Ctrl-C raised in Python's own `threading` can leave a lock taken for good, and then both threads hang. One that comes while Python runs code whose exceptions it drops (a `__del__`, a weakref's callback, one of the garbage collector's) is raised again right after, so it is not lost, and no `Exception ignored in` is printed for it. While a call runs, `sys.unraisablehook` is toft's for that, and the hook that was there is told of all else. Three limits: Python drops such a press as ever outside any call of toft's; in a `close()` that it calls for a file object nobody holds any more, also in a call; and in a call that put a hook of its own in place of toft's, while that hook runs or when it does not tell the one it found. Press again then. |
| `sql.py` | What every DuckDB caller shares: `single_select` (one SELECT only, `READ_ONLY_SQL` else), `sql_error` (a DuckDB failure as `SQL_ERROR`: its words only when they are about the SQL, with `...` for the query's own texts and values, else its type), and `sandboxed`, which opens a connection through the driver's `connect` and locks it in with `sandbox_statements` (no file but its spill files, those in the folders allowed and the files named, no extension, no attached database; given no temp folder it spills nowhere; DuckDB draws no progress bar, which on Windows could end up in another file). The connection it gives is a `Stoppable`: Ctrl-C stops its queries within a second, as nothing of DuckDB's runs on the main thread; closed, its thread has ended too. |
| `sql_text.py` | A caller's own SQL as text: `sql_tokens` splits it as Oracle, PostgreSQL, SQLite or DuckDB does (`ORACLE`, `POSTGRES`, `SQLITE`, `DUCKDB`: words, quoted names, strings, comments), and `bind_names` gives the binds it declares outside strings, comments and quoted names (`:region`, `%(region)s` on PostgreSQL, or `$region` over the lakes). `LAKES` is the engine of a saved query over the lakes, whose SQL is DuckDB's: `lake_tables` tells the tables that such a text names, and whether it may read others. `refused_sql` is what a database's refusal of a text is told as: the line and the word, and one of its sentences in plain words (`Fault`: `NO_COLUMN`, `NO_TABLE`, ...), never the driver's message; `placed` puts the line and the word before any other error. A place is a letter from 0: `letters_in` reads one a driver gives in bytes, `psycopg_at` one in what psycopg sent, and `names_of` and `is_name` find the name that is wrong when the driver gives no place. `condition_names` gives the names of a condition that was copied out of a query, without its values. `without_end` is a statement without its `;` and the comments behind it. `SQL_UNREADABLE` for a quote or a comment that never ends, a bind with no plain name (`?`, `:1`, `%s`), on PostgreSQL a `%` that is no bind in a text with binds (`has_stray_percent`, which db's own binds are held to too), and over the lakes a `$` with no name right after it (`$ region`) or a letter that is not ASCII right after a bind (a no-break space, from text that is copied from a page), which the message names. `match_binds` holds a call's binds against the ones its SQL declares (`BIND_MISMATCH`), `needs_profile` says whether a saved query runs with a profile (`PROFILE_REQUIRED` when it lacks one, `ENGINE_MISMATCH` for one over the lakes that is given one), and `refuse_other_platform` holds its platform against the profile's (`ENGINE_MISMATCH`). |
| `arrow.py` | An Arrow type rewritten part by part: `retyped` (each plain type in a list, map, struct or dictionary), `holds`, `inner_types`, `structs`, `is_list` and `is_list_view`. What a lake makes of a type, and what a pipeline step's file does, is said with it. `no_file_holds` names the first column of a type that no Parquet file has. `parquet_reader` gives the rows of an open Parquet file in batches of up to so many rows, and of some 16 MiB where they are wide, each let go of before the next is read. `length_text` and `duration_text` say a length of time as DuckDB writes an interval (`1 month 2 days`, `-1 day -03:00:00`), and `lengths_said` does it to every one in a value: a grid, the terminal and `--json` show no other form. `values` gives a column's values, and a text for each that Python has no type for (a moment to the nanosecond, or past the year 9999), so that they can be shown. |
| `dsl.py` | The expression language of a pipeline step and of an `expect` rule (`amount >= 0 and status in ('open', 'paid')`), compiled to DuckDB SQL: `parse` (the syntax only: an `Expression`, with the `variables` and the `lookups` it names, and the conditions in it that name nothing: `constant_conditions`) and `to_sql`, of a text or of what `parse` gave (`Compiled`: the SQL and the variables it binds, by `VariableKind`), columns and variables matched to the caller's, calls to `FUNCTIONS` (a `Function` each: its arguments, its literal one, its SQL); a bad one is `ExpressionError` (`EXPRESSION_INVALID`). `AGGREGATES` and `WINDOW_FUNCTIONS` name what takes many rows, which no expression may call; `outer_call` reads one, `sum(price * qty)`, as its name and its arguments, for the pipeline's steps that have them. `variable_sql` is the SQL of one variable, for a text that is SQL already. See "Expressions". |
| `rules.py` | Quality rules (`RuleType`, `RuleLevel`): `parse_rules_toml` reads a file of `[[rules]]` tables (a TOML error names the file and the line), `load_rules` validates them (`INVALID_RULES`, naming the rule), `constant_rules` tells the `expect` rules that are the same for each row, as a condition in them names no column, `compile_rule` turns one into SQL over a view (a lake table's or a pipeline step's alike), `evaluate` runs them on a DuckDB connection into `Verdict`s (a rule that cannot run is a `RuleNotRun`, which names it by its place), `statement` writes the query that `evaluate` counts as a person can run it, `failed_rules`, `warned_rules` and `rule_places` pick the ones that failed and name them in a message with none of their own text, and `json_safe` makes sample rows JSON. It imports no driver. |

## Errors

An expected failure raises `HandlerError(category, CODE, message, hint=...)`:

- **category:** one of the eight `ErrorCategory` members below. Anything else, a string
  too, is refused.
- **code:** a stable upper-case code such as `NOT_FOUND`. Callers and tests match on it, so
  it never changes once it is out. A code that is not upper case is refused.
- **message:** what went wrong. It never holds a value the caller gave: a password typed into
  the wrong field would end up in run history.
- **hint:** how to fix it. For a name that is not known, `did_you_mean` gives the closest one;
  `with_names` adds every name there is (``Did you mean `demo`? Command groups: demo, sessions.``).

```python
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean

names = ["table", "tables"]
error = HandlerError(
    ErrorCategory.NOT_FOUND,
    "TABLE_NOT_FOUND",
    "no table of that name",
    hint=did_you_mean("tabel", names),
)
print(error)  # TABLE_NOT_FOUND: no table of that name
print(error.hint)  # Did you mean `table`?
print(repr(did_you_mean("zzz", names)))  # '': nothing is close
```

| Category | When |
|---|---|
| `INVALID_INPUT` | The caller gave something wrong: a bad param, config or name. |
| `NOT_FOUND` | What was asked for does not exist. |
| `PERMISSION` | The caller may not do this. |
| `CONFLICT` | It clashes with what is there: it exists already, or it is in use. |
| `UNSUPPORTED` | toft cannot do this here. |
| `RESOURCE` | A file is busy, the disk is full, or something ran out. |
| `EXTERNAL` | A system outside toft failed. |
| `INTERNAL` | A bug in toft or a plugin. |

## Params

Every operation takes keyword-only params: a frozen dataclass that subclasses `Params`.

```python
from dataclasses import dataclass, field
from typing import Literal

from toft.core.errors import HandlerError
from toft.core.params import Params, describe, parse, sanitize


@dataclass(frozen=True, kw_only=True)
class FetchParams(Params):
    table: str = field(metadata={"help": "The table to read.", "positional": True})
    limit: int = field(default=100, metadata={"help": "At most this many rows."})
    order: Literal["asc", "desc"] = "asc"
    columns: tuple[str, ...] = ()
    password: str = field(default="", metadata={"help": "Its password.", "secret": True})
```

`parse(cls, raw)` builds them from a mapping. A list is taken for a tuple field and stored as
the tuple, so params stay hashable:

```python
params = parse(FetchParams, {"table": "orders", "columns": ["id", "total"]})
print(params.columns)  # ('id', 'total')
```

It refuses an unknown key (naming the closest field), a missing required key and a wrongly
typed value with `INVALID_PARAMS`, all at once. The message names each field's whole type and
what was given, with its items' types; the hint says how to fix each one. Neither holds a
value that was given:

```python
try:
    parse(FetchParams, {"tabel": "orders", "columns": [7]})
except HandlerError as e:
    print(e.code)  # INVALID_PARAMS
    print(e.message)
    print(e.hint)
```

```text
INVALID_PARAMS
FetchParams: unknown parameter `tabel`; `columns`: expected tuple[str, ...], got list of int; missing required parameter `table`
Did you mean `table`? Set `columns` to a list or tuple of str, e.g. `columns=["id"]`. Pass `table` (str). Valid parameters: table, limit, order, columns, password.
```

A value nests at most `MAX_NESTING` (100) lists, tuples, sets, mappings or configs, one
inside another. A deeper one, or one that holds itself, is `INVALID_PARAMS` (`` `data`: lists
or mappings nested deeper than 100``), checked level by level before anything walks the
value: finding its secrets and what run history keeps recurse, and Python stops at about 1000
frames. CLI JSON too deep for Python to read is refused with the same words. An operation
that reads a value out of a param's text (JSON given as text: lookups' `--json-value`) checks
it with `nested_too_deep` and refuses it with `too_deep(params_cls, field)`, in the same words.

A field's choices are a `Literal` or a `StrEnum` (`Classification`, from
`toft.core.classification`), optional or not (`Literal["a", "b"] | None`): the CLI lists and
completes either, a value off the list is refused with the closest choice
(``Did you mean `designed`?``), and a `StrEnum` field takes
a member or its text from any caller and holds the member
(`parse(P, {"level": "internal"}).level is Classification.INTERNAL`).

Text becomes an `int`, `float` or `bool` (`true`, `yes`, `1`; `false`, `no`, `0`) only from
the CLI, with `from_cli=True`. Numbers are ASCII digits with an optional sign (`-5`, `2.5`,
`1e3`); `١`, `1_000` and spaces stay text and are refused. A `bool` is never taken for an
`int`:

```python
print(parse(FetchParams, {"table": "orders", "limit": "10"}, from_cli=True).limit)  # 10
```

From the CLI a list or tuple field takes several words, one per value (a repeated flag or
several positional words), each read as the item type; one word that is a JSON list works
too. A mapping field with text keys takes `KEY=VALUE` words, or one JSON object. A VALUE is
read as JSON only when it reads back the same: `1521`, `true` and `[1,2]` are JSON, while
`3.10`, `01` and `True` stay text. `cli_value(words, type)` reads words as the CLI does,
`cli_mismatch(text, type)` says what a terminal's answer should have been (`expected int`), and
`list_type` and `pairs_type` say whether a field takes several words or `KEY=VALUE` words:

```python
print(parse(FetchParams, {"table": "orders", "columns": ["id", "total"]}, from_cli=True).columns)
# ('id', 'total')
```

A field's type is one of `str`, `int`, `float`, `bool`, `None`, a `Literal`, a nested
`Config`, or a `Sequence`, `list`, `tuple`, `Mapping` or `dict` of those, alone or in a union
(`str | None`, `CsvOptions | dict[str, Any]`). Containers may hold containers
(`tuple[tuple[str, ...], ...]`), a container's items may be `Any`, and a bare `tuple` or
`Mapping` takes any items. `parse` and `describe` refuse any other type with
`PARAMS_TYPE_UNSUPPORTED`, and a class that is not a frozen, keyword-only dataclass of its own
with `CLASS_NOT_FROZEN_KW_ONLY`.

Field metadata says more about a field; the CLI, the facade and run history read it:

| Key | What it does |
|---|---|
| `help` | The field's help, for `--help`, the facade's docstring and the console's forms. |
| `secret` | Never recorded: run history keeps `<redacted>`. The CLI asks for it hidden. |
| `unrecorded` | Run history keeps how many items it holds (`<2 not recorded>`; a number is one), never the items. None stays None. |
| `bound` | With `unrecorded`, a mapping of values under names the caller chose (a pipeline's variables): each value is also taken out of every other text run history keeps, as a `binds` value is. |
| `names_only` | A mapping: run history keeps its names, sorted, never its values, and `<redacted>` for a key no name looks like (a profile's settings and connector values, where a person may type a secret by mistake). |
| `complete` | What the shell completes for it: `profile`, `scope`, `file` (a file of the scope given before it, by its path in the scope, or in the `dir` given before it), `scope_path` (the same for any path, a folder at a time), `dir_entry` (the name of a file or folder right in `dir`) or `operation`. |
| `revision_of` | It gives a revision of what the named field holds (`rev`, of `name`), or another mark only one level has (its id: `is_id`). A copy in another level goes without it, as the number means another text there (`toft.dispatch.given_names`). |
| `is_id` | With `revision_of`: it is the thing's own id, which says which one is meant whatever it is called by now. `runs rerun` keeps it, and is refused when another thing has the name; for `runs.failures` two calls with two ids are two, and with the same one they are of the same thing. |
| `as_seen` | It says what the caller saw of the thing it names (a pipeline's latest revision), so that nothing else runs in its place. It is no part of what was asked for: `runs rerun`, a preset and `runs.failures` leave it out. Not for what a change is refused by (`after`, `base`): made again, that would undo what came in between. |
| `only_how` | It says only how the caller is given what it asked for (`size`, the rows at a time). For `runs.failures` two calls with two of them are the same; `runs rerun` keeps it. |
| `offers` | Beside `complete`: the type of name whose list a question, Tab and a form show for it, as the call takes only those. `docs.restore` names a `document`, and offers each `trashed_document`. `@last`, and what a kept call named, go by `complete` as ever. |
| `makes` | The call makes the thing it names (`complete`) when there is none, as a write does its lake table: a copy in another level doesn't miss it. |
| `lookups` | A text in it may read a lookup, as `{{lookup:NAME}}` (what an API is asked): a copy in another level names its own. |
| `internal` | Only a child call may set it. A top-level caller gets `INVALID_PARAMS`. |
| `positional` | The CLI takes it without its flag. |
| `flag` | What the CLI calls its flag when that is not the field's name: `vars`, given one at a time, is `--var K=V`. |
| `ask` | The CLI asks for it in a terminal even though it is optional; Enter leaves it out. |
| `confirm` | A terminal asks for it twice and compares, as for a passphrase. |
| `asked_by` | The hidden read that says what a terminal asks for the field, by what is typed already (`AskedBy`): a new profile's settings and secret, by its platform; which of the failures that show were seen, and nothing when none does. What it refuses, the call refuses, and nothing more is asked. |
| `ask_after` | The codes of the refusals it answers when it is left out: a terminal shows the refusal, then asks for it once and runs the call again (files' `format`, for `FORMAT_REQUIRED`). |
| `asks_first` | The field's values that delete or replace something, each with what is lost in a sentence: `{"overwrite": "A file that is already there is replaced, ..."}`. The console asks with it before it runs such a call; an operation that always does so says it on its handler ([dispatch](../dispatch/README.md)). |
| `deletes_for_good` | Those of the `asks_first` values that delete for good: a command typed at a terminal asks for them too. |
| `params_of` | It holds the params of the operation another field names (`"operation"`). |
| `piped` | A text the CLI reads from stdin when it is given as `-`: all of it, as UTF-8 and exactly (a document's). |
| `as_typed` | A list of text whose words are that text from the CLI, whatever they look like: `null`, `none` and `["a", "b"]` are a line each (a kit's sample lines), where another list field reads them as no value or a JSON list. |
| `rest` | A positional list of the words an operation passes on to a tool, kept as given (never read as JSON): the CLI gives it every word after `--`, options too (`toft storage test SCOPE -- -k name`). |

A child call passes its caller, so it may set an `internal` field. An operation with a
required internal field is refused at the top level: only a child call can run it.

```python
@dataclass(frozen=True, kw_only=True)
class WriteParams(Params):
    name: str
    classification: str | None = field(default=None, metadata={"internal": True})


raw = {"name": "orders", "classification": "internal"}
print(parse(WriteParams, raw, caller="storage").classification)  # internal
```

`describe(cls)` gives each public field (internal ones are hidden) as a `FieldInfo`: its
`name`, `type`, `required`, `default`, `help`, `choices` (a `Literal`'s values), `secret`,
`complete`, `offers`, `revision_of`, `lookups`, `makes`, `ask`, `confirm`, `positional`, `params_of`, `rest`, `ask_after`, `asked_by`, `mends`,
`asks_first` and `deletes_for_good`, for the CLI, the facade, completion and the console's forms to build on.
`problems_in(cls, raw, from_cli=False)` lists what `parse` would refuse, a `Problem` each (its
`field`, `kind`, `message` and `fix`), so a form shows each where it is. `message` and `fix` are
for a command line and for code; `kind` (`Wrong.MISSING`, `TYPE`, `TOO_DEEP`, `UNKNOWN`,
`INTERNAL`) is for whoever says it another way:

```python
for info in describe(FetchParams):
    print(info.name, info.required, info.default, info.choices)
```

```text
table True None None
limit False 100 None
order False asc ('asc', 'desc')
columns False () None
password False  None
```

A public field may not be named like one of the CLI's global flags, `GLOBAL_FLAG_NAMES`
(`json`, `tenant`, `environment`, `help`, `version`; `version_` counts too), unless it holds
an option block, a `Config` (`is_option_block`): the CLI shows that one as `--json-opts`.
`global_flag_clashes(cls)` names the fields that break this, and `Dispatcher.register` refuses
them with `PARAM_NAME_RESERVED`.

```python
from toft.core.params import global_flag_clashes


@dataclass(frozen=True, kw_only=True)
class ScopedParams(Params):
    tenant: str


print(global_flag_clashes(ScopedParams), global_flag_clashes(FetchParams))  # ['tenant'] []
```

`sanitize(params)` is what run history keeps. It replaces secret fields and bind values
(fields named `binds` or `values`) with `<redacted>`, an `unrecorded` field with its count,
and, at any depth of a mapping, nested config, list or tuple, the value under a key or
field that names a secret (`is_secret_name`: `password`, `PGPASSWORD`, `DB_PASSWORD`,
`passwd`, `pwd`, `secret*`, `client_secret`, `passphrase`, `token`, `*_token`, `api_key`,
`apikey`, `access_key`, `private_key`, `sig`, `auth`, `authorization`, `credential(s)`, in any
case). Keys such as `token_url` and `keyspace` are kept. A nested config is kept as a mapping
of its fields. `sanitize(params, scrub=...)` also passes each text it keeps, a mapping's keys
too, through `scrub`; a config's field names are toft's own, so they stay as they are. Keys
the scrub makes the same are numbered (`<redacted>`, `<redacted> (2)`): no entry is lost.

```python
params = parse(FetchParams, {"table": "orders", "password": "pw"})
print(sanitize(params)["password"])  # <redacted>
```

A params object's `repr` shows the same: every params class gets it from `Params` (which
`@dataclass` keeps), so `repr(params)` in a log, a traceback or a notebook never shows a
secret.

### Text: `toft.core.redact`

What a run writes down besides its params (its log, the messages of its errors, the text in
its params) goes through `redact(text, secrets)`, or `Scrubber(secrets).scrub(text)` to use one
set many times. `secrets` is the call's values: `secret_values(params)` (the text of every
value `sanitize` leaves out) and what a handler marked secret. One pass replaces:

- each value, as typed, `%`-encoded, `+`-encoded and decoded. One of 4 characters or more
  (`REDACT_MIN`) goes wherever it is; a shorter one only as a whole token. So a bind value is
  never kept, at a cost: a bound `7` hides the 7 in `row 7`, a bound `2026` the year in
  `2026-12-17`;
- a piece of such a value, 4 characters or more, beside the `...`, `…`, `[...]` or `[33 chars]` of a
  text that leaves the rest out. pytest and unittest write a failure so
  (`assert 'Qz7Kp2mV9xRb...aE1uQo0iXzWq3' == 'x'`). A piece of 3 characters stays, and with more
  than 512 values one between two such marks. The cost: a bound `Berlin North` hides the first
  word of `Berlin...`;
- the value after a secret's name: `PGPASSWORD=x`, `DB_PASSWORD: x`, `"client_secret": "x"`,
  `?sig=x`, `Authorization: Bearer x`, and a bearer or basic credential anywhere. A name with
  a number or an age behind it is one too (`password1`, `DB_PASSWORD_PROD`, `PASSWORD_OLD`),
  and `dbpass`. A value in quotes goes up to the quote that closes it, also behind a backslash
  (`{\"password\": \"x\"}`, as JSON is in a string) and with two quotes for one in it. When none
  closes it (`password='x`, a statement with a slip in it), the rest of its line goes. Of a value
  of more than 4,096 characters what is behind them stays;
- the cell beside such a name in a row of a table: `| password | hunter2 |`,
  `| DB password | q7x9Lm2Tz4Kp |`. A table about params or tokens has words there, so the cell must
  look made up: beside a password's name it is no word, or 6 digits or more; beside any other name,
  or with words before the name, it is random. In `| **Password:** | sunshine |` the colon says it,
  and any cell goes. `| password | required |`, `| token | base64url |` and
  `| PASS | test_orders_v2 |` stay. So do about 4 in 100 random passwords of 16 characters with
  many marks in them, which look like code, and a cell under a `password` in the table's head: a log
  is read in parts, and the head may be in one long gone;
- the password that SQL sets, whatever holds the statement (a query, a comment, a string, an error):
  `ALTER USER scott IDENTIFIED BY <redacted>`, `CREATE ROLE bob PASSWORD '<redacted>'`, and the same
  for a login, a group, a database link and MySQL's `SET PASSWORD`. In such a statement any value
  goes, quoted or not. With no such statement before it, only what can't be English goes: in quotes
  after `IDENTIFIED BY` in capitals, or no word (`identified by its number` stays, and so does
  `password 'region'`). `IDENTIFIED BY :pw`, `IDENTIFIED BY &pw`, `IDENTIFIED EXTERNALLY` and
  `PASSWORD NULL` hold none;
- a code in an address that opens something: `/back?code=0.AXoA9f3K...`, 20 characters or more
  and random. `?code=404` and `?code=ORDER_NOT_FOUND` stay;
- a token known by its shape, anywhere: GitHub's (`ghp_...`, `github_pat_...`), GitLab's,
  Slack's (`xoxb-...`, and the URL of a hook), an AWS access key id (`AKIA...`), npm's, PyPI's,
  Stripe's, Google's, Databricks', SendGrid's, Hugging Face's, the secret of a client of Azure
  (`...8Q~...`), age's private key (`AGE-SECRET-KEY-...`), a JWT (`eyJ...`) and an `sk-...` API
  key. They are one table, `redact.TOKENS`: a new one is a line there, a `Token` with what it
  begins with and the pattern of the rest. Promote's scan finds it too;
- a private key's block, from its `-----BEGIN` line to its `-----END` line;
- a connection string, whole, by `<connection string>`: a URL with user info (to the last `@`
  before the host, so a password holding `@`, `/` or `:` goes too), Oracle's
  `user/password@host`, and `key=value` pairs naming two or more of a connection string's keys
  (`host=db user=scott`, `Server=db;Uid=sa;`).

10,000 values over a 1 MiB log take about half a second. Making the `Scrubber` of 100,000 ids
takes a quarter of a second, and a short text then nothing to speak of: make it once and keep it.
A call's own is `Capture.scrubber`, which the Dispatcher makes again only for a new secret.

```python
from toft.core.params import secret_values
from toft.core.redact import redact

params = parse(FetchParams, {"table": "orders", "password": "hunter2-pw"})
line = "connect postgres://scott:pw2@db/prod as hunter2-pw; api_key=k123"
print(redact(line, secret_values(params)))
# connect <connection string> as <redacted>; api_key=<redacted>
```

**What a program prints is read with `toft.core.programs.Printed`**, by whatever starts one. It is
UTF-8, or on Windows the system's page, the console's (`cmd`, a `.bat`, Windows PowerShell 5.1) or
UTF-16, and nobody says which. `Printed` looks for the values in the bytes, in each of these
(`BytesScrubber`), and gives the rest as text; `Scrubber` then takes out what is UTF-8 or only looks
like a secret. It holds back the end of what came only while that may be the beginning of a value:

```python
from toft.core.programs import Printed

printed = Printed(lambda: ["Käfer-77-Größe"])
told = printed.feed("login: Käfer-".encode("cp437"))
told += printed.feed("77-Größe, port 5".encode("cp437")) + printed.finish()
print(told)
# login: <redacted>, port 5
```

What a task or a kit read by itself is for `Scrubber`: a file (`open(path)`, `Get-Content`), or a
program's output (`text=True`, or the bytes that `print(done.stdout)` shows). It knows such a value
however it was written and read, each page with each:

```python
from toft.core.redact import Scrubber

scrubber = Scrubber(["Käfer-77-Größe"])
print(scrubber.scrub("login: KÃ¤fer-77-GrÃ¶ÃŸe"))  # UTF-8 that was read in Windows' own page
print(scrubber.scrub(r"login: K\x84fer-77-Gr\x94\xe1e"))  # the bytes of a console's program
print(scrubber.scrub("login: K?fer-77-Gr??e"))  # what is left of it, 4 characters or more
# login: <redacted>
# login: <redacted>
# login: <redacted>
```

A letter that a page lacks is one `?` to Python. An emoji is two to Windows and .NET, which count in
UTF-16: both are known.

Blanks and line ends about a value tell nothing: it is known without them, and they stay in the text.

- **What stays:** a value that was misread twice, but for UTF-8 that Windows PowerShell read of a file
  and wrote again; the bytes of UTF-16 as Python shows them (`b'K\x00...'`); a value in base64, in hex
  or in numbers.
- **What it costs:** a value with a letter beyond ASCII has some 60 looks, and the time for a log is
  what one look takes. 100,000 such values take 6 seconds to make ready, and 450 MB. A document that
  was bound (3 million characters with umlauts, 40 million without) is looked for in UTF-8 alone, or
  one of 20 MB would take 2.6 GB. What is shorter than it is looked for in every page all the same.

`tests/unit/test_reads_programs.py` lists each place in the source that reads a program.

What keeps text for good refuses a credential in it instead. There are two rules for that:

- `holds_credential(text)`: anything `redact` would hide, for text that has no reason to look
  like one (a profile's settings, a lookup). It takes `pass = 1` for a password.
- `holds_unmistakable_credential(text)`: a URL with a password in its login, a connection
  string with a password written in it, the password that a statement of SQL sets, a token
  known by its shape, a bearer or basic token that is no word, or a private key. For text that
  may be SQL, an expression or a sentence: `where token = :t`, `IDENTIFIED BY :pw`, `Basic plan`
  and `raw/orders@2026.csv` are none. Neither is a table's cell or an address's code: `redact`
  hides those, and this rule lets them be.
  `unmistakable_credentials(text)` says where each one stands, for what keeps the rest.

```python
from toft.core.redact import holds_credential, holds_unmistakable_credential

for text in ("where pass = 1", "Server=db;User Id=sa;Password=hunter2"):
    print(holds_credential(text), holds_unmistakable_credential(text))
# True False
# True True
```

## Configs

Every module and engine has a frozen, keyword-only config: a dataclass that subclasses
`Config`. Its fields are validated against their annotations when it is made, so a bad config
fails at once with `INVALID_CONFIG`, naming `<Class>.<field>` and the type it expects. A list
is taken for a tuple field, at any depth, and stored as the tuple, so the config stays
hashable. A config class that is not a frozen, keyword-only dataclass of its own (a subclass
left undecorated, or `@dataclass(frozen=True)` alone) is refused when it is first made, with
`CLASS_NOT_FROZEN_KW_ONLY`.

```python
from toft.core.config import Config, ConnectorConfig, ModuleConfig


@dataclass(frozen=True, kw_only=True)
class CsvOptions(Config):
    delimiter: str = ","
    null_values: tuple[str, ...] = ()


options = CsvOptions(null_values=["", "NA"])
print(options.null_values)  # ('', 'NA')
print(options.replace(delimiter=";").delimiter)  # ;
print(CsvOptions.from_dict({"delimiter": "|"}).delimiter)  # |

try:
    CsvOptions(delimiter=1)
except HandlerError as e:
    print(e.message)  # CsvOptions.delimiter: expected str, got int

try:
    CsvOptions.from_dict({"delimter": ";"})
except HandlerError as e:
    print(e.hint)  # Did you mean `delimiter`? Valid fields: delimiter, null_values.


@dataclass(frozen=True, kw_only=True)
class ReadOptions(Config):
    csv: CsvOptions = CsvOptions()
    keys: tuple[tuple[str, ...], ...] = ()


read = ReadOptions.from_dict({"csv": {"null_values": ["NA"]}, "keys": [["id", "day"]]})
print(read.csv.null_values, read.keys)  # ('NA',) (('id', 'day'),)
```

- `from_dict(data)` builds one from a mapping, such as parsed JSON. At any depth, a list is
  taken for a tuple and a mapping for a nested config, as JSON has neither. It refuses an
  unknown key (with the closest name) and names every missing required field, a nested
  config's too.
- `replace(**changes)` gives a copy, validated again.
- `to_dict()` gives a plain dict.
- `ModuleConfig` is the base for a module's config. It adds `scope` and `catalog`, both
  `str | None`.
- `ConnectorConfig` is the base for an engine's config, such as a database's:

```python
@dataclass(frozen=True, kw_only=True)
class OracleConfig(ConnectorConfig):
    service: str
    port: int = 1521


print(OracleConfig.from_dict({"service": "ERP"}).port)  # 1521
```

## Catalogs

A catalog is a module's own record store: one SQLite file that only that module opens. A
module subclasses `Catalog`, names itself in `NAME` and adds its tables as `MIGRATIONS`, a
tuple of SQL scripts. `Catalog(path)` opens the file at `path` with the class's migrations.
The base catalog has no tables of its own.

```python
import tempfile
from dataclasses import dataclass
from pathlib import Path

from toft.core.catalog import Catalog


class NotesCatalog(Catalog):
    NAME = "notes"
    MIGRATIONS = (
        "CREATE TABLE notes (id INTEGER PRIMARY KEY, title TEXT NOT NULL UNIQUE)",
        "ALTER TABLE notes ADD COLUMN done INTEGER NOT NULL DEFAULT 0",
    )


@dataclass(frozen=True)
class Note:
    id: int
    title: str
    done: int


path = Path(tempfile.mkdtemp()) / "notes.sqlite"
with NotesCatalog(path) as cat:
    with cat.transaction():
        cat.execute("INSERT INTO notes (title) VALUES (?)", ("read the design",))
        cat.execute("INSERT INTO notes (title) VALUES (?)", ("port the catalog",))
    print(cat.query("SELECT title FROM notes ORDER BY id"))
    print(cat.one("SELECT * FROM notes WHERE id = ?", (2,), row=Note))
    print(cat.execute("UPDATE notes SET done = 1 WHERE id = ? RETURNING id", (1,)))
```

```text
[{'title': 'read the design'}, {'title': 'port the catalog'}]
Note(id=2, title='port the catalog', done=0)
[{'id': 1}]
```

In toft a module opens its catalog with `NotesCatalog.for_tenant(tenant)`, which places it at
the tenant's `TOFT_HOME/tenants/<tenant>/catalogs/notes.sqlite`.

- **Read-only.** Open a tenant's catalog with `for_tenant`. Every path of a read-only
  context (personal, as a tenant session reads it) is a `toft.core.scoped_paths.ReadOnlyPath`, and
  a catalog at one is read-only however it is made: `for_tenant`, `Catalog(path)` or a path
  built from the context's `root`. (`Catalog(path, read_only=True)` asks for it outright.)
  It opens the file with SQLite's `mode=ro` (a URI that also reaches a UNC path) and
  `query_only`, so every write is refused (`CATALOG_READ_ONLY`). It never makes the file
  (`CATALOG_MISSING`), never migrates it (`CATALOG_OUTDATED`) and never switches it to WAL
  mode. The file's bytes stay as they were; reading a WAL file may leave its `-wal` and
  `-shm` files beside it, which the next writer tidies.

- **Opening.** The first use opens the file (`open()` does it early; a `with` block opens and
  closes it). A new catalog's folder is made at mode 0700 and its file at 0600, on Linux and
  macOS. It opens in WAL mode, with a 5-second busy timeout and foreign keys on. A catalog
  that deletes what must not be read back (run history's pruned logs) sets
  `SECURE_DELETE = True`: SQLite then overwrites deleted content with zeros.
- **A new catalog is made whole beside its place.** It is made and migrated in a file
  `.new-<id>` next to where it goes, flushed to disk once, and then moved in. So:
  - Two notebooks and the console may open a new catalog at the same moment, and none waits
    for another, however slow the disk is. Each makes one. The first one moved in is the
    catalog, and the others drop theirs.
  - Nobody sees half of a catalog, and a process killed on the way leaves none. Its
    `.new-<id>` files stay until any catalog in that folder is opened to write. A lock,
    `.new-<id>.lock`, tells them from those of a process still at work: the system drops it
    when its process ends. An open that looks at a lock its maker is just about to take gets it
    first; the maker then begins again under another name.
  - A failed migration of a new catalog leaves no file.
  - In three cases it is made in its place instead. The others then wait for it, as for a
    migration, and what a killed process made of it stays, for the next to go on with:
    - on a volume without hard links (exFAT on Linux or macOS), which can't promise that the
      move replaces nothing;
    - where an old catalog's `-wal` or `-journal` file still stands, whose pages SQLite would
      otherwise read into the new one;
    - where its name is a link to a file that is not there yet.
- **Migrations.** `PRAGMA user_version` counts the migrations a file has. Opening reads it
  first. When the file is behind (an older toft made it), each missing migration runs in its
  own `BEGIN IMMEDIATE`, which reads the version again under the lock, so two processes
  apply each step exactly once. A migration is never edited or removed once it is out:
  change a table with a new migration at the end. A migration holds no `BEGIN` or `COMMIT`
  of its own. What SQL can't say a subclass does in `migrated(version)`, with its own reads and
  writes, in the same transaction.
- **A damaged page.** Once a transaction reads one, SQLite refuses each write of it. `beside()` is
  the catalog through another connection, which only reads: what may be damaged is read there.
- **Transactions.** `transaction()` commits every write inside it, or none when the block
  raises. It does not nest. A write outside it is a transaction of its own. A Ctrl-C that ends a
  call leaves none open, wherever it comes, so what the call's clean-up writes is kept.
- **Rows.** `query` gives every row, `one` the first or None, and `execute` the rows a
  `RETURNING` clause gives (none without one). Rows are dicts, or `row(**columns)` when a
  row type is given: a dataclass, a `NamedTuple` or a `Config`. Values are bound with `?`,
  never formatted into the SQL.
- **Reads never wait.** In WAL mode a read goes ahead while another process writes, and
  opening an up-to-date catalog takes no lock. A write, and an open that must migrate, waits
  up to 5 seconds for the lock, and then is `CATALOG_BUSY`.
- **Keep a transaction short, and call no operation inside it.** Others wait until it ends. A
  child call inside it writes to catalogs of its own, run history's at least, and flushes each
  write to disk, so on a slow disk a few of them hold the others up for longer than 5 seconds.
  So a handler that calls one there is refused, `DISPATCH_IN_TRANSACTION`: call it first, and
  take the lock for your own rows. The refusal knows the calling thread's transactions
  (`held_catalog`), not one that is open on another thread.
- **Kept open between uses.** `with catalog.kept():` opens it at its first use and closes it at
  the end of the block, for uses that other work comes between: run history is written as a call
  starts and as it ends, and to open and close it takes longer than either. Between two uses it
  has no transaction, so nothing waits for it. `close_kept()` closes what this thread keeps so,
  until its next use: a restore calls it before it renames the level's folders, as its own run
  has the history open.
- **Windows.** A catalog's connection belongs to the thread that opened it. Close it (leave
  its `with` block) before deleting or moving its file: Windows refuses to delete an open file.
  While another program holds the file so that nobody may write it (a backup program; for a
  moment, the process that has just moved a new catalog in), an open waits for it, for 2 seconds
  at most. SQLite alone would open it to read only, and say nothing until a write fails; its
  `BEGIN IMMEDIATE` would keep nobody out. `held_to_write(path)` is that wait, for core code that
  opens a catalog with `sqlite3.connect` itself, as a backup does (`one_moment`). A process that
  was killed maps the catalog's `-shm` file for some milliseconds after its locks are gone, and
  SQLite refuses whoever opens the catalog in that time: an open waits for that too
  (`once_it_died`), as long, or as long as `brief_waits` says.
- **A catalog that a restore replaced.** A backup's copy takes the catalog's place, and the
  tenant's `temp/` and whatever runs stay as they are. A catalog with rows about those (what is
  in the trash, which sessions are open, which runs still run) defines `carry_over(today)`: it
  is called on the copy before it goes in, with today's catalog, or None when there is none that can
  be read. After a None its rows about `temp/` are the backup's, which holds no `temp/`: where it has
  any, it defines `forget_gone(temp)` too, which drops those of what is not there. `take_rows(today, table, where)` copies rows from it. So does one that keeps what a change
  replaced, for undo: no undo reaches over a restore. Storage's, sessions', runs', artifacts', the
  datasets', the pipelines', docs' and the tasks' do. Name the class in the module's
  `ModuleSpec.catalog`: a backup's catalogs are migrated and handed over by it.
  `tests/unit/test_module_catalogs.py` holds every module to both.
- **Tests skip fsync.** The root `conftest.py` sets `toft.core.catalog.SYNCHRONOUS` to `OFF`
  for the test process; toft itself and every process it starts keep `FULL`, which survives
  a power cut. A new catalog is flushed once, before it is moved into place, and a catalog
  that is there applies the setting before its first write.

| Code | Category | When | Hint |
|---|---|---|---|
| `CATALOG_TOO_NEW` | `UNSUPPORTED` | A newer toft migrated the file. | Upgrade toft; after an upgrade, start the console or the kernel again that runs since before. |
| `CATALOG_WAL_UNAVAILABLE` | `UNSUPPORTED` | SQLite cannot use WAL mode on this file system. | Keep `TOFT_HOME` on a local disk. |
| `CATALOG_MIGRATION_FAILED` | `INTERNAL` | A migration failed; it was rolled back and the file kept its version (a new one was not made). | Report the bug. |
| `CATALOG_BUSY` | `RESOURCE` | Another process held the lock past the busy timeout. | Try again in a moment. |
| `CATALOG_CORRUPT` | `RESOURCE` | SQLite cannot read the file. | Move it aside with its `-wal` and `-shm` files, then restore a backup. |
| `FOLDER_CLOSED` | `PERMISSION` | You may not look into a folder of `TOFT_HOME`, or read a file in it. Mostly a toft in a terminal opened "as administrator" (or with `sudo`) made it. Or a path outside `TOFT_HOME` that you gave is in such a folder. | Run the command that the hint names, which gives it back to you. Open the folder outside to your account, or give another path. |
| `CATALOG_UNAVAILABLE` | `RESOURCE` | The file cannot be opened or written: a full disk, no permission, a share whose files can't be locked. | Check space and permissions, or keep `TOFT_HOME` on a local disk. |
| `CATALOG_DUPLICATE` | `CONFLICT` | A write broke a `UNIQUE` or primary key. | Pick another name. |
| `CATALOG_CONSTRAINT` | `CONFLICT` | A write broke another rule: a foreign key, a `CHECK`, `NOT NULL`, a `STRICT` type, a trigger's `RAISE`. | Check the values given. |
| `CATALOG_STATEMENT_FAILED` | `INTERNAL` | Any other failure: bad SQL, a value SQLite cannot take. | Run the statement in the sqlite3 shell to see why. |
| `NESTED_TRANSACTION` | `INTERNAL` | A transaction started inside another. | Use the open one. |
| `CATALOG_NAME_MISSING` | `INTERNAL` | `for_tenant` on a subclass with no `NAME`. | Set `NAME`. |
| `CATALOG_READ_ONLY` | `PERMISSION` | A write to a read-only catalog. | Make the change where it can be written. |
| `CATALOG_MISSING` | `NOT_FOUND` | A read-only catalog whose file does not exist. | The first change makes it, where it can be written. |
| `CATALOG_OUTDATED` | `UNSUPPORTED` | A read-only catalog behind this toft's migrations. | Open it once where it can be written. |
| `LEVEL_MISSING` | `NOT_FOUND` | `catalog_path` of a level whose folder, or its `catalogs` folder, is gone: no catalog is read as empty there, and none is made. | Put the folder back where it was, or restore a backup. |

A caller turns the code into its own error: `CATALOG_DUPLICATE` from an insert becomes
`TENANT_EXISTS`, say.

**No catalog error quotes SQLite's text.** SQLite puts values in some of its messages: an
FTS5 query, a JSON path and a trigger's `RAISE` all quote what was bound. So every error a
catalog raises, from SQLite, from the file system or from a value SQLite cannot take, is a
`HandlerError` whose message names the file and the error's code (`SQLITE_CONSTRAINT_UNIQUE`,
`SQLITE_ERROR`, `Permission denied`), and the error SQLite raised is not chained to it. So
no value bound with `?` reaches an error, a result or run history.

## Tenants

Every operation but the tenant commands runs in a tenant, or in personal, your own level,
which toft keeps like a tenant (see [the tenants module](../tenants/README.md)). A call sees
its tenant as a `TenantContext(name, root, environment, archived, read_only=False)`: frozen,
and the `toft.dispatch.Tenant` the Dispatcher runs for. `read_only` marks personal as a tenant
session reads it: the Dispatcher refuses its S1 and S2 operations with `PERSONAL_READ_ONLY`
(`toft.core.personal.personal_read_only(name, operation)` builds that error), and its `root`, and so every path
made from it, is a `ReadOnlyPath` (see Catalogs). `temp_home` is the tenant whose temp holds
the temp scopes of the calls made there, when that is another one: the session's own tenant,
for personal read from it. It says where each module finds its things:

```python
from toft.core.tenant import TenantContext, resolve_tenant, toft_home

acme = TenantContext.at(toft_home(), "acme", environment="prod")
print(acme.catalog_path("vault").relative_to(toft_home()).as_posix())
print(acme.files_root.name, acme.temp.name)
```

```text
tenants/acme/catalogs/vault.sqlite
files temp
```

- **`toft_home()`** is `TOFT_HOME`, or `.toft` in the user's folder.
- **Names.** A tenant's name, and an environment's, match `^[a-z0-9][a-z0-9_-]{0,99}$` and
  are not a Windows reserved name. `toft.core.names.validate_tenant_name(name, what)` refuses
  any other with `INVALID_NAME`; the hint states the rule, and neither message nor hint
  repeats the name. `TenantContext` validates its name and environment when it is made, and
  `catalog_path(module)` validates the module name with the segment rule, so a catalog's path
  never leads out of the tenant's `catalogs/` folder.
- **In a runtime** a job's tenant is `TenantContext.for_runtime(name, environment, temp)`:
  its name, its environment and the call's temp folder (its `root` and `temp`). Catalogs and
  files stay in main, so `catalog_path` and `files_root` are `NOT_GRANTED`, with a hint to
  ask main for reads and let main make the writes (core names no dispatch API; the dispatch
  README says how a plugin declares them).
- **The tenant list** is `TenantCatalog`, one file for the whole home,
  `TOFT_HOME/tenants.sqlite`: name, display name, number, colour (a `TenantColour`, or a later toft's by name), status
  (`active` or `archived`), created and archived times, and each tenant's settings
  (`SettingRecord`). Its statements are its methods (`records`, `record`, `add`, which picks the
  number and the colour, `set_number`, `set_colour`, `set_archived`; `setting`, `setting_changed_by`, `has_settings`,
  `setting_sizes`, `keep_setting`). Every change is made in `changing()`, one transaction that also
  erases what the settings' changes replaced once their undo is over. Only the tenants module
  writes it, and only it reads a setting's value: any other reader asks for sizes. `read_tenants(home)` reads it, and
  makes nothing when there is none yet.
- **`resolve_tenant(home, requested=None)`** gives the context a session runs in: the
  tenant named, then `TOFT_TENANT`, then the only employer tenant that is not archived
  (personal is not counted). It refuses `TENANT_REQUIRED` (none chosen), `TENANT_NOT_FOUND` (with the close name) and
  `TENANT_LOCKED` (a tenant other than a set `TOFT_TENANT`; `locked_out(locked, fix)`
  builds it, for the tenant commands too). On a home with no tenant:

```python
from toft.core.errors import HandlerError

try:
    resolve_tenant(toft_home())
except HandlerError as e:
    print(e.code, "|", e.hint)  # TENANT_REQUIRED | Run: toft tenant create NAME
```

- **Another tenant's folder.** `toft.core.paths.refuse_other_tenant(home, own, path, label)`
  says where a path lies for tenant `own`, and refuses another tenant's folder with
  `OTHER_TENANT_PATH`, naming `label`, never the path. Personal's folder is not refused to a
  tenant: every tenant may read it. It asks `locate`, which decides by file identity and
  on-disk names, links followed: on a case-insensitive volume `TENANTS/Acme` is acme's
  folder.
- **Where a path really is.** To compare two real paths, take each from
  `toft.core.paths.real_path(path)` (text; `resolved(path)` gives a `Path`, and refuses a link
  that leads to itself) and ask `is_within(path, folder)` or `same_path(a, b)`.
  `really_within(path, folder)` does both for two paths as given. Never compare what
  `os.path.realpath` or `Path.resolve` says: on Windows a file that is moved or deleted as it
  is looked at is said to be where it went, or in another spelling (`\\?\C:\x`), and a file
  inside a folder reads as outside. `real_path` believes that a path leads elsewhere only when
  a link, a short name or a drive on its way leads there. Elsewhere than on Windows it is
  `os.path.realpath`.

## Paths

A handler holds a file or folder in one of three kinds of path, never as a bare `Path` or
text: the architecture checker (`scripts/architecture.py`) fails a module that opens, lists,
makes or removes a file any other way.

- **`ScopedPath`**: a path inside one scope (a named folder in the tenant's `files/`, see
  [storage](../storage/README.md)). Only storage makes one: `storage.path(scope, relative)`
  returns it as the call's `value`. The one exception is a runtime's side of the temp scope
  storage made for its call, `toft.dispatch.values.temp_scope` (`ticket_temp`, and
  `files.staged_file` for a file main staged there); the architecture checker refuses any
  other. It can never point outside its scope:
  - `..`, a root (`/x`, `\\host\share`, `\\?\C:\x`, `\\.\CON`) and a drive (`C:\x`,
    `C:x`) are `PATH_OUTSIDE_SCOPE` when it is made; `/` or `\` separate names on every
    platform;
  - a name Windows refuses or changes (`CON`, `nul.txt`, a trailing dot or space, a stream
    `a.csv:s`) is `INVALID_NAME`; a character that only looks like a refused one is a
    name like any other (`会议记录：2026.docx`, `Q＆A？.txt`), and every name is kept composed
    (Unicode NFC), so `é` typed as `e` and an accent names the same file;
  - a link or junction that leads out of the scope's folder, whenever it was made, is
    `PATH_OUTSIDE_SCOPE` at the use it would redirect: every use resolves the path again. A
    file that another program moves or deletes just then is gone, not outside: the use says
    so as for any missing file (`FileNotFoundError`);
  - a hard-linked file is not read (`HARD_LINKED_FILE`): its other name may be in another
    tenant's folder;
  - a pipe or a device is not read (`NOT_A_FILE`), and opening one never waits for whoever
    writes to it.

  It reads and writes itself (`open`, `read_bytes`, `read_text`, `write_bytes`,
  `write_text`, `iterdir`, `mkdir`, `unlink`, `rmdir`, `/`). `iterdir` lists every entry:
  one toft can't serve (`a:b` made on POSIX, a name another program wrote decomposed) comes
  with a `note` saying why, and each use of it is `INVALID_NAME`. For thousands of files,
  `files_at(names)` and `files_in_folders()` look at the way to this folder once, not once for
  each, and give the stat of every file they find; what is at a link is none. A write is atomic: staged
  beside the file, then moved into place in one rename. `open("w")` replaces what is there;
  `open("x")` writes only where nothing is (`FileExistsError`), also when a file came while
  this one was written. `open("rb", shared=True)` lets others move or remove the file while
  it is read, on Windows too, as POSIX does (a job's log, in a temp scope that goes when its
  call ends). `replace_from(staged)` and `create_from(staged)` move a staged file or
  folder in the same two ways; for many files, `HeldFolders().of(path)` holds each folder
  from one file to the next (`.move_in(source, path.name, new=True)`, `.create(path.name)`),
  which finds its real place once. `open("a")` or
  `open("r+")` is `WRITE_MODE_UNSUPPORTED`. One given to read refuses every write (`PATH_READ_ONLY`), and one
  in personal read from a tenant session refuses with `PERSONAL_READ_ONLY`. A `ScopedPath`
  has no `__fspath__`, so `open(scoped)` fails rather than skip the checks. It never changes
  once storage made it: setting or deleting any of its attributes (`path.writable = True`)
  is `PATH_FIXED`, so a path given to read stays one, and a copy of it is itself.
  `unlink(read_only_too=True)` deletes a read-only file on Windows too, as it is
  (`FileDispositionInfoEx`, Windows 10 1809 and later on NTFS; elsewhere the refusal stands):
  the read-only mark is one for every name of a hard-linked file, so its other names keep it.
  `unlink_if(same)` deletes a file only while it holds what was read of it: it is moved aside
  first, so words another program saves under its name meanwhile are never deleted with it.
  `is_link()` and `lexists()` look at the path itself, a link at its last name not followed,
  through `os_path_itself()` (the real folder holding it, checked, and its name); `exists()`,
  `is_file()` and `is_dir()` follow links. `replace_from(staged)` moves a file or folder storage
  staged on the volume into place in one rename, through the held folder.

  A library that opens a path itself (pyarrow, `zipfile`, `sqlite3`) gets one of two forms of
  it, checked when asked for; hand it on at once:
  - `os_path_to_read()`, the read form: a `ReadOnlyPath`, for a call that only reads;
  - `os_path_to_write()`, the write form: refused with `PATH_READ_ONLY` (or
    `PERSONAL_READ_ONLY`) unless the path may be written, which storage grants only to the
    scope's owner, and with `HARD_LINKED_FILE` for a file with other names, since a library
    writes in place.

  Both refuse a hard-linked file (`HARD_LINKED_FILE`); `refuse_hard_link()` refuses one
  without handing a form on, for a plan that checks a source before any runtime reads it
  (`planner.resolve_source`).

  The runtime can refuse only the write form: a library handed the read form could still
  write by its path. The architecture checker closes that side: in a call that may write
  (`open` in a write mode, `os.remove`, `shutil.*`, `sqlite3.connect`, ...) only the write
  form counts as a scoped path (see "What the architecture checker finds" below).
  `sqlite3.connect` has a read form of its own: `read_only_uri(form)`, taken as a URI
  (`uri=True`), opens the file read-only (`mode=ro`), so it takes the read form.
  `read_only_uri(form, immutable=True)` also makes nothing beside the file (no -wal or
  -shm) and takes no lock, for a file that is someone else's (db's SQLite profiles):
  SQLite then reads the file alone, and the caller checks it did not change meanwhile.
- **`OutsidePath`**: a path outside `TOFT_HOME`, taken only by the operations that bring
  files in or send them out (`storage.copy_in`'s `source`, `files.fetch_*`'s `outside`,
  `vault.export`, `vault.import`, a backup's `dir`, an SQLite profile's database file:
  `db.sqlite`'s `database`, the SQL of a query: `query.save`'s `file`, a parcel's file, the
  folder that one is written to, and the folder in which `parcel.doctor` looks for a half one and
  deletes it: `parcel.half`, `parcel.clear`): a params field typed `OutsidePath`, which the architecture
  checker allows only on the params classes it lists. The field declares
  what it reaches in its metadata, an `Outside`:

  ```python
  source: OutsidePath = field(metadata={"help": "A file to copy in."})  # a file, read
  drop: OutsidePath = field(
      metadata={"help": "A folder to write into.", "outside": Outside(folder=True, write=True)}
  )
  ```

  A field that also takes a scope's file as `SCOPE:PATH` (`storage.copy_in`'s `source`)
  declares `Outside(scope_paths=True)`: the Dispatcher leaves a value of that shape
  (`scope_path`: a scope name, a colon, a path; `C:\x` is a drive, `./x:y` an outside file)
  unbound, whatever the working folder, and the handler reads it in the scope. Used as an
  outside path, it is `OUTSIDE_PATH_UNBOUND`.

  It reaches exactly what was given: the file, or the folder and what is inside it. `parent`
  never climbs above it, `/` below a file and a link inside that leads out are
  `PATH_OUTSIDE_GIVEN`, and a write (or a removal) without `write=True` is `PATH_READ_ONLY`.
  The Dispatcher binds it to the call's tenant before the handler runs (and the planner a
  planned child's, while planning), and each use checks it again, links followed: one in another tenant's folder is `OTHER_TENANT_PATH`, one
  anywhere else in `TOFT_HOME` (personal's folder included, which a session reads as
  `s.personal`) or a folder holding it `INSIDE_TOFT_HOME`. A hard-linked file is
  `HARD_LINKED_FILE` only on `TOFT_HOME`'s volume: a hard link can't cross volumes, and files
  uv installs or `git clone --local` makes elsewhere have several names. A runtime has no
  `TOFT_HOME` to check against, and never guesses one: main sends what it found binding each
  path (`placement()`: its folder, real path, the identity of what it named, `TOFT_HOME`'s
  volume) in the ticket's `outside`, the runtime binds the path from that (`placed()`), and a
  use there refuses another file than main checked (`PATH_OUTSIDE_GIVEN`). A path main did
  not bind is `OUTSIDE_PATH_NOT_PLANNED` in a runtime. Errors name the param, never the path; run history keeps the path as it was given. `absolute` is the
  path as it was bound (absolute, `~` expanded, links not followed), for a call that takes
  an outside path as text and checks it itself (`planner.stage` hands it to
  `storage.copy_in`). Two questions look
  above what was given and answer only yes or no, for a file about to be made:
  `holder_exists()` (is the folder that would hold it there) and `in_git_worktree()` (is
  there a `.git` folder or file in that folder or any above it; `vault.export` refuses one,
  as git holds source only).
- **`ReadOnlyPath`**: a `Path` that refuses its own writes (`write_text`, `mkdir`,
  `unlink`, `rename`, `open("w")`, ...) with `PATH_READ_ONLY`. Every path of a read-only
  tenant context is one (see Tenants).

```python
from toft.core.errors import HandlerError
from toft.core.scoped_paths import relative_parts

print(relative_parts("raw\\2026//./a.csv"))  # ('raw', '2026', 'a.csv')
for bad in ("../acme", "C:\\Windows", "CON"):
    try:
        relative_parts(bad)
    except HandlerError as e:
        print(e.code)  # PATH_OUTSIDE_SCOPE, PATH_OUTSIDE_SCOPE, INVALID_NAME
```

A link swapped in while a path is used: a use checks the path, then acts, and another
program that can write in the scope could swap a folder for a link between the two. So what a
use does is held to the folder it checked:

- a write holds the file's folder from first to last, and checks the staged file is in it as
  soon as it is made (on Windows by the path its handle gives); one that is not is dropped
  where it is, by that path, and the write is refused;
- a read checks the file it opened is the one meant (on Windows by its handle's path; on
  POSIX it is opened next to the held folder without following a link);
- deleting a file or folder and making a folder act in the held folder too.

POSIX holds a folder by a handle reached from the root of the file system one name at a
time, without following a link, and acts next to it: a link swapped in for the scope's own
folder, or for a folder above it, is refused too (a folder above the scope that toft may
not read, one of the system's, is passed by its path; Linux needs no read right to pass
one). Windows holds it with a handle that shares no
deletion, so neither it nor a folder above it can be moved or removed meanwhile, and checks
what it made. Measured on Windows (`tests/unit/core/test_scoped_path_race.py`, run for
15 seconds: a second process swapping a folder in the scope for a junction to a folder
outside, 2,877 times, against 5,815 writes and reads): before, 153 staged files landed
outside the scope, 772 were left inside it, and 3 reads returned the outside file; after
(3,672 swaps), none.

What is left: `exists`, `is_file`, `is_dir`, `stat`, `iterdir`, `files_at` and
`files_in_folders` go by path, so a swap can make one answer about the outside folder (its
names, sizes and times, never its contents; each entry is checked again when used). A form handed to a library (`os_path_to_read()`,
`os_path_to_write()`) is opened by the library, by path. On Windows, a delete of a name that
is missing, in an empty folder made a junction between the check and the call, would delete
the name outside. And a folder moved out of the scope while held is acted in where it went
(POSIX).

### What the architecture checker finds

`scripts/architecture.py` reads each module's and plugin's code (not storage's or the tenant
module's, which place folders themselves) and reports a finding under its own rule, `raw
path` or `outside path`, with the line and the fix. It finds:

- a path built from a value (`Path(...)`, `P(...)` for `Path as P`, `pathlib.Path`,
  `os.path.join`, `tempfile`), and a ScopedPath or OutsidePath made outside storage;
- a file call given anything but a form of a scoped path: `open`, `builtins.open`,
  `io.FileIO`, `gzip`/`bz2`/`lzma`/`tarfile`/`zipfile`, `os.listdir`, `os.remove`,
  `os.rename`, `os.utime`, `os.chmod`, `shutil.*` (archives too), `sqlite3.connect`, the
  core's `move_new_file`, by position or by keyword. Where the call may write (a write mode,
  a mode that isn't a constant, a removal, a copy's target), only the write form; elsewhere
  either form.
  `sqlite3.connect` may write, so it takes the write form, or the read form through
  `read_only_uri(form)` with `uri=True` (`READ_ONLY_URIS`); without `uri=True` the URI is
  taken for a file's name, and the read form is refused there. A file a scoped path opened
  (`with p.open("rb") as fh`), a file in memory (`io.BytesIO()`) and a name annotated as an
  open file (`sink: IO[bytes]`) are no paths, and go anywhere;
- a path derived from a form (`form / "x"`, `form.parent`): a form is given as it is;
- a program run (`subprocess.*`, `os.system`, `os.exec*`, `os.spawn*`) with any value but a
  constant or a write form;
- a file call named without being called (`functools.partial(open, ...)`,
  `map(os.remove, ...)`), reached with `getattr(os, "remove")`, or code run from text
  (`exec`, `eval`);
- a library function, reached through an import, given a path written as text
  (`pq.read_table("/etc/x")`, `f"{root}/x"`, `root + "/x"`, `C:/...`);
- a tenant's own folders read (`root`, `files_root`, `temp`, `folders`, `catalog_path`),
  through `self.context.tenant`, a name bound to it, or a `TenantContext` parameter, and
  what such a folder lists;
- a catalog opened at a path (`Catalog(path)`) instead of `XCatalog.for_tenant(tenant)`;
- an `OutsidePath` field in a params class `OUTSIDE_FIELDS` does not list.

Under its own rule, `path access`, and in storage's code too, it finds a path's access
changed after storage made it: `.writable` or `.read_only` assigned or deleted on anything
but `self`, `setattr(path, "writable", ...)`, and `object.__setattr__` or
`object.__delattr__` on anything but `self`.

A parameter counts as a scoped path when its annotation says only that (`ScopedPath`,
`ScopedPath | None`, `list[ScopedPath]`, as text too; `str | ScopedPath` does not). One with
no annotation counts when its function is called in the same file and every call gives it
a scoped path; otherwise a finding on it says to annotate it.

What it can't see, so a review must:

- an annotation that lies (`x: ScopedPath = root + "x"`): the checker believes it;
- a `str` param handed to a library (`pq.write_table(t, p.target)`): a field typed `str` may
  hold a path, and only text the checker can read (`"/etc/x"`, `f"{root}/x"`) is one;
- a params class made while toft runs: the toolkit plugin makes a kit's from its script
  (`toft_toolkit/params.py`), so the `OutsidePath` it gives each input file is not listed;
- an attribute named like a path field (`target`) of another class in the owner's files:
  attributes are matched by name, not by type;
- a method of an object a library made (`frame.to_csv(root + "/x.csv")`): only functions
  reached through an import are checked for text paths;
- what a library does with a form it is given: it opens the path again itself (see the race
  above);
- `read_only_uri` rebound (`read_only_uri = other`, or another function imported under that
  name): `sqlite3.connect(read_only_uri(form), uri=True)` counts as a read by the name;
- SQL run on a connection it allowed: an `ATTACH` or a `PRAGMA query_only = OFF` writes
  through a connection opened to read. The checker sees the open, never the SQL; a
  connection that runs a caller's SQL refuses changes itself (db's SQLite authorizer).

## Expressions

An expression is how a pipeline step names a value or a condition (`map`, `filter`) and how a
check's `expect` rule says what each row must meet. It looks like Python, but toft only reads
it, with Python's `ast`, and writes DuckDB SQL from it (`toft.core.dsl`); nothing in it ever
runs as Python. Anything the language does not have is refused with `EXPRESSION_INVALID`
before DuckDB sees it, and the hint names the close column, variable or function names.

```python
from toft.core.dsl import to_sql

paid = to_sql("upper(trim(status)) in ('OPEN', 'PAID') and amount >= 0", ["status", "amount"])
print(paid.sql)  # ((upper(trim("status")) IN ('OPEN', 'PAID')) AND ("amount" >= 0))
```

**What an expression is made of:**

- a column, by its name (`amount`), in plain letters: a look-alike letter, such as a
  fullwidth one, is refused, as Python would read it as another name;
- text (`'paid'`, or `"paid"`: in quotes of either kind it is never a column's name), a number
  (`12`, `-2.5`, `1e6`) or `None`, which is SQL's NULL. There is no
  `True` or `False`: a boolean column alone, or a comparison, is a condition. A number with
  more digits than it would keep is refused: `cast('0.12345678901234567890', 'decimal(38,20)')`
  keeps them all. In a contract that is stored already it is read as it always was, as Python's
  nearest number (`stored=True`);
- a variable, `:since` (see "Variables" below);
- a call to one of the functions below, with positional arguments only (`round(amount, 2)`);
- a calculation with `+`, `-`, `*` and `/`, or `-` before a value (`price * qty - discount`), in
  brackets where needed (see "Arithmetic" below);
- a comparison, `==`, `!=`, `<`, `<=`, `>` or `>=`, one per pair of operands (`a < b < c` is
  refused). `x == None` is SQL's `x IS NULL`, and `x != None` its `IS NOT NULL`. Numbers of two
  types are compared as they are (see "Numbers of two types" below);
- `in` and `not in` a tuple or a list of values (`status in ('open', 'paid')`, `id in [1, 2]`)
  or a list variable (`id in :ids`);
- conditions joined by `and`, `or` and `not`, in brackets where needed. These words are lower
  case, as Python's are: `IN`, `AND`, `OR`, `NOT` and `IS NULL` are refused, with the word to
  write in the hint.

There is no other operator (`%`, `//`, `**`: write `floor(a / b)` and `power(a, b)`), no
attribute or index (`name.upper()`, `name[0]`), no lambda, no subquery and no keyword
argument. A function's name is written as the list has it: `TRIM(x)` is refused, with
`trim` in its hint. An expression reads one row: what takes many, such as `sum` or `rank`, is for
the pipeline's steps `group_by`, `pivot` and `window`, and refused here with the step in the hint.

**A condition that names nothing** is the same for each row: `"Unit price" > 5` compares a text, and
`1 == 1` two numbers. `parse` and `to_sql` take it, and `Expression.constant_conditions` gives each
one: a comparison, a call that gives true or false (`Function.condition`), and what `and`, `or`,
`not` and `case` take, that names no column, no variable and no lookup. A pipeline's steps refuse
them, and so do `dataset.check` and a new contract, with the column's name in the hint:
`meant_columns` finds the columns that the texts in one are the names of. A contract that is stored
keeps such a rule.

| Group | Functions |
|---|---|
| Strings | `trim(x)`, `upper(x)`, `lower(x)`, `lpad(x, width, fill)`, `rpad(x, width, fill)`, `replace(x, old, new)`, `regexp_extract(x, pattern)` and `regexp_extract(x, pattern, group)` (a whole number literal), `regexp_replace(x, pattern, new)` (the first match) and `regexp_replace(x, pattern, new, 'g')` (every match; the options are a text literal), `split(x, separator)` (a list), `concat(a, ...)` (one or more), `length(x)`, `substr(x, start)` and `substr(x, start, count)`, `starts_with(x, prefix)`, `ends_with(x, suffix)`, `contains(x, part)`, `slice(x, start, end)` (from 1, both ends kept; on lists too) |
| Numbers | `round(x)` and `round(x, digits)`, `floor(x)`, `ceil(x)`, `abs(x)`, `safe_divide(a, b)` (NULL when `b` is 0), `power(x, y)`, `sqrt(x)`, `ln(x)`, `log10(x)`, `exp(x)` |
| Types and dates | `cast(x, 'decimal(12,2)')` (varchar, integer, bigint, double, boolean, date, timestamp or decimal(p,s), in any case, with `p` from 1 to 38 and `s` from 0 to `p`), `parse_date(x, '%Y%m%d')` (a date), `parse_timestamp(x, '%Y-%m-%d %H:%M')`, `strftime(x, '%Y-%m')` (a date as text), `date_trunc('month', x)`, `date_add(x, n, 'day')` (a timestamp), `date_diff('day', start, end)`, `extract('year', x)`. A format is a text literal; a unit is one of `year`, `quarter`, `month`, `week`, `day`, `hour`, `minute`, `second`, and `extract` also takes `dayofweek` (Sunday is 0), `dayofyear` and `epoch` |
| Conditions | `case(when, then, ...)` and `case(when, then, ..., otherwise)` (`case(amount > 100, 'big', amount > 0, 'small', 'none')`), `coalesce(a, ...)` (one or more), `nullif(a, b)`, `between(x, low, high)` (both ends kept), `is_null(x)`, and `in` |
| Hashing | `md5(x)`, `sha256(x)` (hex text) |
| JSON | `json_get(x, '$.a.b')` (the value as text, see "JSON in a text" below), `json_valid(x)` (whether a text is JSON), `parse_json(x)` (the whole text read as JSON, see there too), `to_json(x)` (any value written as JSON, see there too) |
| Lists | `list_contains(l, value)`, `list_distinct(l)` (in no set order), `len(l)` (and `slice`) |

A call becomes its DuckDB function (`split` is `string_split`, `json_get` is
`json_extract_string`, `slice` is `array_slice`) and gives what DuckDB gives: `date_add` on
a date gives a timestamp, for one. The SQL is toft's own only where DuckDB would round a number to the
type of another, and where it reads JSON.

### JSON in a text

`json_get(body, '$.customer.id')` is the value at that path, as a text: null when there is none, or a
null. A list or an object comes as JSON.

- **A value has every digit that it has in the text.** DuckDB reads a number with a point as a
  DOUBLE: `19.990000000000000000001` became `19.99`. A number of less than 16 signs loses nothing and
  is written as DuckDB writes it: `1.50` is `1.5`, and `1e3` is `1000.0`.
- **A text that is no JSON ends the step or the rule** with `JSON_INVALID`, and the error says how many
  rows have one. To go on, say what such a row is to be: `case(json_valid(body), json_get(body, '$.no'))`
  is null for it. Or leave these rows out in a `filter` step before it, with `json_valid(body)`;
  `not json_valid(body)` finds them. DuckDB works out the `json_get` for no row that the `case` keeps
  from it. An `and` is not safe, as DuckDB may work out both of its sides for each row: in place of
  `json_valid(body) and json_get(body, '$.no') == 'A-1'`, write
  `case(json_valid(body), json_get(body, '$.no') == 'A-1')`.
- **JSON is what the standard has.** `NaN`, `Infinity`, a comma after the last value, a byte order mark
  and an empty text are no JSON, though DuckDB takes the first three. `json_valid` of a null is null.
- **A key that an object has twice** ends the step or the rule too, with `JSON_KEY_TWICE`: one reader
  takes the first of the two, another the last. Only the keys on the path count, but with a `*` in the
  path, or a path that is no text literal, no object in the text may have one twice. `json_valid` says
  nothing of it. Where the first is the right one, say so in SQL, where `json_extract_string` takes it.
- **To go on in a pipeline, and still hear of such rows,** take the values with the step `json_flatten`
  (`keys=["no", "customer.id"]`): a row it can't read has nulls, and a warning says how many there are.
- **A path** goes from the whole text, `$`, down: `$.a.b`, `$.lines[0].sku`, `$."order lines"` for a key
  with a blank or a sign in it. One with a `*`, `$.lines[*].sku`, gives a list of texts.
- **What it costs:** some 0.2 s more for a million rows of 200 characters, for each `json_get`, and
  1.6 s when each row has a number of 16 signs or more, or the path a `*`. DuckDB holds some 2,000
  rows for each function that reads JSON, so a `case` with `json_valid` takes the memory of two.
  With texts of 100 kB, leave the broken ones out in a `filter` step before.

`parse_json(body)` is the whole of the text as JSON, as DuckDB's `json` writes it: with no blanks
between its parts, and `1.50` as `1.5`.

- **Every digit stays.** `{"a": 19.990000000000000000001}` is `{"a":19.990000000000000000001}`, where
  DuckDB gives `{"a":19.99}`. Only a number that DuckDB would round stands as the text has it. One
  that loses no digit is as DuckDB writes it, however long it is: `19.9900000000000000` is `19.99`,
  and `1.2345678901234567e5` is `123456.78901234567`. So where a pipeline stored, compared or hashed
  what `parse_json` gave before toft did this, it gets another text only where digits were lost.
  (`json_get` gives these two as the text has them: the same number, written in another way.)
- **A text that is no JSON** ends the step or the rule with `JSON_INVALID`, as for `json_get`, and is
  guarded in the same way: `case(json_valid(body), parse_json(body))`.
- **A key that an object has twice** stays there twice: nothing is taken, so nothing is lost.
- **Of a value that is no text,** such as a struct, it reads the JSON that `to_json` makes, and
  refuses what that refuses.
- **To take one value** `json_get(body, '$.a')` is enough, with no `parse_json` in it.
- **What it costs:** some 0.2 s more for a million rows of 200 characters, and about 1 s more for each
  million numbers of 16 signs or more in them, or 2 s where such a number would lose digits. So 16,000
  lists of 1,500 floats take 22 s, where DuckDB takes 3 s. The memory is what DuckDB needs; only rows
  with a number that would lose digits take two to four times as much.

`to_json(x)` is any value written as JSON: a text in quotes, a struct as an object, a list as a list.

- **A value that is JSON already** goes in as it is, with no quotes round it and with every digit:
  what `parse_json` gives, a column of the type JSON, and a list, a struct or a map that holds one.
  DuckDB reads such a value again, so its `to_json` gives `19.99` for `19.990000000000000000001`.
  Here too only a number that would lose digits is written in another way than DuckDB's.
- **A NaN or an infinite number** ends the step or the rule with `JSON_INVALID`, and the error says how
  many rows have one: JSON has no way to say either, and what reads the text next would refuse it. So
  it is in `to_json`, and in `json_get` and `parse_json` of a value that is no text, however deep the
  number stands in a list, a struct or a map. `json_valid` of such a value is false, so
  `case(json_valid(s), to_json(s))` is null for it, and `not json_valid(s)` finds the rows. DuckDB's own
  `to_json`, in a step in SQL, writes `NaN` and `Infinity`.
- **What it costs** is nothing for a value with no JSON and no FLOAT or DOUBLE in it. With one of
  these it is some 0.1 s more for a million numbers, 0.2 s for a million rows of 200 characters, and
  twice the time for long lists of them. For one that is JSON it is what `parse_json` costs, and for
  JSON in a list up to five times that.

### Numbers of two types

DuckDB makes one type of two numbers before it compares them or takes one, and rounds what does
not fit it, without a word: `coalesce(price, total)`, a `DECIMAL(12,4)` beside a `DECIMAL(38,2)`,
would make 1.2350 into 1.24. In a step and in a rule no digit is lost:

- **`coalesce` and `case` give the number itself,** and `concat` of lists each number in them. The
  type has the most places of any of the values and 38 digits in all, here `DECIMAL(38,4)`; it is a
  `DOUBLE` when one of them is a `DOUBLE`. A number that this type has not fails
  (`VALUE_NOT_TAKEN`), and the hint has the cast to write: `coalesce(n, f)` with 9007199254740993 in
  a `BIGINT` beside a `DOUBLE`, which keeps some 15 digits. A value that is not taken fails nothing.
  A `UBIGINT` beside a number that may be negative makes a `DECIMAL(20,0)`, as a file has no `HUGEINT`.
- **`==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `between`, `nullif`, `list_contains` and `contains`
  compare the numbers as they are:** 1.2350 is not 1.24, and 9007199254740993 is more than the
  `DOUBLE` 9007199254740992. Beside a decimal, a fraction in a `DOUBLE` or a `FLOAT` is the one it is
  written as, `19.99`.
- **A text beside a number is read as one,** as DuckDB does it, but with all its digits:
  `total == '1.2350'` is false for 1.24. When the two differ only past the 38 digits of a decimal,
  `<` and the like can't tell which comes first, and fail (`VALUE_NOT_TAKEN`).
- **Numbers inside lists, structs and maps go the same way,** each with the one in its place. `<` of
  two that differ only in digits that one of them has not fails too.

To round, say so: `coalesce(cast(price, 'decimal(38,2)'), total)`. Where nothing can be lost, the
SQL and its type are DuckDB's own, as for `coalesce(price, 0)`. A calculation has rules of its own,
which come next.

### Arithmetic

`+ - * /` bind as they do in Python and in school: `a - (b - c)` and
`a - b - c` are two calculations. The types are DuckDB's, and what goes wrong is an error, never
another number. A call gives what DuckDB gives, so `cast('2026-03-01 11:30 PM', 'timestamp')`
drops the `PM`, and an offset too: use a pipeline's `cast` step for text like it.

| Calculation | What it gives |
|---|---|
| whole number `+ - *` whole number | exact, in the wider of the two types: `id + 1` stays a BIGINT. Two literals are INTEGERs. |
| anything `/` anything | a DOUBLE: `7 / 2` is 3.5, never 3. It keeps some 15 digits, of a decimal and a long whole number too: round what you compare. |
| decimal `+ - *` decimal or whole number | an exact decimal: `price * qty` has the digits after the point of both. |
| a number written with a point, `0.1` | a decimal, exactly one tenth. Beside a DOUBLE it is one: `d + 0.1`. |
| a whole number past 64 bits, `12345678901234567890123`, written or a pipeline's variable | a decimal of its own digits, `DECIMAL(23,0)`, with each of them *(2026-12-30, ticket 99: alone in a column it was rounded to a DOUBLE as it went to a file)*. To append it to a column that is a `DOUBLE` since then, write `cast(:v, 'double')`. A variable that gets longer numbers from run to run is `cast(:v, 'decimal(38,0)')` from the first one on: a column takes no more digits than it was made with. |
| a number under 0.0001, or of 10^16 and up with a point or an `e` (`1e-20`, `0.00001`, `1e16`) | a DOUBLE, some 15 digits. |
| DOUBLE with anything | a DOUBLE. NaN and infinity that are in the data stay what they are: `nan + 1` is NaN, and a DOUBLE too large beside one is no error. |
| FLOAT with anything but a DOUBLE | a FLOAT, some 7 digits: `f + 0.1`, `f / 3` and a FLOAT with a decimal too. `cast(f, 'double')` first keeps 15. |
| unsigned with signed | a type that holds both; for a UBIGINT that is a HUGEINT, which a file of a pipeline's step holds as a DOUBLE. Cast one side to keep every digit. |
| date `+` or `-` a whole number | the date so many days later or earlier. The number is an INTEGER: `day + cast(n, 'integer')` for a BIGINT. A date `+` a time is the timestamp. |
| date `-` date | the days between them, a BIGINT. |
| timestamp `-` timestamp | an interval, which no table keeps: `extract('epoch', b - a)`, or `date_diff`. |
| null on either side | null, whatever the other side is: `a / b` too, with `a` null and `b` 0. |
| text, a boolean, date `+` date | refused, by the types' names: `concat(a, b)` joins text, `case(paid, 1, 0)` counts a condition, and `date_add` moves a timestamp. |
| a list | refused. DuckDB's `+` joins two: `concat(a, b)` does. |
| `/` by zero | the error `DIVISION_BY_ZERO`. `x / 0` as it is written is refused before that (`EXPRESSION_INVALID`), `None / 0` too. `safe_divide(a, b)` gives null there. A divisor that is a calculation is worked out first, so its own error comes even when `a` is null: `a / (b / c)` with `c` 0. |
| too large for its type | the error `NUMBER_OVERFLOW`, for a whole number, a decimal, a date and a DOUBLE alike: `100 + 100` of two TINYINTs, `5 - 6` of two unsigned ones. Cast a side first: `cast(a, 'bigint') * b`. |

Both errors say where the expression stands (a step's arg, a rule's place) and never a value. One
row is enough: the step or the rule fails. To calculate only where it can be done, use a call:
`case(b != 0, a / b, 0)`. `b != 0 and a / b > 2` is not safe, as DuckDB may work out both sides of
an `and` for each row.

Each calculation is tested once, however long it is. The tests cost some 0.02 s for a million rows.

### Variables

A variable is `:` and a name of letters `a`-`z` (either case), digits and `_` that starts
with a letter, with nothing between: `:since`. A colon inside text (`'10:30'`) is text. Each
variable has a kind, given with the expression:

- **`scalar`**, one value, goes wherever a value goes (`updated_at > :since`). It is the
  DuckDB parameter `$since`, bound when the SQL runs.
- **`list`**, many values in a Parquet file whose one column is `v`, goes only after `in` or
  `not in` (`customer_id in :ids`). It is a subquery over the file, whose path is the
  parameter `$ids`; a file without a `v` column is an error when the SQL runs. A NULL in the
  list means `not in` is never true, as in SQL.

A variable's value is never written into the SQL: `to_sql` is given each variable's kind,
never its value, and `Compiled` names what to bind (`scalars` and `lists`, each in the order
the expression first uses it). Two variables whose names differ only in case are refused,
as DuckDB reads `$a` and `$A` as one parameter. A check's `expect` rule has no variables: one
that names one is refused when the rules load.

```python
from toft.core.dsl import to_sql

recent = to_sql(
    "updated_at > :since and customer_id in :ids",
    ["updated_at", "customer_id"],
    variables={"since": "scalar", "ids": "list"},
)
print(recent.sql)
# (("updated_at" > $since) AND ("customer_id" IN
#   (SELECT "_list"."v" FROM read_parquet($ids) AS "_list")))
print(recent.scalars, recent.lists)  # ('since',) ('ids',)
```

### Lookups

In a pipeline's step, `lookup('vat_rate')` is the value kept under that name in the lookups
(`toft lookups get vat_rate`): one text, number or yes/no.

- **The name is a text literal.** `lookup(:which)` and `lookup(code)` are refused, so an
  expression says before it runs which lookups it reads (`Expression.lookups`), and
  `rename_lookups` gives the text with another name in each one's place.
- **Its value is bound, never written into the SQL:** as the parameter `lookup_parameter(name)`,
  beside the variables (`Compiled.lookups`).
- **Only a caller that reads lookups takes one,** and says so (`lookups=True`). A
  check's `expect` rule and a direct function ask nobody for a value, so they refuse it.

## Contracts

`toft.contracts` holds the shapes toft writes down and reads back, such as `ExecutionResult`
(see [its README](../contracts/README.md)). Every contract has a schema version, and its
reader follows one rule: it ignores a field it does not know and refuses any other schema
version. Adding a field with a default keeps the version; removing a field or changing what
one holds needs a new version.

## The small helpers

```python
import sys

from toft.core.ages import now, own_stamp, parse_age, parse_moment, stamp
from toft.core.ids import new_id
from toft.core.names import validate_segment, slug
from toft.core.sizes import human_size
from toft.core.terminal import is_terminal

print(len(new_id()))  # 26
print(validate_segment("erp-2"))  # erp-2
print(slug("My ERP"))  # my-erp
print(human_size(3650722202))  # 3.4 GiB
print(now().tzname())  # UTC
print(parse_age("2d", "since"))  # 2 days, 0:00:00
print(parse_moment("2026-12-01T10:30+01:00", "since"))  # 2026-12-01 09:30:00+00:00
print(stamp(parse_moment("2026-12-01T10:30+01:00", "since")))  # 2026-12-01T09:30:00.000+00:00
print(own_stamp(now()) == own_stamp(now()))  # False, in the same moment too
print(is_terminal(sys.stdin))  # False when stdin is a pipe, a file or < NUL
```

- **Names.** A scope segment matches `^[a-z0-9][a-z0-9_.-]{0,99}$`, does not end in a dot
  (Windows drops it), and is not a Windows reserved name: `con`, `prn`, `aux`, `nul`,
  `com0`-`com9`, `com¹`-`com³`, `lpt0`-`lpt9`, `lpt¹`-`lpt³`, `conin$`, `conout$` and
  `clock$`, in any case and with any extension (`CON.txt`). `validate_segment` refuses any other
  with `INVALID_NAME`. Its message says what was wrong and its hint states the rule; neither
  holds the name given. `slug(name)` gives the closest name that follows the rule, for a
  caller that offers one. A tenant's name (and an environment's) follows the same rule
  without the dot: `validate_tenant_name`, `TENANT_NAME_RULE`.
- **Progress.** `Progress(total)` writes `copying 1.2 GiB of 3.4 GiB (35%)` at most once a
  second as `add(count)` is called, then `copied 3.4 GiB` at `finish()`. It writes only to
  stderr, and only when stderr is a terminal: a pipe, a log or a notebook gets nothing.
- **Terminals.** `is_terminal(stream)` says whether a person types at `stream`: a tty, and on
  Windows a console too, since Windows calls the null device (`< NUL`) a tty. The CLI asks
  for missing values, and storage before a large copy in, only at one.
- **Classification.** `strictest(*levels)` is the strictest level given (`internal` when
  none is). `check_classification(value, target, allow, scope=)` is the check every write
  into a scope makes: data stricter than the scope's level (`internal` when it has none) is
  `CLASSIFICATION_BLOCKED`, whose hint names `--allow-classification` and the
  `toft storage mark` that raises the scope; an `allow` that covers the data lets it through
  and gives back the override to record (`{"value", "scope", "allowed"}`). What a query over the
  lakes gives is as strict as the strictest lake it can see, whether it reads that one or not:
  `lakes_seen` are those (all but the archived), and `strictest_lake` is the level, with the lake.
- **The time** is `ages.now()`, in UTC, and never `datetime.now()`: then a test that sets the clock
  (`toft.testing.clock_at`) has set it for all of toft in its process, in every thread.
  `now().astimezone()` is the owner's own time, and `.date()` of that their day; a handler that means the
  day of its call takes `context.called_at`. A catalog keeps a time as `stamp(now())`. One that is
  compared later, to tell whether the thing was changed since it was seen, is an `own_stamp(now())`:
  the same time, with six digits more that tell it from every other, as two changes may come in one step
  of the clock, and a clock may be put back. `time_of` gives the time of one alone. What stays on the computer's clock all the same, and where
  such a test mixes the two, stands in the text of `clock_at`.
- **Ruff refuses another clock** (`TID251`) in toft and its plugins: `datetime.now()`, `date.today()`,
  `time.time()`, and what reads the clock when it is given no moment, as `time.localtime()`. A line that
  means the computer's own, or gives the moment, says so: `# noqa: TID251`, and why. Ruff can't see the
  class once a variable holds it (`D = datetime`, `type(at).now()`) or another clock put into
  `ages._CLOCK`, and in tests it refuses none of this, `use_clock` neither.
- **Ages** are a whole number of up to 5 digits and a unit: `s`, `m`, `h` or `d`. Anything
  else is `INVALID_PARAMS`, with examples in the hint. A **moment** (`--since`, `--before`) is
  an age back from now or an ISO time (`2026-12-01`, `2026-12-01T09:30`), in local time
  unless it names a zone, given back in UTC; anything else is `INVALID_PARAMS`, naming the
  field only, and so is a time with no UTC time (the first hour of year 1 east of UTC).

## Tests

```sh
uv run pytest tests/unit/core
```

A change here is a core change, so it runs every unit test and every plugin's tests (see
`AGENTS.md`, "Tests").
