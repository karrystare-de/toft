# 99: Docs, measurement, QoL sweep, final review

**What to build:** The finish for the whole of toft. The README is rewritten around what toft
is and how it is used, with an end-to-end example that really runs; start-up time is measured
and the warm-pool question answered with numbers; every operation and every console screen is
swept against the QoL baseline and the gaps are fixed; and a whole-branch review on the most
capable model is fixed until a full pass finds nothing, before the final PR goes to the owner.

**Blocked by:** Every other ticket (01–98)

**Status:** ready-for-agent

**Design:** "Build order", "Quality of life", "Console QoL", "Doctor", "Tests", "Left to the
builder", "Anti-goals"

**Port from:** debox plan Task 50, for the whole of toft.

## Acceptance criteria

- [ ] `README.md` is rewritten around the levels (personal, tenants, global), where work runs
      (main, projects, runtimes), plugins and kits, the data flows and the console, with one
      end-to-end example that really runs: create a tenant, a lake and a profile;
      `db.fetch_all(..., to=...)`; `dataset.check`; save a pipeline and run it by hand; open
      the console.
- [ ] Every package area, plugin and toolkit folder has a README for the person using it;
      `uv run python scripts/gen_plugin_readmes.py --check` and the toolkit's
      `uv run python template/gen_readmes.py --check` pass, and the help text matches what
      each operation does.
- [ ] Start-up time is measured (a cold `db.fetch_all` with pyarrow and the driver imported,
      and a `files.fetch_all` of a small CSV), and the numbers and the warm-pool
      recommendation are recorded under "Left to the builder" in the design.
- [ ] The QoL sweep tests every operation against the baseline (a `hint` and close names,
      defaults, prompts, `--json`, completion, `@last` and `@last-run`, `_repr_html_`,
      `to_arrow()` and real signatures, `dry_run`, `toft doctor`) and every console screen
      against "Console QoL"; each gap is listed in the PR and fixed.
- [ ] `toft doctor` on a fresh `TOFT_HOME` exits 0; with one finding of each doctor planted,
      it lists each with the command that fixes it and exits 5, and the console's Doctor
      screen shows the same findings.
- [ ] The docs and help text use `GLOSSARY.md`'s terms, and none of the words its _Avoid_
      lists name.
- [ ] The full suite, the end-to-end job, ruff, `uv run python scripts/architecture.py`, the
      console's own tests and the toolkit's tests pass in CI on Linux, macOS and Windows.
- [ ] A whole-branch review on the most capable model covers the single gate, single-use
      tickets, no secrets anywhere (the console and the clipboard included), runtimes and
      projects kept apart, sealed tenants and promote, Windows, and missing QoL; every finding
      is fixed and the review repeated until a full pass finds nothing.
- [ ] Sources and Dictionaries stay out: they are the design's later phase.
- [ ] The design's status is updated, every ticket is `Status: done`, and the final
      PR has the owner's OK.

## Comments

- 2026-12-22, from ticket 75's review: many small files download slowly, about 130 ms a file
  (5,000 of them would take some 10 minutes), mostly storage's one write per file. Measure it
  with the others, and write them in batches if that is where the time goes.
