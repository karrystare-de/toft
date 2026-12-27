"""How a screen of the console was left: the filters that were picked on it, its sort and its view,
each by its name (screens only). The console opens it so again, the next day too.

It stands here, beside the saved views, the pins and the recent artifacts, because it is of the
level as they are: a filter's value may be a tag or an initiative, which no other level may see. So
a backup has it, and a restore brings it back; Promote copies artifacts, and leaves it. What the
screens of every level share (whether the menu is folded) the console keeps in personal.

`keep_screen` is told what changed, and the rest stays: so two pages of the browser that each fold
one group of the menu leave both as they were. An empty value is the screen's default, and a screen
that is at its default has no row. Which screens there are, and what each of them keeps, is the
console's to know (`console/src/keeps.ts`); this module only holds it to so many screens and to
short text, none of which is a credential.

Neither is a run: opening a screen, and picking a filter on it, is no work."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from toft.artifacts.base import ArtifactsHandler, Report
from toft.artifacts.levels import Levels
from toft.artifacts.reads import Read
from toft.core.descriptions import one_line, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Request

SCREEN = re.compile(r"[a-z][a-z-]*(/[a-z-]+)*")  # as an address has it: `storage/trash`
NAME_MAX = 60  # characters of a screen's name, and of a filter's
VALUE_MAX = 2000  # of what one holds: several tags, say
NAMES_MAX = 40  # that one screen keeps
SCREENS_MAX = 60  # that a level keeps: twice as many as the console has

_SCREEN = {"help": "The screen, as its address has it: runs, or storage/trash."}


@dataclass(frozen=True, kw_only=True)
class ScreenParams(Params):
    screen: str = field(metadata=_SCREEN)


@dataclass(frozen=True, kw_only=True)
class KeepScreenParams(Params):
    screen: str = field(metadata=_SCREEN)
    changed: dict[str, str] = field(
        metadata={
            "help": "What changed on it, by its name; an empty value is the screen's default. "
            "What is not named stays.",
            "unrecorded": True,
        }
    )


class Screen(Read):
    """How a screen of the console was left (screens only)."""

    name = "artifacts.screen"
    params_cls = ScreenParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: ScreenParams, r: Request) -> Report:
        refuse_no_screen(p.screen)
        kept = {} if levels.own is None else levels.own.screen(p.screen)
        return {"screen": p.screen, "kept": kept}


class KeepScreen(ArtifactsHandler):
    """Keep how a screen of the console is left: what changed on it (screens only)."""

    name = "artifacts.keep_screen"
    params_cls = KeepScreenParams
    safety_tier = "S0"  # as `artifacts.visit` is; refused where a change is (`changes`)
    hidden = True
    recorded = False
    touches = False

    def changes(self, params: object) -> bool:
        return True

    def run(self, levels: Levels, p: KeepScreenParams, r: Request) -> Report:
        refuse_no_screen(p.screen)
        changed = {one_line(name, "changed", NAME_MAX): held(v) for name, v in p.changed.items()}
        cat = self.catalog(levels)
        with cat.transaction():
            was = cat.screen(p.screen)
            now = {name: value for name, value in (was | changed).items() if value}
            if len(now) > NAMES_MAX:
                raise _invalid(f"a screen keeps at most {NAMES_MAX} things")
            if now and not was and cat.screens() >= SCREENS_MAX:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT, "TOO_MANY_SCREENS",
                    f"a level keeps at most {SCREENS_MAX} screens as they were left",
                    "The console has fewer: reload its page, which may be older than the console.",
                )  # fmt: skip
            if now != was:
                cat.put_screen(p.screen, now)
        return {"screen": p.screen, "kept": now}


def refuse_no_screen(screen: str) -> None:
    if len(screen) > NAME_MAX or not SCREEN.fullmatch(screen):
        raise _invalid("`screen` is no address of a screen")


def held(value: str) -> str:
    """What a filter holds, once it is one line of text, and no credential."""
    if len(value) > VALUE_MAX or (value and not value.isprintable()):
        raise _invalid(f"what a screen keeps is one line of at most {VALUE_MAX:,} characters")
    refuse_secret(value, "changed")
    return value


def _invalid(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message,
        "The console keeps what is picked on a screen by itself: reload the page.",
    )  # fmt: skip


HANDLERS = (Screen, KeepScreen)
