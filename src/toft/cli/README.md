# cli: the `toft` command line

`toft` runs every operation from a terminal. Its commands are generated from each registered
operation's params, so a new operation is a new command with no CLI code:

```sh
toft [--tenant T] [--environment E] [--json] <module> <operation> [--field value ...]
```

| File | What it does |
|---|---|
| `main.py` | `main(argv, specs)`: builds the parser from `Dispatcher.operations()`, runs the command, closes its session, and reports Ctrl-C and SIGTERM. |
| `flags.py` | How the CLI spells things: the global flags (one table the parser, the hints and completion read), a field as `--flag` or `NAME`, and the flags each operation takes. |
| `deleting.py` | The question before a command that deletes for good, and what it shows first. |
| `on_level.py` | The level that was typed, put into each command that an answer names. |
| `prompts.py` | What a terminal asks for, a secret given as `-`, and whether stdin is a terminal at all. |
| `render.py` | What is printed: a short table or `key: value` lines, the result contract with `--json`, each warning and error with its hint, and the exit code. |
| `commands.py` | toft's own commands beside the command groups (`completion`, `doctor`, `console`): one table the parser, completion and the unknown-flag hint read. And the short words for one operation (`SHORT`): `toft use` is `toft tenant use-here`, `toft today` is `toft day show`, `toft capture` is `toft inbox capture` and `toft log` is `toft docs daily-line`, each with its params, its help and its Tab. No module may take their names (`MODULE_NAME_RESERVED`). `BESIDE` is what such a word takes beside its operation: `toft capture --window` and `--shortcut` (`toft.capture.command`). |
| `escaped.py`, `spell.py` | A command written for a person to paste: `spell.command` spells a call as its words, `escaped.command_line` quotes them for any shell, and `unescaped` reads an `--escaped` one back. |
| `complete.py`, `bash_line.py` | The hidden `toft _complete WORDS...`: what Tab offers; and how bash's typed line is read and a name written into it. |
| `runners.py` | What runs an operation: a session on the chosen tenant, or the tenant commands' runner for one that needs no tenant. Running an operation and `toft doctor` both choose it here. |
| `scripts.py` | The scripts `toft completion SHELL` prints. |
| `doctor.py` | `toft doctor`: every module's doctor in one summary. |

`specs` are the modules that the call has, as `Session(specs=...)` takes them; with none given they
are `toft.modules.MODULES`. `main` reads that once and hands the list to whatever the command uses:
the parser, the session or the tenant commands that run it, Tab, `toft doctor`, `toft console` and
the window of `toft capture --window`. So a test gives a list of its own
(`toft.testing.run_cli(..., specs=...)`) and patches nothing. The module `tenant` is in every list.

## Commands

```sh
toft tenant create acme --display-name "Acme Corp"
toft tenant list
toft tenant show acme
toft sessions list
toft tenant show --help        # every field, with its help
toft --help                    # every command group and its operations
```

- **Names.** `toft <module> <operation>`: `tenant.show` is `toft tenant show`. A dashed name
  works as well as the operation's own (`fetch-many`, `fetch_many`). Hidden and child-only
  operations are not offered.
- **Fields.** A field is `--name value` (`display_name` is `--display-name`); a positional
  one is a bare word (`NAME`; usage shows a required one bare, an optional one as `[NAME]`,
  and `--help` marks each required field `(required)`). A `bool` field is `--dry-run` /
  `--no-dry-run`. A `Literal` field lists its choices in `--help` and completes them on Tab.
  A flag is typed whole: `--colo` is no `--color` (a typo must not run a command), and gets
  "Did you mean `--color`?".
- **Several values.** A tuple or list field takes one word each when it is positional, a
  repeated flag (`--kit a --kit b`), or one JSON list (`--kit '["a", "b"]'`). A mapping
  field with text keys takes `--settings KEY=VALUE` once per key, each VALUE read as JSON
  only when it reads back the same (`1521`, `true` and `[1,2]` do; `3.10`, `01` and `True`
  stay text), or one JSON object (`--settings '{"host": "db1"}'`). Windows PowerShell 5.1 takes plain
  double quotes out, so there JSON is typed `--csv '{\"delimiter\": \";\"}'`, and a refusal says so.
  Keep the blank after a colon: without it, a value with a blank in it arrives as two words. Explain's `--params` is
  such a field: its KEY=VALUE flags merge, before and after OPERATION
  (`src/toft/runtimes/README.md`, "Explain").
- **A file** (an operation that takes `FileSource`) is one `DIR/NAME` word, split at its
  last `/` when `--dir` is not given: `toft files fetch-all landing 2026/12/orders.csv` reads
  `orders.csv` in the folder `2026/12` of the scope `landing`. A bare name is in the scope's
  own folder; a part left empty (`2026/`, `/orders.csv`) is `INVALID_ARGS`. A file on a
  profile's server is split the same way (`toft transfer download bank out/a.csv`), and
  there `/a.csv` is a file in the server's top folder. A format's
  options are one JSON object (`--csv '{"delimiter": ";"}'`), and the `json` block is
  `--json-opts`, since `--json` is the global flag (`src/toft/dispatch/README.md`, "Files:
  sources and targets").
- **Global flags** go anywhere before `--`: `--tenant` (default: `TOFT_TENANT`, else the only
  employer tenant), `--environment` (default: `TOFT_ENVIRONMENT`, else none) and `--json`. The tenant commands need no tenant: their help and
  completion leave `--tenant` and `--environment` out, and given anyway they have no effect
  there, which a `TENANT_FLAG_IGNORED` warning says. `--version` goes right after `toft`.
- **`--` passes words on.** An operation that passes words on to a tool (a `rest` field:
  `storage test`, `run`, `lint`, `git`) gives it every word after the first `--`, options
  too, and toft reads none of them: `toft storage test SCOPE --json -- -k name`. Plain words
  before `--` go to the tool too (`toft storage git SCOPE status`); an option there is
  toft's, and one toft lacks is `INVALID_ARGS`, whose hint says to put it after `--`. For
  any other command, `--` means what it means to argparse.
- **A call that is kept** (`runs rerun RUN_ID`, `runs preset_run NAME`, `runs preset_save NAME
  OPERATION`) takes its operation's own flags after that word, and Tab completes them. A word of
  that operation has a flag here too, by its field's name, so that one can be given alone:
  `toft runs rerun @last-run --scope raw`. A yes/no flag of `runs rerun` itself (`--confirm`)
  goes anywhere before a `--`; any other flag of these commands goes before the first word
  (`toft runs preset_save --description "..." NAME OPERATION ...`).
- **`--escaped`**, as the first word, says that the rest is written with escapes: `\n` a line end,
  `\t` a tab, `\\` a backslash, `\u0027` a character by its number, `\z` nothing. A command copied
  from the console begins with it when a value holds what some shell would change, so that bash,
  PowerShell 5.1 and 7, and `run.bat` give toft the same words. A second `--escaped` ends it: what
  you type in a placeholder's place, after it, is read as you typed it. Anywhere else it is
  refused (`INVALID_ARGS`), as the words before it were read already.
- **`TOFT_TENANT`** holds the tenant commands to its tenant and personal: `toft tenant list`
  shows those two, and naming another is `TENANT_LOCKED` (unset `TOFT_TENANT` for the rest).
- **One short session per command.** Each command runs in a session of its own that records
  nothing of itself (no token, never resumed, not in `toft sessions list`), and closes it
  when it ends, on Ctrl-C (exit 130) and SIGTERM (exit 143) too. The tenant commands run on
  a Dispatcher with no tenant, and each is recorded in the history of the tenant it names
  (`src/toft/tenants/README.md`, "In run history"). Like every session, it sweeps the tenant's temp scopes when it
  opens and when it closes (`src/toft/storage/README.md`, "Temp scopes and the sweep").

## `toft doctor`

`toft doctor` runs every module's doctor (its operation `<module>.doctor`) with no params,
in main and offline, and prints one line per doctor, each finding with its fix, and a
summary:

```text
$ toft doctor
storage.doctor: found
  warning LAKE_TOML_DRIFT: erp/lake.toml is missing or does not match the lake's scope
  hint: Rewrite it: toft storage mark erp --alias erp
1 doctor, 1 with findings
```

A doctor is `ok`, `found` (it found something), `failed` (it could not run, which counts as
a finding) or `skipped`. A `note` below a doctor is shown but never counted. It exits 5 when
any doctor finds something and 0 when all are clean, so a script can tell. `--json` prints
`{"doctors": [...]}`, every doctor's result contract. The tenant's doctors run in the
command's session (`--tenant`, `--environment`), whose sweep comes first; with no tenant
chosen they are `skipped`: one line names them, and its hint says how to choose one (in `--json`,
each is `{"operation", "status": "skipped", "message", "hint"}`: a doctor that never ran has no
run). When the tenant's folder is gone they are `failed`, and `LEVEL_MISSING` is printed once, under
the first. A doctor changes nothing unless you ask: one that can fix what it finds takes a flag for
it (`toft artifacts doctor --repair`). One does so unasked: `sessions` closes each session that
expired and whose process is gone (`toft sessions doctor --dry-run` only lists them).

The console's Doctor tab runs the same doctors through the same code (`doctor.examine`), so it finds
what this command finds.

## `toft console`

`toft console` starts toft's web app on `127.0.0.1` and opens it in the browser; Ctrl-C stops it
and exits 0. `--tenant` is the level it opens at, not one it is held to; `TOFT_TENANT` holds it as
it holds every command. `--no-browser` prints the link instead, and `--json` prints
`{"address", "opened"}`, with the `link` when the browser does not have it:
[src/toft/console/README.md](../console/README.md).

## Output and exit codes

Plain output is a short table (a report that is one list of records) or `key: value` lines,
never a raw dict: `None` is `-`, a bool is `yes`/`no`, a long cell is cut (a search's `snippet`
around its hit, which stands between `**`), and text of
several lines (a run's log) is `key:` with its lines indented below, as is a value that holds
a list of records (a contract's rules in `dataset show`), which shows as a table. A table whose every row
has a readable `size` leaves out its `bytes`, which `--json` keeps, as one with a readable `inputs`
does its `inputs_detail`. Control
characters in a value show as escapes, so a value cannot break the table or recolor the
terminal; a character the output's code page lacks (a Windows pipe) shows as its escape:
`☃` as `\u2603`. On Windows a pipe gets the console's code page (`chcp`), in which `more`, `findstr`
and PowerShell (`$x = toft docs list`) read it, and a file (`> list.txt` in cmd) the system's.
A pipe in a notebook (`!toft docs list`), or in a task that runs hidden, gets the
system's too, which is what Python reads. So a Python program that you start in a terminal, and that
reads toft's output, takes `--json`, which is ASCII, or says `encoding="oem"`
(`subprocess.run([...], capture_output=True, encoding="oem")`); `PYTHONUTF8=1` gives UTF-8 everywhere.

What reads the output may leave early (`toft runs list | head -1`, `toft --help | less` that you
quit): `toft` ends without a word, and its exit code says how the command went.

`--json` prints the result contract (`ExecutionResult.to_dict()`) and nothing else on
stdout, for scripts. A params error names the flags there too (`--n`, not `n`), as the plain
output does:

```sh
toft --json tenant show acme
```

A fetch (`fetch-one`, `fetch-all`) prints its table instead of the report; with no rows, its
columns and `(no rows)`. Column names are escaped as values are, so none can reach the
terminal as a control sequence. With `--json` the rows are added as `value`; `--json` prints
strict JSON, a number JSON cannot hold (NaN, infinity) as `null`.

An operation with a preview (`toft files show`) prints its report, an empty line, then the
preview's rows as such a table; `--json` adds them as `value`. A command debox had and toft
moved says where it went: `toft storage write-parquet` points at `files.write`.

`fetch-many` (or `fetch_many`) opens a cursor, which can't outlive one command. In a terminal
it prints the first batch and asks `more? [y/N]` before each next one, until the rows run out
or you answer anything but `y` (end of input is no; Ctrl-C there ends the command, exit 130,
and closes the cursor as a no does: its run is `success`, its effects applied). With
`--json`, or outside a terminal, it prints the first batch only. Either way the cursor is
closed before the command ends, so its run is finished:

```sh
toft echo fetch-many --n 2500 --size 1000   # 1,000 rows, then: more? [y/N]
toft --json echo fetch-many --n 2500 --size 1000 > first.json   # the first 1,000 only
```

Warnings and errors go to stderr, each with its hint:

```text
error TENANT_NOT_FOUND: tenant 'nope' does not exist
hint: Tenants: acme, personal.
```

A command in a hint works as it stands: after `toft --tenant acme ...` it has that `--tenant acme` too, also in a
doctor's fixes and with `--json`:

```text
$ toft --tenant acme runs show nope
error RUN_NOT_FOUND: no run nope in this tenant
hint: See the recent runs: toft --tenant acme runs list (or name the last one: @last-run).
```

| Exit code | When |
|---|---|
| 0 | It worked. |
| 2 | Invalid input: a bad flag or value, a missing param, `CONFIRM_MISMATCH`. |
| 3 | Not found (`TENANT_NOT_FOUND`, `NOT_AVAILABLE`). |
| 4 | Refused permission. |
| 5 | A partial result (its report and warnings are printed), or findings (`toft doctor`). |
| 1 | Anything else. |
| 130 | Interrupted (Ctrl-C), also while toft is still starting. |
| 143 | Terminated (SIGTERM). |

Stopped by Ctrl-C or SIGTERM, `toft` prints `interrupted` or `terminated` on stderr. After a call that
writes to a lake it also says to look at the table's versions (`toft dataset history TABLE`) before you
run it again: the rows may be in already, and an append would add them twice. With
`--json` it prints the result contract of the stopped run instead (its run id, failed with
`INTERRUPTED`), or of none when nothing had started (Ctrl-C at a prompt). A stop that comes after the
answer is printed, as the session closes, adds no second one: stderr and the exit code tell of it.

An unknown command gets "Did you mean" with the closest name. An unknown flag gets the
closest valid flag, or, for a flag a field replaced (its `was` metadata, e.g.
`{"--overwrite": "--if-exists overwrite"}`), what to type now; nothing typed after a flag is
ever shown back, since it may be a password:

```text
$ toft tenant create acme --dispay-name "Acme Corp"
error INVALID_ARGS: unknown flag `--dispay-name` (and 1 word not shown)
hint: Did you mean `--display-name`? Run: toft tenant create --help
```

## Asked for in a terminal

When stdin and stdout are a terminal and `--json` is not given, `toft` asks for what follows.
On Windows a terminal is a console that somebody sees: `< NUL` is none, though Python calls it a tty, nor
is a hidden one, as a task of Task Scheduler has that runs whether you are logged on or not: a question
would wait for ever there. In Git Bash's own
window (mintty) a program gets pipes and no console, so toft asks nothing there: type `winpty toft ...`.

A script that a person starts in a terminal (`run.bat`, `run.sh`) has that terminal, so it is asked too, and so
is a CI step or a `tmux` that has one of its own, and a task whose window Task Scheduler shows on your desktop:
it may be a shell that you type in. Give such a command all that it needs, and `--confirm` where it
deletes for good.

- each required param left out. A `Literal`'s choices and the known names of a field's
  `complete` type (`toft tenant show` lists the tenants) are numbered, a profile with its environment
  beside it (`2) erp (prod)`): type the number or
  the value. Only what the call can take is listed: `toft docs restore` lists what is in the trash,
  `toft runs cancel` what runs, `toft work undo` the changes it still keeps, each with what
  it did and to what (`work.create: Reply to Ana`): one whose thing was changed again since is refused, as
  `CHANGED_SINCE`. When there is none,
  the question says so (`there is no document in the trash here`). A param that is a list takes several numbers, `1 3` or `1, 3`, or several names with a
  comma between: `red blue` is one name, as a name may have a space. A number that is the place of one and
  the name of another (a query called `3`) is asked again, and says which is which: `3)` is always the
  place. Between commas each goes by the same rule: `3), new` is the third and one called `new`. A KEY=VALUE param takes one pair, or a JSON object for several. A wrong answer is asked again.
  Enter leaves it out, and the operation says what is missing;
- each optional field marked `ask`; Enter leaves it out;
- what a value typed before it calls for (`asked_by`), or what there is now: `toft day seen` asks which of the
  failures that show, and nothing when none does; `toft vault add` asks for the settings that the
  profile's platform needs, each with what it is, and says which others it may have. A call that is
  refused as it stands, for a setting that there is not say, is refused before anything is asked;
- a field a call was refused for leaving out, when only the call could tell (the field's
  `ask_after` metadata names the refusal's code): `toft files fetch-all raw x/export` is
  `FORMAT_REQUIRED`, as the file's name
  says no format, so its message is shown and `format` asked for (its choices numbered), and
  the call runs again with the answer. Enter leaves the refusal as it was;
- each param that `runs rerun` and `runs preset_run` have to be given again, with why and what is
  left of it (`src/toft/runs/README.md`, "Run it again"), and whether to run a call that deletes,
  stops or replaces something;
- whether to run a command that deletes for good (below), also with `--json`;
- whether to show a cursor's next batch (`fetch-many`, above).

A secret field is typed hidden and never shown back. A field marked `confirm`
(a passphrase that seals an export, say) is typed twice; after three pairs that differ the
command stops with `CONFIRM_MISMATCH`, having done nothing.

### Before it deletes for good

A command whose work no trash and no other command brings back shows what would go, says what is lost,
and asks:

```text
$ toft storage gc --older-than 0s
...
items:
  trash_id                    scope  path  kind    size  deleted_at                 age
  01MAYKRS5BM0V2BDP1474MGMEB  raw    old   folder  0 B   2026-12-28T15:19:41+00:00  3s
dry_run: yes
What has been in the trash longer than older_than is deleted for good.
Delete for good? [y/N]
```

Only `y` or `yes` is a yes. Anything else is `NOT_CONFIRMED` (exit 4), and nothing was deleted. What goes
is what was shown: toft looks once more after the `y`, and when something else would go by then, it shows that
and asks again. Of a long list the first 20 stand there, and how many more there are. When there is nothing to
delete, or toft refuses the command anyway, nobody is asked. All of it is on stderr, so `--json` on stdout stays
the result alone.
`--confirm` leaves the question out, and `--dry-run` asks nothing. Who isn't at a terminal is not asked: a pipe,
most CI, a hidden task of Task Scheduler, a notebook, and Git Bash's own window without `winpty`. A script that
runs in a terminal is, whoever wrote it, also in the window that Task Scheduler shows for a task: it waits
there, and nothing is deleted. Put `--confirm` there.

These ask: `storage gc`, `docs gc`, `runs gc`, `runtimes gc`, `runtimes remove`, `backup prune`, `backup delete`,
`backup take-secret` when it replaces a secret that is there, `lookups remove`, `vault archive` and
`artifacts views delete`. The operation says it
(`deletes_for_good`, [dispatch](../dispatch/README.md)), and `deleting.py` asks. What goes to the trash
(`storage trash`), or says so in what you typed (`--if-exists overwrite`), just runs.

Off a terminal nothing is asked: a missing param is `INVALID_PARAMS`, whose hint names its
flag (`Pass `--n` (int).`).

A secret can also be given as `-`: in a terminal it is then typed hidden (twice for a
`confirm` field), from a pipe it is the first line of stdin (`... --password - < file`), or all
of it when a private key begins there, after a comment too. A key pasted in a terminal is read
to its last line, so none is left for the shell, and then its passphrase is asked for; either way
the passphrase is the line after the key. (`toft.core.private_keys` tells a key's text.)
A console that nobody sees, as a task that runs hidden has one, asks nothing: `-` is
`NOBODY_TO_ASK` there, whose hint says to give a file (`... --passphrase - < file`).
A pipe gives one secret only (`STDIN_USED`); an empty one is `STDIN_EMPTY`. It is read
as UTF-8 whatever the console's code page (a UTF-8 BOM is dropped); bytes that are no UTF-8
are `STDIN_NOT_UTF8`, never shown. Pass a secret that way, never as its value: a value on the
command line stays in the shell's history.

A text field marked `piped` (a document's text, the SQL of a query or a fetch) takes `-` too: all of stdin, as UTF-8 and exactly,
its line ends and its last line as they are (`toft docs save Plan --text - < plan.md`); a UTF-8
BOM is dropped, and nothing on stdin is an empty text, which is said on stderr. More than 100 MB is `STDIN_TOO_LONG`.

## `@last`

A field marked `complete` takes `@last` (and a run field `@last-run`): the newest name of its
type, found at the call's own level. The artifacts module fills `@last` in an artifact field
(the last artifact the tenant's runs touched: `toft artifacts get @last`) and a scope field
(the last scope: `toft storage show @last`), and a preset's name (`toft runs preset_run @last`); runs fills `@last-run`, the tenant's latest
top-level run (`toft runs show @last-run`), through `ModuleSpec.shortcuts`. Where no module
fills a word for a field's type it is `NOT_AVAILABLE`, whose hint says to pass the name
itself. The same words work in Python (`s.<module>.<operation>(name="@last")`).

`@today`, `@yesterday`, `@today-7`, `@month` and `@last-month` are words for a day, not for a name: a
pipeline's variables take them (see [its README](../../../plugins/pipeline/README.md)). One of the two
kinds in a place for the other is `WRONG_WORD`, which says what it stands for and what goes there. Type
them in quotes, `--var 'day=@yesterday'`, as a bare `@` is PowerShell's own. `@@today` is the text itself.

## Shell completion

The script calls `toft` by name, so `toft` must be on `PATH`: activate main's `.venv` first
(`source .venv/bin/activate`; `source .venv/Scripts/activate` in Git Bash;
`.venv\Scripts\Activate.ps1` in PowerShell).

```sh
eval "$(toft completion bash)"                          # in ~/.bashrc
eval "$(toft completion zsh)"                           # in ~/.zshrc
toft completion powershell | Out-String | Invoke-Expression   # in $PROFILE
```

Tab completes command groups, operations, flags, a `Literal`'s choices and the known names
of each field's `complete` type, or those of its `offers` type, when it has one: the ones that the call
can take (`--tenant` offers the active tenants). What is put away is offered by its title, which the call
takes (`toft docs restore Note<Tab>`), and by its id only where two have the title, or something else has it by
now. An id is offered by the start of what it is of too, and PowerShell shows that beside it (`toft runs
cancel <Tab>`). It offers `@last` where it is filled. A module lists the names of a type with `ModuleSpec.names`
(`NameSource("tenant.list", key="tenants")`, see the dispatch README); completion dispatches
that operation in a session that records no run and nothing of itself, and opens one only
when a name list needs a tenant. A name list that cannot run (no tenant yet, say) offers no
names. A file in a scope completes by its path in the scope typed before it
(`toft files fetch-all landing 2026/<Tab>` offers `2026/12/orders.csv`), or in the `--dir`
typed before it. A folder, or a path to write, completes a folder at a time
(`toft files pack landing 2026/<Tab>` offers `2026/12/`): bash and zsh put a space after the
only candidate, so delete it to go on into the folder. Both come from `storage.entries`, 200
at most: type more of the name to see the others. A dotted name is offered once its dot is
typed. A value with no names, such as an outside path (`--outside`, copy-in's
SOURCE), gets the shell's own path completion: bash's `-o default`, zsh's `_files` and
PowerShell's own.

A name with spaces or a character the shell reads (`$`, a quote, `#`) is written with the quotes or
backslashes it needs, so `toft work show Rep<Tab>` gives toft the one title; a quote you began is
kept in bash and zsh, and PowerShell gets a single-quoted name. Nothing in the line is run. bash cuts
a word at each `:`, `=` and `@`, so its script hands toft the line, which answers with what takes the
place of the last piece. PowerShell gets what an id is of after a tab. After a name that a value follows (`since=`) there is no space, but in
bash 3.2, which macOS has: delete it there.

Completion never prints a traceback: a bug is one line on stderr, `toft _complete:
RuntimeError at complete.py:212`, which the scripts drop, and exit 1. Its lines end in `\n`
alone on every OS, so Git Bash keeps no `\r` in a candidate.

## Errors of its own

| Code | When |
|---|---|
| `INVALID_ARGS` | An unknown command, flag or word, no operation with `--json`, or a `DIR/NAME` with an empty part. |
| `CONFIRM_MISMATCH` | A `confirm` field typed differently three times; nothing was done. |
| `STDIN_USED` | A second secret, or text, given as `-` from a pipe. |
| `STDIN_EMPTY` | A secret given as `-` from an empty pipe. |
| `STDIN_NOT_UTF8` | A secret given as `-` from a pipe whose line is not UTF-8, or a text that is not. |
| `STDIN_TOO_LONG` | More than 100 MB on stdin for a text given as `-`. |
| `INTERRUPTED` | (`--json` only) The command was stopped by Ctrl-C or SIGTERM. |
| `TENANT_FLAG_IGNORED` | (warning) `--tenant` or `--environment` given to a tenant command. |
