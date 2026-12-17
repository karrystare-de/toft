# toft

toft is a personal, local-first workspace for data engineering: the one place where the owner
develops, runs and keeps track of their daily work, under managed control. It keeps each
employer's work in its own sealed tenant, keeps what the owner learns in a personal level that
moves with them from job to job, and grows as their work does.

The name: a toft is the plot a house and its yard stand on. This one is the owner's own ground.

## Status

Early build. The plan builds toft ticket by ticket. So far there is:

- the repository skeleton, with its lint, tests and CI, and `toft --version`;
- the errors, params and configs every operation will use, and the catalog each module keeps
  its records in ([src/toft/core/README.md](src/toft/core/README.md));
- the versioned result contracts ([src/toft/contracts/README.md](src/toft/contracts/README.md));
- the instant toolkit ([toolkit/README.md](toolkit/README.md)): standalone kits and the `kit`
  command that bundles them, a uv project of its own.

toft rebuilds [debox](https://github.com/karrystare-de/debox) to a new design. It ports
debox's code where the design keeps it.

## Set up, lint and test

toft needs [uv](https://docs.astral.sh/uv/); uv brings Python 3.12 if it is missing.

```sh
uv sync --all-packages --all-extras    # install main, every plugin and the dev tools
uv run toft --version                  # prints toft's version
uv run ruff check . && uv run ruff format --check .
uv run pytest -m "not integration and not e2e" -n logical --dist worksteal
```

- `ruff format` also formats the Python blocks in Markdown files such as this one.
- pytest refuses a marker the project hasn't declared. The markers are `integration` (needs a
  disposable database or an installed driver), `e2e` (builds a real runtime), and the engine
  markers `oracle`, `postgres` and `sftp`.
- Every test gets its own temporary `TOFT_HOME`, and `TOFT_TENANT` is unset, so a test never
  touches your own `TOFT_HOME` and no test sees another's state.
- CI runs the same lint and tests on Linux, macOS and Windows for every pull request. For a
  change that touches only the toolkit, those steps skip (`.github/scripts/ci_changes.py`
  decides); the toolkit's own workflow (`.github/workflows/toolkit.yml`) lints, tests and
  bundles it on Linux and Windows. The toolkit's checks: `toolkit/README.md`.

## Read

- [The design](docs/superpowers/specs/2026-12-13-toft-design.md): what toft is and how it works.
- [The glossary](GLOSSARY.md): the words toft uses, and the ones it avoids.
- [Decision records](docs/adr/): the hard-to-reverse choices and why.
- [The plan](docs/superpowers/plans/2026-12-14-toft-rebuild.md): the tickets in build order.
- [AGENTS.md](AGENTS.md): how to work on toft, for people and coding agents.
- [The instant toolkit](toolkit/README.md): standalone kits and the `kit` command.
