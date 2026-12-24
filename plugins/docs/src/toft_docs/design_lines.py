"""The lines of a design's review checklist: how many there can be, how long each, and a checklist
as text, which a design that goes on from another one is given (`docs.new --checklist`).

As text it is a task list, `- [x] Ask Ana` for a line that is ticked, with `## Security` above
the lines of a topic."""

from __future__ import annotations

import re
from dataclasses import replace

from toft.core.ages import stamp
from toft.core.descriptions import one_line
from toft_docs import clock
from toft_docs.catalog import LineRow
from toft_docs.design_templates import Template
from toft_docs.params import invalid
from toft_docs.templates import lines_of

LINES_MAX = 200  # of a design's checklist: far more than anybody goes through
LINE_MAX, TOPIC_MAX = 200, 100  # characters
OWN_TOPIC = "This design"  # what a line that was added without a topic stands under
_TOPIC, _LINE = re.compile(r"##\s(.*)"), re.compile(r"- \[([ xX])\]\s(.*)")
_SHORT = "Each line of it is `- [ ] TEXT`, or `- [x] TEXT` when it is ticked, or `## TOPIC`."


def checklist_of(template: Template, text: str) -> list[LineRow]:
    """The checklist of a new design made of `template`, with the lines of `text`: one that the
    template has under that topic is ticked as `text` says, any other is the design's own."""
    lines, now = {one.line: one for one in lines_of(template)}, stamp(clock.now())
    topics = {one.topic.casefold(): one.topic for one in lines.values()}
    left = {}
    for one in reversed(lines.values()):
        left[one.topic, one.text] = one.line
    topic = OWN_TOPIC
    for n, said in enumerate(text.split("\n"), 1):
        if not said.strip():
            continue
        if found := _TOPIC.fullmatch(said):
            topic = _checked(found[1], n, TOPIC_MAX)
            topic = topics.setdefault(topic.casefold(), topic)
        elif found := _LINE.fullmatch(said):
            at, its = None if found[1] == " " else now, _checked(found[2], n, LINE_MAX)
            line = left.pop((topic, its), None)
            if line is not None:
                lines[line] = replace(lines[line], ticked_at=at)
                continue
            line = len(lines) + 1
            if line > LINES_MAX:
                raise invalid(
                    f"a design's checklist has {LINES_MAX} lines at most, its template's too",
                    "Give fewer lines.",
                )
            lines[line] = LineRow(line=line, topic=topic, text=its, own=True, ticked_at=at)
        else:
            raise invalid(f"line {n} of `checklist` is no line of one", _SHORT)
    return list(lines.values())


def _checked(text: str, n: int, most: int) -> str:
    """`text` as `one_line` has it; what it refuses is said of line `n`."""
    return one_line(text, f"checklist, line {n}", most)
