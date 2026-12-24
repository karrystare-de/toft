"""The five templates of a design (the design, "Design space"): the sections each starts a new one
with, the diagrams that are begun in it, and the review checklist it is given.

Every design has the sections of `SECTIONS`, in that order; a template adds its own between them.
Their names are kept here alone: what reads a design by its sections (its open questions, say)
asks for them here.

The checklist is no part of the text: a design gets a copy of its template's as it is made
(`toft_docs.designs`), so a later toft changes no design's. Nor is what a section is for: the
console says it beside the text, and nobody has to delete it from there."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

DESIGN = "design"  # the kind they are of
CONTEXT = "Context"
GOALS = "Goals and non-goals"
OPTIONS = "Options"
DECISION = "Decision"
CONTRACTS = "Interfaces and contracts"
DIAGRAMS = "Diagrams"
RISKS = "Risks and failure modes"
QUESTIONS = "Open questions"  # an unticked line under it is one: `toft_docs.checklist`
SECTIONS = (CONTEXT, GOALS, OPTIONS, DECISION, CONTRACTS, DIAGRAMS, RISKS, QUESTIONS)

TRADE_OFFS = """| Criterion | Option A | Option B |
| --------- | -------- | -------- |
| Fit       |          |          |
| Cost      |          |          |
| Risk      |          |          |"""

# how each kind of diagram is begun, in Mermaid: enough to be drawn, and to be typed over
_DRAWN = {
    "context": """flowchart LR
  source[Source system] --> this[This system]
  this --> reader[Who uses it]""",
    "component": """flowchart TD
  entry[Entry point] --> part[Component]
  part --> store[(Store)]""",
    "data flow": """flowchart LR
  source[(Source)] --> stage[Staging]
  stage --> target[(Target)]""",
    "sequence": """sequenceDiagram
  participant A as Caller
  participant B as This system
  A->>B: asks
  B-->>A: answers""",
    "ER": """erDiagram
  PARENT ||--o{ CHILD : has
  PARENT {
    int id PK
  }
  CHILD {
    int id PK
    int parent_id FK
  }""",
    "state": """stateDiagram-v2
  [*] --> waiting
  waiting --> running
  running --> done
  running --> failed
  done --> [*]""",
}


type Checklist = tuple[tuple[str, tuple[str, ...]], ...]  # each topic, with its lines


@dataclass(frozen=True)
class Section:
    """A section of a template: its heading, what it is for, and what is begun under it."""

    title: str
    about: str = ""
    begun: str = ""

    @property
    def text(self) -> str:
        return f"## {self.title}" + (f"\n\n{self.begun}" if self.begun else "")


@dataclass(frozen=True)
class Template:
    """What a new document of `kind` starts as; a design's has a review checklist too."""

    name: str
    kind: str
    about: str
    sections: tuple[Section, ...]
    diagrams: tuple[str, ...] = ()
    checklist: Checklist = ()

    @property
    def text(self) -> str:
        return "\n\n".join(section.text for section in self.sections) + "\n"


_ABOUT = {
    CONTEXT: "What exists today, who it is for, and what it talks to.",
    GOALS: "What this must do, and what it deliberately will not.",
    OPTIONS: "At least two real options, compared on named criteria in the trade-off table.",
    DECISION: "The option picked, why, and what would make you change it.",
    CONTRACTS: "Inputs, outputs and schemas, each with its version.",
    DIAGRAMS: "Mermaid text; the drawing follows as you type.",
    RISKS: "What can fail, how you will notice, and what happens then.",
    QUESTIONS: "What is not settled yet, each as a checklist line: - [ ] Who owns the vault entry?",
}


def _begun(diagrams: tuple[str, ...]) -> str:
    return "\n\n".join(
        f"### {name[0].upper()}{name[1:]}\n\n```mermaid\n{_DRAWN[name]}\n```" for name in diagrams
    )


def _topics(written: str) -> Checklist:
    """A checklist as it is written below: a topic, then each of its lines after a `-`."""
    found: list[tuple[str, list[str]]] = []
    for line in filter(None, map(str.strip, written.splitlines())):
        if line.startswith("- "):
            found[-1][1].append(line[2:])
        else:
            found.append((line, []))
    return tuple((topic, tuple(lines)) for topic, lines in found)


def _design(
    name: str,
    about: str,
    diagrams: tuple[str, ...],
    checklist: str,
    own: Mapping[str, tuple[Section, ...]] | None = None,
) -> Template:
    """A design's template: `SECTIONS`, each with those of its `own` that come after it."""
    begun = {OPTIONS: TRADE_OFFS, DIAGRAMS: _begun(diagrams)}
    sections: list[Section] = []
    for title in SECTIONS:
        sections.append(Section(title, _ABOUT[title], begun.get(title, "")))
        sections += (own or {}).get(title, ())
    return Template(name, DESIGN, about, tuple(sections), diagrams, _topics(checklist))


DESIGNS = (
    _design(
        "system",
        "A service or component, and how it fits with the rest.",
        ("context", "component", "sequence", "state"),
        """
        Security
        - Credentials come from the vault
        - Least privilege for every account
        - No secrets in logs, errors or runs
        Failure handling
        - Timeouts and retries are bounded
        - A partial failure leaves no half-written state
        - A restart is safe at any point
        Operability
        - Runbook written and linked
        - Its doctor finds what is wrong with it
        - Metrics and alerts named
        Testing
        - Failure paths have tests
        - Runs on Linux and Windows
        - Load measured on real-sized data
        """,
    ),
    _design(
        "data pipeline",
        "Moving data from its sources into the lake on a schedule.",
        ("context", "data flow", "sequence", "ER", "state"),
        """
        Security
        - Credentials come from a vault entry
        - The source account is read-only
        - No connection strings or bound values in output
        Failure handling
        - Rerunning a window gives the same table
        - A failed merge leaves the target unchanged
        - Late or missing data is detected
        Operability
        - Runbook written and linked
        - Alerts on failure and lateness
        - Backfill tested on a full month
        Data
        - Classification set for every column
        - Row-count and checksum checks
        - Schema change policy agreed
        """,
        {
            GOALS: (
                Section(
                    "Sources and targets",
                    "Each source and target: who owns it, how much comes, how often it changes.",
                ),
            ),
            DIAGRAMS: (
                Section(
                    "Schedule and backfill",
                    "When it runs, how late it may be, and how the past is loaded.",
                ),
            ),
        },
    ),
    _design(
        "api",
        "Operations other code calls, with typed params and errors.",
        ("component", "sequence"),
        """
        Security
        - Every operation asks for permission
        - Errors carry no secrets
        - Input is refused by typed params
        Failure handling
        - Writes are idempotent
        - Timeouts are documented
        Contracts
        - Schemas are versioned
        - Readers ignore unknown fields
        - A breaking change gets a new version
        Operability
        - Rate and error metrics
        - Runbook written and linked
        """,
        {
            CONTRACTS: (
                Section("Endpoints", "Each operation: its name, its params, what it answers."),
                Section(
                    "Errors and versioning",
                    "The codes a caller can meet, and how a breaking change is made.",
                ),
            )
        },
    ),
    _design(
        "data model",
        "Tables, keys and history for one domain.",
        ("ER", "data flow"),
        """
        Data
        - Grain and keys stated
        - History strategy chosen
        - Classification set for every column
        - Retention set
        Quality
        - Row-count and uniqueness checks
        - Null rules per column
        Operability
        - Backfill plan
        - Schema change policy
        - Owner named
        Security
        - Personal data masked where needed
        """,
        {
            GOALS: (Section("Entities", "Each table: what one row of it is."),),
            CONTRACTS: (
                Section(
                    "Keys and history",
                    "How a row is told from another, and what is kept when it changes.",
                ),
            ),
        },
    ),
    _design(
        "decision record",
        "One decision, the options weighed, and why.",
        (),
        """
        Decision
        - Options compared on named criteria
        - Reversibility stated
        - Owner and date set
        - Linked to what it affects
        - Review date set
        """,
        {
            GOALS: (Section("Decision drivers", "What the decision has to answer to, by weight."),),
            DECISION: (Section("Consequences", "What gets easier, and what gets harder."),),
        },
    ),
)
# What a design started as before it had templates: one that is still this was never written in.
EARLIER = "\n\n".join(f"## {title}" for title in SECTIONS) + "\n"
SYSTEM = DESIGNS[0]  # a design that was not made of a template has this one's
