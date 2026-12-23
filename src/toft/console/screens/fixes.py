"""The commands a fix names, to copy or to run: a doctor's hint is a sentence for a person, such
as `Rewrite it: toft storage mark erp --alias erp`. Each `toft` command in it is read as the
command line reads it, and written out again (`toft.cli.spell`) for the level the fix is about
and for bash and PowerShell alike; so a copied one works as it stands.

**Never one that says less.** A command ends where its sentence does: at the end, at a bracket or
a full stop, or at a word that it has no place for. Where a word might still be one of its own,
or it reads as no call, there is no command: the sentence says it all the same.

`uv` commands of toft's checkout (`uv sync`) are given as they are."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.cli import spell
from toft.cli.flags import ENVIRONMENT, PASS_ON, TENANT, flag, is_bool
from toft.cli.main import read_words
from toft.console.screens.again import started_by, typed
from toft.core.errors import HandlerError
from toft.core.packages import TOFT
from toft.core.params import FieldInfo, describe, list_type, pairs_type
from toft.dispatch import OperationInfo

TYPED_HIDDEN = "-"  # what a secret's flag takes for one that the terminal then asks for
MOST = 10  # commands of one fix
WORDS = 200  # and words of one command
_START = re.compile(rf"(?<![^\s(`]){TOFT}(?=\s)")
_PART = re.compile(r"\"([^\"]*)\"|'([^']*)'|([^\s\"'`]+)")
_ENDS = ".,;:)"  # after a word, outside its quotes: its sentence, or a part of it, ends there
_FILL = re.compile(r"[A-Z][A-Z_]*(=+[A-Z][A-Z_]*)?")  # NAME, KEY=VALUE, NAME==VERSION
_UV = re.compile(r"(?<![^\s(`])uv (?:sync|run|lock)\b[^;,()`]*")


@dataclass(frozen=True)
class Fix:
    """A command that a fix names.

    `operation` and `values`, what a form of it is filled in with, are there for one of toft's
    (no `values` where it asks for a secret, which a terminal does); `level`: whose it is;
    `fill`: the words a person puts something else for. It works in the folder the console was
    started in (`in_folder`), or in toft's checkout (`in_checkout`)."""

    command: str
    operation: str | None = None
    level: str | None = None
    values: Mapping[str, Any] | None = None
    fill: tuple[str, ...] = ()
    in_folder: bool = False
    in_checkout: bool = False


@dataclass(frozen=True)
class _Word:
    text: str
    plain: bool  # nothing of it was in quotes
    ends: bool  # its sentence, or a part of it, ends with it


def fixes_in(
    hint: str, infos: Sequence[OperationInfo], level: str, environment: str | None
) -> list[Fix]:
    """The commands `hint` names, in its order, each once."""
    ops = {info.name: info for info in infos}
    found: list[tuple[int, Fix]] = []
    for at in _START.finditer(hint):
        fix = _toft(list(_words(hint, at.end())), ops, level, environment)
        if fix is not None:
            found.append((at.start(), fix))
        if len(found) == MOST:
            break
    for uv in _UV.finditer(hint):
        found.append((uv.start(), Fix(uv.group().rstrip(" ."), in_checkout=True)))
    found.sort(key=lambda one: one[0])
    return list({fix.command: fix for _, fix in found}.values())[:MOST]


def _words(text: str, at: int) -> Iterator[_Word]:
    """The words after `at`, up to a bracket or a quote that never ends, as a shell takes them."""
    for _ in range(WORDS):
        while at < len(text) and text[at].isspace():
            at += 1
        if at == len(text) or text[at] in "(`":
            return
        said, plain, last = "", True, ""  # `last`: what stands after its last quote
        while at < len(text) and not text[at].isspace() and text[at] != "`":
            part = _PART.match(text, at)
            if part is None:  # a quote that never ends
                return
            if part[3] is None:
                said, plain, last = said + last + (part[1] or part[2] or ""), False, ""
            else:
                last += part[3]
            at = part.end()
        left = last.rstrip(_ENDS)
        yield _Word(said + left, plain, ends=left != last or text[at : at + 1] == "`")


def _toft(
    words: list[_Word], ops: Mapping[str, OperationInfo], level: str, environment: str | None
) -> Fix | None:
    tenant, words = _global(words)
    if len(words) < 2 or words[0].ends:
        return None
    info = ops.get(f"{words[0].text}.{words[1].text.replace('-', '_')}")
    if info is None or not (words[0].plain and words[1].plain):
        return None
    fields = describe(info.params_cls)
    taken = [] if words[1].ends else _taken(words[2:], fields)
    if taken is None:
        return None
    given = [word.text for word in taken]
    params = read_words(info, [*info.name.split("."), *given])
    if params is None or [f for f in fields if f.required and f.name not in params]:
        return None
    secrets = [params[f.name] for f in fields if f.secret and f.name in params]
    if any(secret != TYPED_HIDDEN for secret in secrets):
        return None  # no hint holds one: this is no command of toft's
    at = (tenant or level) if info.needs_tenant else None
    start, hard = started_by()
    try:
        line = spell.command(
            info, params, tenant=at, environment=environment if at else None, hard=hard
        )
        values = {f.name: typed(f, params[f.name]) for f in fields if spell.said(f, params)}
    except HandlerError:  # it can't be written so that every shell reads it
        return None
    return Fix(
        f"{start} {line}",
        operation=info.name,
        level=at,
        values=None if secrets else values,
        fill=tuple(word.text for word in taken if word.plain and _FILL.fullmatch(word.text)),
        in_folder=start != TOFT,
    )


def _global(words: list[_Word]) -> tuple[str | None, list[_Word]]:
    """The tenant a command names before its operation, and the words after it."""
    tenant = None
    while len(words) > 1 and words[0].text in (TENANT.spelled, ENVIRONMENT.spelled):
        if words[0].text == TENANT.spelled:
            tenant = words[1].text
        words = words[2:]
    return tenant, words


def _taken(words: list[_Word], fields: Sequence[FieldInfo]) -> list[_Word] | None:
    """The words that are the command's; None when it can't be told, or one is missing."""
    flags = {flag(f): f for f in fields if not f.positional}
    flags |= {f"--no-{name[2:]}": f for name, f in flags.items() if is_bool(f)}
    places = [f for f in fields if f.positional]
    out: list[_Word] = []
    only_places = False
    while words:
        word = words[0]
        name, equals, _ = word.text.partition("=")
        takes = 1
        if word.text == PASS_ON and not only_places:
            only_places = True
        elif word.plain and not only_places and word.text.startswith("--"):
            f = flags.get(name)
            if f is None:
                return None
            if not (is_bool(f) or equals):
                takes = 2
                if word.ends or len(words) < 2:
                    return None
        elif not places:
            return out  # no place for it: the sentence goes on
        else:
            many = list_type(places[0].type) is not None or pairs_type(places[0].type) is not None
            sure = places[0].required and not many
            alone = word.ends or len(words) == 1 or not word.plain
            if not (sure or alone):
                return None  # its next word, or the sentence's: nobody can tell
            if not many:
                places.pop(0)
        out += words[:takes]
        if out[-1].ends:
            return out
        words = words[takes:]
    return out
