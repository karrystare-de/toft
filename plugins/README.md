# Plugins

For whoever builds toft or a plugin of it; to use toft you need none of this.

A plugin is one feature of toft in its own package: `plugins/<name>/`, installed as
`toft-<name>` and imported as `toft_<name>`. The repository is a uv workspace, so every folder
under `plugins/` is a member. This page is the guide for writing one. Copy the closest existing
plugin (`echo` is the smallest) instead of starting from nothing.

## Layout

```
plugins/<name>/
  pyproject.toml     name "toft-<name>"; base dependency: toft only (a workspace source)
                     [project.optional-dependencies]: `run` (execution dependencies) and one
                     extra per engine, named after its platform (`oracle`, `postgres`, `sftp`)
                     [tool.toft]: title, summary, module, tags, features (extra -> help)
  README.md          generated above the notes markers, hand-written below
  src/toft_<name>/
    __init__.py      MODULE = ModuleSpec(...)
    configs.py       module config and connector configs (light)
    params.py        Params classes (light)
    handlers.py      handlers with `runs_in` (light: no driver at import time)
    cli.py, facade.py
    types/<engine>/  driver code, imported lazily inside on_init or on_handle
  tests/             unit tests with fake drivers, never shipped
```

`plugins/echo/` shows the smallest working shape: `pyproject.toml`, `README.md`,
`src/toft_echo/{__init__,params,handlers}.py` and `tests/test_echo.py`.

## The light part

Everything outside `types/` is the light part. It imports with only `toft` installed, because
main imports every plugin's `MODULE`, `cli` and `facade` to build the CLI, completion and help.
Never import a driver there. `tests/unit/core/test_light_main.py` imports every plugin's light
part with the drivers refused, and fails on a plugin laid out another way; CI runs it in its
`light main` job, where main is installed with no extras at all.

- A plugin imports only itself, `toft.core.*`, `toft.dispatch` and `toft.contracts`. It
  reaches another module through child dispatch, `self.context.dispatch(...)` (see
  [the dispatch README](../src/toft/dispatch/README.md)), never through the Dispatcher
  itself (`self.context.dispatcher.dispatch(...)`), which would run the call with no caller.
  `uv run python scripts/architecture.py` finds every import that breaks these rules; CI runs
  it on every pull request (a change to the toolkit alone skips it).
- A plugin opens, lists, makes or removes a file or folder only through a `ScopedPath`
  storage gave it: `self.context.dispatch("storage.path", scope=..., relative=...).value`,
  with `write=True` in its own scope. A library that opens a path itself gets the path's
  read form (`p.os_path_to_read()`) or, where the plugin may write, its write form
  (`p.os_path_to_write()`), handed on at once. It builds no path itself (`Path(...)`,
  `os.path.join`, text such as `f"{root}/x"`, the tenant's folders), and only the params
  classes the checker lists take an `OutsidePath` (see
  [the core README](../src/toft/core/README.md), Paths). `scripts/architecture.py` finds
  these too, under the rules `raw path` and `outside path`; the core README, "What the
  architecture checker finds", says what it can't see, which a review must.
- Drivers (`oracledb`, `psycopg`, `paramiko`, `exchangelib`, `deltalake`, `duckdb`) are
  imported only in `types/<engine>/`, lazily: inside `on_init` or `on_handle`, never at the
  top of a module. `deltalake` and `duckdb` belong to the `dataset` and `pipeline` plugins
  only. A module of your own that a function imports, as an engine is, goes into `loads` of your
  `MODULE` too: a job imports it before its call begins, so that an update of toft meanwhile takes
  nothing from it (`tests/unit/dispatch/test_loads.py` finds one that is not there). `keyring` belongs to main's vault: a plugin never imports it.
- The packages of a plugin's other extras (its features) are imported only in its
  `types/<engine>/`, lazily, like drivers: main may not have them, nor a runtime built for
  another feature. A plugin whose `run` extra installs such a package (pipeline has the
  defusedxml of `files[xml]`) imports it in its `types/<engine>/` too.
  `scripts/architecture.py` reads them from each plugin's `pyproject.toml`
  and finds an import elsewhere (rule `feature package`); `test_light_main.py` refuses them.
- A plugin that exists only for tests sets `[tool.toft] internal = true`. Main does not
  depend on it and `toft.modules` does not list it; tests register it.
- A first-party plugin (main installs it) is named in three places: the root
  `pyproject.toml`'s `main` extra, its `[tool.uv.sources]` (`{ workspace = true }`), and
  `toft.modules.FIRST_PARTY`. `toft.modules.MODULES` imports `toft_<name>` when it is first
  read, never when `toft.modules` is imported. `dataset` is the example:
  - the `main` extra names the plugin without its extras, with a lower bound only
    (`"toft-dataset>=0.1"`): it comes from the workspace beside main, as toft comes to a
    plugin, so a cap would only block the plugin's own next release
    (`tests/unit/core/test_dependencies.py` refuses one);
  - a driver main itself runs the plugin with goes in the `main` extra by its own name, and
    only with an ADR that says why (deltalake and duckdb: ADR 0004; openpyxl, with which
    files writes a workbook: ADR 0006). Its other drivers stay in the plugin's extras, which
    a runtime gets with the plugin's features. A package both name (pyarrow, deltalake,
    duckdb, openpyxl) takes the same bound in both, which the same test checks;
  - run `uv lock`, commit `uv.lock`, then `uv run python scripts/gen_plugin_readmes.py`;
  - main without the plugin is `NOT_INSTALLED` (its hint is the one command that installs toft), and CI's
    `light main` job, which installs every workspace package with no extras, imports it
    with its drivers missing;
  - `tests/unit/core/test_first_party.py` checks all of this for every plugin
    `FIRST_PARTY` names, so a new one needs no install test of its own;
  - its extras are named in the root's `all` extra, which `uv sync --all-packages --extra all`
    installs for the checks and the tests. Nothing syncs `--all-extras`: `plugins/toolkit` has
    an extra for each of the toolkit's kits.
- A plugin that keeps records has a `tally` (`ModuleSpec.tally`): how many there are, for the global
  view, in numbers alone. See "Numbers for the global view" in
  [dispatch](../src/toft/dispatch/README.md#numbers-for-the-global-view); one that has a catalog and
  nothing to tell says why in `tests/unit/test_overview.py`.
- `plugins/toolkit` alone imports `toft_kit`, the toolkit's own package, for `show`, `bundle`,
  `zip`, `zip_sizes`, `verify`, `cache` and `doctor`. `scripts/gen_kit_extras.py` writes its extras from the kits' `pyproject.toml`
  files, the ones that clash into the root's `[tool.uv] conflicts`, and `toolkit/kits.json`, one
  index of the kits, which toft reads when it starts (and with it the extras of the other
  plugins: run it after you add one). CI runs it with `--check`.

## The README

A plugin's README is generated above its notes markers from `[tool.toft]` (title, summary,
module, tags and features) and its `MODULE`'s operations, in a table of each operation's
name, where it runs, its tier and its help (the first line of the handler's docstring). A
plugin that makes operations from files of its own, as `plugins/toolkit` does from the kits,
names them in `[tool.toft.made]` (`name` and `help`): they are one row. Write your own text between the notes markers at the end; it is kept. After you change
`pyproject.toml` or an operation, regenerate it:

```sh
uv run python scripts/gen_plugin_readmes.py           # rewrite the READMEs that differ
uv run python scripts/gen_plugin_readmes.py --check   # name them and change nothing (CI)
```

## Features

- The base feature `<plugin>` installs the plugin with its `run` extra. A plugin with no
  execution dependencies has an empty `run` extra (`run = []`, as echo has).
- An engine feature is `<plugin>[<platform>]`. A profile's platform names the feature
  directly; the plugin whose `ModuleSpec.connector_configs` holds that platform owns it, so
  `db[oracle]` is the db plugin's `oracle` extra.
- Every dependency has a lower bound and a cap on the next major. The exceptions come from
  the workspace: a plugin names toft bare (`dependencies = ["toft"]`) and takes it from the
  workspace (`[tool.uv.sources] toft = { workspace = true }`), so it always gets the toft
  beside it, and main names a first-party plugin with a lower bound only.
  `tests/unit/core/test_dependencies.py` checks every plugin's extras as it checks main's,
  and gives a package two plugins name (duckdb in dataset and pipeline) one bound, as it
  does a package main and a plugin both name: a runtime with both features gets one copy.
- A plugin depends on no other plugin, in a dependency, an extra or a uv source: it names
  the drivers it needs itself, at the bounds the other plugin gives them. A runtime goes
  stale when a plugin its features name changes, and only then, so a plugin it got through
  another would change unseen. `tests/unit/core/test_first_party.py` refuses one.
- The README's Features table names each feature as a runtime installs it: `<plugin>` for
  the `run` extra, `<plugin>[<extra>]` for another.

## Platforms and profiles

A plugin that provides a platform (its `ModuleSpec.connector_configs` holds it) owns it: a
second plugin that names it is refused when it registers (`PLATFORM_EXISTS`), and reaches it
through the owner's operations. The owner has three
duties, so the vault can keep profiles on it (see [the vault README](../src/toft/vault/README.md)):

- **List `connector_schema_handler(name)`** (from `toft.dispatch`) in its `handlers`: the
  vault tests a profile's `connector` values through `<module>.connector_schema`, by child
  dispatch. `Dispatcher.register` refuses a module with connector configs and without it
  (`CONNECTOR_SCHEMA_MISSING`).
- **Give every connector field a default.** A profile's connector values are tuning knobs it
  may leave out; connection details (host, service, user) are its settings, and its
  credentials are its secret. `Dispatcher.register` refuses a field without one
  (`CONNECTOR_FIELD_WITHOUT_DEFAULT`).
- **Say what a form asks for**, with the config's `profile_form()`: each setting its profiles take
  with a help text and an example, those that are required first, and what its secret is in words
  (`the password`; None for a platform that needs none). The console's add and edit forms are made of
  it (screen 30), and `toft vault add` in a terminal asks for the same. One of its `more` that may be given
  in the place of a needed setting says so (`stands_for=("dsn",)` of `host` and of `service`, which do it
  together); nothing else does. One that is a whole number says that too (`number=True` of `port`): any
  other is kept as text, so a user `1234` is a name. Left out, a form asks for what `profile_settings()` names, and for a secret.
- **Say which settings there are**, with `profile_settings()`: `return cls.profile_form().helps()` when
  the form names them all. `vault add` and `vault edit` then refuse another at once, with the near
  name. Left out, only the plugin can say so, when the profile is used.
- **Offer a `<module>.probe`** for `toft vault test`: a `runs_in="runtime"` operation whose
  params take the profile (`profile`, `complete: "profile"`), which connects with it and
  reports `ok` (true or false) and what it learned, never the secret. Without `ok`,
  `vault test` is `PROBE_REPORT_INVALID`; without a probe, `PROBE_MISSING`. `echo.probe` is
  the example.

**Keeping a profile's name.** A plugin that saves something which names a profile (a pipeline's
steps, say) tells the vault so: it lists a subclass of `toft.dispatch.profiles.NamesProfile` as
`<module>.names_profile`. A profile's page says what would fail without it, before it is archived.
What it can't read (a pipeline of a newer toft, say) it gives as `Unread`, never leaves out: the
page then says that not everything could be read, and which.

**Keeping a run's id.** `toft runs gc` deletes old runs for good. A plugin that keeps the id of a run
and follows it later, or shows how the last run of each of its things went, lists a subclass of
`toft.dispatch.needed_runs.NeedsRuns` as `<module>.needs_runs`; its `needed()` gives their whole ids:

```python
class NeedsRunsOfBoxes(NeedsRuns):
    """Tell the last fetch of each box, which its page shows."""

    name = "box.needs_runs"
    module = "box"

    def needed(self) -> list[str]:
        return self.last_runs(operations=["box.fetch_all"], key="id")  # over the whole history
```

What can't be read is an error, never left out: gc then deletes nothing. A plugin that uses the id for
its undo alone needs none, as gc takes no run of the last hour. `tests/unit/test_runs_kept.py` lists
every column of toft's own plugins that holds a run's id; a new one fails there until it has a line. It
is seen by its name (`run_id`, `line_run`), or by what `filled_level` has in it: fill one that has
another name. A plugin of your own is in no test of toft's: without `needs_runs` its runs go.

**Using a profile.** `plan()` calls `planner.profile(params.profile)`: main resolves the
profile, puts its secret in the ticket and adds the engine feature. The job asks the same two
questions, `self.context.dispatch("vault.resolve", name=...)` and `"vault.secret"`, and gets the
ticket's answers. Read the settings in both, with one function, so a profile that can't connect
is refused before a runtime is built. `toft.dispatch.profiles` holds what every such plugin says
the same way:

| Name | What it does |
|---|---|
| `known_settings(profile, settings, platform, keys)` | refuses a setting the platform does not take, with its close name |
| `text_setting(...)`, `port_setting(profile, settings, default)` | read one setting |
| `settings_invalid(profile, what, fix)` | any other refusal (`SETTINGS_INVALID`); it names the setting, never its value |
| `no_secret(profile, what)` | the profile needs a secret and has none (`vault.resolve`'s `has_secret` says so while planning) |
| `level_of(resolved)`, `level_from(profile)` | the level of what is read through it, and what a refusal says set that level |
| `Profile` | the profile as the module reads it: its name, `settings`, connector `config` and level, never its secret. A module names its own: `BoxProfile = Profile[BoxSettings, BoxConfig]`, and writes `read_profile(name, resolved)`, which makes one of `vault.resolve`'s answer |
| `planned_profile(name, planner, read_profile, dry_run=)` | it in `plan()`: refused now for what the job would fail on (a dry run fetches no secret) |
| `job_profile(name, context, read_profile)`, `job_secret(name, context)` | it in the job, and its secret |

What a job makes of a secret (a token, a header's base64) goes to `self.context.mark_secret(...)`
before it is used, so no output can hold it. `plugins/httpapi/` (`settings.py`, `engines.py`) and
`plugins/db/` are the examples.

## `runs_in`

Every handler declares `runs_in`, `"main"` (the default) or `"runtime"`:

- `main`: needs nothing beyond main's own dependencies, such as an operation on the plugin's
  catalog.
- `runtime`: touches a driver or a remote system. The Dispatcher builds the call's params and
  records its run as for any call, then hands it to the executor, which runs it in a runtime
  (built from the call's features) instead of in main. With no executor registered the call
  is `NO_EXECUTOR`.

`Dispatcher.register` refuses anything else with `INVALID_RUNS_IN`.

On Windows, whatever a `runtime` operation leaves running ends with its worker as the call ends,
main gone or not: a program it opens (an editor, `os.startfile`), a helper a driver started. Open
what should stay from a `main` operation, and don't count on it elsewhere: on Linux and macOS a
program left running after a normal end goes on.

A `main` operation that a job runs too sets `child_in_runtime = True` (ADR 0004: dataset's
lake reads and writes). It runs in main with no plan, so `on_handle` checks everything
itself; inside a job it runs as a planned child, so its `plan()` asks main every question
the runtime half will ask (`planner.path(...)` for the folder it writes) and `on_handle`
asks the same ones: one `on_handle` serves both. In a job `request.planned` is set (its run
id, when it was planned and its temp scope); in main it is `None`. A main operation whose
data comes only as the call's value sets `value_required` to the hint a call without one
gets (`dataset.write`).

A plugin may wrap its command group's facade (`ModuleSpec.facade`, a callable given the
generic facade): `toft_dataset.facade.DatasetFacade` adds `s.dataset["alias.table"]`. The
wrapper is light, like the rest of the facade. One that works by itself, with no operation, takes
the module's config from the generic facade (`module_config`), as `toft_pipeline.facade` does for
its direct functions.

**A value is the plugin's own data.** A runtime operation returns its rows as the call's
value, an Arrow table the worker writes as a file in the call's temp scope. toft scrubs every
secret the call met from the envelope it sends back to main (the report, its keys, the
warnings and errors, the child runs, the effects), but never from the tables a plugin builds:
it can't tell a secret from a row. Never put a secret, or anything made from one, in a value.

```python
from toft.dispatch import Handler, Outcome, Request
from toft_echo.params import SayParams


class Say(Handler):
    """Say the text back (a fixture for runtime routing)."""

    name = "echo.say"
    module = "echo"
    params_cls = SayParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"text": request.params.text})
```

### Reading data: the fetch verbs

A plugin that reads data writes no cursor of its own: it subclasses `FetchHandler`, writes
`batches(params, context)` (record batches with one schema, its connection released in a
`finally`), gives its module a config that extends `FetchConfig`, and registers
`*MySource.verbs()`: `<module>.fetch_one`, `fetch_many` and `fetch_all`, runtime operations at
S0. Echo's `Numbered` source is the example (`plugins/echo/src/toft_echo/handlers.py`); see
`src/toft/dispatch/README.md`, "Fetch verbs and cursors". A source whose rows have a level
gives `planned_classification` (what its plan says the level will be), so its
`fetch_all(to=)` write is granted at that level, and `classification_origin`,
`source_label` and `no_records_fix` for the hints. dataset's `Rows` reads lake tables in main: its verbs are
`runs_in = "main"` with `child_in_runtime = True`, `fetch_many` too, whose cursor main then
holds in memory (`HeldCursor`, closed after the module's `cursor_idle_s` without a request).
A source that runs in main gets a handler of its own for each cursor, so it may keep what it
read on `self` for `source_report`.

### Writing files: a download

A `download` writes what a remote system gives into a scope, and never opens the target itself:
it stages each file in the call's temp scope and asks storage to move it into place. Its params
mix in `DownloadInto` (`to_scope`, `to_dir`, `to_name`, `if_exists`, `dry_run`,
`allow_classification`):

```python
from toft.dispatch import Delivery, Handler, Outcome, Planner, Request
from toft.dispatch.downloads import Downloading, DownloadInto, would_download
from toft.dispatch.profiles import job_profile, level_from, planned_profile


@dataclass(frozen=True, kw_only=True)
class GetParams(DownloadInto):
    profile: str = field(metadata={"help": "The profile.", "complete": "profile"})
    name: str = field(metadata={"help": "The remote file, or a pattern."})


class Download(Handler):
    """Download the files `name` matches into a scope."""

    name = "box.download"
    module = "box"
    params_cls = GetParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        profile = planned_profile(params.profile, planner, read_profile, dry_run=params.dry_run)
        planner.download_targets(
            params, classification=profile.level, level_from=level_from(params.profile)
        )

    def on_handle(self, request):
        p = request.params
        profile = job_profile(p.profile, self.context, read_profile)
        if p.dry_run:  # it has no secret: nothing is asked of the server
            return would_download(request, [None], "the server")
        delivery = Delivery(self.context, request, classification=profile.level)
        done = Downloading(
            delivery, profile=p.profile, max_files=..., max_bytes=..., last=("BOX_GONE",)
        )
        with connected(profile, self.context) as box:
            found = box.files(p.name)  # each has a `name` and a `size`; none is a refusal
            delivery.refuse_many([f.name for f in found])  # MULTIPLE_FILES in a shortcut
            done.take(found, lambda file, sink, room: box.read(file, sink, room))
        return done.outcome({"profile": p.profile}, profile.level)
```

`Downloading` holds the call to its limits and brings one file after another: what it can refuse
before the first byte it does (two files written to one name, the ones already in the scope),
and one that fails does not stop the others unless its code is in `last`. The report's `files`
rows are main's to add. Where two files of the source may have one name, `take(..., label=...)`
says what each is part of (`plugins/mail/`). A call that brings one file whose name the source
gives only as it answers (a web server) uses `Delivery` itself: see
[the dispatch README](../src/toft/dispatch/README.md), "Files: sources and targets", and
`plugins/httpapi/src/toft_httpapi/handlers.py`; `plugins/transfer/` is the example of many.

### A remote file as rows: a shortcut

A fetch of one remote file is that download, then `files.fetch_*` of the file. A plugin gets it by
naming its download: its fetch params mix in `ReadOptions` (`format`, `columns`, `csv={...}`), and
its `FetchHandler` gives a `RemoteFile`. It opens no file and depends on no other plugin:

```python
class BoxFetch(FetchHandler):
    """Read one remote file's rows."""

    module = "box"
    source_cls = FetchParams  # profile, name and ReadOptions

    @classmethod
    def remote_file(cls, params):  # None: `batches` reads the rows (httpapi's JSON pages)
        return RemoteFile(
            download="box.download",
            source={"profile": params.profile, "name": params.name},  # never the target
            name=params.name,  # its extension says the format when `format` does not
            options=params,
        )

    @classmethod
    def planned_classification(cls, params, ask):
        return level_of(ask("vault.resolve", name=params.profile))

    @classmethod
    def classification_origin(cls, params, ask):
        return level_from(params.profile)
```

Both children are planned in main, so what the download's plan refuses, a format nothing says and
a missing files plugin (`NEEDS_FILES`) stop the call before anything is downloaded. The limits are
the plugin's own `max_rows` and `fetch_size`. See the dispatch README, "Shortcuts: a fetch that
downloads its file".

A source that knows it may have more without reading on (an API whose answer names its next page)
says so with `may_have_more()`, and its cursor asks for a page only when a batch needs it.

`toft.testing.RemoteBox` is all of this in 100 lines, with its files in memory.

## HTTP

A plugin that speaks HTTP uses `toft.dispatch.http` and writes no client of its own. It sends a
profile's requests to the profile's own host only, tries again what may be tried again, reads
each answer to a limit, and says what went wrong in the plugin's words: subclass `HttpErrors`.
A job makes one with `job_client`:

```python
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.http import Access, Call, HttpErrors, job_client, parse_site, status_text


class BoxErrors(HttpErrors):
    module, server, setting = "box", "the box", "box_url"
    less = "Ask for fewer files (--name 'a*')"

    def status_refused(self, place, status, *, login):
        said = f"with profile {self.profile!r}, the box answered {place} with {status_text(status)}"
        return HandlerError(ErrorCategory.EXTERNAL, "BOX_FAILED", said, "Run it again later.")


def list_files(profile, secret, context, transport):
    """The names of the files in the box of `profile` (`toft.dispatch.profiles.job_profile`)."""
    site = parse_site(profile.name, profile.settings, "box_url", "--settings box_url=https://HOST")
    client = job_client(
        profile,
        secret,
        context,
        site=site,
        errors=BoxErrors(profile.name),
        transport=transport,
        access=lambda key: Access("Authorization", f"Bearer {key.in_a_header()}"),
    )
    call = Call(method="GET", target=client.target("/files", (("sort", "name"),)))
    page = client.exchange(
        call,
        lambda answer, body: body.read(),
        place="the list of files",
        limit=1_000_000,
        raised_by="max_page_bytes",
    )
    return page.decode().split()
```

- `transport` is `toft.dispatch.http.stdlib.HttpTransport()`, imported in the job when it
  connects; a test gives `toft.testing.FakeServer()` instead, which has no network.
- `profile.config` is a connector config with `timeout_s` and `retries`.
- `access` says how the profile logs in: `Access` for a header made of its secret, `TokenAccess`
  for a token that is asked for first, at the profile's `login_url`.
- `parse_site` takes `http://` as well as `https://`. Plain http to this computer
  (`Site.loopback`) crosses no network. To any other host it sends the secret where anyone on the
  way can read it (`Site.in_the_clear`): refuse that, as mail does, or, for a server that has no
  https, warn of it with each call, as httpapi does (`SECRET_NOT_ENCRYPTED`).

## Tests

- Unit tests live in `plugins/<name>/tests/` and use fake drivers: no network, no database.
- Test an operation through the Dispatcher: register the plugin's `MODULE` and dispatch.
  Drive a handler directly only for lifecycle and edge cases.
- A `runtime` operation needs an executor. Run it through `toft.testing.inline_session`:
  a session with toft's modules, yours and an executor that runs each call's whole ticket
  path (plan, ticket, stand-ins, grants, effects, run history) in the test's process, as
  `plugins/echo/tests/test_echo.py` does:

  ```python
  import toft_echo
  from toft.testing import inline_session


  def test_say():
      with inline_session(modules=(toft_echo.MODULE,)) as s:
          assert dict(s.dispatch("echo.say", text="hi").report) == {"text": "hi"}
  ```

  A call the plugin's `plan()` did not declare is `NOT_GRANTED` here as in a runtime, so
  the test also proves the plan. See `src/toft/dispatch/README.md`, "Inside a runtime".
- A test of toft without another plugin, or with a module of its own in a command, gives the list:
  `inline_session(specs=toft.modules.MANAGING, ...)`, `Session(..., specs=...)`,
  `TenantCommands(specs=...)`, `run_cli(..., specs=...)` and `tenant_cli(..., specs=...)` take one.
  Never patch `toft.modules.MODULES` for it: only `toft.init()`, which has no such keyword, needs that.
- The root `conftest.py` gives every test, plugin tests included, a temporary `TOFT_HOME`
  and no `TOFT_TENANT`. A script, or a test outside this repository, has no such file: set
  `TOFT_HOME` and `TOFT_BACKUP_DIR` to folders of its own first. `toft.testing` refuses to write
  into your own `~/.toft` and `~/.toft-backups` (`THE_USERS_OWN_FOLDER`).
- `toft.testing` has what plugins' tests share: `add_profile` and `MemorySecrets` (a vault with
  no keyring), `plan_of` (a call's plan), `ok` and `failed` (a result), `tenant_cli` (the plugin's
  commands on a tenant, as a person types them), `answer_prompts`, `clock_at` (one clock for all of
  toft, where the test puts it: `plugins/day/tests/conftest.py`; its text says what it does not reach), `refused_imports` (a missing
  driver), `RemoteBox` (a plugin with files to download), `FakeServer` (what a plugin's HTTP
  requests reach, with no network), `killed_mid_job` with `finish_left_jobs` (a job that
  outlives its kernel, for an operation whose job writes files), `start_kernel` (a real
  kernel, started again when another program took its port), and `Made` (a home that takes
  long to make, made once for the test worker and copied for each test: `lakes_home` in
  `plugins/pipeline/tests/conftest.py` is an example).
- Run one plugin's tests with `uv run pytest plugins/<name>`. Set up the workspace first with
  `uv sync --all-packages --extra all`, which installs every plugin.
- Cover the failure paths, and make sure no secret appears in output, errors or stored runs.
