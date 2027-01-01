"""Params of the dataset operations (light: no driver)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.classification import Classification
from toft.core.days import BIND_WORDS_HELP, TODAY_HELP, refuse_today
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.rules import BOUND_KEYS
from toft.dispatch.downloads import DownloadInto
from toft.dispatch.fetch import LAKE_TABLE, WriteMode
from toft.dispatch.files import CsvOptions, ParquetOptions
from toft_dataset.refs import Onto, OntoWhat

_TABLE = "A lake table: alias.table (e.g. sales.orders)"
BINDS_HELP = (
    "The values of sql by name, e.g. region=EU for $region: text, numbers, true/false or null. "
    f"DuckDB is given them beside the text, never in it. {BIND_WORDS_HELP}"
)
# how check and contract take their rules, the same fields in both
_RULES = {
    "help": 'The rules, as a JSON list (e.g. \'[{"type": "not_null", "column": "id"}]\'). '
    "Not with rules_file.",
    "bound_keys": BOUND_KEYS,  # run history keeps each rule's kind, never its values
}
_RULES_SCOPE = {
    "help": "The scope that holds the rules file (with rules_file).",
    "complete": "scope",
}
_RULES_FILE = {
    "help": "A TOML file of [[rules]] tables, as a path inside rules_scope "
    "(e.g. rules/orders.toml). Not with rules."
}


@dataclass(frozen=True, kw_only=True)
class TableParams(Params):
    table: str = field(
        metadata={
            "help": f"{_TABLE}; alias.table@3 reads version 3 (default: the latest).",
            "positional": True,
            "complete": LAKE_TABLE,
        }
    )


@dataclass(frozen=True, kw_only=True)
class RegisterParams(TableParams):
    written: bool = field(
        default=False,
        metadata={"help": "Name the table in this run as changed: no run of a write does."},
    )


def _some_tables() -> Any:
    return field(metadata={"help": "Lake tables, each as alias.table."})


def _marks() -> Any:
    help = (
        "The `mark` you have of each, in the same order: one that is still its is told to be the "
        "same, and is not opened."
    )
    return field(default_factory=list, metadata={"help": help})


@dataclass(frozen=True, kw_only=True)
class FactsParams(Params):
    tables: list[str] = _some_tables()
    marks: list[str] = _marks()
    compare: bool = field(
        default=False,
        metadata={"help": "Tell only whether each still has its mark, and open none."},
    )


@dataclass(frozen=True, kw_only=True)
class ColumnsParams(Params):
    tables: list[str] = _some_tables()
    marks: list[str] = _marks()


@dataclass(frozen=True, kw_only=True)
class NewestParams(Params):
    tables: list[str] = field(
        metadata={"help": "Lake tables, each as alias.table, or alias.table@3 for version 3."}
    )


@dataclass(frozen=True, kw_only=True)
class ContractsParams(Params):
    """It takes none."""


@dataclass(frozen=True, kw_only=True)
class RowsParams(Params):
    """What the fetch verbs read: one lake table, at its latest version or at `@N`, or one
    SELECT over every active lake's tables, and its binds. Exactly one of the two, refused
    otherwise as the params parse: in main, and while a job is planned, before any runtime
    starts."""

    table: str | None = field(
        default=None,
        metadata={
            "help": f"{_TABLE}; alias.table@3 reads version 3 (default: the latest). Not with sql.",
            "positional": True,
            "complete": LAKE_TABLE,
            "ask": True,  # a terminal asks for the table, as when it was required
            "ask_unless": ("sql",),  # but not when a query stands in for it
        },
    )
    sql: str | None = field(
        default=None,
        metadata={
            "help": "One SELECT over every active lake's tables, each a view "
            '"alias"."table" (e.g. SELECT * FROM sales.orders); an older version is named in '
            'quotes, as in sales."orders@3". It reads no file, extension or '
            "database, and timestamps come back in UTC. The result is as strict as the "
            "strictest active lake. Not with table. Run history keeps it, with any token, "
            "password or connection string in it hidden. Its values go in binds, as $name.",
            "piped": True,
        },
    )
    binds: Mapping[str, Any] = field(
        default_factory=dict, metadata={"help": BINDS_HELP, "day_words": "today"}
    )
    today: str | None = field(default=None, metadata={"help": TODAY_HELP})

    def __post_init__(self) -> None:
        refuse_today(self.today)
        if (self.table is None) == (self.sql is None):
            raise table_or_sql(self)
        if self.table is not None and self.binds:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`binds` are the values of a query, and a table takes none",
                "Leave binds out, or ask for the rows with sql=: "
                "sql='SELECT * FROM sales.orders WHERE region = $region', "
                "binds={'region': 'EU'}.",
                param="binds",
            )
        _refuse_empty(self.sql, ", or read a table with table=")


def _refuse_empty(sql: str | None, instead: str = "") -> None:
    """INVALID_PARAMS for an `sql` that is given and has nothing in it."""
    if sql is not None and not sql.strip():
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`sql` is empty",
            f"Pass one SELECT, e.g. sql='SELECT * FROM sales.orders'{instead}.",
            param="sql",
        )


def table_or_sql(params: RowsParams) -> HandlerError:
    """TABLE_OR_SQL: both a table and a query, or neither; the hint names the verb called."""
    verb = _command(params)
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "TABLE_OR_SQL",
        "pass table or sql, not both"
        if params.table is not None
        else "pass a table or an SQL query to read",
        f"Read one table with table= (toft dataset {verb} sales.orders), or query the lakes "
        f"with sql= (toft dataset {verb} --sql 'SELECT * FROM sales.orders').",
    )


def _command(params: RowsParams) -> str:
    """The CLI verb whose params these are, for a hint: toft.dispatch.fetch names each verb's
    params after the verb (FetchOneParams: fetch-one)."""
    verb = re.sub(r"(?<!^)(?=[A-Z])", "-", type(params).__name__.removesuffix("Params")).lower()
    return verb if verb.startswith("fetch-") or verb == "download" else "fetch-all"


@dataclass(frozen=True, kw_only=True)
class DownloadParams(RowsParams, DownloadInto):
    """`dataset.download`'s: what the fetch verbs read, and the file its rows go to."""

    to_name: str = field(  # type: ignore[assignment]  # required: rows have no name of their own
        metadata={
            "help": "The file's name, e.g. orders_{date}.parquet; may use {date}, {time} and "
            "{run_id}."
        }
    )
    format: Literal["parquet", "csv"] = field(
        default="parquet",
        metadata={"help": "parquet or csv; to_name's ending must agree."},
    )
    csv: CsvOptions | dict[str, Any] = field(
        default_factory=dict,
        metadata={"help": 'CSV options, as JSON, e.g. {"delimiter": ";", "encoding": "cp1252"}.'},
    )
    parquet: ParquetOptions | dict[str, Any] = field(
        default_factory=dict,
        metadata={"help": 'Parquet options, as JSON, e.g. {"compression": "snappy"}.'},
    )


@dataclass(frozen=True, kw_only=True)
class HistoryParams(Params):
    table: str = field(metadata={"help": f"{_TABLE}.", "positional": True, "complete": LAKE_TABLE})
    limit: int = field(default=50, metadata={"help": "At most this many versions, newest first."})


@dataclass(frozen=True, kw_only=True)
class WriteParams(Params):
    table: str = field(
        metadata={
            "help": f"{_TABLE}; made by the first write.",
            "positional": True,
            "complete": LAKE_TABLE,
        }
    )
    mode: WriteMode = field(
        default="append",
        metadata={
            "help": "append adds the rows; overwrite replaces the table, its columns too "
            "(older versions stay readable); merge puts each new row in place of the rows with "
            "the same `keys`, or adds it when there is none."
        },
    )
    keys: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "The columns that say which rows are the same one (with merge, which needs "
            "them; e.g. order_id)."
        },
    )
    dry_run: bool = field(
        default=False,
        metadata={
            "help": "Say whether the rows fit the table, and how many they are; write nothing."
        },
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Write rows up to this classification into a lake that holds less strict ones."
        },
    )
    classification: Classification | None = field(
        default=None,
        metadata={
            "help": "The rows' level, from their producer (default: internal).",
            "internal": True,  # set by the calling operation (fetch_all's to=), never a person
        },
    )
    level_from: str | None = field(
        default=None,
        metadata={
            "help": "What set the rows' level, named in a refusal's hint.",
            "internal": True,
        },
    )
    onto: OntoWhat | None = field(
        default=None,
        metadata={
            "help": "What the rows are made for: one version of the table (onto_id), no_table yet, "
            "or any_version of one that is there. Anything else is refused, in a dry run too.",
            "internal": True,  # set by the calling operation (write_query)
        },
    )
    onto_id: str | None = field(
        default=None,
        metadata={"help": "The version_id of that one version.", "internal": True},
    )
    parquet: str | None = field(
        default=None,
        metadata={
            "help": "The rows, instead of a value: a Parquet file in the temp scope of the "
            "calling operation, as a path inside it.",
            "internal": True,  # set by the calling operation (a pipeline's write step)
        },
    )

    @property
    def made_for(self) -> Onto | None:
        return None if self.onto is None else Onto(self.onto, self.onto_id)


@dataclass(frozen=True, kw_only=True)
class WriteQueryParams(Params):
    """`dataset.write_query`'s: one SELECT over the lakes, by its text or a saved one by its name,
    with its binds, and the lake table its rows go to."""

    table: str = field(
        metadata={
            "help": f"{_TABLE}, for the query's rows. The query may read it too.",
            "positional": True,
            "complete": LAKE_TABLE,
            "makes": True,
        }
    )
    mode: Literal["replace", "append", "new"] = field(
        metadata={
            "help": "replace takes the query's rows and columns in place of the table's (older "
            "versions stay readable); append adds the rows to it; new makes a table that is not "
            "there."
        }
    )
    sql: str | None = field(
        default=None,
        metadata={
            "help": "One SELECT over every active lake's tables, each a view "
            '"alias"."table", as dataset fetch-all --sql takes it. Its values go in binds, as '
            "$name. Not with saved_query. Run history keeps it, with any token, password or "
            "connection string in it hidden.",
            "piped": True,
            "ask": True,
            "ask_unless": ("saved_query",),
        },
    )
    saved_query: str | None = field(
        default=None,
        metadata={
            "help": "A saved query over the lakes, by its name, instead of sql.",
            "complete": "query",
        },
    )
    rev: int | None = field(
        default=None,
        metadata={
            "help": "Revision N of the saved query (default: the one saved last).",
            "revision_of": "saved_query",
        },
    )
    binds: Mapping[str, Any] = field(
        default_factory=dict, metadata={"help": BINDS_HELP, "day_words": "today"}
    )
    today: str | None = field(default=None, metadata={"help": TODAY_HELP})
    dry_run: bool = field(
        default=False,
        metadata={
            "help": "Say the columns, their types and what the write would do to the table; make "
            "no row and write nothing."
        },
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Write rows up to this classification into a lake that holds less strict ones."
        },
    )

    def __post_init__(self) -> None:
        refuse_today(self.today)
        if (self.sql is None) == (self.saved_query is None):
            raise _one_query_only(both=self.sql is not None)
        _refuse_empty(self.sql)
        if self.rev is not None and self.saved_query is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`rev` is a revision of a saved query, and `sql` holds the text itself",
                "Leave it out, or name the query with saved_query.",
                param="rev",
            )


def _one_query_only(*, both: bool) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        "it takes the query's text (`sql`) or the name of a saved one (`saved_query`)"
        + (", and was given both" if both else ""),
        "For a text: toft dataset write-query sales.big --mode new --sql 'SELECT * FROM "
        "sales.orders WHERE amount > 900'. For a saved query over the lakes: --saved-query NAME "
        "(toft query list).",
        param="sql",
    )


@dataclass(frozen=True, kw_only=True)
class TablesParams(Params):
    lake: str | None = field(
        default=None,
        metadata={
            "help": "Only this lake's tables, by its alias (default: every lake).",
            "complete": "lake",
        },
    )


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    lake: str | None = field(
        default=None,
        metadata={
            "help": "Only this lake, by its alias (default: every lake).",
            "complete": "lake",
        },
    )
    deep: bool = field(
        default=False,
        metadata={
            "help": "Also open each table with deltalake, in a runtime (BAD_TABLE); without "
            "it the doctor stays in main and starts nothing."
        },
    )
    repair: bool = field(
        default=False,
        metadata={
            "help": "Fix what it lists: remove notes and contracts whose table is gone, and "
            "artifacts whose trash is gone; rename or archive artifacts an alias change left "
            "behind. Never a folder, or a live table's contract.",
            "asks_first": {
                True: "A note or a contract whose table is gone is deleted, and toft keeps no "
                "copy of it."
            },
        },
    )


@dataclass(frozen=True, kw_only=True)
class InspectParams(Params):
    lake: str = field(metadata={"help": "The lake whose tables to open, by its alias."})


@dataclass(frozen=True, kw_only=True)
class DropParams(Params):
    table: str = field(
        metadata={
            "help": f"{_TABLE}; every version goes to the trash.",
            "positional": True,
            "complete": LAKE_TABLE,
        }
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Show what would go to the trash; change nothing."}
    )


@dataclass(frozen=True, kw_only=True)
class RestoreParams(Params):
    trash_id: str = field(
        metadata={
            "help": "The trash id that dataset drop gave: Tab lists them.",
            "positional": True,
            "complete": "dropped_table",
        }
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Bring rows up to this classification back into a lake that holds less strict "
            "ones."
        },
    )


@dataclass(frozen=True, kw_only=True)
class StatsParams(Params):
    table: str = field(
        metadata={
            "help": f"{_TABLE}; alias.table@3 summarizes version 3 (default: the latest).",
            "positional": True,
            "complete": LAKE_TABLE,
        }
    )


@dataclass(frozen=True, kw_only=True)
class CheckParams(Params):
    table: str = field(
        metadata={
            "help": f"{_TABLE}; alias.table@3 checks version 3 (default: the latest).",
            "positional": True,
            "complete": LAKE_TABLE,
        }
    )
    rules: tuple[dict[str, Any], ...] | None = field(default=None, metadata=_RULES)
    rules_scope: str | None = field(default=None, metadata=_RULES_SCOPE)
    rules_file: str | None = field(default=None, metadata=_RULES_FILE)


@dataclass(frozen=True, kw_only=True)
class RuleQueryParams(Params):
    table: str = field(metadata={"help": f"{_TABLE}; alias.table@3: its version 3."})
    place: int = field(metadata={"help": "Which rule of its contract, from 1."})
    checked_as: str = field(
        metadata={"help": "The contract at a version, as the check said it (`checked_as`)."}
    )


@dataclass(frozen=True, kw_only=True)
class AnnotateParams(Params):
    table: str = field(metadata={"help": f"{_TABLE}.", "positional": True, "complete": LAKE_TABLE})
    note: str = field(
        metadata={
            "help": 'The note, up to 4000 characters, which dataset show says; "" clears it. Run '
            "history keeps its length only.",
            "positional": True,
            "unrecorded": True,
        }
    )
    was: str | None = field(
        default=None,
        metadata={
            "help": 'The note you replace, as you read it ("" for none): when the table has '
            "another by now, nothing changes (NOTE_CHANGED).",
            "unrecorded": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class ContractParams(Params):
    table: str = field(metadata={"help": f"{_TABLE}.", "positional": True, "complete": LAKE_TABLE})
    rules: tuple[dict[str, Any], ...] | None = field(default=None, metadata=_RULES)
    rules_scope: str | None = field(default=None, metadata=_RULES_SCOPE)
    rules_file: str | None = field(default=None, metadata=_RULES_FILE)
    clear: bool = field(
        default=False,
        metadata={
            "help": "Remove the table's contract: its writes are checked no more. Not with rules."
        },
    )
    replaces: str | None = field(
        default=None,
        metadata={
            "help": 'The id of the contract you replace, as dataset show says it ("" for none): '
            "when the table has another by now, nothing changes (CONTRACT_REPLACED)."
        },
    )
    put_back: bool = field(
        default=False,
        metadata={
            "help": "The rules are those of a contract that the table had, as dataset show gave "
            "them: they mean what they meant, also one that a new contract may not have."
        },
    )


@dataclass(frozen=True, kw_only=True)
class ContractRulesParams(Params):
    table: str = field(metadata={"help": f"{_TABLE}, without a version."})
    lake_id: str = field(metadata={"help": "Its lake's scope id."})
    stamp: str | None = field(
        default=None, metadata={"help": "The contract's stamp, as a write found it."}
    )


@dataclass(frozen=True, kw_only=True)
class ReadRulesParams(Params):
    scope: str = field(metadata={"help": "The scope that holds the rules file."})
    path: str = field(metadata={"help": "The TOML file, as a path inside the scope."})


@dataclass(frozen=True, kw_only=True)
class ReconcileParams(Params):
    left: str = field(
        metadata={
            "help": f"{_TABLE}; alias.table@3 compares version 3 (default: the latest).",
            "positional": True,
            "complete": LAKE_TABLE,
        }
    )
    right: str = field(
        metadata={
            "help": f"{_TABLE}, to compare with left; the same table at another version "
            "works (sales.orders@3 against sales.orders).",
            "positional": True,
            "complete": LAKE_TABLE,
        }
    )
    keys: tuple[str, ...] = field(
        metadata={"help": "The key columns that identify a row (one or more)."}
    )
    group_by: tuple[str, ...] = field(
        default=(),
        metadata={"help": "Columns to group by when comparing the measures' sums (with measures)."},
    )
    measures: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "Integer or decimal columns whose sums per group must match exactly "
            "(with group_by)."
        },
    )
    exclude: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "Columns that differ by design, or that one table has alone (load times, audit "
            "columns): skipped."
        },
    )
    float_tolerance: float = field(
        default=1e-9,
        metadata={
            "help": "Float columns match when they differ by at most this (a small "
            "non-negative number)."
        },
    )

    def __post_init__(self) -> None:
        # refused as the params parse: in main, and in a job's plan before any ticket is made
        if not math.isfinite(self.float_tolerance) or self.float_tolerance < 0:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "ReconcileParams: `float_tolerance` must be a finite number, not negative",
                "Use a small non-negative number, e.g. 1e-9 (the default), or 0 for an exact "
                "match.",
            )
