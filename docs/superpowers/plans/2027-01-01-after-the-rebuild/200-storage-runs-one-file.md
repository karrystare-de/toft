# 200: Storage runs one file

**What to build:** `storage.run_file`, hidden and for modules: it runs one Python file of a scope with `uv run --script`, in the clean environment of a project's task. The packages are those that stand in the file's own `# /// script` block.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "A run" and "How it is built" (`docs/superpowers/specs/2027-01-02-python-tryouts-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] It runs on the seam of ticket 150 (`storage/programs.py`), so its tests need no uv and no network. One test in `tests/integration` runs the real uv, in the workflow `uv`.
- [ ] The environment is that of `storage.run`, by the same code: no variable of toft's reaches the file, `import toft` fails in it, and it starts in the file's own folder. A test lists the variables that it sees.
- [ ] A file with no block runs with no package. A block that can't be read is refused before anything starts, with the line and what is wrong there.
- [ ] What it prints arrives as it is printed, as UTF-8 (`Xin chào, tiếng Việt` on Windows too), with secrets hidden by the code that hides them for a task. A file that prints without end fills neither memory nor disk.
- [ ] It ends with the file's exit code. After `limit` seconds, or by `runs.cancel`, the program ends with all that it started, on Windows, Linux and macOS, and the run says which of the two it was.
- [ ] No uv, no network, or a package that isn't there: each has a code of its own, and a hint that says what to do. An `import` that fails gives its module's name in the result.
- [ ] The scope must be one that the calling module owns. A path outside it, a link out of it and a runtime are refused.
- [ ] The history has the run, its time and its exit code, and no word of the file.
- [ ] What toft adds to `uv run --script` is measured, on Windows, with a file that has no package, and stands in the pull request.
- [ ] The README, the help text and the designs where this makes them false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
