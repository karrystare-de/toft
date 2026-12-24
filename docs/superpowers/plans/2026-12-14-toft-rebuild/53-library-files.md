# 53: Library files

**What to build:** The owner keeps the files they collect (PDFs, slides, images, any file) in
one library instead of attaching them to documents. Each one is a `library_file` artifact with
a title, a source, tags and a preview, stored once in the `docs` module's `library` scope, and
it can be linked to anything. A document shows one inside it with `![[name]]`, and pasting or
dropping a file into a document adds it to the library and embeds it. The console gets the
Library screen (screen 12).

**Blocked by:** 51 Documents

**Status:** done

**Design:** "Library files", "The editor", "Module scopes", "Owner writes, classification and
cross-catalog steps", "Files from outside toft", "Doctor"

**Port from:** Nothing: new in toft. Adding a file reuses `storage.copy_in`, ported from debox
plan Task 22 in ticket 12.

## Acceptance criteria

- [x] Adding a file makes a `library_file` artifact with a title, a source and tags, and
      stores the file in the `library` scope, which storage creates on first use with owner
      `docs`.
- [x] A file from outside toft is copied by default and moved only with `mode="move"`, through
      `storage.copy_in`: the same size prompt over `StorageConfig.copy_warn_bytes`
      (`COPY_NOT_CONFIRMED` on No, hint `--confirm` or `--dry-run`), the `max_copy_bytes` cap
      and `dry_run` behave as for any copy in.
- [x] The library screen and the library file's page show a preview for PDFs, images and
      text; other files show their name, type and size.
- [x] A library file can be linked to any artifact with the fixed link types, and its page
      shows its links both ways.
- [x] `![[name]]` in a document shows the library file inside it. A file embedded in several
      documents is stored once.
- [x] Pasting or dropping a file into a document adds it to the library and puts `![[name]]`
      at the cursor, as one change with an Undo notice.
- [x] Writes into the `library` scope by anyone but `docs` are refused with `SCOPE_OWNED`, and
      the owner cannot rename, trash or re-kind it; reads stay open.
- [x] From a tenant session, personal's library files can be viewed, and adding to personal's
      library is refused with `PERSONAL_READ_ONLY`.
- [x] `docs.doctor` reports each library file whose file is missing, with the command that
      fixes it, and `toft doctor` exits 5 when it finds one.
- [x] Adding takes `--json`, the title defaults to the file's name, and every expected error
      has a hint; viewing the library records no run.
- [x] Matches the approved mockup (there was none for screen 12 before this ticket: see the
      comment of 2026-12-24).
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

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
- 2026-12-24: the owner approved the mockup of screen 12, made for this ticket
  (https://claude.ai/artifact/Shcre7NMQh1TTpCcRLBTr6, version `1798115334-90de`, private to the
  owner), with these five choices. Each is in the design, under "Library files", marked
  *(owner, ticket 53)*:
  1. Files that are dropped or picked open a form first, filled in already. It shows what is here
     already, what is too large and which title is taken; `Ctrl`+`Enter` adds all.
  2. A file goes to the trash without a question, also while documents show it: a notice says how
     many do, and has Undo. It stays 30 days, and each document says so in its place.
  3. The same contents a second time add nothing: the row leads to the file that is there, or
     restores it from the trash. A file is stored once for each level.
  4. A newer edition is a file of its own that `supersedes` the old one. A document goes on showing
     the edition it was written with.
  5. The list has no small pictures, only a sign for the type.
- 2026-12-24: the owner also approved a PDF inside the page, in the browser's own viewer. That is the
  one opening in the console's policy; what it lets in, and why no more, is in the design under
  "Security".
- 2026-12-25: `docs` catalog migration 5 is this ticket's; 4 is ticket 62's, which was merged first.
  The code has it by name (`LIBRARY_IN`). A test takes a level from 4 to 5, with its designs whole.
- 2026-12-25: a file's page shows no field for its initiative: neither this ticket nor the approved
  mockup has one. A file can belong to one all the same, as any artifact: by the field on its
  artifact page, or `toft work initiative-link`.
- 2026-12-25, from the two reviews. Each is in the design under "Library files":
  1. A document never turns to another file by itself: a title stays taken until its file is in the
     trash, and while documents still show that one, another file gets it only when the owner says so
     (`take_over`): added, renamed or restored alike, in Personal too.
  2. One whole copy of a file at every moment of a move, whatever stops it, and the original goes
     last.
  3. A library of 5,000 files is measured: its list takes 0.5 s, `docs doctor` 4.4 s, and adding one
     among 4,000 of its size 0.5 s. `tests/test_library_many.py` keeps a question from being asked
     once for each file again.
