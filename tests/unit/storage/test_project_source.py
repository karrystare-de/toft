"""A project's source as its last commit holds it (`storage.source`), and a new project made of
given files (`storage.create`'s value): how promote takes a project to personal, without its git
history. Git is real here."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from toft.dispatch import Dispatcher
from toft.storage import projects, source

from .conftest import as_, err, ok


@pytest.fixture
def root(d, files, monkeypatch) -> Path:
    """Project `work/fx`'s folder."""
    monkeypatch.setattr(projects, "find_uv", lambda: "uv")
    ok(d.dispatch("storage.create", scope="work/fx", kind="project"))
    return files / "work/fx"


def git(root: Path, *args: str, given: str | None = None) -> str:
    who = ("-c", "user.name=Ann Lee", "-c", "user.email=ann@example.com")
    done = subprocess.run(
        ["git", "-C", str(root), *who, "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
         *args],
        check=True, capture_output=True, text=True, encoding="utf-8", input=given,
    )  # fmt: skip
    return done.stdout.strip()


def commit(root: Path, **files: bytes) -> None:
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    git(root, "add", "--force", "--all")
    git(root, "commit", "-q", "-m", "x")


@pytest.fixture
def read(d) -> Callable[[], tuple[dict[str, Any], dict[str, str]]]:
    """What a module reads of `work/fx`: the report, and the texts by path."""

    def call() -> tuple[dict[str, Any], dict[str, str]]:
        done = as_(d, "notes", "storage.source", scope="work/fx")
        return ok(done), done.value

    return call


def left(report: dict[str, Any]) -> dict[str, str]:
    return {one["path"]: one["why"] for one in report["left_out"]}


# -- reading it ---------------------------------------------------------------------------------


def test_the_committed_files_are_given_with_their_text(read, root) -> None:
    commit(root, **{"src/fx/naïve.py": b"\xef\xbb\xbfx = 1\r\ny = 2"})
    report, texts = read()
    assert texts["src/fx/naïve.py"] == "\ufeffx = 1\r\ny = 2"
    assert {"pyproject.toml", "README.md", ".gitignore", "inputs/.gitkeep"} <= set(texts)
    assert not any(path.startswith(".git/") for path in texts)
    assert (report["commit"], report["uncommitted"]) == (git(root, "rev-parse", "HEAD"), 0)
    assert report["left_out"] == []


def test_what_is_not_committed_is_not_given_and_it_says_how_much(read, root) -> None:
    (root / "README.md").write_text("changed", encoding="utf-8")
    (root / "new.py").write_text("x", encoding="utf-8")
    (root / "outputs/rows.csv").write_text("x", encoding="utf-8")  # git-ignored: data
    report, texts = read()
    assert texts["README.md"] != "changed" and "new.py" not in texts
    assert report["uncommitted"] == 2


def test_what_is_no_source_text_is_left_out_and_named(read, root, monkeypatch) -> None:
    monkeypatch.setattr(source, "FILE_MAX", 20_000)
    pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 1\n"
    commit(
        root,
        **{
            "inputs/orders.csv": b"id\n1\n",
            "outputs/deep/rows.txt": b"x",
            "logo.png": b"\x89PNG\r\n\x00\x01",
            "old.txt": "é".encode("latin-1"),
            "big.sql": b"x" * 20_001,
            "model.bin": pointer,
            ".env": b"A=1\n",
            "conf/.env.prod": b"A=1\n",
            ".env.example": b"A=\n",
        },
    )
    report, texts = read()
    assert left(report) == {
        "inputs/orders.csv": "data: the project's inputs/ stays",
        "outputs/deep/rows.txt": "data: the project's outputs/ stays",
        "logo.png": "no text, so nothing can look through it",
        "old.txt": "no UTF-8 text, so nothing can look through it",
        "big.sql": "too large to look through",
        "model.bin": "kept by Git LFS: only a pointer to it is here",
        ".env": "it holds this machine's settings and secrets",
        "conf/.env.prod": "it holds this machine's settings and secrets",
    }
    assert texts[".env.example"] == "A=\n" and not set(left(report)) & set(texts)


def test_links_and_submodules_are_left_out(read, root) -> None:
    blob = git(root, "hash-object", "-w", "README.md")
    head = git(root, "rev-parse", "HEAD")
    git(root, "update-index", "--add", "--cacheinfo", f"120000,{blob},link.md")
    git(root, "update-index", "--add", "--cacheinfo", f"160000,{head},vendor/kit")
    git(root, "commit", "-q", "-m", "x")
    report, texts = read()
    assert left(report) == {
        "link.md": "a link",
        "vendor/kit": "another repository (a submodule)",
    }
    assert not {"link.md", "vendor/kit"} & set(texts)


def test_a_name_that_no_other_machine_takes_is_left_out(read, root) -> None:
    """Git keeps names that Windows does not: what is copied has to exist everywhere."""
    blob = git(root, "hash-object", "-w", "README.md")
    odd = ("readme.MD", "aux.py", "a:b.txt", "tail. ")
    held = git(root, "ls-tree", "-z", "HEAD")
    more = "".join(f"100644 blob {blob}\t{name}\0" for name in odd)
    tree = git(root, "mktree", "-z", given=held + more)
    git(root, "update-ref", "HEAD", git(root, "commit-tree", tree, "-m", "x"))
    report, texts = read()
    assert set(left(report)) == set(odd)
    assert left(report)["readme.MD"] == "its name differs from README.md's only in case"
    assert "README.md" in texts


def test_a_project_with_no_commit_has_no_source(d, root) -> None:
    git(root, "update-ref", "-d", "HEAD")
    error = err(as_(d, "notes", "storage.source", scope="work/fx"), "NO_COMMIT")
    assert "work/fx" in error.hint


def test_a_project_of_more_than_can_be_looked_through_is_refused(d, root, monkeypatch) -> None:
    asked = {"scope": "work/fx"}
    with monkeypatch.context() as few:
        few.setattr(source, "FILES_MAX", 5)
        err(as_(d, "notes", "storage.source", **asked), "SOURCE_TOO_LARGE")
    commit(root, **{"a.sql": b"x" * 9_000, "b.sql": b"x" * 9_000})
    monkeypatch.setattr(source, "TOTAL_MAX", 17_000)  # of all, though each is small enough
    err(as_(d, "notes", "storage.source", **asked), "SOURCE_TOO_LARGE")


def test_a_repository_that_git_can_not_read_gives_no_part_of_its_source(d, root) -> None:
    tree = git(root, "rev-parse", "HEAD^{tree}")
    kept = root / ".git/objects" / tree[:2] / tree[2:]
    kept.chmod(0o600)
    kept.unlink()
    error = err(as_(d, "notes", "storage.source", scope="work/fx"), "GIT_FAILED")
    assert "fsck" in error.hint


def test_reading_it_runs_nothing_of_the_projects_own_config(d, root, tmp_path) -> None:
    marker = tmp_path / "ran"
    git(root, "config", "filter.x.clean", f"touch '{marker.as_posix()}' #")
    (root / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    err(as_(d, "notes", "storage.source", scope="work/fx"), "GIT_CONFIG_RUNS_COMMAND")
    assert not marker.exists()


def test_reading_it_enters_no_submodule(read, root, tmp_path) -> None:
    """A submodule stays behind, so whatever its own config names is nothing to ask about."""
    marker = tmp_path / "ran"
    own = root / "vendor/kit"
    own.mkdir(parents=True)
    git(own, "init", "-q")
    commit(own, **{"a.txt": b"a\n", ".gitattributes": b"* filter=x\n"})
    commit(root)
    for key in ("filter.x.clean", "core.fsmonitor"):
        git(own, "config", key, f"touch '{marker.as_posix()}' #")
    (own / "a.txt").write_bytes(b"b\n")
    report, _ = read()
    assert left(report) == {"vendor/kit": "another repository (a submodule)"}
    assert report["uncommitted"] == 0 and not marker.exists()


def test_only_a_module_reads_it(d, root) -> None:
    err(d.dispatch("storage.source", scope="work/fx"), "CHILD_ONLY")
    err(as_(d, "notes", "storage.source", scope="notes"), "SCOPE_NOT_FOUND")


# -- making one of given files ------------------------------------------------------------------


GIVEN = {
    "pyproject.toml": '[project]\nname = "fx"\nversion = "0.1.0"\n',
    ".gitignore": "outputs/*\n",
    "src/fx/a[1].py": "x = 1\r\n",
    "docs/ü.md": "\ufeffé\n",
}


def test_a_project_is_made_of_the_files_given_and_no_other(d, files, root) -> None:
    done = ok(d.dispatch("storage.create", scope="copies/fx", kind="project", value=GIVEN))
    copy = files / "copies/fx"
    held = {
        p.relative_to(copy).as_posix(): p.read_bytes().decode("utf-8")
        for p in copy.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(copy).parts
    }
    assert {name: held.get(name) for name in GIVEN} == GIVEN
    # beside them only what toft writes for this machine, which git never keeps
    assert set(held) - set(GIVEN) <= {".vscode/tasks.json"}
    assert committed(copy) == sorted(GIVEN)
    assert done["first_commit"] == git(copy, "rev-parse", "HEAD")


def test_only_the_files_given_are_committed(d, files, root) -> None:
    """VS Code's buttons are this machine's own when the source ignores them, and stay out of the
    commit though a file's name reads as a pattern that they match; else they are the source's."""
    buttons, ignored = ".vscode/tasks.json", {".gitignore": ".vscode/tasks.json\n"}
    given = {**GIVEN, **ignored, ".vscode/[t]asks.json": "{}\n"}
    ok(d.dispatch("storage.create", scope="copies/fx", kind="project", value=given))
    assert (files / "copies/fx" / buttons).is_file()
    assert committed(files / "copies/fx") == sorted(given)
    given = {**GIVEN, buttons: "{}\n"}
    ok(d.dispatch("storage.create", scope="copies/of-it", kind="project", value=given))
    assert committed(files / "copies/of-it") == sorted(given)


def test_the_buttons_that_the_source_s_git_keeps_call_the_copy(d, files, root) -> None:
    """A project that is older than their own line in `.gitignore`. They would call the source, or
    in another level one of the same name."""
    task = {"label": "toft: lint", "command": "toft", "args": ["storage", "lint", "work/fx"]}
    given = {**GIVEN, ".vscode/tasks.json": json.dumps({"tasks": [task, {"label": "mine"}]})}
    ok(d.dispatch("storage.create", scope="copies/fx", kind="project", value=given))
    task["args"] = ["--tenant", "acme", "storage", "lint", "copies/fx"]
    held = json.loads((files / "copies/fx/.vscode/tasks.json").read_text("utf-8"))
    assert held == {"tasks": [task, {"label": "mine"}]}
    assert committed(files / "copies/fx") == sorted(given)


def test_a_copy_says_how_to_fill_its_context_package_when_git_ignores_it(d, files, root) -> None:
    """Its AGENTS.md, a copy too, sends agents there; the source's own is no file of git."""
    ok(d.dispatch("storage.create", scope="copies/fx", kind="project", value=GIVEN))
    assert not (files / "copies/fx/.toft").exists()
    given = {**GIVEN, ".gitignore": ".toft/\n"}
    ok(d.dispatch("storage.create", scope="copies/of-it", kind="project", value=given))
    said = (files / "copies/of-it/.toft/docs/README.md").read_text("utf-8")
    assert "toft storage context copies/of-it" in said
    assert committed(files / "copies/of-it") == sorted(given)


def committed(root: Path) -> list[str]:
    return sorted(name for name in git(root, "ls-files", "-z").split("\0") if name)


def test_it_has_one_commit_of_tofts_own(d, files, root, monkeypatch, tmp_path) -> None:
    """Nothing of the owner's git config, their name above all, gets into it."""
    config = tmp_path / "gitconfig"
    config.write_text("[user]\nname = Ann Lee\nemail = ann@acme.example\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Ann Lee")
    ok(d.dispatch("storage.create", scope="copies/fx", kind="project", value=GIVEN))
    copy = files / "copies/fx"
    log = git(copy, "log", "--all", "--format=%an <%ae> %cn <%ce> %s").splitlines()
    assert log == ["toft <toft@localhost> toft <toft@localhost> First commit"]
    assert git(copy, "status", "--porcelain") == ""


def test_the_copy_gets_a_debug_port_of_its_own(d, files, root) -> None:
    launch = (root / ".vscode/launch.json").read_text("utf-8")
    port = projects.known_debug_port(d.tenant, _row(d, "work/fx"))
    assert f'"port": {port}' in launch
    given = {**GIVEN, ".vscode/launch.json": launch}
    ok(d.dispatch("storage.create", scope="copies/fx", kind="project", value=given))
    own = projects.known_debug_port(d.tenant, _row(d, "copies/fx"))
    copied = (files / "copies/fx/.vscode/launch.json").read_text("utf-8")
    assert own != port and copied == launch.replace(f'"port": {port}', f'"port": {own}')


def _row(d: Dispatcher, name: str) -> Any:
    from toft.storage.catalog import StorageCatalog

    with StorageCatalog.for_tenant(d.tenant) as cat:
        return cat.scope(name)


def test_what_it_is_made_of_is_in_no_history(home, monkeypatch) -> None:
    monkeypatch.setattr(projects, "find_uv", lambda: "uv")
    from toft.testing import inline_session

    with inline_session("acme") as s:
        ok(s.dispatch("storage.create", scope="fx", kind="project", value={"a.py": "zQ7 = 1"}))
    assert b"zQ7" not in (home / "tenants/acme/catalogs/runs.sqlite").read_bytes()


@pytest.mark.parametrize(
    "value",
    [
        {},
        "text",
        {"a.py": b"x"},
        {1: "x"},
        {"../a.py": "x"},
        {"/a.py": "x"},
        {".git/config": "x"},
        {"a/.GIT/hooks/pre-commit": "x"},
        {"a.py": "x", "A.py": "y"},
        {"a": "x", "a/b": "y"},
        {"a.py": "\ud800"},
    ],
)
def test_files_that_can_not_be_a_project_make_none(d, files, root, value) -> None:
    result = d.dispatch("storage.create", scope="copies/fx", kind="project", value=value)
    assert not result.ok and result.errors[0].hint, result
    assert result.errors[0].code in ("INVALID_PARAMS", "PATH_OUTSIDE_SCOPE")
    assert not (files / "copies").exists()
    err(d.dispatch("storage.show", scope="copies/fx"), "SCOPE_NOT_FOUND")


def test_a_folder_that_holds_something_is_no_place_for_them(d, files, root) -> None:
    (files / "copies/fx").mkdir(parents=True)
    (files / "copies/fx/mine.txt").write_text("x", encoding="utf-8")
    result = d.dispatch("storage.create", scope="copies/fx", kind="project", value=GIVEN)
    err(result, "PROJECT_FOLDER_NOT_EMPTY")
    assert [p.name for p in (files / "copies/fx").iterdir()] == ["mine.txt"]


def test_only_a_project_is_made_of_files(d) -> None:
    err(d.dispatch("storage.create", scope="x", kind="folder", value=GIVEN), "INVALID_PARAMS")


def test_very_many_files_fit_in_one_commit(d, files, root) -> None:
    given = {f"src/{'long' * 15}/{n:04}.py": "" for n in range(480)}  # over one command line
    ok(d.dispatch("storage.create", scope="copies/fx", kind="project", value=given))
    assert len(git(files / "copies/fx", "ls-files").splitlines()) == 480


def test_a_dry_run_of_a_project_made_of_files_makes_none(d, files):
    asked = {"scope": "copies/fx", "kind": "project", "dry_run": True}
    ok(d.dispatch("storage.create", value=GIVEN, **asked))
    assert not (files / "copies").exists()
    err(d.dispatch("storage.create", value={"../a": "x"}, **asked), "PATH_OUTSIDE_SCOPE")
    (files / "copies/fx").mkdir(parents=True)
    (files / "copies/fx/a.txt").write_text("x", encoding="utf-8")
    err(d.dispatch("storage.create", value=GIVEN, **asked), "PROJECT_FOLDER_NOT_EMPTY")
