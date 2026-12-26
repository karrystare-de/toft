"""A tick made by `docs.daily_tick` and one made in the console's editor end in the same text."""

from __future__ import annotations

import json
import os
from pathlib import Path

from toft_docs.checklist import boxed_points, tick

TEXTS = Path(__file__).parents[3] / "console" / "tests" / "ticks.json"
LOG = """# Saturday 26 December 2026

## Plan

- [ ] Load the [[ledger]]
  - [ ] find the number
  - [x] ask Anna
- [ ]
- [ ] a line that goes on
  below it
* [ ] with a star
1. [ ] and a number
2) [X] done with a big letter

## Log

- 09:10 Restarted the slot, see [[Grants]]
- 09:12 - [ ] is no box here
"""
OTHERS = (
    "- [ ]",
    "- [ ]no gap",
    "- [  ] two",
    "[ ] no mark",
    "- [ ]\ttabbed",
    "-   [ ] wide",
    "> - [ ] said\n> - [x] by somebody",
    "> > 1. [ ] twice",
    "- - [ ] in one line",
    "- a\n\n  - [ ] after a gap\n\n- [ ] b",
    "```\n- [ ] code\n```\n- [ ] not code",
    "~~~~md\n- [ ] code\n```\n- [ ] still\n~~~~\n- [ ] not",
    "words\n\n    - [ ] four in is code",
    "- a\n\n      - [ ] code in a point",
    "- [ ] `[ ]` twice [ ]",
    "- [ ] Việt \U0001f600 [ ] after it\n- [ ] next",
    "+ [ ] plus\n+ [x] plus",
    "- \\[ ] no box",
    "<!--\n- [ ] in a comment\n-->\n- [ ] after it",
    "- [ ] last line without an end\n",
)


def test_the_consoles_editor_ticks_the_same_line_into_the_same_text():
    """`console/tests/ticks.test.ts` reads these. Each text has, for each line with a box, the text
    once that is ticked. Write them again, once a tick is another, with TOFT_WRITE_ANSWERS=1."""
    said = []
    for text in (LOG, *OTHERS):
        after = {}
        for one in boxed_points(text):
            done = tick(text, one.line)
            assert done is not None and done.already == one.ticked
            after[str(one.line)] = done.text
        said.append({"text": text, "ticked": after})
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        whole = "[\n" + ",\n".join(json.dumps(one) for one in said) + "\n]\n"
        TEXTS.write_text(whole, encoding="utf-8", newline="\n")
    assert json.loads(TEXTS.read_text(encoding="utf-8")) == said
