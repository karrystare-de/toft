"""A project's `.env` files, which hold settings and secrets: toft never has a person put one into
git. Only their names are told, and no one is read: git says which it has (`EnvFiles.held`) and
which it would take with the next `git add .` (`EnvFiles.open`).

The lines of `.gitignore` that keep them out are the template's (`template.ENV_LINES`);
`storage.project_update` adds those a project lacks (`lacking`)."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from toft.contracts import Issue
from toft.core import shell
from toft.core.errors import ErrorCategory
from toft.core.tenant import TenantContext
from toft.storage import scopes, temp_folders, template
from toft.storage.catalog import ScopeRow
from toft.storage.projects import clean_variables, find_git, git_output

HELD = "ENV_FILE_IN_GIT"
OPEN = "ENV_FILE_OPEN"
SHOWN = 5  # names in one message
# the files at any depth, whatever the case of their letters (Windows opens each as `.env`)
ANYWHERE = tuple(f":(glob,icase)**/{name}" for name in (".env", ".env.*"))
# what each line keeps out, to ask git whether another does so already
EXAMPLES = {".env": ".env", ".env.*": ".env.local"}


@dataclass(frozen=True)
class EnvFiles:
    """The `.env` files in a project's folder that git has, in a commit or staged for one, and
    those that it neither has nor ignores."""

    held: tuple[str, ...] = ()
    open: tuple[str, ...] = ()


def asked(tenant: TenantContext, row: ScopeRow) -> tuple[EnvFiles, tuple[Issue, ...]]:
    """What git says of the `.env` files of project `row`: nothing without a git or a
    repository, and a warning when git can't say."""
    git, root = find_git(), scopes.checked_folder(tenant, row.name)
    if git is None or not os.path.lexists(root / ".git"):
        return EnvFiles(), ()
    listing = ("ls-files", "-t", "-z", "--cached", "--others", "--exclude-standard", "--")
    listed = git_output(git, root, _variables(tenant, row, root), *listing, *ANYWHERE)
    if listed is None:
        why = Issue(
            "GIT_FAILED",
            f"git could not say whether it has a .env file of {row.name}",
            f"See git's own message: toft storage git {row.name} -- status",
            ErrorCategory.EXTERNAL,
        )
        return EnvFiles(), (why,)
    held, taken = set(), set()
    for line in filter(None, listed.split("\0")):
        mark, _, path = line.partition(" ")
        if template.ENV_FILE.fullmatch(path.rpartition("/")[2]):
            (taken if mark == "?" else held).add(path)
    return EnvFiles(tuple(sorted(held)), tuple(sorted(taken))), ()


def lacking(
    tenant: TenantContext, row: ScopeRow, text: str, found: EnvFiles | None = None
) -> list[str]:
    """The template's lines that `text`, the project's `.gitignore`, needs so that no `.env` file
    gets into git. A rule of the owner's that covers one is enough: git says so, by `text` and the
    repository's own exclude file. Without `found` (what git said of the files there) no git is
    asked, and `text` says it."""
    ignored = template.ignored_by(text, EXAMPLES.values())
    if found is not None:
        ignored |= _ignored_by_git(tenant, row)
    needed = {line for line, example in EXAMPLES.items() if example not in ignored}
    for path in found.open if found is not None else ():
        bare = path.rpartition("/")[2].lower() == ".env"
        needed.add(".env" if bare else ".env.*")
    there = {line.strip() for line in text.splitlines()}  # one that is, and undone: the owner's
    lines = [line for line in EXAMPLES if line in needed and line not in there]
    return [*lines, template.KEPT_EXAMPLE] if ".env.*" in lines else lines


def _ignored_by_git(tenant: TenantContext, row: ScopeRow) -> set[str]:
    """Those of `EXAMPLES` that the repository's own rules leave out: not those of this computer's
    git alone, which its other clones lack. None of them where git can't say."""
    git, root = find_git(), scopes.checked_folder(tenant, row.name)
    if git is None or not os.path.lexists(root / ".git"):
        return set()
    asks = ("-c", "core.excludesFile=", "check-ignore", "--no-index", "--", *EXAMPLES.values())
    said = git_output(git, root, _variables(tenant, row, root), *asks)
    return set((said or "").splitlines())


def _variables(tenant: TenantContext, row: ScopeRow, root: Path) -> Mapping[str, str]:
    """git's variables for a call that only reads: no temp folder is made for it."""
    env = clean_variables(tenant.temp / temp_folders.PROJECTS / row.id)
    env["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    return env


# -- what is said of them ------------------------------------------------------------------------


def issues(row: ScopeRow, found: EnvFiles) -> tuple[Issue, ...]:
    """What to do about the files that git would take, and about those it has."""
    return tuple(filter(None, (still_open(row, found.open), in_git(row, found.held))))


def still_open(row: ScopeRow, paths: Sequence[str]) -> Issue | None:
    if not paths:
        return None
    them = "it" if len(paths) == 1 else "them"
    return Issue(
        OPEN,
        f"git does not ignore {_named(paths)} in {row.name}: git add . would take {them}, with "
        "every secret inside",
        f"Before you add anything, put these lines into its .gitignore: {lines()} (toft storage "
        f"project_update {row.name} adds them, with the rest of the template that it "
        "lacks).",
        ErrorCategory.CONFLICT,
    )


def in_git(row: ScopeRow, paths: Sequence[str]) -> Issue | None:
    if not paths:
        return None
    files = " ".join(shell.word(path) for path in paths[:SHOWN])
    more = f" (and the {len(paths) - SHOWN} others)" if len(paths) > SHOWN else ""
    return Issue(
        HELD,
        f"git has {_named(paths)} of {row.name}, where settings and secrets are",
        f"Take it out of git and keep the file: toft storage git {row.name} -- rm "
        f"--cached -- {files} , then commit{more}. A secret that was ever committed stays in git's "
        "history, so change it where it is used.",
        ErrorCategory.CONFLICT,
    )


def before_adding(row: ScopeRow, found: EnvFiles) -> str:
    """What a hint that says `git add .` says first, while git would take a `.env` file."""
    if not found.open:
        return ""
    return f"First keep {_named(found.open)} out of git: toft storage project_update {row.name}. "


def lines() -> str:
    return ", ".join(f"`{line}`" for line in template.ENV_LINES)


def _named(paths: Sequence[str]) -> str:
    shown = ", ".join(paths[:SHOWN])
    return shown if len(paths) <= SHOWN else f"{shown} and {len(paths) - SHOWN} more"


def unreadable_ignore(scope: str) -> Issue:
    """UPDATE_BY_HAND for a `.gitignore` that is no UTF-8 text: git reads no line of one that
    Windows PowerShell 5 wrote."""
    return Issue(
        "UPDATE_BY_HAND",
        f"the lines that keep .env files out of git can't be added to {scope}'s .gitignore: it "
        "is not UTF-8 text",
        "Save it again as UTF-8 (in VS Code: Save with Encoding; Windows PowerShell 5 writes "
        f"UTF-16 with `>`, of which git reads no line), with these lines in it: {lines()}.",
        ErrorCategory.INVALID_INPUT,
    )
