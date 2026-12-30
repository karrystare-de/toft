# 99: Docs, measurement, QoL sweep, final review

**What to build:** The finish for the whole of toft. The README is rewritten around what toft
is and how it is used, with an end-to-end example that really runs; start-up time is measured
and the warm-pool question answered with numbers; every operation and every console screen is
swept against the QoL baseline and the gaps are fixed; and a whole-branch review on the most
capable model is fixed until a full pass finds nothing, before the final PR goes to the owner.

**Blocked by:** Every other ticket (01–98)

**Status:** done

**Design:** "Build order", "Quality of life", "Console QoL", "Doctor", "Tests", "Left to the
builder", "Anti-goals"

**Port from:** debox plan Task 50, for the whole of toft.

## Acceptance criteria

- [x] `README.md` is rewritten around the levels (personal, tenants, global), where work runs
      (main, projects, runtimes), plugins and kits, the data flows and the console, with one
      end-to-end example that really runs: create a tenant, a lake and a profile;
      `db.fetch_all(..., to=...)`; `dataset.check`; save a pipeline and run it by hand; open
      the console.
- [x] Every package area, plugin and toolkit folder has a README for the person using it;
      `uv run python scripts/gen_plugin_readmes.py --check` and the toolkit's
      `uv run python template/gen_readmes.py --check` pass, and the help text matches what
      each operation does.
- [x] Start-up time is measured (a cold `db.fetch_all` with pyarrow and the driver imported,
      and a `files.fetch_all` of a small CSV), and the numbers and the warm-pool
      recommendation are recorded under "Left to the builder" in the design.
- [x] The QoL sweep tests every operation against the baseline (a `hint` and close names,
      defaults, prompts, `--json`, completion, `@last` and `@last-run`, `_repr_html_`,
      `to_arrow()` and real signatures, `dry_run`, `toft doctor`) and every console screen
      against "Console QoL"; each gap is listed in the PR and fixed.
- [x] `toft doctor` on a fresh `TOFT_HOME` exits 0; with one finding of each doctor planted,
      it lists each with the command that fixes it and exits 5, and the console's Doctor
      screen shows the same findings.
- [x] The docs and help text use `GLOSSARY.md`'s terms, and none of the words its _Avoid_
      lists name.
- [x] The full suite, the end-to-end job, ruff, `uv run python scripts/architecture.py`, the
      console's own tests and the toolkit's tests pass in CI on Linux, macOS and Windows.
- [x] A whole-branch review on the most capable model covers the single gate, single-use
      tickets, no secrets anywhere (the console and the clipboard included), runtimes and
      projects kept apart, sealed tenants and promote, Windows, and missing QoL; every finding
      is fixed and the review repeated until a full pass finds nothing.
- [x] Sources and Dictionaries stay out: they are the design's later phase.
- [x] The design's status is updated, every ticket is `Status: done`, and the final
      PR has the owner's OK.

## Comments

- 2026-12-22, from ticket 75's review: many small files download slowly, about 130 ms a file
  (5,000 of them would take some 10 minutes), mostly storage's one write per file. Measure it
  with the others, and write them in batches if that is where the time goes.
- 2026-12-28, 99a (measurements, `runs.gc`, `runs.doctor`, `pipeline.doctor`, many small files):
  - The warm pool is decided (none), so its numbers are not under the design's "Left to the
    builder" but in a section before it, "How long a start takes"; the line there is gone. What a
    file of a download takes is in the section after it: 23 ms in place of 57.
  - For 99c, what the console's main page file holds (1,366 kB before it is made small, 84 ms to
    compile): CodeMirror's view 309 and state 84, and of the screens documents 196, queries 147,
    artifacts 119, tasks 116, storage 112, lakes 106, search 96 and runs 94. The file of about 900 kB
    is another one, the worker that draws diagrams, and loads only for one. To make the main file
    smaller, each screen would be loaded with its route; no single line does it.
  - For 99b: `toft console` started with `TOFT_TENANT` set warns at each start that personal's
    documents in the trash were not deleted (`TENANT_LOCKED`). *(Mended in 99b: it tidies that
    tenant alone.)*
- 2026-12-29, 99b (the sweep, `toft doctor`):
  - The sweep is `tests/unit/sweep/`, and `python -m tests.unit.sweep.table` prints operation by
    rule. A new operation needs a line in `calls.py`, and a new finding of a doctor a plant in
    `test_doctor.py`, or the reason why not.
  - What it found is listed in PR 250. Every small gap is mended there. Eight are features of
    their own: each stands there with what it would do and cost, for the owner to say yes or no.
- 2026-12-29, 99c (the words):
  - The root README's blocks run as they stand there, in order, on a home of their own
    (`tests/unit/test_readme.py`). What the documents, the help and the console's pages name is held
    by `tests/unit/test_every_{command,help,install,link,word}.py`, and the design's contents by
    `tests/unit/test_design.py`. A new README is read by them from its first commit.
  - One command installs toft, `uv sync --all-packages --extra all`, and each hint names it: uv
    removes what a command leaves out, so the older hints took JupyterLab and the plugins away.
  - The design's status is updated and says that this review goes on. For 99d: take that sentence out,
    set this ticket to `done`, and tick the last criterion with the owner's OK.
  - Only 9 of the 183 kits run inside toft. The README says so, and "Later" in the design has it.
- 2026-12-30, 99d (the last review):
  - The whole of `main` was read, not a diff, and what was found is mended in PR 253 to 270, each
    fault with a test that failed first. What had changed was read again after each round.
  - The db plugin's queries and `test_integration.py` ran against a real Oracle and PostgreSQL
    (`.github/workflows/databases.yml`), and JupyterLab ran for real.
  - What is left for the owner to decide, and what nobody could try, stands in the final PR.
