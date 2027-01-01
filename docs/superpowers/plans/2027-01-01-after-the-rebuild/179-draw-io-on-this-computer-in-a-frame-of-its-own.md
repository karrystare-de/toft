# 179: draw.io on this computer, in a frame of its own

**What to build:** The operation that fetches draw.io, and the address `/draw/` that the console serves it from, as the trial of 1 January 2027 found it to work
(its notes: `D:/Proj/toft-wt/_handoff/jan/drawio/answer.md`, with the list of files and sums).

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "Diagrams": "draw.io is fetched, not shipped", "Kept apart from toft" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `toft docs get-drawio` and the page's button fetch version 33.0.9 from GitHub after a yes that names size and place, with progress in bytes and Cancel; a picked archive does the same without a network.
- [ ] 750 files and no other are taken, out of the archive without unpacking it, each compared with the list that comes with toft. One bit changed, one missing, a name that leads out of the folder: nothing is kept and it is said.
- [ ] Killed at any moment there is the whole folder or none. Two that fetch at once make one.
- [ ] `/draw/33.0.9/` answers with the policy, `sandbox allow-scripts` and the headers of the trial; the page wants the cookie, its files don't, and no other path, method or `Host` gets one without. Each tried.
- [ ] From inside the frame toft's page, cookie, storage and operations can't be reached (tried in the real browser, by a script in the frame's place).
- [ ] toft's own policy is as before but for one address in `frame-src`; its test says so.
- [ ] The list of licences names draw.io 33.0.9 with its licence. Its logo is nowhere.
- [ ] Doctor says when files are missing or changed, and its fix fetches them again.
- [ ] The fetching is a run with progress in bytes and Stop. A picked file is looked at first: a wrong version is told with the one it looks like. The page shows the address of the archive to copy, for a computer without internet.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
