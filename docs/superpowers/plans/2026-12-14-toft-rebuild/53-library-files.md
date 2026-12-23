# 53: Library files

**What to build:** The owner keeps the files they collect (PDFs, slides, images, any file) in
one library instead of attaching them to documents. Each one is a `library_file` artifact with
a title, a source, tags and a preview, stored once in the `docs` module's `library` scope, and
it can be linked to anything. A document shows one inside it with `![[name]]`, and pasting or
dropping a file into a document adds it to the library and embeds it. The console gets the
Library screen (screen 12).

**Blocked by:** 51 Documents

**Status:** ready-for-agent

**Design:** "Library files", "The editor", "Module scopes", "Owner writes, classification and
cross-catalog steps", "Files from outside toft", "Doctor"

**Port from:** Nothing: new in toft. Adding a file reuses `storage.copy_in`, ported from debox
plan Task 22 in ticket 12.

## Acceptance criteria

- [ ] Adding a file makes a `library_file` artifact with a title, a source and tags, and
      stores the file in the `library` scope, which storage creates on first use with owner
      `docs`.
- [ ] A file from outside toft is copied by default and moved only with `mode="move"`, through
      `storage.copy_in`: the same size prompt over `StorageConfig.copy_warn_bytes`
      (`COPY_NOT_CONFIRMED` on No, hint `--confirm` or `--dry-run`), the `max_copy_bytes` cap
      and `dry_run` behave as for any copy in.
- [ ] The library screen and the library file's page show a preview for PDFs, images and
      text; other files show their name, type and size.
- [ ] A library file can be linked to any artifact with the fixed link types, and its page
      shows its links both ways.
- [ ] `![[name]]` in a document shows the library file inside it. A file embedded in several
      documents is stored once.
- [ ] Pasting or dropping a file into a document adds it to the library and puts `![[name]]`
      at the cursor, as one change with an Undo notice.
- [ ] Writes into the `library` scope by anyone but `docs` are refused with `SCOPE_OWNED`, and
      the owner cannot rename, trash or re-kind it; reads stay open.
- [ ] From a tenant session, personal's library files can be viewed, and adding to personal's
      library is refused with `PERSONAL_READ_ONLY`.
- [ ] `docs.doctor` reports each library file whose file is missing, with the command that
      fixes it, and `toft doctor` exits 5 when it finds one.
- [ ] Adding takes `--json`, the title defaults to the file's name, and every expected error
      has a hint; viewing the library records no run.
- [ ] Matches the approved mockup (the existing mockup for screen 12).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 10's review: a library file from outside toft is an `OutsidePath`
  param; add the field to `OUTSIDE_FIELDS` in `scripts/architecture.py`, keyed by module, then
  by params class (ticket 10 keyed it by class, so a field of another class is refused), and
  declare what it reaches in its metadata, `field(metadata={"outside": Outside(...)})`
  (`toft.core.scoped_paths.Outside`: a file to read by default; `folder=True` for a folder and
  what is inside it; `write=True` only if the operation writes or removes it). `mode="move"`
  removes the source, so the field declares `Outside(write=True)`, and the handler removes it
  only when asked to move.
- 2026-12-23, from ticket 51: the `docs` module owns the `library` scope already
  (`toft_docs.unsaved`). `library/unsaved/` holds the texts of `docs.edit` that no document could
  take. They are no library files: list, find and repair none of them as one, and take no library
  file named `unsaved`.
