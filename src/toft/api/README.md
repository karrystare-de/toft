# api: the Python facade

`toft.api` is how a session's operations look from Python: one `Facade` per command group,
whose methods have real signatures, and the results they return. A session builds its
facades here (`toft.init()`, then `toft.<group>.<operation>(...)`); see
[the sessions README](../sessions/README.md) for opening one.

| File | What it gives |
|---|---|
| `__init__.py` | `Facade`, `facade_method`, `method_name`, `command_groups`, `wrap` and `facade_result` (what a facade returns, by `OperationInfo.returns`), and the names it takes from the other files. |
| `rows.py` | `Item`, `Previewed` and `Rows`, the results, with a plain table, an HTML table, Arrow and pandas; `is_records`, `is_table`, `text_table`, `table_text` (an Arrow table as text), `html_table`, `heading` (a column name, escaped), `cell` and `visible`. |
| `cursor.py` | `Cursor`, what `<module>.fetch_many` returns, and `CursorSteps`, what its steps go through. |
| `errors.py` | `OperationError`, raised by a failed call, and `raise_or_warn`. |

The CLI shares some of this, so a result reads the same in a terminal and in a notebook:
`command_groups` gives it its commands, and `is_records`, `is_table`, `text_table` and `cell` print its
plain output.

## Facades

`command_groups(ops, needs_tenant=None)` groups the Dispatcher's `operations()` by command
group (the name before the dot), leaving out the hidden and child-only ones; a session makes
one `Facade(group, ops, run)` per group whose operations run in a tenant
(`needs_tenant=True`). Of the tenant commands only `promote` does: the others need no tenant, so no
facade has them and asking for one says where it runs, in a terminal (`toft tenant list`). A method:

- has a real keyword-only signature: each public field of its params, with its type and
  default, so Jupyter's `?` and Tab show them, then `value` for an operation that needs one
  (`value_required`: `s.dataset.write(table=..., value=rows)`);
- has the operation's one-line help and each field's help as its docstring;
- is named after the operation, with a trailing underscore when that is a Python keyword
  (`vault.import` is `s.vault.import_()`; the CLI keeps `toft vault import`);
- runs the call through the session: it returns `Item` or `Rows` (a fetch: the table
  itself, or a `Cursor`; see below), raises `OperationError` when the call failed, and
  turns each of the call's warnings into a Python warning with its hint.

```python
import inspect

import toft

s = toft.init()
print(inspect.signature(s.sessions.list))  # () -> toft.api.rows.Item | toft.api.rows.Rows
print(s.sessions)  # each operation, its signature and its help
s.close()
```

A name that is no operation gets the closest one and the full list (`AttributeError`); one
debox had and toft moved says where it went (`s.storage.write_parquet`: use `s.files.write`).

A module may wrap its facade (`ModuleSpec.facade`): the session builds the generic one and
gives what the wrapper returns. The dataset plugin's adds `s.dataset["sales.orders"]` (the
table's rows, as `fetch_all` returns them) and takes the table first in
`s.dataset.write("sales.orders", value=table)`. A face that does something by itself reads the
module's config of this session from the generic one, `facade.module_config`: the pipeline
plugin's direct functions (`toft.pipeline.filter(table, "a > 1")`) run with it. The generic one
also has `facade.as_rows(records, columns)`, which shows records a face made itself as `Rows`, and
`facade.other(name, more)`, the error for a name the face lacks, with the closest among the
operations and the names in `more`. A module with a face has a group before it has any operation.

A field marked `complete` takes `@last` (and a run field `@last-run`), as the CLI does: the
newest name of its type at the call's own level, which the artifacts and runs modules fill
through `ModuleSpec.shortcuts` (`s.artifacts.get(id="@last")`, `s.storage.show(scope="@last")`).
In a field whose type no module fills it for, the call raises `NOT_AVAILABLE`, whose hint
says to pass the name itself.

## Results

`wrap(result)` gives `Rows` for a report that is one list of records
(`{"sessions": [...]}`), and an `Item` for any other. Both keep the call's
`ExecutionResult` as `.result` (its run id, warnings and metrics).

- **`Item`** is a read-only mapping whose keys are also attributes: `item.name` and
  `item["name"]` are the same. A key named like a mapping method (`items`, `keys`) is reached
  only as `item["items"]`.
- **`Rows`** is a sequence of records: `rows[0]` is a dict, `rows[1:]` is `Rows`.

Both show as a plain table in a terminal (`repr`) and as an HTML table in a notebook
(`_repr_html_`, at most 50 rows, then how many more). Every key and value in the HTML is
escaped, so a value can never be markup; control characters in a value show as escapes
(`\n`, `\x1b`), so a value cannot break a table or recolor a terminal. Only a text of several
lines in an `Item` (a pipeline's graph, a log) shows as lines, under its key. `to_arrow()` gives a
`pyarrow.Table` (an `Item` is one row), and `to_pandas()` a `pandas.DataFrame`; without
pandas it is `NOT_INSTALLED`, with the hint to use `to_arrow()` or install it.

An operation whose report comes with a preview (`Returns.PREVIEW`: `s.files.show`) gives a
`Previewed`: the report's `Item`, with the preview's rows shown below it (in a notebook too).
Its `to_arrow()` and `to_pandas()` give the preview, or None when there was nothing to show.

An operation declares the tables its report holds, with each column's type
(`Handler.tables`): `artifacts.graph` declares `nodes`, `links`
and `counts`. In an `Item`, each
declared table is `Rows` of its own (`g.nodes`, `g.links`), shown below the item's other
keys, and its `to_arrow()` has those columns and types even with no row, or no value in a
column. A column declared `list` is a list of text; one declared `dict`, whose keys a call
chooses (a reconcile's `key`, `{"id": 7}`), is compact JSON text in Arrow
(`'{"id":7}'`) and stays a mapping in the rows; a list of records (the steps of each of a
pipeline's runs) is declared `dict` too. Such an item makes no single row, so its
own `to_arrow()` and `to_pandas()` are `RESULT_HAS_TABLES`, whose hint names each table's
(`.nodes.to_arrow()`).

```python
g = s.artifacts.graph()
g.nodes.to_arrow()  # id, type, kind, name, level, stage, status, tags: typed when empty too
g.links.to_arrow()  # id, source, type, target, written_by
```

## Fetches and cursors

A fetch returns the table itself: `s.<module>.fetch_all(...)` and `fetch_one(...)` give a
`pyarrow.Table` (their signatures say so), and a `TRUNCATED` fetch warns and returns the rows
it read. In a notebook that `toft.init()` was called in, it shows as an HTML table of its first
50 rows (`show_tables`), and an Arrow table that toft did not make does too. A formatter that you
set for tables yourself stays. `fetch_all(to="alias.table")` writes the rows instead and returns
the write's report as an `Item`, so its signature says `pyarrow.Table | Item` and its help says when each
comes back (a generated method has no overloads). `fetch_many(...)` returns a `Cursor`, which works like a DB-API cursor
(`src/toft/dispatch/README.md`, "Fetch verbs and cursors"):

```python
with s.echo.fetch_many(n=25, size=10) as cur:  # the first 10 rows
    cur.to_arrow()  # those rows
    cur.fetch_many()  # the next 10 (or pass a size)
    cur.fetch_one()  # the next row
    cur.fetch_all()  # everything left
```

- Each fetch continues where the last stopped. Once the source runs out, fetches return an
  empty table with the columns; after `close()` they raise `CURSOR_CLOSED`. Closing twice
  does nothing; so does closing a cursor its session already closed.
- The cursor is one run (`cur.run_id`): its effects are applied and its run finished when
  it closes. A `with` block closes it; an error inside the block is the one you see (a
  failed close is then a warning).
- A cursor dropped without `close()` (`del cur`) is closed at its session's next call, or
  when the session ends: its finalizer only queues the id. `Session.close()` closes every
  open cursor. An open cursor keeps its session alive.
- In a notebook it shows its state (open, done or closed, rows and batches fetched) and its
  last batch as an HTML table, every value escaped; `to_pandas()` needs pandas.
- **One thread per cursor**: it takes no lock. Share it only behind your own.

A `Cursor` steps through its session (`Session.next_batch`, `close_cursor`,
`release_cursor`, the `CursorSteps` it holds), never a source of its own, so it is the same
object whether the source runs in this process or in a runtime.

## Errors

`OperationError` is a `HandlerError` with the whole `ExecutionResult` as `.result`. Its text
ends with the hint, so a notebook's traceback shows how to fix it:

```text
OperationError: INVALID_PARAMS: SomeParams: unknown parameter `nmae`
hint: Did you mean `name`? Valid parameters: name.
```

Above it a cell shows your own lines alone, also those of a function of yours that toft called, and
none of toft's: they say nothing of what to mend. An error that isn't toft's looks as ever, and a
handler that you or a library set (`set_custom_exc`, rich) stays yours. All of toft's lines are there for a bug (`INTERNAL`), after `%xmode Verbose`
and in `%debug`. The error itself is `sys.last_value`, so `sys.last_value.result.report` is what the
failed call reported.

`raise_or_warn(result, stacklevel=...)` raises it for a failed result and warns about each
warning of any other.
