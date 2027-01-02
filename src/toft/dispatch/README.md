# dispatch: how every call runs

For whoever builds toft or a plugin of it; to use toft you need none of this.

`toft.dispatch` is one of the three core packages (with `toft.core` and `toft.contracts`):
the only toft code a module or plugin may import. Every module and plugin uses it to define
its operations, and every call goes through it: the CLI, the console, notebooks, scripts and
sessions all reach a handler through the `Dispatcher`. It has no operations of its own.

| File | What it gives |
|---|---|
| `handler.py` | `Handler` and its lifecycle, `Request`, `Outcome`, `HandlerContext` (child dispatch). |
| `module.py` | `ModuleSpec`: what every module and plugin exports as `MODULE`. |
| `tally.py` | What a module tells the global view of a level: `Tallied`, `TallyHandler`, `Held`, `Daily`, `Span`, `Busy`. |
| `dispatcher.py` | The `Dispatcher`. |
| `_registry.py` | `Registry` (private: the Dispatcher's): the modules registered with one Dispatcher and their operations, every rule that `register` refuses a spec by (the table of codes before "The Dispatcher"), and what an unknown name is told. It is given the Dispatcher's configs, its rules and its one lock. |
| `_history.py` | `History` (private: the Dispatcher's): how a run is written. `begin`, `end` and `cancel` tell the run store of it, and `take` of one that a runtime ran; the Dispatcher says when. It has what history keeps of a result (its operation's `history_keys` and `result_names`, which it looks up itself), what a runtime's record may say, and what comes of a store that fails or is busy: a warning, once an end was tried twice ("Run history" below). It is given the store, `Registry.find`, and the tenant, the session's id and its opener. `RunStore`, `RunStart`, `NullRunStore`, `Opener` and `runs_told` stand in it, and come from `toft.dispatch`. |
| `_frames.py` | `Frames` (private: the Dispatcher's): the calls in progress on every thread, and the one context that each module acts with. `running` runs a block as a call (a `Frame`: its runs, its log and secrets, what its plan allows), `now` is the one this thread is in, and `of` the one that a context acts in, on a thread that a handler started too ("Child dispatch" below). `refuse_forged` refuses a context that is not genuine, and `mark_secret` and its like put what a handler marks where it belongs. It is given the Dispatcher's one lock and its `interrupted`. A `Frame` tells run history how its call's run ended (`write_end`, `write_cancelled`), with the call's log and its secrets taken out. |
| `_cursors.py` | `Cursors` (private: the Dispatcher's): the cursors that calls left open ("Cursors" below). `next` and `close` are a step of one, `release` queues one to close and takes no lock, and `close_released` is a safe point; `hold` and `keep_if_open` keep one as its call ends. Who serves a cursor, main or the executor, only this file knows, and that its run ends once: whoever takes it out of the open ones ends its run. It is given the history, the calls in progress, a way to ask for the executor, `interrupted` and a lock of its own, so that no look at a cursor waits for a handler that starts. |
| `_results.py` | What a call gives (private): `result_of`, a handler's outcome as an `ExecutionResult`, `failed_result`, and `unexpected_error`, what is said of a bug. |
| `scrubbing.py` | What of a result goes through the scrubber of its call's secrets, and the names that never do. |
| `runlog.py` | `RunLog` and how a call's log is caught: what it writes to `sys.stderr`, redacted, its end kept. |
| `programs.py` | The programs that calls in this process wait for (a project's tests): `HandlerContext.waits_for(stop, keeps=None)` around the start and the wait says how to end one, and `runs.cancel` from another session of the process does. With `keeps`, the reason why it can't be ended, a cancel is refused and says that: give it where a forced end would leave something half changed that the handler can't make good. A cancel holds for the whole call, so that its next program does not start. `cancel_all` ends them as the process is about to end. |
| `outside_programs.py`, `job_objects.py` | The computer's programs that toft finds, asks a short question or runs to their end (uv, git, VS Code), behind one interface: `outside_programs.current()`. A program runs with all that it starts (`Together`, on Windows in a job object of its own), so that whoever ends it ends that too. |
| `executor.py` | The `Executor` interface and `RuntimeCall`, for `runs_in="runtime"` operations, with a cursor's steps; `no_executor`, the refusal where no module provides one. |
| `handoff.py` | `HandOff`: what a `fetch_many` that runs in main gives instead of a cursor, for the Dispatcher to open one with a call of its own ("Cursors" below). |
| `asking.py` | What a call made for a person by another name (a run's id, a preset's, a form) needs of its operation first: `operation_named`, what it declares, and `asked_first`, what the call deletes, stops or replaces, a sentence each. |
| `named.py` | `NamedArtifacts`: what a plugin that keeps things by name (saved queries, saved pipelines) needs of their artifacts. It finds one, or every active one, at the call's level or at personal's, refuses a name that is none with the closest name or what became of an archived one. That refusal names `listing`, the plugin's command that lists them. With `quiet` its reads leave no run, for an operation that is not recorded itself. `for_save` gives the one a save keeps a revision under, registered when there is none, and `describe` says what it is for once the save is kept. `rename` gives one another name: of two renames of it at once, the second finds no such name. `next_rev` gives the number a new revision takes: one more than any the plugin's catalog tells of, in the columns it is given (`RevNumbers`). `ranges` says revision numbers in a few words. |
| `given_names.py` | What a call's params name (`named_by`: a type, a name and the revision it keeps to), as their fields say it with `complete`, `revision_of`, `makes` and `lookups`, which revisions those are, of a thing with no name too (`kept_to`), and the same params as a level calls its own things (`own_names`); `HOLE` and `lookup_in`, how a text reads a lookup: `{{lookup:NAME}}`. |
| `fetch.py` | The fetch verbs: `FetchConfig`, `FetchHandler` and the `fetch_one`, `fetch_many`, `fetch_all` it gives a module. |
| `files.py` | How a file is named: `FileSource` and `FileTarget`, the format option blocks (`CsvOptions`, `ExcelOptions`, `JsonOptions`, `XmlOptions`, `ParquetOptions`; `options_for_writing` gives the one a written file follows), `safe_name`, the name templates (`check_name_template`), the one folder rule (`check_folder`), `planned_dir` / `planned_name` / `planned_path`, `staged_name` / `staged_file` (an outside file main staged), and `download_report` (a call's `files` rows). |
| `row_files.py` | Record batches as files, for `files.write` and `db.download`: `row_format` gives a `RowFormat`, one format (Parquet, CSV, JSON, JSON Lines, XML) with its options: `refuse_columns` before a row is read, `write` as they come. files' Excel writer is a `RowFormat` of its own. |
| `downloads.py` | Where a `download` operation puts its files: `Delivery` (a scope, through one deferred write a file; or, in a shortcut, the call's own temp scope), `DownloadInto`, the params they share, `fixed_name` / `source_name` / `would_download` for a file whose name only the job learns, `Delivery.already_there` for the files only the job learns of, `Downloading`, which brings them one after another within the call's limits, `shown`, how a source's name is told, and `kept_file`, how a reader finds the file a shortcut kept. |
| `shortcuts.py` | A fetch that reads one remote file: `RemoteFile`, what a module gives to name its download, and the two child calls made of it. See "Shortcuts: a fetch that downloads its file". |
| `profiles.py` | What a plugin that connects with a profile does with `vault.resolve`'s answer, in the same words everywhere: `Profile`, the module's own reading of it (`planned_profile` in the plan, `job_profile` in the job), its level (`level_of`, `level_from`) and its settings' refusals (`settings_invalid`, `known_settings`, `text_setting`, `port_setting`, `no_secret`), which name the setting and never its value. `NamesProfile` is the hidden read `<module>.names_profile` of a module that keeps the names of profiles: which of its things name one. |
| `needed_runs.py` | `NeedsRuns`: the hidden read `<module>.needs_runs` of a module that needs runs of history, which `runs.gc` asks before it deletes any (the plugins' README, "Keeping a run's id"). |
| `http/` | An HTTP client for a job that carries a profile's secret, for every plugin that speaks HTTP (httpapi, mail; the plugins' README, "HTTP", has an example): `job_client` makes a job's `HttpClient` (one place only: no redirect or link leads off the profile's own host; tried again when that is safe; each answer read to a limit), `Access` and `TokenAccess` (the header it logs in with, a token asked for first), `parse_site` (a URL setting), and `HttpErrors`, whose words each module gives. Import it as `toft.dispatch.http`: `toft.dispatch` does not load it. Only `stdlib.HttpTransport` sends a request, and a job imports it when it connects; a test gives `toft.testing.FakeServer` instead. |
| `archive_listing.py` | What an archive that comes from outside toft may hold, a zip or a tar: `Listing` takes its entries one at a time and refuses, never repairs (a path out of its folder, a name Windows reserves, two that differ in case alone, a link, a bomb, too many), for files.unpack and the parcels. It has the ratio rule that a workbook and a Parquet file are held to as well. |
| `carried.py` | How a module's things go out in a parcel and come in from one (`ModuleSpec.carried`, by artifact type): the version of a thing's document, and the four hidden operations that the parcel plugin asks, `needs`, `out`, `take` and `back`. `Fields` reads what came field by field, as a stranger's words. docs has an example (`parcels.py`). |
| `zips.py` | Such a zip, given to zipfile through a bound: `ZipBytes` (its directory's size and the number of its entries are looked at before zipfile makes an object of each), and `entries_of`, its entries by the names that the zip gives. |
| `sealing.py` | The key that a password gives (`derive`, scrypt), what a file may ask scrypt for (`accepted`) and the cipher (`aesgcm`), for the vault's export and the parcels. |
| `readers.py` | What readers of every format share: `MAX_DEPTH` (how deep data may nest), `INT64` (the whole numbers a column holds) and `near_name` (a close name for a hint). |
| `binds.py` | The binds of a person's own query, for each module that runs one (db's on a server, dataset's over the lakes): what a value may be, and the day of each date word among them. |
| `paging.py` | How an API gives its next page: `Paginate`, httpapi's option block, which a pipeline validates as it is saved. |
| `jsonrows.py` | JSON records as Arrow rows, for a file (files) and an answer (httpapi) alike: `JsonRows` (flattening, types, exact numbers), `too_deep`, and `Limits` for how wide records may be. |
| `jsonvalues.py` | JSON values as Arrow arrays, each unchanged or refused (`Unfit`): pyarrow alone reads 10.75 into a column of whole numbers as 10. |
| `planner.py` | The `Planner` and its `Plan`: what main works out before a runtime call runs, and the `Ticket` it builds. |
| `connectors.py` | `platform_owner`: which plugin owns a profile's platform; `connector_schema_handler(module)`, the `<module>.connector_schema` operation every module with `connector_configs` lists, which tests a platform's connector values for the vault and gives what a form asks for on it (`ConnectorConfig.profile_form`); and the register checks that such a module lists it (`CONNECTOR_SCHEMA_MISSING`) and that every `ConnectorConfig` field has a default (`CONNECTOR_FIELD_WITHOUT_DEFAULT`). |
| `writing.py` | The rule for a text that is sent as it is typed (a document's draft, a query's): `Writing`, the params that say what it was made from and which of its writer's texts it is, `is_late`, `follows` and `goes_over`, which tell an older one from the one to keep, and one whose writer has not seen the current text ("Text that is kept as it is typed"). |
| `wire.py` | `to_json` and `fields_to_json`: params and reports as the JSON values that cross to a runtime (sets sorted, paths as text, an outside path as the text it was given, configs as their fields); the rest is refused with the contracts' own `refuse_not_json`. `fields_from_json` gives them back in the shapes a params or config class declares. |
| `grants.py` | `CallRules`, what a Dispatcher asks of the place it runs in: `IN_MAIN` in main, or `Grants`, what one ticket allows inside a runtime (a child, an answer, a deferred write), each deferred grant once. |
| `_ticketrun.py` | `TicketRun` (private: the worker's and `toft.testing`'s only): one ticket run as a runtime runs it, its main-side operations replaced by stand-ins (`StandIn`) but those marked `child_in_runtime`; `BufferedRunStore` keeps the runtime's child runs for main. |
| `apply.py` | `apply_result`: what main does with a runtime's result, once (child runs recorded, then effects in order); `Progress`, how far a session that is gone got with it. |
| `finishing.py` | What a session says on stderr of the jobs it finishes for sessions that are gone: a line each, and one while a job takes long. |
| `calls.py` | Main's side of a runtime call, for every executor: its temp scope, its plan and its ticket; and `own_temp`, a temp scope of its own for an operation that makes a file in main, discarded however the call ends (`TEMP_NOT_REMOVED` when storage can't); the call's children find a file there by its name (`values.shared_file`). |
| `loaded.py` | toft's code as this process has it: `load_ahead(names)` for `ModuleSpec.loads`, and `updated(exc, what)`, the error for what goes wrong because an update changed the files since. |
| `writes.py` | What a job says of its lake writes in its temp scope (`writes.json`), for whoever ends it: `say_write(request, table, version=None)`, first once all its rows are handed over and again with the version it made, and `say_no_write` when it made none. `left_in_tables(folder)` gives the warnings of a job that gave no answer (`COMMITTED_BEFORE_STOP`, `MAY_BE_COMMITTED`). |
| `explain.py`, `ahead.py` | The operations every executor module shares, on a call's plan: what the call would need (`Explain`), its runtime made ready ahead of it (`Ensure`), and a job refused whose features can't be installed together (`Conflicts`, `refuse_conflict`: what `[tool.uv] conflicts` declares, with no uv run). A subclass gives the name and module (`runtimes.explain`, `runtimes.ensure`, `runtimes.conflicts`). |
| `_inline.py` | `InlineExecutor` (private): the whole ticket path in this process, for tests (`toft.testing.inline_session`). |
| `channel.py` | The frames between main and a worker (`write_frame`, `read_frame`, `MAX_FRAME`), main's end of them (`WorkerChannel`), the worker's result payload (`result_payload`), the command that starts a worker (`worker_argv`), and how a hint names a runtime and the command that fixes it (`runtime_name`, `doctor_hint`: `toft runtimes doctor NAME, then toft runtimes reset NAME`). See `src/toft/worker/README.md`. |
| `values.py` | A call's Arrow value as a file in its temp scope, through `ScopedPath`: `write_value`, `write_value_in`, `read_value`, and `temp_scope`, a call's temp scope inside a runtime (`ticket_temp`, `files.staged_file`) and the path a `storage.path` answer carries (`answered_path`): the one `ScopedPath` maker outside storage. And a table a child call shares with its caller, as a Parquet file in the caller's temp scope: `shared_file` finds it, `write_parquet` writes it. |
| `debug.py` | `TOFT_DEBUG`: with it set to `1` (or `debug_on()`, the worker's `--debug`), a bug a call hits prints where it happened on stderr (`print_where`), its type, file and line, never its message. |

`HandlerError` (from `toft.core.errors`) is exported here too.

## Handlers

An operation is a class that subclasses `Handler`. It declares:

| Attribute | What it is |
|---|---|
| `name` | `<module>.<operation>`, stable once it is out: `hello.greet`. |
| `module` | The module it belongs to: the first part of `name`. |
| `params_cls` | Its keyword-only `Params` (see `toft.core.params`). The base `Params` takes none. `LateParams(read)` for params that are slow to load (a kit's script holds them): they are read when the operation is described, planned or run, never when it is registered or listed. |
| `safety_tier` | `S0` reads only; `S1` and `S2` change something, and an archived tenant refuses both. The console asks twice before it runs one of `S2`: `backup.restore`, `runtimes.remove`, `storage.command`. The tier doesn't say whether something is deleted for good: `deletes_for_good` does (below), and `docs.gc` is `S1`. |
| `runs_in` | `"main"` (the default) or `"runtime"`, for anything that touches a driver or a remote system. A runtime operation may also have a `plan()` hook (see "Planning a runtime call"). |
| `planned_in_main` | `True`, for an operation in main whose params say which calls it makes (a pipeline's run): main plans the call first, and its handler then makes the calls its plan named and no other. See "A call main plans for itself". Default `False`. |
| `may_be_job` | With `planned_in_main`: `True` when a call of it may need a runtime, which its plan says (`planner.as_job()`). Such a call is a job; any other runs in main. Default `False`. |
| `ends_with` | With `planned_in_main`: an operation of its own module that main runs as each call whose plan said `planner.at_end(...)` begins, and once as it ends, whatever ended it. Default `None`. |
| `days_by` | For an operation whose params may hold date words (`@yesterday`): a hidden read of its own module, with params of the same names, whose report says what each is (`dates`, each with its `word` and `day`), the day they count from (`today`) and this computer's (`now`, the day of `context.called_at`), and which given value can't be read (`wrong`: its `name`, `param`, `message` and `hint`). The console shows them above Run and gives the call that day as its `today`. An operation that is not there, may change something or takes another param is `INVALID_DAYS_BY` as the module is registered. Default `None`. |
| `child_in_runtime` | `True`: a main operation a runtime runs too, as a job's planned child (`planner.child`), never a stand-in there: dataset's lake reads and writes (ADR 0004). Default `False`. |
| `hidden` | `True`: left out of the CLI, completion and the facades. Default `False`. |
| `full_help` | `True`: `--help` gives the operation's whole docstring, which is then written for the person who runs it (`tenant.archive` says what becomes of what still runs). Default `False`: the first line alone. |
| `needs_terminal` | `True`: it opens a program in the person's terminal (`docs.edit`, their editor), so the console never runs it: the terminal it would find is the one `toft console` was started in. The operation itself still refuses a call that has none. Default `False`. |
| `needs_level_alone` | `True`: it takes the level away from every other call while it runs (`backup.restore`), so the console, which keeps a session open for each level, runs it in that session and holds its other calls back. The operation still looks itself who has the level open. Default `False`. |
| `level_may_be_gone` | `True`: it runs also in a level whose folder is gone, where every other call is `LEVEL_MISSING`: `backup.list`, `backup.restore` and what the restore asks. It makes nothing there but what a restore puts back. Default `False`. |
| `child_only` | `True`: only another operation runs it; a top-level call is `CHILD_ONLY`. Default `False`. |
| `recorded` | `False`: run history does not keep it (the session's bookkeeping, reads of run history); a recorded child of it hangs under the nearest recorded run, but one that only reads (`reads_only`) records none of the reads it makes. Default `True`. |
| `tables` | The report's lists of records, each with its columns' Python types (`str`, `int`, `float`, `bool`): `{"nodes": {"id": str, ...}}`. A facade gives each as `Rows` whose `to_arrow()` has those typed columns even with no row (see `toft.api`). Default: none. |
| `none_found` | A sentence for a listing that came out empty: where else to look (`artifacts.search` names `docs search`). The command line says it as a hint under `(no artifacts)`, on stderr; `--json` and Python have the empty list alone. Default `""`. |
| `shows_first` | For a listing with more columns than a terminal has room for: each list of the report with the columns a person needs, the most needed first (`{"queries": ("name", "last_status", ...)}`). In a terminal the list has those first, then its others, as far as there is room, and what a search found (`snippet`) is cut around its hit to the room that is left. A hint on stderr names the ones left out. A pipe, `--json` and Python have every column as the report has it, and so has a terminal when the operation has a param `wide` and it is given. Default: none, and a terminal has them all. |
| `history_keys` | The report keys run history keeps, each when its value is a number, a yes/no or text of at most 200 characters (`HISTORY_TEXT_MAX`); `toft runs list --where KEY=VALUE` matches them. `KEY.*` names a mapping of names to such values, which is kept whole, however many they are, or not at all (`dataset.write_query`: `versions.*`, the version of each table it read). Default `()`: none (`vault.secret` names none, so its secret is never stored). |
| `result_names` | The places in the result that hold a name, never a text of a source, a driver or a value the call was given: each the keys down to it, `*` for each item (`("report.steps.*.id", "report.writes.*.table", "metrics")`). What stands there is not redacted for a secret whose letters it holds, as toft reads it again; of a mapping there, that goes for its keys. Default `()`: none. |
| `persons_words` | The report keys that hold what the person wrote (`dataset.show`: `("note",)`): the command line shows it as they wrote it. In every other `hint`, `fix`, `restore` and `note` it puts the level that was typed into each command of toft's. Default `()`: none. |
| `warns_caller` | `True`: what it warns of is a warning of the call whose handler dispatched it too, whatever that handler does with the result, and also when it fails later. For an operation that is asked for its value alone, so that no caller has to hand its warnings on, or can forget to: `storage.path`, whose first use of a module's own scope makes it. Any other child's warnings are in its result, for its caller to hand on. Default `False`. |
| `needs_tenant` | `False` only for the tenant commands, which run without a tenant (and refuse a tenant's Dispatcher). Default `True`. |
| `value_required` | The hint for a call with no value, for an operation whose data comes only as the call's value (`dataset.write`'s rows). A top-level call with none is `VALUE_REQUIRED` once its params parse, before it plans or runs, with no run recorded; the CLI, which never has a value, refuses it before any prompt. A child call reaches the handler. Its facade method takes `value`. Default `None`. |

The docstring's first line is its one-line help. `on_handle(request)` does the work and
returns an `Outcome`: a status, a report, warnings, errors, metrics, a value, the data's
classification and the artifacts it touched. Metrics are numbers (an int or a finite float,
never yes/no): any other is a bug, and the call fails with `INVALID_RESULT`, naming the key
and never the value. An expected failure raises `HandlerError` with a hint that says how to
fix it.

```python
from dataclasses import dataclass, field

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request


@dataclass(frozen=True, kw_only=True)
class GreetParams(Params):
    name: str = field(metadata={"help": "Who to greet.", "positional": True})


class Greet(Handler):
    """Greet someone."""

    name = "hello.greet"
    module = "hello"
    params_cls = GreetParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"greeting": f"hello, {request.params.name}"})


MODULE = ModuleSpec("hello", ModuleConfig, (Greet,))

acme = TenantContext.at(toft_home(), "acme")  # a session takes it from resolve_tenant
dispatcher = Dispatcher(acme, {}, NullRunStore())
dispatcher.register(MODULE)
result = dispatcher.dispatch("hello.greet", name="ada")
print(result.status, dict(result.report))

refused = dispatcher.dispatch("hello.greet", nmae="ada")
print(refused.errors[0].code, "|", refused.errors[0].hint)
```

```text
success {'greeting': 'hello, ada'}
INVALID_PARAMS | Did you mean `name`? Pass `name` (str). Valid parameters: name.
```

### The lifecycle

A handler holds what it opens (a connection, a file) in three hooks. Only the Dispatcher
calls them; a handler never calls its own.

- `on_init(context)` runs once, on the operation's first call: make sure the config and the
  drivers are usable, open long-lived resources. When it raises anything but a `HandlerError`, the call
  fails with `HANDLER_INIT_FAILED` naming the exception's type, and the next call tries again
  with a new handler, after shutting the failed one down. When that shutdown fails, the
  retrying call's result carries a `SHUTDOWN_FAILED` warning. Over an update of toft it is
  `TOFT_UPDATED`, as in the call itself.
- `on_handle(request)` runs for each call, with the params already built.
- `on_shutdown()` runs once, when the Dispatcher closes (`dispatcher.close()`, or the end of
  `with dispatcher:`), newest handler first. It also runs after an `on_init` that failed part
  way, so it must tolerate a partial init.

## Modules: `ModuleSpec`

Every module and plugin exports `MODULE = ModuleSpec(...)`:

| Field | What it is |
|---|---|
| `name`, `config_cls`, `handlers` | The module's name, its `ModuleConfig` class and its handler classes. |
| `owns_scope`, `scope` | Whether it owns a scope, and the scope's top-level name: its own name unless set (`notebooks` for `notebook`). |
| `made_again` | The folders in that scope that it makes again (the toolkit's `cache` and `zips`): no backup has them. |
| `artifact_types` | The artifact types it registers. |
| `shared_names` | Those of its artifact types whose active artifacts may share a name (`task`); every other artifact's name is its type's once. |
| `stages` | Those of its artifact types whose artifacts have a stage, each to `Staged(kinds=(), unfinished=None)`: of which kinds (all, when it names none), and the hidden read that says what is still open of one by its `id`, which a move to a later stage warns of (`artifacts.set_stage`). It reports `unfinished`: per warning its `code`, `message`, `hint` and `names`, the owner's words in it. |
| `whereabouts` | Those of its artifact types whose things can go to a trash or be gone, each to the hidden read that says where any number of them are (`WhereaboutsParams`): by their artifacts' `ids`, by `names` for those that have no artifact, and of `personal` for a tenant. It reports `{"ids": {ID: …}, "names": {NAME: …}}` (`WhereaboutsParams.told`), each a `Whereabouts`: `state` is `there`, `trash`, `gone` or `away`, and of one in the trash `until` when it is kept and the command that restores it (`restore`, None once nothing does). While a thing is not there, nobody but its module makes its artifact active (`artifacts.set_status`). |
| `carried` | Those of its artifact types that a parcel can hold, each to a `Carried` (`toft.dispatch.carried`): the version of the document that one is written as, and four hidden operations of the module's own. `needs` says of each thing how large it is, which other things come along with it, and what of it stays out for someone else; `out` gives its document and how to read its files; `take` takes such things in, or says in a dry run what would become of each; `back` takes them back. `register` refuses an operation that the module doesn't have, or whose params are others. docs is the example (`toft_docs.parcels`). Default: none. |
| `tally` | How much the module keeps in a level, for the [global view](#numbers-for-the-global-view): `Tallied(operation, held=(), daily=(), busy=False)`. Every module that keeps records of its own has one. |
| `connector_configs` | Platform to `ConnectorConfig` class; the plugin that holds a platform owns its feature, and no second module may name it (`PLATFORM_EXISTS`). |
| `loads` | The modules of toft's or its own that its calls import only as they work (`toft_dataset.types.delta.tables`), by their whole names. A job imports them before its call begins, so an update of toft takes nothing from one that runs. A test finds a late import that is not named here. |
| `catalog` | The class of the module's catalog (`catalogs/<name>.sqlite`), when it has one: a restore migrates a backup's copy with it and hands over what the copy keeps of today's (`Catalog.carry_over`, [core](../core/README.md)). Name it, or a restore says the catalog is no module's. |
| `run_store` | Set by the module that keeps run history (`runs`): its tenant and its config to its `RunStore`. |
| `executor` | Set by the one module that runs runtime operations (`runtimes`): its context to the `Executor`. |
| `names` | `complete` type to `NameSource(operation, key, field="name", where={}, given=(), params={}, maybe=(), typed=None, suffix="", beside=None, of=None, titled=None, own=False, said="")`: the operation whose report lists that type's names under `key` (each record's `field`, only those matching `where`). It runs with its fixed `params` (profiles: `artifacts.find` with `type="profile"`), plus the values of its `given` fields already typed for the command being completed (a project's tasks: `given=("scope",)`); with one of them not typed yet there are no names. A `maybe` field's value goes along when it is typed (a file's `dir`), and the param `typed` names takes the word typed so far, for a list too long to give whole. `suffix` follows each name (`=` where a value is typed next: `--var since=`), and a question shows the record's field `beside` with each (a failure's id says little without what failed), and the name of the artifact whose id the field `of` has (what a change was done to: `work.create: Reply to Ana`). `titled` says that what is beside is a title, which the call takes too: Tab offers it in the place of the id, but where two have it, or something of one of the types that `titled` names (`(DOCUMENT,)`). `own` leaves out what is personal's, for a call that changes the tenant's own. `said` is what the question calls the type when there is none to offer (`there is no document in the trash here`): the type itself when it is empty, and None when the list may lack some, so that nothing is said. A field whose call takes only some of a type names their list in its `offers` (see the core README), and `to_undo("work")` is the source of the changes that a module's `undo` can take back. The CLI's completion and prompts dispatch it. |
| `shortcuts` | Shortcut word (`@last`, `@last-run`: `SHORTCUT_WORDS`) to `Shortcut(types, find)`: in a field whose `complete` type is in `types`, the word stands for `find(dispatch, complete)`, which dispatches at the level of the call it serves. The module that keeps what the word names fills it (artifacts `@last`, runs `@last-run`). |
| `facade` | What wraps the module's command group facade (`s.<module>`, `toft.<module>`): the session calls it once with the generic facade, whose `module_config` is the module's config, and gives what it returns. `None` (the default) gives the generic facade. dataset's adds `s.dataset["alias.table"]`. |

### Numbers for the global view

The global view shows every level side by side, and only counts, dates and lengths of time may leave a
tenant for it. So a module that keeps records tells how much, by an operation made for that alone: a
`TallyHandler`, which is hidden, child-only and not recorded, only reads, and answers with a `Tally`.
A new plugin `notes`, once `Held.NOTES` and `Daily.WRITTEN` stand in `tally.py`:

```python
class TallyNotes(TallyHandler):
    """Count the level's notes, and those written on each day (modules only)."""

    name = "notes.tally"
    module = "notes"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        rows = ...  # from the module's own catalog
        return Tally(
            {Held.NOTES: len(rows)}, {Daily.WRITTEN: span.counted(r["made_at"] for r in rows)}
        )


MODULE = ModuleSpec(
    "notes",
    NotesConfig,
    (TallyNotes, ...),
    tally=Tallied("notes.tally", (Held.NOTES,), (Daily.WRITTEN,)),
)
```

- **What it may tell stands in `tally.py`:** `Held` is what a level holds now, `Daily` what is told of each
  day. The module's `Tallied` says which of them are its own; each has one module that tells it, and a
  second is refused (`INVALID_TALLY`: documents and what is created are docs').
- **A new number** is a new name there, and has a place on the page: of `Held`, a name in `Kind`
  (`console/src/screens/global/shapes.ts`) and its words in `PARTS` (`words.ts`); of `Daily`, a name in
  `Counted` (`shapes.ts`) and a row in `MEASURES` (`trends.ts`). `console/tests/global.test.ts` fails for one
  that has none, once `console/tests/answers.json` is written again. The tenants README says what it counts.
- `Span` is the days that are asked for, by this computer's clock: `counted` puts a catalog's times on
  their days, `seconds` a stretch of time (past midnight it falls on both), `day_of` one time.
- A level that has nothing yet has 0 of it. A day that can't be known is `None` in its list, never 0.
- What takes longer the more there is (`SIZES`) is told only with `sizes`.
- What no list shows, a trashed or an archived thing, is not counted: `self.away(type)` gives the ids of
  the artifacts that are put away.
- **When the level's owner is busy** is a second question to the same operation, for a module that says so
  (`Tallied(..., busy=True)`; the schedule does). Its `busy(span)` answers with a `Busy`: moments from and
  until, whole days, and how many more there may be whose time nobody can say. Not what any of it is.

The tenants module asks for them (`tenant.overview`, `tenant.week`):
`context.tally_level(level, since=, until=, sizes=)`, or with `busy=True` for the second question, goes
through the gateway to that level and gets the answer of every module there that has a `tally`, and
nothing else can be asked this way. The level's catalogs are opened to be read alone, no run is recorded
there, and one that is being restored is said to be (`LEVEL_BEING_RESTORED`) without a wait. Any other
module is `GATEWAY_OWNED`, and in a tenant's session it is `LEVEL_OUT_OF_REACH`.

### A module's doctor

A module's doctor is its operation named `<module>.doctor` (`doctor.py`, `is_doctor`): no
field names it. `toft doctor` runs every one and prints each finding with its fix. A doctor:

- runs with no params, in main and offline: it is S0, `runs_in="main"`, shown on the CLI
  (neither hidden nor child-only), and every param has a default (`DOCTOR_INVALID`
  otherwise). S0 lets it run in an archived tenant too;
- needs a tenant or not (`needs_tenant`): `toft doctor` runs a tenant's doctors in one
  session, which sweeps the tenant's temp scopes first, and the rest on a Dispatcher with no
  tenant; with no tenant chosen it skips the tenant's doctors;
- reports each **finding** as a warning (`Outcome.warnings`) whose code names the problem and
  whose `hint` is its fix: a command that really runs, or what to do. A doctor that fails
  counts as a finding too. Its report holds the details for `--json`;
- may add **notes** that are not findings (shown, never counted) as `report["notes"]`, a list
  of `DoctorNote` (`{"code", "message", "hint"}`): a tool that is missing but optional, say;
- only reads unless a param asks it to fix: `toft doctor` never passes one. A doctor that can
  fix what it finds takes a param for it with a default (`artifacts.doctor --repair`, with
  `dry_run`), refuses it itself where it may not write (an archived tenant, or
  personal from a tenant: `refuse_changes`), and says the fix command in each finding's hint:
  `Finding(code, what, fix, mend)` and `report_of(findings, repair=...)` do that, with what
  each repair came to (`mend` may give back warnings: what it left as it was, and why), and `of_personal` finds why a tenant can't read personal's catalog
  (query and docs use them). One doctor writes without being asked: `sessions.doctor`
  finishes each expired session whose process is gone, as the design asks (`--dry-run` only
  lists them); what it finished is a note, and one it could not finish is a finding;
- never names a secret, and names no path outside `TOFT_HOME`.

```python
class Doctor(Handler):
    """Test main's packages against the lock."""

    name = "notebook.doctor"
    module = "notebook"
    safety_tier = "S0"
    needs_tenant = False  # main's packages: it runs with no tenant chosen too

    def on_handle(self, request: Request) -> Outcome:
        drifted = self.drifted()  # the packages whose version is not the lock's
        findings = tuple(
            Issue(
                "PACKAGE_DRIFT",
                f"{name} differs from the lock",
                "In toft's checkout, run: uv sync --all-packages --extra all",
            )
            for name in drifted
        )
        return Outcome(report={"drifted": drifted}, warnings=findings)


MODULE = ModuleSpec("notebook", NotebookConfig, (Doctor, ...))  # found by its name
```

`dispatcher.modules()` gives the registered specs, in the order they were registered. That is
how storage reads `owns_scope` and the vault finds `connector_configs`.

`dispatcher.operation(NAME)` gives the `OperationInfo` of one operation, and
`dispatcher.operations()` one per registered operation, in name order:
its name, module, safety tier, one-line help (the docstring's first line), `params_cls`,
`needs_tenant`, `hidden`, `child_only`, `runs_in`, `dry_run` (whether its params take
one), and `returns`: a `Returns`, what the call gives beside its report (`REPORT`, the
default; a fetch's `VALUE`, its Arrow table; `fetch_many`'s `CURSOR`, an open cursor whose
first batch is the value; `PREVIEW`, a table to show after the report, such as `files.show`'s
first rows, or no value when there is nothing to show). The CLI's help, shell completion and the facades' signatures read it, and leave out
the hidden and child-only operations.

`Dispatcher.register(spec)` refuses a spec that breaks a rule, registers nothing of it, and
says how to fix it:

| Code | When |
|---|---|
| `INVALID_RUNS_IN` | A handler's `runs_in` is not `main` or `runtime`. |
| `INVALID_READS_ONLY` | A handler says `reads_only`, and is not S0 in main. |
| `INVALID_DELETES_FOR_GOOD` | A handler says `deletes_for_good`, or a field of its params does, and there is no `dry_run` that says what would go, or no `asks_first` for the question. |
| `INVALID_CHANGES_TENANT` | A handler of another module than the tenants module says `changes_tenant = False`, so that an archived tenant would run it. |
| `INVALID_PLANNED_IN_MAIN` | A handler says `planned_in_main`, and runs in a runtime or opens a cursor; or it says `may_be_job` and is not `planned_in_main`. |
| `INVALID_ENDS_WITH` | A handler has `ends_with` and is not `planned_in_main`, or names an operation of another module, one its module doesn't have, or one that can't be told: it must run in main, be no planned call itself and take the params `run` and `status`. |
| `INVALID_SAFETY_TIER` | A handler's `safety_tier` is not `S0`, `S1` or `S2`. |
| `HANDLER_MODULE_MISMATCH` | A handler's `module` is not its spec's `name`. |
| `HANDLER_NAME_INVALID` | A handler has no `name`, or it is not `<module>.<operation>` with the operation in lower-case letters, digits and `_`, starting with a letter. |
| `MODULE_EXISTS`, `OPERATION_EXISTS` | A module or an operation of that name is registered already. |
| `MODULE_NAME_RESERVED` | The module is named `session` (the caller of what a session runs for itself), or like a command of toft's own beside the command groups (`CLI_COMMANDS`: `completion`, `doctor`, `console`, and the short word `use`), which its command group would hide. |
| `MODULE_SCOPE_RESERVED` | The module owns a scope (`owns_scope`) at `runtimes` or in it (`RUNTIMES_FOLDER`): that folder holds the runtimes and the package store, and is no scope. |
| `DOCTOR_INVALID` | Its `<module>.doctor` could not run as `toft doctor` runs it: not S0, not in main, hidden or child-only, or a param with no default (the message says which). |
| `INVALID_TALLY` | Its `tally` names an operation it does not have, or one that is no `TallyHandler` that stays hidden, child-only and unrecorded, or it tells a number that another module tells, or it says `busy` and its handler has no `busy()`. |
| `PARAM_NAME_RESERVED` | A param is named `value`, `check` or `from_cli`, which `dispatch` and `context.dispatch` take themselves; or like a global CLI flag (`json`, `tenant`, `environment`, `help`, `version`) without being an option block (a `Config` field). |
| `EXECUTOR_EXISTS` | A second module sets `executor`. |
| `PLATFORM_EXISTS` | A second module provides a platform (`connector_configs`): one plugin owns it, with its settings, feature and probe. |
| `NAME_SOURCE_EXISTS` | A second module lists the names of one `complete` type. |
| `SHORTCUT_UNKNOWN` | A module fills a shortcut word toft does not have. |
| `SHORTCUT_EXISTS` | A second module fills one shortcut word. |
| `INVALID_CONFIG` | The config given for the module is not its `config_cls`. |

## The Dispatcher

`Dispatcher(tenant, configs, run_store, session_id=None)` runs calls for one tenant: a
`toft.core.tenant.TenantContext`, or anything with its `name`, `environment`, `archived` and
`read_only` (the `Tenant` protocol). It is None only before a tenant is chosen, for the tenant
commands. `session_id` names the session it runs for (a notebook's or a script's token); left
out, the Dispatcher takes an id of its own.
`configs` maps a module's name to its config; a module without one gets its `config_cls()`
defaults. `dispatch(operation, value=None, **params)` runs a call and returns its
`ExecutionResult`. It never raises a `HandlerError`: every failure is in the result.

- **Params first.** It builds `params_cls` from the call before the handler runs, so a bad
  call fails with `INVALID_PARAMS` and the handler never runs.
- **Refused before it runs.** An unknown operation is `UNKNOWN_OPERATION`, with a "Did you
  mean" hint and the module's operations; a name debox had (`MOVED_OPERATIONS`) answers with
  where it went: "storage.write_parquet moved: use files.write". A `child_only` operation called at the top level is
  `CHILD_ONLY`. Without a tenant, an operation that needs one is `TENANT_REQUIRED`, whose
  hint says how to name one; the Dispatcher does not read the tenant list for it, so a
  damaged list cannot change the refusal. In an archived tenant, an `S1` or
  `S2` operation that needs it is `TENANT_ARCHIVED`, whose hint is `toft tenant unarchive
  NAME`; an `S0` one still runs, and so does one of the tenants module's that never changes the
  tenant it runs in (`changes_tenant = False`: promote, which changes personal). Personal read from a tenant session (`read_only`) refuses
  them the same way with `PERSONAL_READ_ONLY`, whose hint says to open a personal session or
  promote, also for an operation that needs no tenant. Both refuse a child call too. A
  refused call is not recorded: nothing ran.
- **Run history.** Every call that runs is recorded through the injected `RunStore`, unless
  its handler sets `recorded = False`: `started(RunStart(...))` (its tenant; its `level`,
  `personal` for a run at personal, a read of personal from a tenant session included, else
  `tenant`; its environment; its parent, the nearest recorded run above it; the session's
  id; and its params sanitized: secret fields and bind values redacted, and every text in
  them scrubbed as a log is), then `finished` with the result,
  or `cancelled` when Ctrl-C (or SIGTERM) stops it, however often it is pressed: it stops
  the handler at once, and what comes after waits for the handler's own clean-up (10 s at
  most) and for the record. The exception then carries the outermost
  stopped run's id, which `cancelled_run(exc)` reads (the CLI reports that run with
  `--json`). History keeps of a result only the report's `history_keys` with short values,
  and each warning and error redacted; the caller still gets the whole result. An executor
  says where it ran a call in `Outcome.placement`, a `Placement` (`runtime`, `installed`,
  `ticket_id`): the report gains each under a key the handler's report does not use
  (`ExecutionResult.executor_keys` names them, and `ExecutionResult.own_report()` leaves them
  out, so a listing still shows as a table) and history keeps them too
  (`EXECUTOR_HISTORY_KEYS`, `Placement`'s fields).
  `NullRunStore` records nothing (shell completion). `with runs_told(tell):` tells whoever waits
  for a call on this thread of each run once history has it: how the console knows the run of a
  call it started, without looking for it. A store that fails
  never fails the call: the result gets a `RUN_NOT_RECORDED` warning, after `finished` is
  tried twice. Its hint is the catalog's own where that knows more (`CATALOG_TOO_NEW`: a newer toft
  made it, so start this one again). A store that has a `kept_open()` (a context manager) is held open by it for the
  thread of a call, from its first event to the end of the call and of those it makes there: a
  call that makes ten others opens run history once, not 22 times. The store still writes each
  event at once and locks nothing between two. One that has a `param_dropped(run_id, param)` takes that
  param out of the run's params: a day that the call had no use for (`planner.day_unused`).
- **A call's one time.** A call has the time it was made (`context.called_at`, this computer's, with its
  offset), and so have its plan (`planner.planned_at`), its job's ticket and the reads it is planned by.
  A param that is the day of a call's date words (`day_words` names it) gets the day of that time before
  the first event, so history has it with the words, whatever refuses the call after that; when it can't
  write that event, the call says so (`RUN_NOT_RECORDED`). A test sets the time with
  `toft.testing.clock_at`.
- **A call's log.** While a recorded call runs, what it writes to `sys.stderr` still reaches
  the terminal and is copied to its log; its children's lines go to the same log. A session
  puts the tee on `sys.stderr` when it opens and takes it off when it closes (`runlog.hold`,
  `runlog.release`), so a logging handler made before the first call writes to the tee; one
  made before the session opened, writing to stderr, is pointed at a tee while it is on and
  back after. The tee is found by identity: never put on twice, and a wrapper a library leaves over it never
  doubles a line. The outermost recorded run hands the log to `finished` or `cancelled` as
  a `RunLog(text, written, cut)`: redacted first (`toft.core.redact`, with the secrets of
  every run in the call and what handlers marked secret; one `Scrubber` for the whole call,
  `Capture.scrubber`, made again only for a new secret), then cut to the store's
  `max_log_bytes`, keeping the end from a line start; `cut` says how many bytes were left
  out. Memory holds the raw end only; where it dropped the front, a further `reach`
  characters go too, so a secret the drop cut through leaves no piece. A store with
  `max_log_bytes = 0` gets no log and nothing is caught. A thread a handler starts, and a
  child process writing to the descriptor itself, reach the terminal only.
- **Code that isn't toft's** (a kit of the toolkit) runs inside `with scrubbed(secrets):`. What it
  prints, on `sys.stdout` too, then goes to stderr and the call's log alone, with `secrets()` and
  what looks like a secret taken out first, as a job's output does. stdout stays the caller's: the
  CLI's `--json` document goes there. What it writes to a descriptor itself (`os.write(1, ...)`), or
  a program it starts, is caught in a worker only.
- **Bugs.** An unexpected exception in a handler, or in a params class while the params are
  built, becomes `UNEXPECTED_ERROR`, which names the exception's type only: its message can
  hold a connection string or a bound value. So does an `Outcome` that cannot become a
  result (a status it does not know). What the computer refuses is no bug: `PATH_TOO_LONG`,
  `DISK_FULL`, or `RESOURCE_BUSY` for a file that another program holds. Nor is a package that
  is installed and does not load, as a file of it is gone: `PACKAGE_DAMAGED`, with the command that
  puts it back. In a process that was open over an update of toft it is `TOFT_UPDATED`: its code on
  disk is newer than the code that runs, so the hint says to start it again.
- **Runtime operations.** A `runs_in="runtime"` operation has its params built and its run
  recorded like any call, then goes to the executor instead of to its handler. The one
  module whose spec sets `executor` provides it, built on the first runtime call and closed
  with the Dispatcher. With none, the call is `NO_EXECUTOR`.
- **Reads with recording off.** `read(operation, **params)` runs an operation whose handler
  says `reads_only = True`, and records nothing, the children that say it too included; any
  other child is still recorded, as a top-level run. It is for a caller's own reads that are
  no work of the owner's: the console's page loads and polls (`Session.read`). Any other
  operation is `NOT_A_READ`.
- **`reads_only`** says that an operation changes nothing, whatever its params: no file, no
  record, no program or job started. It is off by default, and only an S0 operation in main can
  say it (`INVALID_READS_ONLY`). The tier is not enough: `artifacts.doctor --repair`,
  `sessions.finish` and `storage.open` are S0 too. To say it of an operation, add a case to
  `tests/unit/test_reads_only.py`, which runs each one and compares the whole home.
- **`asks_first`** says in a sentence what a call deletes, stops or replaces that no other call
  simply puts back (`toft storage gc`). The console asks with it before it runs one, and so do
  `runs.rerun` and `runs.preset_run`, whoever calls them: `asked_first(operation, params)` gives
  the sentences of one call, none for a dry run. A field one of
  whose values does so says it for that value (`asks_first` in its metadata). Every
  operation but a `reads_only` one says it, S0 too, or is listed in
  `tests/unit/test_asks_first.py` with why it needn't.
- **`deletes_for_good`** says that nothing brings back what the call deletes, so that a command typed at
  a terminal asks too (`toft.cli.deleting`, with the words of `asks_first`). It has a `dry_run`, which refuses
  what the call would refuse and says what would go: the person reads that above the question, and
  what goes is what they read, since it runs again after a `y`. Its value names the lists of that report
  that say so (`("items",)`): when all are empty, nobody is asked, and when they are others by then, the
  person is shown them and asked again. So each names the things, not how many, and nothing in it ticks but an
  `age`. `()` is for one that deletes the one thing it is given: all of the report says which. A field one of
  whose values deletes names the value (`"deletes_for_good": ("delete",)` in its metadata). An operation
  with an `asks_first` that doesn't delete for good is listed in the same test, with why: its files go
  to the trash, it only stops something, it is an edit.
- **`changes_with`** names the params that make an S0 operation change something, as the command
  line has them (`("--repair",)`): its tier says that it reads, so a screen says this too. A test
  (`tests/unit/console/test_tools_screen.py`) finds one that repairs, writes or asks first by a
  param and does not say so.
- **Session calls.** `session_call(operation, **params)` runs a `child_only` operation for
  the session itself (the `sessions` module's bookkeeping), with the caller `session`.
  Anything else is `NOT_CHILD_ONLY`; a child-only operation whose handler does not set
  `session_runs = True` (the vault's answers, storage's temp finish) is `CHILD_ONLY` there
  too, as at the top level: it needs a module's handler as its caller. `failed_result(operation, error, run_id=None)` is the
  result of a call refused before it ran, for a caller that refuses one itself (the session
  does), under a new run id or a stopped run's. A
  handler reads which session it runs in from `self.context.dispatcher.session_id`.
  Guards refuse the wrong caller: `refuse_unless_session(request, operation, hint)`
  (`SESSION_ONLY`, for what a session runs for itself: its record, its temp sweep),
  `refuse_unless_caller(request, operation, callers, hint)` (`NOT_FOR_CALLER`, for a step of the work of
  the modules `callers`) and `refuse_unless_sessions_module(request, operation)`
  (`SESSIONS_MODULE_ONLY`, for a step
  of finishing a gone session, which only the `sessions` module, `SESSIONS_MODULE`, runs).
  `refuse_unless_console(request, operation, hint)` (`CONSOLE_ONLY`) is for what a page of the console
  alone may ask, as `query.values`: the call is made in a session that the console opened, and by no
  handler (`request.from_console`). It prevents mistakes, not hostile code: Python that runs as the
  owner can open such a session too (`Session(opened_by="console")`).
- **Closing.** `close()` closes the executor, then shuts every started handler down, and
  returns what failed (`SHUTDOWN_FAILED`). A closed Dispatcher refuses calls with
  `DISPATCHER_CLOSED`.

## Child dispatch

A handler reaches another module only by dispatching a child operation, never by importing it:
`self.context.dispatch(operation, value=None, **params)`. The child runs on the same
Dispatcher and tenant, as a run of its own whose `parent_run_id` is the calling run. Its
`request.caller` is the calling handler's module; a top-level call has `caller=None`. Only a
child call may set a param marked `internal`. Inside a runtime, every request also carries
`request.planned` (`Planned(run_id, at)`): the run id and the time main planned the call
with, from the ticket; in main it is None.

A failed child raises its error in the parent as a `HandlerError`, whose hint names the
child's run: `(child run 01J...)`. From further down, the note says how many levels down the
call failed and in which run, `(child run 01J...; failed 3 levels down, in run 01K...)`, so it
stays one short note. Pass `check=False` to get the failed result instead. A chain of child
calls deeper than 8 is `DISPATCH_TOO_DEEP`: an operation that calls itself.

An operation that is no run itself (`recorded = False`) reads another module's with
`self.context.read(operation, **params)`: the child, which must be `reads_only`, leaves no run
either. With `dispatch` it would stand in run history as a call of the owner's, and `@last-run`
would name it.

`context.dispatch` goes through `dispatcher.dispatch_child(context, operation, value=None,
**params)`, the Dispatcher's entry point for child calls. It takes only a context the
Dispatcher gave a handler or its executor, so no caller can be forged; any other is
`NOT_A_HANDLER_CONTEXT`. Call `context.dispatch`, not `dispatch_child`.

A child call made inside a catalog's `transaction()` is `DISPATCH_IN_TRANSACTION`, a bug in the
handler: it names both operations and the catalog. It is raised with `check=False` too, so the
handler can't take it for a failed child. Call the operation before the transaction or after it.

A thread a handler starts has none of its call's context, so the Dispatcher keeps each
module's calls in progress: a child dispatched from such a thread hangs under its module's
latest call, and what the thread writes while the child runs goes to that call's log. Two
calls of one module running at once on two threads can't be told apart this way; the child
then hangs under the later one. When one of them is held to its plan (`planned_in_main`), the
child is refused with `THREAD_HAS_NO_CALL` instead: it could get the other's answers, or do what
no plan named. Start the thread with its call's context, and it is always known:

```python
pool.submit(contextvars.copy_context().run, work)
```

`context.mark_secret(value)` adds a secret the handler resolved, one no param held, to its
call's redaction set: the call's log, its runs' errors and the text in their params are
redacted of it, as of a secret param. The vault marks each secret it resolves, so a caller
that prints or raises it leaves no trace of it. What a call plans to give a child
(`planner.child(..., binds={"day": day})`) is a secret of the call from then on, as the child's own
secret param is, and a child's child's too: nobody needs to mark it.

`context.mark_open(*values)` says the opposite of values it gives its children as binds: the owner
wrote them down where toft keeps them (a constant of a saved pipeline), so nothing is redacted for
them. A value the call was given itself, or that was marked secret, stays one. `planner.mark_open`
says it in a plan, before the children are planned with them or after.

`context.mark_names(*names)`, and `planner.mark_names` in a plan, name files and folders. One that
holds a secret of the call is kept in no history or log at all, for what is left of it would say
which value it was (see "A file's name"). Call it before the name is asked about or written.
`download_targets` and the writes of a job do so themselves.

`context.dispatch_for(module, operation, value=None, check=True, **params)` dispatches a
child as another module: `request.caller` is `module`. It is for the module that provides
the executor, which acts for a plugin when it applies the writes a job asked for. Any other
module gets `NOT_EXECUTOR`, whose hint names the executor's module.

`with context.at_home() as home:` gives the executor's module its own context in the session's own
tenant. It is `context` itself, but for a call that reads personal from a tenant's session
(`s.personal`): there it acts through the session's own Dispatcher, which the session gives the
reading one (`Dispatcher(home=...)`). The runtime such a call runs in is made, locked and marked as
used in the tenant, never in personal. What is dispatched on `home` is a child of the call in
progress: in its run, its log and its secrets. Any other module is `NOT_EXECUTOR`.

`context.dispatch_as_called(operation, check=True, **params)` makes a call for whoever made the
call in progress: with no caller when the owner did, with that module's name when a module's
operation or a job did. The Dispatcher takes the caller from its own record of that call, so a
handler can't say whose it is. It is for the runs module, whose `runs.rerun` and
`runs.preset_run` make the owner's call again: any other module, and a thread a handler started,
is `RUNS_MODULE_ONLY`. The call meets what a direct one meets (`CHILD_ONLY`, the tier,
`VALUE_REQUIRED`, internal params), and it opens no cursor (`CURSOR_IN_CHILD`).

`with context.at_level(level) as there:` opens a session of another level's own for as long as the
`with`, and `there.dispatch(operation, value=None, check=True, **params)` runs an operation in it.
It is how the tenants module copies to personal (`tenant.promote`), and from a tenant it reaches
personal alone (`LEVEL_OUT_OF_REACH`). That level's history records each operation as a call of
the owner's, with no parent, no environment and no notebook, so nothing there says where it came
from; in the caller's history it is a child of the call in progress, at level `personal`. Any
other module, and a thread a handler started, is `GATEWAY_OWNED`. The session gives the Dispatcher
what opens the other level (`TenantGateway`); without one, as in a runtime, it is `NO_GATEWAY`. A
process that `TOFT_TENANT` holds to its tenant gets `TENANT_LOCKED`.

`context.at_level(level, dry_run=True)` only asks: every operation there runs with `dry_run=True`,
and neither history has it. An operation whose params have no `dry_run` is `NO_DRY_RUN`.

`context.elsewhere(ids)` is the one thing that a call in a tenant learns of another tenant: which of
these ids some other level has, and how many levels could not say. It is for `tenant.elsewhere`, which a
parcel asks before it takes anything in; any other module is `GATEWAY_OWNED`. Every other level is asked
as it stands, an archived one too, and nothing is written there.

Either way the level of `at_level` is in use for as long as the `with`: a restore of it is refused meanwhile
(`LEVEL_IN_USE`). While it is being restored, the `with` waits a moment for the end, and is then
`LEVEL_BEING_RESTORED`.

```python
class Welcome(Handler):
    """Welcome someone, through hello.greet."""

    name = "door.welcome"
    module = "door"
    params_cls = GreetParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        greeted = self.context.dispatch("hello.greet", name=request.params.name)
        return Outcome(report={"said": greeted.report["greeting"]})


dispatcher = Dispatcher(acme, {}, NullRunStore())
dispatcher.register(MODULE)
dispatcher.register(ModuleSpec("door", ModuleConfig, (Welcome,)))
print(dict(dispatcher.dispatch("door.welcome", name="ada").report))
dispatcher.close()
```

```text
{'said': 'hello, ada'}
```

## Planning a runtime call

A runtime operation runs as a job: it gets everything it needs at the start, in one ticket,
and can never ask main for more. So before it runs, main plans it with a `Planner`:

1. It adds the plugin's base feature, its module's name (`hello`): the plugin with its
   `run` extra.
2. It plans every param whose metadata has `complete="profile"` with `planner.profile`.
3. It runs the handler's own `plan(params, planner)` classmethod, if it has one.

Every question runs now, through the Dispatcher, as the plugin's own module: owner checks see
the plugin, not main, and run history records the question. So only the executor plans a
call: `dispatcher.planner_for(context, module, run_id=..., temp_scope=..., dry_run=False,
explain=False)` takes the executor's own context (the one its `ModuleSpec.executor` was
given) and gives a planner that asks as `module`. Any other module's context is
`NOT_EXECUTOR`, and one the Dispatcher did not give is `NOT_A_HANDLER_CONTEXT`. A `plan()`
hook may use:

| Verb | What it does |
|---|---|
| `planner.feature(name)` | The runtime must install this feature, e.g. `db[oracle]`. |
| `planner.profile(name)` | Resolves the profile (`vault.resolve`) and fetches its secret (`vault.secret`) now, keeping both answers for the job, and adds the feature of the plugin whose `connector_configs` holds the profile's platform: `db[oracle]` for an `oracle` profile. Returns the resolved profile, never the secret. A profile planned twice is fetched once. |
| `planner.ask(operation, **params)` | Runs a main-side read now and keeps its report for the job, which gets it without asking main again. Only S0 operations: a write is planned with `defer`. Returns the report as the job sees it, in JSON values (a path as text, a set as a sorted list). |
| `planner.path(scope, relative="", *, write=False)` | `ask("storage.path", ...)`, giving the `ScopedPath` main's answer holds. The answer carries that path as data (`AnsweredPath`: where storage placed the scope and the folder's real path then), so in the job the same `storage.path` call gets, as its value, the same `ScopedPath` (`values.answered_path`). A runtime reaches a granted folder as main does, never by building a path, and a link that replaced the folder since the plan is PATH_OUTSIDE_SCOPE at the use, as in main. |
| `planner.child(operation, **params)` | The job may run this runtime operation itself, in the same runtime (or a main one marked `child_in_runtime`). It is planned too: its features, profiles, questions and writes join the plan. What refuses its plan refuses the call's; a hook that catches that and goes on has granted the child all the same, and the job that calls it hears the refusal (`Ticket.refused`). Returns the level of its rows when it is a fetch that knows it before it runs (`planned_classification`), else `None`. |
| `planner.defer(operation, allocate=(), path_under=None, known_files=(), **params)` | The job may ask main to run this main-side write once it finishes. Each `defer` grants one write. A session that dies as it runs one leaves it to the next, which runs it again with the same params and ids: defer only an operation that stands that (`storage.write_file` and `storage.write_files` know a file they moved). `allocate` names params main fills now with a new id each; `defer` returns them, and the job leaves them out. `path_under` grants a folder instead of one path, for `storage.write_file` only: a relative folder such as `orders/2026` (`""` is the scope itself) whose names Windows takes as they are. `known_files` are the paths in the scope of the files under it that the plan knows already: a value of the call may stand in such a name, and in no other (see "A name is no secret"). |
| `planner.at_end(**params)` | For a call `planned_in_main`: the operation it `ends_with` is run with these params, now (`running`) and once as the call ends. Nothing in a dry run, or in a child's plan. |
| `planner.day_unused(param)` | For an operation whose day is marked `day_always`, as what it names may have date words of its own (a pipeline's document). The call has none after all, so the day it has in `param` says nothing: one that toft filled in goes from the run's params, and one that a person gave is a warning (`DAY_NOT_USED`). Of every other operation with `day_words` the Dispatcher does this by itself. Nothing for a child, in the plan of a job, or in explain. |
| `planner.as_job()` | For an operation that `may_be_job`: this call needs a runtime. `True`: name nothing more and return, for the hook runs again to plan the job. `False`: go on. See "A call main plans for itself". |
| `planner.reading()` | The planner for a child that a dry run runs all the same, as it only reads: `planner.reading().child(...)` plans its profile with its secret and its driver in a dry run too. |
| `planner.use_runtime(name, made_for=None, takes_over=None, exact=False)` | The call must run in this runtime. Without `made_for` it is one somebody made, which must hold every feature. With it (`pipeline:<id>`) it is that pipeline's alone: found by `made_for` whatever it is called, or made as `name`; when there is none, the one made for `takes_over` (`draft:<name>`: it was dry run before it was saved) becomes it. `exact`: features the call does not need go from it, when no other call uses it. |
| `planner.resolve_source(params)` | Checks a `FileSource` and asks storage for its file now (`storage.path`), so a scope's rules refuse it before any runtime starts. See "Files: sources and targets". |
| `planner.stage(path)` | Copies an outside file into the call's temp scope now. |
| `planner.download_targets(params, classification=..., sources=(), names=(), level_from=None)` | Grants one `storage.write_file` per file under a `FileTarget`'s folder. `sources` are what the source calls the files, `names` what they are called in the folder, when the plan names them itself (a kit's outputs). |
| `planner.mark_open(*values)`, `planner.mark_names(*names)` | As the context's: values that are no secret, and names no history keeps a part of. |
| `planner.fetch_targets(params, classification=None, level_from=None)` | Plans `fetch_all(to=)`'s `dataset.write` child, with the rows' planned level and what set it. |

Those verbs are all a hook can do. It can read `planner.module` (the module it plans as),
`planner.config` (its config), `planner.dry_run`, `planner.explain`, `planner.run_id`,
`planner.planned_at` and `planner.call_scope` (the name of the call's own temp scope, which
`planner.is_call_scope(scope)` compares), and ask `planner.has_operation(name)`, but the
planner keeps the context it asks with private: a hook that could dispatch past the verbs
could fetch a secret in explain.

`planner.features_only` is true when the plan is made for the runtime's sake alone and the call
does not follow (`toft.dispatch.ahead`). A hook that would refuse the call for what only a run
gives it, such as the value of a variable, goes on without that, so that the plan still names
every feature. Past a refusal of one part of the call it goes on with `planner.goes_on(refusal)`,
and `runtimes.ensure` warns of it in those words.

`planner.dry_run` is true in a dry run and in explain. Then `defer` grants nothing (it still
returns the ids) and an `ask` with `write=True` is refused, so the plan cannot write. A child
planned for it keeps the dry run, so the child's writes are not granted either. An explain
planner (`explain=True`, the design's `Planner.for_explain`) plans the same way and never
fetches a secret: `profile` still resolves the profile, so the features are right. Its
`Plan` also says what the call would be allowed, by name, for an explain to show:
`profiles` (each profile planned, by name), `would_ask` (the `vault.secret` call each
profile's secret would be fetched with, never run) and `would_defer` (the writes the call
would be granted; none when the call is a dry run itself). A plan made any other way leaves them empty.

`toft.dispatch.calls.explain_plan(context, operation, params)` is that in one call, for the
executor's own `explain` operation (`runtimes.explain`; `toft.dispatch.explain.Explain` is
its base): it parses `params` with the operation's own params class (`INVALID_PARAMS`
otherwise) and gives back the handler and, for a runtime operation, its explain plan (None
for a main-side one, which has nothing to plan, unless its `Handler.runtime_call` names the
runtime call it makes: then both are that call's). Another module's context is
`NOT_EXECUTOR`.

Here a stand-in executor plans each runtime call and gives back the plan instead of running
it:

```python
from dataclasses import dataclass, field

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerContext,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Planner,
    Request,
    RuntimeCall,
)


@dataclass(frozen=True, kw_only=True)
class TableParams(Params):
    table: str = field(metadata={"help": "The table.", "positional": True})
    id: str | None = field(default=None, metadata={"internal": True})


@dataclass(frozen=True, kw_only=True)
class FetchParams(TableParams):
    dry_run: bool = field(default=False, metadata={"help": "Plan it, write nothing."})


class Where(Handler):
    """Say where a table lives (a read, in main)."""

    name = "hello.where"
    module = "hello"
    params_cls = TableParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"schema": "sales", "caller": request.caller})


class Keep(Handler):
    """Keep a table's name under an id main gives it (a write, in main)."""

    name = "hello.keep"
    module = "hello"
    params_cls = TableParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"id": request.params.id})


class Fetch(Handler):
    """Read a table, in a runtime."""

    name = "hello.fetch"
    module = "hello"
    params_cls = FetchParams
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: FetchParams, planner: Planner) -> None:
        planner.feature("hello[fast]")
        where = planner.ask("hello.where", table=params.table)  # runs now, in main
        if where["schema"] == "sales":
            planner.defer("hello.keep", table=params.table, allocate=("id",))

    def on_handle(self, request: Request) -> Outcome:
        raise NotImplementedError  # runs in a runtime, from the ticket


class PlanOnly:
    """A stand-in executor: it plans each runtime call, as the real one does first, and
    gives back the plan instead of running the call."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context  # the executor's module's own context

    def execute(self, call: RuntimeCall) -> Outcome:
        params = call.request.params
        planner = self.context.dispatcher.planner_for(
            self.context,
            call.handler.module,
            run_id=call.request.run_id,
            temp_scope="t1",
            dry_run=params.dry_run,
        )
        return Outcome(value=planner.plan(call.handler, params))

    def close(self) -> None:
        pass


dispatcher = Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore())
dispatcher.register(ModuleSpec("hello", ModuleConfig, (Where, Keep, Fetch)))
dispatcher.register(ModuleSpec("runner", ModuleConfig, (), executor=PlanOnly))

plan = dispatcher.dispatch("hello.fetch", table="orders").value
print(plan)
print([(a.call.operation, dict(a.report)) for a in plan.answers])
print([(d.call.operation, sorted(d.ids)) for d in plan.deferred])
print(dispatcher.dispatch("hello.fetch", table="orders", dry_run=True).value.deferred)
dispatcher.close()
```

```text
Plan(features=('hello', 'hello[fast]'), answers=1, children=0, deferred=1, runtime=None)
[('hello.where', {'schema': 'sales', 'caller': 'hello'})]
[('hello.keep', ['id'])]
()
```

A unit test of a plan hook does the same: it registers a stand-in executor, or a handler of
the executor's module that gives back its own context to plan with.

### The plan and its ticket

`Plan` holds the features, the answers (`Answer`: the call, its report and, for a read whose
value is a `ScopedPath`, that path as data), the children
(`Call`), the deferred writes (`DeferredGrant`, with `path_under`, its `files` and the allocated
`ids`),
the outside paths it bound (`PlannedOutside`: `planner.child` binds a child's as the
Dispatcher binds a call's, so another tenant's file is refused while planning), the children
whose own plan was refused (`RefusedCall`), the runtime, the tenant and its environment, the run
id, the call's temp scope and
`planned_at`: main's local time, with its UTC offset, when planning started. The runtime
fills `{date}` and `{time}` with it, so a folder planned before midnight is the one written
after it.

`plan.ticket(operation=..., params=..., configs=..., value_in=None, caller=None)` builds the
single-use `toft.contracts.Ticket` from it, with a new ticket id, toft's version and main's
version of each `toft-<name>` plugin its calls name. `ticket_params(params, caller)` gives
the params a ticket carries: every field as JSON, less the internal fields of a top-level
call. Calls in a plan are made with `call_of(module, operation, params)`: every param,
defaults too, as JSON, so a call matches whether a param was given or left to its default.

An answer can hold a secret (a profile's), so the ticket carries it, and no `repr` of a plan,
a planner or a ticket shows params, answers or reports.

A job runs in a tenant and works in its call's temp scope, so `ticket` refuses a plan with
no tenant (`TENANT_REQUIRED`, whose hint says how to choose or make one) or no temp scope
(`TEMP_REQUIRED`, a bug in the executor: an explain plan has none and is never a ticket).
`plan.tenant` and `plan.temp` are `None` then.

A profile planned by two modules (a plan and its child in another plugin) is fetched once
and answered under each module: the job's calls are granted by module, operation and
params.

### When planning is refused

Every refusal raises a `HandlerError` whose hint says how to fix it, and the call fails
before any runtime starts. A planned call that does not exist or has bad params gets the
Dispatcher's own `UNKNOWN_OPERATION` or `INVALID_PARAMS`.

| Code | When |
|---|---|
| `ASK_NOT_READ_ONLY` | `ask` was given an operation that is not S0. Plan the write with `defer`. |
| `ASK_SECRET` | `ask` was given `vault.secret`. Only `profile` fetches a secret, and never in explain. |
| `NOT_A_MAIN_OPERATION` | `ask` or `defer` was given a runtime operation: use `child`. |
| `NOT_A_RUNTIME_OPERATION` | `child` was given an operation that runs in main and is not marked `child_in_runtime`: use `ask` or `defer`. A call `planned_in_main` may name any. |
| `NOT_A_JOB` | `as_job` was asked by the plan of an operation that doesn't say `may_be_job`. |
| `NOT_JSON` | An `ask` answer holds a value JSON cannot carry (bytes, a date, a decimal, a NaN), or is nested too deeply. The message names its type, never the value, in the contracts' words: `the report of storage.raw: holds a bytes, which JSON cannot carry`. |
| `PROFILE_PLATFORM_UNOWNED` | No registered plugin's `connector_configs` holds the profile's platform. Raised before the secret is fetched. |
| `PLATFORM_REMOVED` | The profile is on `local`, a platform toft's predecessor had, and no plugin provides it: local files come in with `toft storage copy-in`. |
| `PLAN_CYCLE` | A `child` loops back to an operation being planned. The hint shows the loop. The same child planned by two siblings is fine. |
| `PERSONAL_NOT_COPIED` | A tenant's plan asked for a path in one of personal's scopes (`personal:NAME`). A job uses only its tenant's own files: the hint has the Python that takes a copy. The vault, dataset, queries, lookups and pipelines say the same of a name of personal's, by its form alone. So is any question of a job planned through `s.personal` in a tenant's session (a path, a profile), as its ticket would carry the answer; what main runs itself (`planned_in_main`) may ask. |
| `PLAN_WRITE_IN_DRY_RUN` | `ask` was given `write=True` in a dry run or explain. |
| `INVALID_ALLOCATE` | `allocate` names a param the deferred operation does not have (with a close name and its params), or one the call also gives. |
| `PATH_UNDER_NOT_SUPPORTED` | `path_under` was given for an operation other than `storage.write_file`. |
| `INVALID_PARAMS` | `path_under` is a folder no file could match: `..`, a drive or a leading `/`, read as storage reads a path in a scope (`relative_parts`; or not text). |
| `INVALID_NAME` | A folder name in `path_under` breaks Windows' name rule (`core.names.WINDOWS_NAME_RULE`: a forbidden character, a dot or a space at the end, a device name, more than 255 bytes). The message names the folder by its place, never by its text. |
| `UNEXPECTED_ERROR` | A `plan()` hook raised something other than a `HandlerError`, and no path too long, full disk or held file. The message names the exception's type and the operation only, never the exception's text, which could hold a secret. |
| `PATH_TOO_LONG` | A `plan()` hook or a handler met a path longer than the system allows, and said nothing of its own about it: Windows' long paths are off. The hint says how to turn them on. |
| `TENANT_ARCHIVED` | In an archived tenant, a planned child or deferred write is not S0. |
| `STAGE_WITHOUT_TEMP` | `stage` was called on a call that has no temp scope (an explain plan, or a planner made without one). |
| `NO_EXECUTOR` | `stage` was called and no module provides an executor, so there is no temp scope to stage into. |
| `NEEDS_FILES` | A shortcut was planned and no installed plugin provides `files.fetch_*`. The hint says how to add it, and that the download still works. |
| `NEEDS_DATASET` | `fetch_targets` was given `to=` and no installed plugin provides `dataset.write`: call `fetch_all` without `to` to get the rows back. |

### A call main plans for itself

An operation that runs in main calls what it likes. One whose params say which calls it makes, as
a pipeline's document does, sets `planned_in_main = True`: main then plans the call as it plans a
job's, and holds its handler to the plan (`Grants.from_plan`). So `runtimes.explain` lists all it
can do, and what changes between the plan and the run can't make it do anything else.

- **Its handler's own calls** are the ones its plan named, param for param: a `child` runs, in
  main or in a runtime, and may name any operation; a read planned with `ask` gets the answer the
  plan heard, and is not asked again; a write planned with `defer` runs at once, once for each
  `defer`. Anything else is `NOT_GRANTED`, from a thread its handler started too. What a child
  calls is the child's own.
- **An in-process value is `VALUE_NOT_PLANNED`,** as a plan names params alone. Write the data
  into the call's temp scope (`own_temp`) and pass its path as a param.
- **A call is held for as long as it runs.** A thread its handler started that goes on after it,
  or a generator read then, has no plan to be held to. So wait for the threads and close the
  generators before the handler returns.
- **`request.planned`** has the call's run id, the plan's time and the folder of a temp scope
  made for the call, which goes when it ends (`own_temp` gives that one).
- **The plan fetches no secret and copies no file.** Each child is a call of its own, which
  main plans again as it runs.
- **`ends_with`** names an operation of the same module, hidden and child-only, that writes down
  that the call began and how it ended. As the plan says `planner.at_end(**params)`, before it
  asks anything more, main runs it with the status `running`; and it runs it exactly once as the
  call ends: done, failed, refused by the rest of its plan, or stopped by Ctrl-C, which waits for
  it and for each call it makes, so keep it short. It gets those params, `run` (the run's id) and `status` (`cancelled` for a call that was
  stopped), and at the end as its value the call's result as JSON with its secrets taken out
  (None for `cancelled`). When it fails, the call goes on, or keeps its result, with a
  `START_NOT_RECORDED` or `END_NOT_RECORDED` warning. So say `at_end` first: a call refused,
  stopped or killed before it leaves no trace there.
  A call whose process was killed could tell nothing more: finishing its session does
  (`runs.session_finished`, or `runs.job_unbegun` for a job that never began, so the runs module
  is its caller then), with the run and `interrupted` alone. Of a run it was never told of, the
  operation says so in a warning, which the finish passes on. A dry run is not told of.
- **`may_be_job`** is for an operation that only sometimes needs a runtime: a pipeline whose
  document reads a source. Its plan hook asks `planner.as_job()` as soon as it knows, right after
  `at_end` and before it names a child:

  ```python
  @classmethod
  def plan(cls, params, planner):
      steps = read(params, planner.ask)
      planner.at_end(name=params.name)
      if steps.need_a_runtime and planner.as_job():
          return  # it is a job: this hook runs again, to plan it as one
      ...
  ```

  When the answer is `True`, main hands the same call to the executor. The hook then runs once
  more and plans it as any job: it hears what it heard the first time, `as_job()` is `False`, and
  the plan has secrets, stand-ins, deferred writes and the rules of "Planning a runtime call". It
  stays one call with one run, which run history shows in its runtime. A job of it outlives its
  kernel, and `toft runs cancel` ends it.
- **How far such a job got** it says itself: `toft.dispatch.progress.write_progress(request, {...})`
  keeps the whole of it in the job's temp scope (`progress.json`, with a `schema_version`), as often
  as it likes, also while others read it. One that can't be read, as another toft wrote it or it has
  another shape, counts as none, and the job's end is told all the same. `toft runs show` has it as
  `progress` while the job runs. When there is no result to tell, as its worker crashed or it was
  stopped, the operation it `ends_with` gets the progress as its value's `report`. Beside a result, the report's own keys count. Whoever ends
  the job tells of it: main, the session that finds it done, or `toft runs cancel`. So that
  operation may be told of one end twice. It keeps the first, but for how far the job got: who
  is first may know only that it is over, as the job's folder was gone. When it could not write
  all of the end, it says `tell_again` in its report (true): the job is kept then, and the next
  call or session tells it again. Ctrl-C tells such a job to stop
  and waits 5 s for it before it ends the worker; a second Ctrl-C ends it at once. Put names,
  counts and codes in the progress. A value of the call, or the message of an error, may be
  secret, and nothing takes it out.

## Inside a runtime: grants, stand-ins and effects

A job gets everything it needs in its ticket and can never ask for more. In the runtime a
Dispatcher in worker mode (`Dispatcher(..., grants=Grants.from_ticket(ticket))`) runs it:

- **The ticket's own call** is the only top-level call, and it runs once (a second is
  `NOT_GRANTED`). It takes the ticket's run id and caller, its params are parsed as main
  parsed them, and each outside path in them is bound again here (a path in another
  tenant's folder is `OTHER_TENANT_PATH` in the runtime too). Main records its run.
- **A child call** runs in one of three ways, by what the ticket grants the calling module:
  a runtime operation planned with `child` runs here, and so does a main one marked
  `child_in_runtime` (only as a planned child); a main-side read planned with `ask`
  gets the stored report; a main-side write planned with `defer` is recorded as an effect
  and returns `{"deferred": true}` at once, with the ids main allocated (and `"again": true` when
  the job asked for the very same write before, which its plan had twice). Calls match exactly
  on `call_of(caller, operation, params)`, so a param left out matches its default, and a
  grant belongs to the module whose plan declared it: a child in another module cannot use
  it. A folder grant (`path_under=`) takes `storage.write_file` of a file strictly inside
  its folder, read by storage's own rule (`relative_parts`, so `a.csv.`, `CON` or a NUL byte
  is no file), once per file: names are keyed as storage spells them (`same_name_key`: NFC,
  then casefolded on Windows and macOS).
- **Anything else is `NOT_GRANTED`**, an operation with no handler too (never
  `UNKNOWN_OPERATION`). The hint names the operation and the plugin whose `plan()` must
  declare it. A deferred write whose grant was used already is `NOT_GRANTED`, and its hint
  says to plan one `defer` per write. A deferred write cannot carry an in-process value
  (`VALUE_NOT_DEFERRABLE`): stage the data in the call's temp folder and pass its path. A file
  whose name held a secret of the call is `VALUE_IN_FILE_NAME` (see "A file's name").
- **The tenant** is its name, its environment and the call's temp folder
  (`TenantContext.for_runtime`): opening a catalog or reaching `files/` is `NOT_GRANTED`.
  `dispatch_for` and `planner_for` are `NOT_EXECUTOR`: a runtime has no executor.

`TicketRun(ticket, modules, value)` (in `_ticketrun.py`) builds that Dispatcher from the
modules the runtime loads. It runs runtime handlers with nothing recorded in main, so it is
not exported: only the worker and `toft.testing` import it, and the architecture checker
refuses it in a module or plugin, however it is reached. The modules' runtime handlers are
registered as themselves and every main-side handler as a **stand-in**, with the same name
and params, that never runs the real one. Stand-ins are not recorded: main records the
questions when it plans and the writes when it applies them. The runtime's own child runs
are kept in a `BufferedRunStore`, sanitized, with their start and end times by the
runtime's clock. `result()` runs the call once (`TICKET_USED` after) and gives the
`RuntimeResult` envelope. A report JSON cannot carry fails the call with `NOT_JSON` (`the
report of sink.stamp: holds a datetime, which JSON cannot carry`), and the envelope still
carries the effects and child runs.

**Secrets stay in the runtime.** The planner marks the answer of a profile's secret
(`vault.secret`) as one (`Answer.secret`). When a job reads it, its stand-in marks each of
its texts (`mark_secret`), as the vault does in main. Before `TicketRun` returns the
envelope it scrubs every text the job made in it of the secrets the call met
(`Dispatcher.ticket_secrets`: its secret params, the secret answers it read, what its
handlers marked): the outcome's report, keys included, every warning's and error's code,
message and hint, the child runs' results, and what stands in their params and the effects'. A
code stays a code: `SAID_HUNTER2` is `SAID_REDACTED`. Main scrubs what it records again with the call's own secrets.

**A name is no secret** (`scrubbing.py`). A scrubber goes by the letters alone, and a value may be
any word: a run given `sales` lost its table `sales.a`, and main refused the write. So four
things stay as they are: a result's own fields, what stands at the operation's `result_names`,
the names of an operation's own params, of an effect and of a child run (`scrubbed_params`; main
goes by its own list of them, not by the runtime's), and main's own words in the write of a file
(below). What else stands in a write main planned is
scrubbed like the rest, and the write says which grant it is under (`Effect.grant`): main knows a
param it planned again though it is scrubbed (`is_scrubbed`), a mapping's keys too, and takes it
from its own ticket. Any other param counts as it was sent. A planned param the runtime scrubbed is
kept in no run history of main's either.

**A file's name** under a folder grant is main's word or the job's, and only the job's is scrubbed
(`Grants.own_words`):

- A file the plan named (`download_targets` with `sources` or `names`, or a `to_name` that needs
  nothing of the source's name) goes to main under its whole path, letter for letter the one in the grant. So
  the rows of today, bound by today's date, are written to `orders_{date}.csv`, and `a-1.csv` and
  `a-2.csv` of a call given `1` and `2` are never one text, which main would have to tell apart.
- Of any other file only the granted folder stays, and the name behind it is scrubbed. One that
  held a value is `VALUE_IN_FILE_NAME`: main can't say which file it is, and doesn't receive the
  value. The file is made by then and isn't kept; the hint says to name it with a `to_name`.
- Of where a file is staged the call's temp folder stays, and the name `Delivery.staging()` gives
  it (`part_name`: the ticket's run, which no source knows, an id of the `Delivery`'s own, and a
  number).
  A plugin that stages one under another name (`staging_file`) has that scrubbed too, with the
  same refusal if a value was in it.

A value that begins in main's words and ends in the job's is taken out whole. In main, a path a
value stands in is kept in no history or log, not in part either: `orders_<redacted>.csv` beside a
`to_name` of `orders_{date}.csv` would say which value it was. That holds for each run of the call
(the plan's `storage.path`, the write) and for what a refusal says (`FILE_EXISTS`), and for the
folder too (`mark_names`), and for what is left of a name in `VALUE_IN_FILE_NAME`. What the call returns has
the names, in its `files` and its errors. One name stays in part: a name only the job knew, in what
the job itself says of it, which reaches main scrubbed as all it sends.

Back in main, `apply_result(context, ticket, result)` takes the envelope against the ticket
main planned, and trusts nothing else:

1. A result for another ticket, or whose outcome is another run's, is `TICKET_MISMATCH`, and
   nothing of it is applied.
2. The result is taken once, for the call in progress (`Dispatcher.record_imported`, the
   executor's module only: `NOT_EXECUTOR` for another). The same envelope again is
   `RESULT_APPLIED`, and in another call `TICKET_MISMATCH`, so no effect is applied twice.
   The child runs are recorded first, under the call's run, with their `caller`,
   `parent_run_id` and the runtime's times, held within the call's window (from its start
   to now: a time outside is clamped), and scrubbed again with the call's secrets. A record
   toft's worker would not write (a field missing or of another type, another run's result)
   is not recorded: a `RUN_RECORD_INVALID` warning says why, naming the field, never its
   value.
3. Each effect is applied in order, as a child dispatch from its module through the normal
   gates (`dispatch_for`), and only if the ticket deferred it and the grant is still free;
   allocated params take the grant's ids, and planned ones that were scrubbed what the plan
   said (`Grants.as_planned`). The first effect that does not fully succeed,
   `FAILED` or `PARTIAL` (read from its status, not its errors), stops the rest, which may
   depend on it: the call is `PARTIAL` (`FAILED` stays `FAILED`) with every error and
   warning of that effect, and an `EFFECTS_SKIPPED` warning counts the rest. A call that
   failed still gets the effects it asked for before it failed. The reports of the effects
   applied (a `PARTIAL` one's too) go in the report's `effects`, in order.

### The inline executor

`InlineExecutor` runs that whole path in this process, with no runtime to build: each call
gets its own temp scope from storage (`storage.temp_create`) and gives it back when it ends
(`storage.temp_discard`; one that stays is a `TEMP_NOT_REMOVED` warning). The ticket and the
result go through their bytes on the way, as with a real runtime. In-process values pass
straight through, and no report names a runtime.

`toft.testing.inline_session(tenant="t", *, modules=(), specs=None, environment=None, **configs)`
is how a test uses it: a session for `tenant` (made in `TOFT_HOME` if missing) with every module
`toft.modules` lists (or `specs`, in their place), the given `modules`, and a stand-in
`runtimes` module whose executor is the inline one. A module of a listed name that is not the
listed one is `MODULE_EXISTS`. In a script, set `TOFT_HOME` to a folder of its own first: in
your own, `~/.toft`, it is `THE_USERS_OWN_FOLDER`.

```python
import toft_echo
from toft.testing import inline_session

with inline_session(modules=(toft_echo.MODULE,)) as s:
    assert s.dispatch("echo.say", text="hi").report["text"] == "hi"
```

A real runtime runs the same `TicketRun` in a worker process, `python -m toft.worker`, one
ticket per process over its stdin and stdout: see `src/toft/worker/README.md`.

`toft.testing.killed_mid_job(s, operation, **params)` leaves that call's job as a killed kernel
does: it ran to its end, and its result and staged files wait in its temp scope.
`finish_left_jobs(s)` then finishes it as the next session does, and returns each run's status
and `files`. An operation whose job writes files has a test with the two (`test_left_job.py` in
the db, httpapi and transfer plugins).

**What inline mode can't prove.** The job runs in the test's process, so a handler that keeps
a context in a global, or finds main's Dispatcher through `gc`, can reach main's Dispatcher
here and call past its ticket. A real runtime runs the job in a worker process where main's
Dispatcher does not exist, so only there is that path closed. A green inline test shows the
operation keeps to its ticket when it asks through its own context.

## Fetch verbs and cursors

A module that reads data (a database, a file, a lake table) writes one `FetchHandler` and
gets three operations, which work like a DB-API cursor:

| Operation | Returns |
|---|---|
| `<module>.fetch_one` | The first row as a one-row table; the source is closed at once. |
| `<module>.fetch_many` | A cursor holding the first `size` rows (default: the module's `fetch_size`). |
| `<module>.fetch_all` | Every row as one table, up to `max_rows`. Past it the call is `PARTIAL` with `TRUNCATED`, and the source is cancelled. |

Each is a runtime operation at S0 that returns a value (`Returns.VALUE`, or `CURSOR` for
`fetch_many`: an Arrow table in
`ExecutionResult.value`, never stored in run history; its `rows` are in the metrics), and
each takes `allow_classification`, which lets the target `to=` writes take data of a higher
level: levels are checked only where data is written, so without `to` it is
`INVALID_PARAMS`. `fetch_all` also takes `to`, `mode` and `keys`, which write every row to a
lake table: its plan declares a `dataset.write` child (`planner.fetch_targets`, which is
`NEEDS_DATASET` when no installed plugin provides `dataset.write`), and the call runs it in
the same runtime and returns its report as `written`, with no table, and its warnings
(`TIMESTAMP_TRUNCATED`) as the call's. The rows go to it as a
`pyarrow.RecordBatchReader`, read as the write asks for them, never all held at once, with
the level the source reports (`classification`); a source that fails on the way fails the
call with its own error. With no row,
every verb returns an empty table that keeps the columns.

The write's level is part of what its grant matches, so the plan holds it: the source's
`planned_classification(params, ask)` classmethod says the level its rows will be (`ask` is
`planner.ask` while planning and main's stored answer in the job), and
`classification_origin(params, ask)` names where it comes from, which a
`CLASSIFICATION_BLOCKED` hint gives ("The rows are confidential because of ..."). The write
gets the stricter of the planned level and the one the source reports; a reported level the
plan never saw (stricter than it, or no planned level at all) is
`CLASSIFICATION_NOT_PLANNED` before any row is sent, and the failed call keeps that level as
its `classification`. A source whose rows have no columns (a
JSON `[]`) writes nothing: the call succeeds with a `NO_RECORDS` warning naming
`source_label(params)` ("the source" unless it says), whose hint is the source's own fix,
`no_records_fix(params)` (a file's: check the file and its records option; by default:
check what the call reads), and `written` has `rows` 0. `max_rows` with `to` is
`INVALID_PARAMS`: a lake write takes every row. The verbs of a module that runs in main
(dataset's) validate their params in main as they would while planning
(`validate_params`).

**Rows too many for a value.** An operation that runs a `fetch_all` as its child can have the
rows kept in its own temp scope instead of returned: `to_parquet="rows.parquet"`, a path inside
that scope, with the operation's temp scope open (`own_temp`; in a job, the one all its calls
share). They are written as they come, `fetch_size` at a time, and `metrics["rows"]` counts
them. `max_rows` is then the caller's own cap: without it every row is kept, and with it the
source is asked for no row past it, with no `TRUNCATED`. Records with no columns are
`NO_RECORDS`. A caller with no temp scope is `NO_CALLER_TEMP`, a path that leaves it
`PATH_OUTSIDE_SCOPE`, a file that can't be written (a full disk) or is there already
`VALUE_NOT_WRITTEN`, and with `to` it is `INVALID_PARAMS`. Only a child call may give it: from
a person it is `INVALID_PARAMS`. `dataset.write`'s `parquet` takes such a file.

```python
from collections.abc import Iterator

import pyarrow as pa

from toft.dispatch import FetchConfig, FetchHandler, ModuleSpec


class Orders(FetchHandler):
    """Rows of the orders table."""

    module = "shop"
    source_cls = OrdersParams  # what names the rows to read: the verbs add their own params

    def batches(self, params, context) -> Iterator[pa.RecordBatch]:
        conn = open_connection(params)
        try:
            yield from read_batches(conn)  # every batch with the first batch's schema
        finally:
            conn.close()  # closing the generator is how a verb cancels the source


MODULE = ModuleSpec("shop", FetchConfig, (*Orders.verbs(),))
```

- The module's config extends `FetchConfig` (`max_rows=1_000_000`, `fetch_size=10_000`, each
  1 or more, and `cursor_idle_s=600`, above 0: else `INVALID_CONFIG`). A verb of a module
  without one is `NOT_A_FETCH_CONFIG`. `cursor_idle_s` is only for a cursor main holds (below).
- A source param named like a verb's own (`size`, `max_rows`, `to`, `mode`, `keys`,
  `allow_classification`, `to_parquet`) is `FETCH_PARAM_CLASH` when `verbs()` builds them.
- `batches` yields one schema throughout (another is `SCHEMA_CHANGED`) and, with no rows,
  one empty batch with the schema. A failure to close the source is a `SOURCE_NOT_CLOSED`
  warning naming the error's type only: the rows read are complete.
- Optional: `source_report()` (the call's report, asked once the source is closed; with
  `reports_at_once = True` as a cursor opens too, for a report that is whole by then),
  `source_warnings()` and `source_classification(params)`.
- Optional: `stage_source(params, planner)`, a classmethod, for a source that reads a file
  from outside toft (`planner.stage(params.outside)`). The verbs plan it last, after the
  source's own `plan()` and `fetch_all`'s `to=` write, so a call those refuse copies nothing.
  In the job, `batches` finds the copy from the call itself: `self.request` is the call being
  read, set by its verb (`files.staged_file(self.request, params.outside)`).

### Cursors

`fetch_many` opens a cursor. Its source stays where the call runs, and main asks for each
next batch:

- `Dispatcher.next_batch(cursor_id, size=None)`: the next batch, up to `size` rows. A size
  under 1 is `INVALID_PARAMS`, and the cursor stays open. An id with no open cursor is
  `CURSOR_NOT_FOUND`.
- `Dispatcher.close_cursor(cursor_id)`: cancel the source and finish the cursor.
- `Dispatcher.release_cursor(cursor_id, reason=None)`: the owner dropped it, or its executor
  ended it (`reason`, an `Issue`: the runtimes module's idle watch). This only queues the id
  (safe in a finalizer and on any thread); the cursor is closed at the next safe point: the
  start or the end of a top-level call, a cursor step, `close_released()`,
  `close_cursors()` or `close()`. Each safe point also calls the executor's `drain()`, which
  gives back the temp scopes of released values and the files of released batches. A
  later step on a cursor closed that way gets `reason` instead of a bare `CURSOR_NOT_FOUND`
  (kept for the latest 256 such cursors).

The cursor's id is its run's id. **A cursor is one run**, `running` while it is open and
finished when it closes: by `close_cursor`, by the batch in which its source runs out (the
cursor reads one batch ahead, so that batch says `done`; a source that knows it may have more,
`FetchHandler.may_have_more`, is not read ahead, and its last batch may hold no rows), when it
is dropped, or when its
session ends or changes environment (`close()` closes every open cursor first). The
finished run has `rows` and `batches` in its metrics. Next-batch requests are no runs. The
cursor's effects (deferred writes) are applied when it closes, as children of its run. A
source that fails in a later batch closes the cursor `FAILED`, its effects so far applied;
Ctrl-C during a batch, or while the cursor opens, records the run `cancelled`, drops its effects
and closes the source. A session whose
process died with a cursor open leaves the run `running`; finishing that session ends it
`interrupted` (`runs.session_finished`).

**Stopping one from another thread.** No Ctrl-C reaches a thread, so a program that reads a cursor
in one (the console does) calls `Session.interrupt()` from another: the call or the batch that waits
for a runtime ends as with Ctrl-C, its worker stopped and its run `cancelled`, and
`KeyboardInterrupt` is raised where it waited. It is for good: each later runtime call of that
session ends so too. So use it on a session that has one thing to do, then close it: `close()`
raises nothing for it, and a cursor still open is dropped as Ctrl-C drops one, its run `cancelled`.

**Letting go of a batch at once.** A batch read from a runtime is a file in the call's temp scope,
memory-mapped, and goes at the session's next call once nothing holds the table. A program that
waits long between two batches drops the table and calls `Session.close_released()`.

Only a top-level call opens a cursor: a child's `fetch_many` is `CURSOR_IN_CHILD`, because
nothing lets a handler step a cursor (read with `fetch_all` or `fetch_one` there). The one
exception is a runtime call that is a `fetch_many` itself and gives its child's cursor as its
own: a shortcut, below. Main steps and closes that one as it does any other.

**A cursor handed off.** A `fetch_many` that runs in main and only finds out what to fetch (a
saved query's) can't open the cursor as its child. It gives the call that opens it as its
outcome's value:

```python
params = {"profile": "erp", "sql": sql, "binds": binds}
return Outcome(report={"query": "orders"}, value=HandOff("db.fetch_many", params, own))
```

The Dispatcher then makes that call as a top-level one. Its result is what the caller gets,
with the first call's warnings and what its report adds, so the cursor's id is the opened
call's run, stepped and closed as any other. When the opened call fails, so does the first
one: the caller gets the first call's failed result, each hint naming the opened call's run.
`own` puts an issue of the opened call in the first module's words (`query.fetch_all` for
`db.fetch_all`).

Run history has two runs: the first with its own params and `history_keys`, never the params it
handed over, and the cursor's, which keeps the first one's id (`RunStart.handed_by`), so two
cursors open at once, or one left `interrupted`, can be told apart. Only a `fetch_many` that
runs in main hands off, only to one that opens its cursor (`INVALID_HAND_OFF`), and a child call
of one is still `CURSOR_IN_CHILD`.

Where the cursor lives is the executor's business (`Executor.next_batch`, `Executor.close_cursor`): the inline executor keeps its `TicketRun`
in this process, and a runtime's worker keeps it there. Inside the runtime each step runs in
the call's own frame (`Dispatcher.serving_cursor`), so what the source calls in a later
batch is still that call's child, under the ticket's grants.

**A cursor main holds.** A source that runs in main (`runs_in = "main"`: dataset's `Rows`)
opens its cursor in main when main calls `fetch_many`: no executor, no plan, no ticket. The
Dispatcher keeps it beside the cursor's run (`HeldCursor`, over the same `SourceCursor`) and
serves `next_batch` and `close_cursor` from memory. It closes as any cursor closes (its rows
run out, `close_cursor`, a dropped cursor, its source failing, the session's end), and once
it got no request for its module's `FetchConfig.cursor_idle_s`: it holds no process, so the
next safe point closes it, its run gets `CURSOR_IDLE_CLOSED`, and a later step on its id says
why. Each one gets a handler of its own, started for it and shut down when it closes, so two
cursors open at once each keep their source's state (`source_report`).

**One thread per cursor.** A cursor takes no lock: use each from one thread, or share it only
behind your own lock. In Python, `fetch_many` returns a `toft.api.Cursor`
(`src/toft/api/README.md`); on the command line, `fetch-many` pages through it
(`src/toft/cli/README.md`).

### Shortcuts: a fetch that downloads its file

`transfer.fetch_all(profile="sftp1", name="orders.csv")` is two flows in one call: a child
`transfer.download` into the call's own temp scope, then a child `files.fetch_all` of the
file there. A module gets it by naming its download, and reads nothing itself:

```python
@dataclass(frozen=True, kw_only=True)
class RemoteParams(SourceParams, ReadOptions):  # format, columns, csv={...}, excel={...}, ...
    ...


class Remote(FetchHandler):
    module = "transfer"
    source_cls = RemoteParams

    @classmethod
    def remote_file(cls, params):  # None: this call's rows come from `batches`
        return RemoteFile(
            download="transfer.download",  # writes through `downloads.Delivery`
            source={"profile": params.profile, "name": params.name},  # its own params
            name=params.name,  # what the file is called: made safe here
            options=params,
        )
```

- **Both children are planned in main**, so nothing is downloaded for a call main can refuse:
  whatever the download's own `plan()` refuses, a format nothing says (`FORMAT_REQUIRED`:
  neither `format` nor the name's extension), options of another format, `to=`'s write, and
  no files plugin (`NEEDS_FILES`).
- **Each child is a run** under the fetch's own. The report and the metrics are both
  children's, the read's winning. The file goes with the call's temp scope: when the fetch
  is done, or when its cursor closes.
- **The limits are the calling module's**: its config's `max_rows` and `fetch_size`, never
  files'. `TRUNCATED` names the operation that was called.
- **The rows' level is the source's** (`planned_classification`), and a refused `to=` names
  what set it (`classification_origin`), not a temp scope.
- **One file.** The download calls `delivery.refuse_many(names)` before it reads a byte:
  `MULTIPLE_FILES` lists up to 20 of the files and says to `download` them, then read them
  together with a name pattern. Where a name alone may mean two files, `refuse_many(names, one)`
  also gives the options that mean one.
- A remote name is no template and no pattern: `{`, `}`, `[` and `]` in it become `_` where
  the file is kept.

## Files: sources and targets

Every operation that reads or writes a file names it the same way, from `toft.dispatch`. A
module mixes the params into its own, and storage resolves every file to a scoped path, so
no handler builds a path from a param.

**`FileSource`**, where a file is read from and how it is parsed:

| Param | Default | What it is |
|---|---|---|
| `scope` | | the storage scope |
| `dir` | `""` | the folder inside the scope (`""` is the scope's own) |
| `name` | | a file name, or a pattern (`orders_*.csv`: `*`, `?`, `[`), read as one table |
| `outside` | `None` | a file outside toft instead of `scope` and `name` (an `OutsidePath`) |
| `format` | `None` | `csv`, `json`, `jsonl`, `parquet`, `xlsx` or `xml`; else from the extension |
| `columns` | `None` | the columns to read (default: all) |
| `csv`, `excel`, `json`, `xml` | `{}` | the format's option block |
| `add_file_column` | `None` | a column recording the file each row came from |

`check()` refuses, with `INVALID_PARAMS`, a source that names no file (`scope` and `name`, or
`outside`), names two, or has a folder in `name` (it belongs in `dir`), and an option block
another format takes (an `excel` block for a CSV). `format`, `columns` and the option blocks
are `ReadOptions`, which a shortcut's params mix in without the place. `source_format()` is `format` or the
extension (`FORMAT_REQUIRED` when neither says), and `options()` the format's block, its
defaults when none was given.

**Option blocks** are frozen configs, given per call as a mapping or the class itself:

| Block | Class and defaults |
|---|---|
| `csv` | `CsvOptions(delimiter=",", quote='"', header=True, encoding="utf-8", skip_rows=0, null_values=("",))` |
| `excel` | `ExcelOptions(sheet=None, header_row=1, range=None, skip_rows=0)`: `sheet` a name or a position from 0; `range` like `B2:F100`, its first row the header (not with `header_row`) |
| `json` | `JsonOptions(records=None)`: the dotted path to the list of records in one document (`data.items`); JSON Lines takes no `records` |
| `xml` | `XmlOptions(records, types={})`: `records` (required) the repeating element, `orders/order` or `//order`; `types` a column's Arrow type (`int64`, `decimal128(10, 2)`) |
| writing Parquet | `ParquetOptions(compression="zstd")` |

A value a block can't hold is `INVALID_CONFIG` (an unknown key too, with a close name). A
list given for a tuple (`null_values`) comes back as the same tuple from the CLI and across
a ticket.

**`FileTarget`**, where files are written:

| Param | Default | What it is |
|---|---|---|
| `to_scope` | | the scope to write into |
| `to_dir` | `""` | the folder inside it, made if missing; a template |
| `to_name` | `None` | the file name (default: the source's own); a template |
| `if_exists` | `"fail"` | `fail`, `overwrite` or `skip`: `storage.write_file`'s own rule |
| `dry_run` | `False` | say what would be written; write nothing |

**Name templates.** `to_dir` fills `{date}` (`2026-12-07`), `{time}` (`235959`) and `{run_id}`;
`to_name` fills those and the source's `{name}`, `{stem}` and `{ext}` (with its dot):
`to_dir="orders/{date}", to_name="{stem}_{run_id}{ext}"`. An unknown placeholder is
`INVALID_PARAMS`, listing the ones that work there. Main fills them once, with the plan's run
id and time (`planned_at`, main's local time): in the runtime, `planned_dir(params,
request)`, `planned_name(params, request, source_name)` and `planned_path(...)` fill them the
same way from `request.planned`, so a folder planned just before midnight is the one written
after it. Of an operation that has a param for its day (`day_words`), `{date}` is that day (`files.named_at`):
the one its date words count from, that its caller gave, or that it was called on. History keeps it, so the
call made again another day names the same file. An operation that fills a template itself asks `named_at` too. Outside a planned call they are `NOT_PLANNED`.

**Names from a source** (a remote file's, an attachment's) are untrusted: `safe_name(raw)`
keeps the last segment and replaces what Windows forbids with `_` (`../../etc/passwd` gives
`passwd`, `a:b.csv` gives `a_b.csv`; a byte that is no UTF-8 is written out: `caf_xe9.csv`), and
drops the characters that turn text around (U+202E and its like, with which `gnp.exe` shows as
`exe.png`); an empty, reserved (`CON.txt`) or over 255-byte name is `INVALID_NAME`. `planned_name` runs it on
the source's name, and fills `to_name`'s `{name}`, `{stem}` and `{ext}` from the safe one.
**The caller's own `to_name` is never rewritten**:
`check_name_template` (run by `download_targets` while planning) refuses one that holds a
folder (`sub/a.csv`: `INVALID_PARAMS`, put it in `to_dir`) or that Windows would refuse or
change (`a:b.csv`, `CON.csv`, `a.csv.`, an empty name: `INVALID_NAME`), with a hint.
An operation that takes a `format` calls `refuse_other_format(to_name, format, writes=...)` too:
a name whose ending is another format's (`orders.csv` for Parquet) is `INVALID_PARAMS`, and the
hint gives the right name and, when it is one of `writes`, the format to pass. `others` names
formats only that operation has, which no file reader knows (db's `sql`); `cli=False` leaves the
flag out of the hint of an operation that runs from Python alone. Call `own_name` first, which
refuses a name no file can have. `files.write` and `db.download` do both; db as its params parse,
since a plan reads the profile's secret before the operation's `plan()` runs.

**Planning.** A file plugin's `plan()` uses the planner's file helpers:

- `planner.resolve_source(params)` runs `check()` and asks `storage.path(scope, dir/name)`
  (`storage.path(scope, dir)` for a pattern) now, so `SCOPE_NOT_FOUND`, `PATH_OUTSIDE_SCOPE`
  (a path that leaves the scope, a folder linked into another tenant's too) and the scope's
  own rules refuse the call before any runtime starts, and a hard-linked file is
  `HARD_LINKED_FILE` (a pattern's files are refused one by one as they are read). It
  returns storage's answer, or `None` for an `outside` file.
- `planner.stage(path)` copies an `outside` file into the call's temp scope now
  (`storage.copy_in`, as the executor's module) under `staged_name(path)`, its name made
  safe (`in.csv:hidden` is `in.csv_hidden`), and returns its path in the temp scope. The job
  finds the copy from its own params, with no path of its own: `staged_file(request,
  params.outside)`, a read-only `ScopedPath`. The Dispatcher already checked the path when it
  bound it (`INSIDE_TOFT_HOME`, `OTHER_TENANT_PATH`, a link that leads out,
  `HARD_LINKED_FILE`) and copy_in checks it again. The file's identity, size and change time
  are compared before and after the copy, which begins once a write would show in them
  (`toft.core.paths.at_rest`): a file written to or replaced meanwhile is `SOURCE_CHANGED`,
  never read torn. A folder is `OUTSIDE_NOT_A_FILE`, no file
  `FILE_NOT_FOUND` (`files.validate_outside`, which a plugin's `plan()` calls too, so a dry run
  or explain, which copy nothing, refuse them alike), no executor the Dispatcher's own
  `NO_EXECUTOR`. A fetch source stages in `stage_source`.
- `planner.download_targets(params, classification=...)` checks `to_name`
  (`check_name_template`), asks `storage.show(to_scope)` (`SCOPE_NOT_FOUND`, hint `toft
  storage create SCOPE`) and `storage.path(to_scope, to_dir)` (`PATH_OUTSIDE_SCOPE` for a
  folder already linked out of the scope), and defers one `storage.write_file` folder grant
  under the filled `to_dir`, with `if_exists`, the source's level and the call's `allow_classification` (its
  params are a `DownloadTarget`: a `FileTarget` plus `allow_classification`), so storage's
  own gate rules on the level in main. `to_dir` and a grant's `path_under` follow one rule,
  storage's (`check_folder`, by `relative_parts`: `/` or `\` between names, each name
  composed): one that leaves a scope (`..`, a drive, a leading `/`) is `INVALID_PARAMS`, one
  with a name Windows would refuse or change `INVALID_NAME`. A dry run grants nothing. It
  returns the folder. `sources` are the source's names of the files, when the plan knows them, and
  `names` the files' own under `to_dir`, when the plan makes them: give it every one it can, for a
  value of the call may stand in no other file's name (the grant's `files`). Given `level_from` (`profile erp`), a level the scope does not take is
  `CLASSIFICATION_BLOCKED` now, before anything is read, and the hint names it. In a shortcut
  (`to_scope` is `planner.call_scope`) nothing is asked or granted: the file stays where it is.
- `planner.fetch_targets(params)` turns `fetch_all`'s `to=` into a `dataset.write` child
  with `mode`, `keys`, `allow_classification` and the rows' level.

In the runtime a download makes one `Delivery(context, request, classification=level)`:
(its params are a `DownloadInto`, `FileTarget` and `allow_classification`).
`delivery.staging()` is where the next file is written, in the temp scope, under a name no other
`Delivery` of the job uses (all of a job's files wait there until it ends), and
`delivery.put(staged, source_name)` moves it into place with
`storage.write_file(scope=to_scope, path=planned_path(...), staged=..., if_exists=...,
classification=..., allow_classification=..., source_name=<the remote name>)`: only `path`,
`staged` and `source_name` may differ from the grant, so no write can leave the folder or
change the rule. `delivery.already_there(names, sources)`, called before the first byte, does
in the job what the plan does for names it knows (`download_targets(sources=...)`): two files of
one call that would land on one name (a fixed `to_name` for two sources, or `Report.csv` and
`report.csv` on Windows and macOS) are `INVALID_PARAMS`, whatever `if_exists` says, since one
would be lost; under `fail` the files already in the scope are `FILE_EXISTS`, listed together;
under `skip` it returns them, and the job downloads only the rest. `names` are safe ones
(`delivery.named(raw)`), `sources` what the source calls them. Main applies the writes, and the
call's report gets `files`, one row per file, its `source` the write's `source_name` (where the
file came from, `b:c.csv`, not the name it was staged under; `None` when the write named none):

```json
{"source": "a.csv", "to_scope": "landing", "to_dir": "orders/2026-12-07",
 "to_name": "a.csv", "size": 1024, "sha256": "…", "action": "written"}
```

`action` is `written`, `overwritten` or `skipped`: only main knows, since the write is its. The
files the job left as they were come first, `skipped` with `sha256` `None` (nobody read them):
`delivery.kept()` is those rows, for the job's own report. A source's name is text from outside:
`downloads.shown(raw)` is how a row or a message says it, `?` for what would move a terminal's
cursor and `caf\xe9.csv` for a byte that is no UTF-8.

**Many files.** `Downloading` brings a list the job made (a remote folder's files a pattern
matches) one after another through one `Delivery`: `take(files, read)`, then `outcome(report,
level)`. It refuses before the first byte what it can (`already_there`; more than the config's
`max_files`, `TOO_MANY_FILES`; more than its `max_download_bytes`, `TOO_MUCH_DATA`), and gives
each file the bytes the call has left. One that fails does not stop the others (the call is then
`PARTIAL`), unless it is the only one or no other can come after it: a full disk (`DISK_FULL`,
`files.onto_disk`), the call's bytes spent, or a code the module names (`last`: the connection
is gone).

A source that may call two files the same (mail: two messages that each hold an `invoice.pdf`)
gives `take` a `label`, what each file is part of. It goes into the file's name before the
extension (`invoice_LABEL.pdf`), in every call and not only in one that matches both: `skip` knows
a file by its name. `told` is then what a person reads as its source (the message's subject and the
file's name), and `lost` the errors of what the source could not list, which fail the call as a
file's do. A `to_name` is every file's of a call, so one whose name no file can have (`CON.pdf`)
needs a call of its own among others: `own_call(file)` is the hint that gives it, in the
operation's options.

A dry run's report has `would_write`, one row a file with the same `source`, `to_scope`,
`to_dir` and `to_name` (`downloads.would_write(request, sources)`). A server may name its file
only when it answers:
- the plan gives `download_targets(sources=("file",) if fixed_name(params) else ())`: where
  `to_name` holds none of the source's `{name}`, `{stem}` and `{ext}`, a file already there is
  refused before anything is read;
- the job calls `delivery.named(raw)`, which makes the server's name safe, or refuses it
  (`INVALID_NAME`), then `already_there`, both before the file is read;
- a dry run gives `would_download(request, [None], "the API")`: `would_write`, whose `source` is
  `None`, and `to_name` too unless the call fixes it, and a `note` that nothing was asked, so a
  file that isn't there fails only when the call runs.

**On the command line** a file can be one `DIR/NAME` argument, split at its last `/` when
`--dir` is not given: `toft files fetch-all landing 2026/12/orders.csv` reads `orders.csv`
in `2026/12`. A part left empty (`2026/`, `/orders.csv`) is `INVALID_ARGS`. Option blocks
are JSON: `--csv '{"delimiter": ";"}'`. The `json` block is `--json-opts`, because `--json`
is the global flag; any other param named like a global flag (`json`, `tenant`,
`environment`, `help`, `version`) is refused when its module registers
(`PARAM_NAME_RESERVED`).

## Text that is kept as it is typed

A document's draft, a query's, and what is typed for an artifact (`artifacts.draft`) go by one rule,
`toft.dispatch.writing`. **A text of an artifact needs nothing more:** `artifacts.draft` keeps what is
typed for the params of any operation, by its name and by what it changes, and `useDraft`
(`console/src/drafts.ts`) sends it. A text that is no param of an operation needs a row of its own:

- Its params inherit `Writing` (`base`, `writer`, `number`), and its row has an `edit`, a `writer` and a
  `number`. In one transaction it reads the row, drops the text when `is_late`, refuses it with
  `DRAFT_STALE` unless it `goes_over` the one there is, or the two are the same, and else writes the
  text, one `edit` higher, with who sent it.
- What is saved or thrown away empties the row and does not delete it, so `edit` only goes up and a
  late text is known. A save from a terminal names no writer, and the row keeps its last one.
- A save that the console ends drops the draft itself, as its page may be closed by then: `saves()` of
  the keeper gives what goes with it, and keeps a number below it for what the closing page sends.
- In the page, `keepTyped` (`console/src/typed.ts`) sends the text, waits, tries again and has both of
  two. Its place says what is the text's own: the address, `read`, which makes the text of the server's
  answer, `without`, which leaves out what holds a credential, and the longest it waits. `KeptLine.vue`
  and `KeptBox.vue` show how it goes. The keeper of documents (`screens/documents/keeper.ts`) stays by
  itself: it also keeps versions and a second text aside.

## Tests

```sh
uv run pytest tests/unit/dispatch
```

A change here is a core change, so it runs every unit test and every plugin's tests (see
`AGENTS.md`, "Tests").
