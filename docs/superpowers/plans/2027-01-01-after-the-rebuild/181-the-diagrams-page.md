# 181: The diagram's page

**What to build:** The page with the editor in it, from New diagram to the picture in somebody's mail.

**Blocked by:** 152 The mockups of January approved, 179 draw.io on this computer, in a frame of its own, 180 A diagram: kept, versioned, shown in documents

**Status:** ready-for-agent

**Design:** "Diagrams" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Diagrams of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] It is the mockup's page, in light and dark, at 1,440 and 1,024 px.
- [ ] It keeps itself as one draws; Ctrl+S makes a version; Ctrl+Z is draw.io's. A tab that is closed in the middle of a drag loses at most the last second.
- [ ] toft's keys work with the focus in the drawing, F6 leaves it, and the key list says which are draw.io's there.
- [ ] *Save in* Knowledge or a design, *Start a design*, *Show in…*, *Copy picture*, *Save as* picture or `.drawio`, and Share once 170 is there: each by mouse and key.
- [ ] The pictures: SVG that follows light and dark; PNG white and twice the size; both with the drawing inside, opened again with the same text.
- [ ] Nothing from the editor within 15 s: words of toft's own, the last picture, and "Get it again". A frame that crashes takes nothing of toft's page with it (the trial saw it twice, unexplained).
- [ ] Earlier versions show as pictures, two side by side, and one can be made the latest.
- [ ] One CI job runs the real editor through the list under "Tests", with every way out closed; nothing was asked for outside.
- [ ] Alt+S *Versions*, Alt+K *Save in…* and Alt+P *Picture…* work with the focus in the drawing *(owner)*, without F6 first as the board has it; F8 shows the drawing alone.
- [ ] Below 1,280 px toft's menu folds by itself on this page. The box for the picture says that it gives away what lies under another shape.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
