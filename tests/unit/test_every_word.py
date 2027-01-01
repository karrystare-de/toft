"""The words that GLOSSARY.md says to avoid, in what toft says and in its READMEs. Most of them are
everyday words too (a file's path, a call of a function), which only a reader can tell from the
glossary's sense. The others are looked for here, each new one of the glossary among them."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from functools import cache

from .test_every_command import PLANS, ROOT, documents, texts

# avoided in one sense of theirs, and right in another one
EVERYDAY = """
archive, asset, attachment, backlog, backup, behind, bundle, bus, call, chart, check, client, clip,
clone, code, connection, console, container, core, daily log, database, device, dictionary,
directory, disk, dismissed, downloads, draft, drawing, DSN, dump, edge, env, environment, event,
execution, export, extension, extra, extract, file path, filesystem, flow, folder, form, helper,
history, home, host, image, import, inbox, index, install, instance, issue, item, job, kernel,
keywords, launcher, layout, library, login, macro, missed, node, note, object, old level, org,
output, overview, package, page, parameter, password, path, phase, placeholder, profile, project,
promote, publish, queue, reference, registry, reminder, remove, repeat, replay, repo, resolved,
resource, restore, retry, rollback, router, sandbox, saved query, scheduler, scratch, script,
search, selection, share, shortcut, snapshot, stage, status, subset, sync, task, template, test,
ticket, token, tool, trace, unsaved changes, upload, utility, validation, venv, view, weekly review,
workflow, worksheet, workspace
"""
DUE = "`toft work list --due overdue`: a value of a filter, which `late` is another one of"
# (file, word) -> why it is right there
RIGHT = {
    ("src/toft/capture/drawn.py", "UI"): "the name of a font",
    ("src/toft/console/address.py", "bookmarks"): "the browser's own",
    ("src/toft/core/redact.py", "todo"): "a word somebody puts where a secret should stand",
    ("src/toft/runtimes/ensure.py", "todo"): "a name in the code",
    ("src/toft/tenants/addresses.py", "portal"): "the first word of a host's name",
    ("src/toft/vault/README.md", "Keychain"): "the name of Apple's",
    ("src/toft/vault/handlers.py", "Keychain"): "the name of Apple's",
    ("plugins/dataset/src/toft_dataset/types/duckdb/refused.py", "relation"): "DuckDB's own word",
    ("plugins/docs/src/toft_docs/line_tasks.py", "todo"): "the name of a file",
    ("plugins/inbox/src/toft_inbox/words.py", "todo"): "a word that a captured line begins with",
    ("plugins/work/src/toft_work/listing.py", "overdue"): DUE,
    ("plugins/work/src/toft_work/params.py", "overdue"): DUE,
    ("plugins/work/README.md", "overdue"): DUE,
}


def listed(text: str) -> set[str]:
    return {" ".join(word.split()) for word in text.split(",") if word.strip()}


@cache
def avoided() -> frozenset[str]:
    said = re.findall(
        r"^_Avoid_: (.+?)$\n(?=\n|\Z)", (ROOT / "GLOSSARY.md").read_text("utf-8"), re.S | re.M
    )
    words = {w for one in said for w in listed(re.sub(r"\([^)]*\)", "", one))}
    return frozenset(words - listed(EVERYDAY))


def told() -> Iterator[tuple[str, int, str]]:
    """What a person reads of toft: each text of the source, and each line of a README."""
    for folder in (ROOT / "src", *sorted(ROOT.glob("plugins/*/src"))):
        for file in sorted(folder.rglob("*.py")):
            for line, text in texts(ast.parse(file.read_text("utf-8"))):
                yield file.relative_to(ROOT).as_posix(), line, text
    for document in documents():
        if document.endswith("README.md") and not document.startswith((PLANS, "toolkit/")):
            for line, text in enumerate((ROOT / document).read_text("utf-8").splitlines(), start=1):
                yield document, line, text


def test_toft_says_no_word_that_the_glossary_avoids():
    words = "|".join(map(re.escape, sorted(avoided())))
    word = re.compile(rf"(?<![\w.-])({words})s?(?![\w(])", re.IGNORECASE)
    found = [
        (file, m[1], f"{file}:{line}: {text[max(0, m.start() - 40) : m.end() + 40]!r}")
        for file, line, text in told()
        for m in word.finditer(text)
    ]
    assert [where for file, said, where in found if (file, said) not in RIGHT] == []
    assert set(RIGHT) <= {(file, said) for file, said, _ in found}, "one that is no more"
