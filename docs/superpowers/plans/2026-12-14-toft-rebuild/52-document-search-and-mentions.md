# 52: Document search and mentions

**What to build:** The owner finds any document by what it says, from Ctrl+K or the CLI, and
connects documents to the rest of their work by writing `[[name]]`. A full-text index over
document text returns ranked matches with highlighted snippets, and Ctrl+K merges them with
the artifact search. Every `[[name]]` in a saved document becomes a `mentions` link, kept in
step with the text on every save, so each artifact shows what mentions it. Renaming a
document updates every `[[ ]]` that names it.

**Blocked by:** 47 Search and commands, and the Artifacts screen, 51 Documents, 111 The Knowledge
home and the document page

**Status:** ready-for-agent

**Design:** "Documents", "Artifacts (module `artifacts`)", "Personal, tenant and global",
"Console QoL", "What it is" (what is recorded), "Doctor"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] `docs.search` searches an FTS5 index over document text and returns ranked matches with
      highlighted snippets, filtered by kind, tag, level, stage and date; `--json` gives the
      same matches.
- [ ] The index follows every change: a new version is found by its new text, a trashed
      document is not found, and a restored one is found again.
- [ ] Ctrl+K shows document text matches merged with `artifacts.search` results in one list.
      Searching as the owner types records no run.
- [ ] Saving a document keeps its `mentions` links in step with its text: a new `[[name]]`
      adds a `mentions` link written by `docs`, a removed one deletes it, and links of other
      types or written by the owner are left alone.
- [ ] `[[name#heading]]` makes the same `mentions` link to the named artifact, and following
      it in the console opens that section. A `[[name]]` that names no artifact writes no
      link.
- [ ] Inside a tenant, a plain `[[name]]` always means the tenant's own artifact, and
      `[[personal:name]]` links to personal's artifact with a `personal:<id>` target. A
      personal document never links to a tenant's artifact.
- [ ] Renaming a document rewrites `[[old name]]` in every document of the level that
      mentions it, as a new version of each, and keeps their links. `dry_run=True` lists the
      documents it would change and changes nothing.
- [ ] The Document page lists the document's backlinks (every artifact that links to it, from
      `artifacts.related`), each opening its source.
- [ ] `docs.doctor` reports each document whose `mentions` links are out of step with its
      text, with the command that fixes it; `toft doctor` lists it and exits 5.
- [ ] Matches the approved mockups (the existing mockups for screens 4 and 10).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
