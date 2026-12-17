# api: the Python facade

`toft.api` is how a session's operations look from Python: one `Facade` per command group,
whose methods have real signatures, and the results they return. A session builds its
facades here (`toft.init()`, then `toft.<group>.<operation>(...)`); see
[the sessions README](../sessions/README.md) for opening one.

| File | What it gives |
|---|---|
| `__init__.py` | `Facade`, `facade_method`, `method_name`, `command_groups` and `wrap`, and the names it takes from the other two files. |
| `rows.py` | `Item` and `Rows`, the results, with a plain table, an HTML table, Arrow and pandas; `is_table`, `text_table`, `cell` and `visible`. |
| `errors.py` | `OperationError`, raised by a failed call, and `raise_or_warn`. |

The CLI shares some of this, so a result reads the same in a terminal and in a notebook:
`command_groups` gives it its commands, and `is_table`, `text_table` and `cell` print its
plain output.

## Facades

`command_groups(ops, needs_tenant=None)` groups the Dispatcher's `operations()` by command
group (the name before the dot), leaving out the hidden and child-only ones; a session makes
one `Facade(group, ops, run)` per group whose operations run in a tenant
(`needs_tenant=True`). The tenant commands run only without a tenant, so they are the CLI's
alone (`toft tenant list`). A method:

- has a real keyword-only signature: each public field of its params, with its type and
  default, so Jupyter's `?` and Tab show them;
- has the operation's one-line help and each field's help as its docstring;
- is named after the operation, with a trailing underscore when that is a Python keyword
  (`vault.import` is `s.vault.import_()`; the CLI keeps `toft vault import`);
- runs the call through the session: it returns `Item` or `Rows`, raises `OperationError`
  when the call failed, and turns each of the call's warnings into a Python warning with its
  hint.

```python
import inspect

import toft

s = toft.init()
print(inspect.signature(s.sessions.list))  # () -> toft.api.rows.Item | toft.api.rows.Rows
print(s.sessions)  # each operation, its signature and its help
s.close()
```

A name that is no operation gets the closest one and the full list (`AttributeError`).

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
(`\n`, `\x1b`), so a value cannot break a table or recolor a terminal. `to_arrow()` gives a
`pyarrow.Table` (an `Item` is one row), and `to_pandas()` a `pandas.DataFrame`; without
pandas it is `NOT_INSTALLED`, with the hint to use `to_arrow()` or install it.

An operation declares the tables its report holds, with each column's type
(`Handler.tables`): `artifacts.graph` declares `nodes` and `links`. In an `Item`, each
declared table is `Rows` of its own (`g.nodes`, `g.links`), shown below the item's other
keys, and its `to_arrow()` has those columns and types even with no row, or no value in a
column. Such an item makes no single row, so its own `to_arrow()` and `to_pandas()` are
`RESULT_HAS_TABLES`, whose hint names each table's (`.nodes.to_arrow()`).

```python
g = s.artifacts.graph()
g.nodes.to_arrow()  # id, type, kind, name, level, stage, status: all text, typed when empty
g.links.to_arrow()  # id, source, type, target, written_by
```

## Errors

`OperationError` is a `HandlerError` with the whole `ExecutionResult` as `.result`. Its text
ends with the hint, so a notebook's traceback shows how to fix it:

```text
OperationError: INVALID_PARAMS: SomeParams: unknown parameter `nmae`
hint: Did you mean `name`? Valid parameters: name.
```

`raise_or_warn(result, stacklevel=...)` raises it for a failed result and warns about each
warning of any other.
