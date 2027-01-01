# 180: A diagram: kept, versioned, shown in documents

**What to build:** What a diagram is without its page: its text and versions, the words in it, its picture, and how documents and designs show it.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "Diagrams": "What a diagram is", "Where it shows" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Make, show, save, draft, versions, diff, rename, trash, restore, archive, tags and links work as they do for a document, by operations and in a terminal, with what documents have for it and no second copy.
- [ ] The text is kept without `dx` and `dy`; one that differs in them alone is no new version.
- [ ] It is read with a parser that takes no entity and no outside address, with caps for size, depth and shapes. What is no drawing is refused.
- [ ] Search finds the words of its shapes, without their markup, Vietnamese too.
- [ ] `![[title]]` shows the picture as an `<img>` with toft's picture policy; a hostile SVG (script, frame, outside address) does nothing in the page or in a tab of its own.
- [ ] A picture that is behind its text is told by the sum kept with it, and the document says so.
- [ ] A `.drawio` file, and an SVG or PNG with the drawing inside, are brought in; several pages become one diagram each. `Đơn hàng` comes back as `Đơn hàng`.
- [ ] A backup and a restore bring it back with all versions. Once 161 is there, a parcel carries it.
- [ ] A diagram can be put into a design under a heading that is named, and a new design can start with it, each in one operation. The `/` menu of documents has "Diagram, drawn" for it and "Diagram, written" for Mermaid *(owner)*.
- [ ] Beside an earlier version it can be asked which shapes came, went and changed since.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
