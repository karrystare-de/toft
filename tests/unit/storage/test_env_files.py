"""A project's `.env` never gets into git by toft's advice: a new project's `.gitignore` leaves
it out, `storage.create` over a folder names the files to add and warns of each `.env` that git
would take, `storage.project_update` adds the lines, and `storage.doctor` names one that git has.
Each is told by its name alone: no file's text is in what an operation says."""

from __future__ import annotations

import shlex
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import projects

from .conftest import as_, err, ok, remove_git, stand_in

SECRET = "hunter2-in-a-dotenv"
LOCAL = {".toft/docs/README.md", ".vscode/tasks.json"}  # this machine's own: git keeps neither
EXAMPLES = ("!.env.example", "!.env.sample", "!.env.template")
LINES = (".env", ".env.*", *EXAMPLES)
PART = {"part": ".env ignore lines", "file": ".gitignore"}


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit(root: Path, *paths: str) -> None:
    git(root, "add", "-f", "--", *paths)
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")


def put(root: Path, rel: str, text: str = f"PASSWORD={SECRET}\n") -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(text.encode("utf-8"))


def staged(root: Path) -> set[str]:
    return set(git(root, "-c", "core.quotePath=false", "ls-files").splitlines())


@pytest.fixture
def home(made, create, uv) -> Path:
    def make() -> None:
        create("acme")
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            d.register(STORAGE)
            d.register(ARTIFACTS)
            ok(d.dispatch("storage.create", scope="p", kind="project"))

    return made.copy("acme-p-env", make)


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as opened:
        opened.register(STORAGE)
        opened.register(ARTIFACTS)
        opened.register(stand_in("notes", owns_scope=False))
        yield opened


@pytest.fixture
def files(home) -> Path:
    return home / "tenants/acme/files"


@pytest.fixture
def project(files) -> Path:
    return files / "p"


def cloned(files: Path, name: str = "fxrates", ignore: str | None = "*.log\n") -> Path:
    """A colleague's repository in the tenant's files, with what he keeps in git."""
    root = files / name
    root.mkdir(parents=True)
    git(root, "init", "-q")
    put(root, "README.md", "# fxrates\n")
    if ignore is not None:
        put(root, ".gitignore", ignore)
    commit(root, ".")
    return root


def ignore_lines(root: Path) -> list[str]:
    return (root / ".gitignore").read_text("utf-8").splitlines()


def older(root: Path, text: str = ".venv/\n") -> None:
    """The project as one made before the template had the lines."""
    put(root, ".gitignore", text)


def said(result) -> str:
    return str(result.to_dict())


# -- a new project -------------------------------------------------------------------------------


def test_a_new_projects_git_leaves_out_each_env_file_but_the_example(d, project):
    before = staged(project)
    for rel in (".env", ".env.local", "src/p/.env", "config/.env.prod"):
        put(project, rel)
    harmless = {".env.example", "config/.env.sample", ".env.template"}
    for rel in harmless:
        put(project, rel, "PASSWORD=\n")
    git(project, "add", ".")
    assert staged(project) - before == harmless


# -- a folder that is there already --------------------------------------------------------------


def to_paste(note: str, name: str) -> list[str]:
    """The files of the command that `note` gives, as a shell takes it."""
    start = f"toft storage git {name} "
    words = shlex.split(note[note.index(start) + len(start) :].split(" , then")[0])
    assert words[0] == "add"
    return words[1:]


def test_a_repository_taken_over_is_told_to_add_toft_s_files_alone(d, files):
    root = cloned(files)
    for rel in (".env", "src/x/.env", "config/.env.prod", "my data/.env", "notes of mine.txt"):
        put(root, rel)
    before = staged(root)
    result = d.dispatch("storage.create", scope="fxrates", kind="project")
    report = ok(result)
    note = report["note"]
    assert "add ." not in note
    git(root, "add", *to_paste(note, "fxrates"))  # what is pasted works
    assert staged(root) - before == set(report["files"]) - LOCAL
    assert SECRET not in said(result)


def test_a_file_the_repository_ignores_is_not_in_the_command(d, files):
    root = cloned(files, ignore=".vscode/\n.env\n.env.*\n")
    report = ok(d.dispatch("storage.create", scope="fxrates", kind="project"))
    named = to_paste(report["note"], "fxrates")
    assert ".vscode/settings.json" in report["files"]
    assert "pyproject.toml" in named and not [n for n in named if n.startswith(".vscode/")]
    git(root, "add", *named)


def test_a_repository_that_holds_every_file_already_has_nothing_to_add(d, files):
    root = cloned(files)
    first = ok(d.dispatch("storage.create", scope="fxrates", kind="project"))
    commit(root, *first["files"])
    ok(d.dispatch("storage.trash", scope="fxrates"))
    again = cloned(files)
    for rel in first["files"]:
        put(again, rel, "x = 1\n")
    note = ok(d.dispatch("storage.create", scope="fxrates", kind="project"))["note"]
    assert " add " not in note and "no commit" in note


def open_ones(result) -> list:
    return [w for w in result.warnings if w.code == "ENV_FILE_OPEN"]


def test_an_env_file_that_git_would_take_is_a_warning_with_the_lines_to_add(d, files):
    root = cloned(files)
    for rel in (".env", "src/x/.env", "config/.env.prod", "my data/.env"):
        put(root, rel)
    put(root, ".env.example", "PASSWORD=\n")
    result = d.dispatch("storage.create", scope="fxrates", kind="project")
    ok(result)
    (told,) = open_ones(result)
    for rel in (".env", "src/x/.env", "config/.env.prod", "my data/.env"):
        assert rel in told.message
    assert "example" not in told.message
    assert all(line in told.hint for line in LINES)
    assert "toft storage project_update fxrates" in told.hint
    assert SECRET not in said(result)
    ok(d.dispatch("storage.project_update", scope="fxrates"))  # what the hint says ends it
    git(root, "add", ".")
    assert not {f for f in staged(root) if ".env" in f} - {".env.example"}


def test_an_env_file_in_a_folder_without_a_repository_is_told_too(d, files):
    root = files / "loose"
    put(root, ".gitignore", "*.log\n")
    put(root, ".env")
    result = d.dispatch("storage.create", scope="loose", kind="project")
    assert ok(result)["first_commit"]
    assert ".env" not in staged(root)  # the first commit is of toft's own files
    (told,) = open_ones(result)
    assert ".env" in told.message


@pytest.mark.parametrize("ignore", [".env\n", "*.env\n", "/.env\n", "**/.env\n", ".env*\n"])
def test_an_env_file_that_git_ignores_is_no_warning(d, files, ignore):
    root = cloned(files, ignore=ignore)
    put(root, ".env")
    result = d.dispatch("storage.create", scope="fxrates", kind="project")
    assert ok(result) and not open_ones(result)


def test_many_env_files_are_counted(d, files):
    root = cloned(files)
    for n in range(30):
        put(root, f"d{n:02}/.env")
    (told,) = open_ones(d.dispatch("storage.create", scope="fxrates", kind="project"))
    assert "d00/.env" in told.message and "d29/.env" not in told.message
    assert "25 more" in told.message


# -- project_update ------------------------------------------------------------------------------


def test_an_older_project_gets_the_lines_once(d, project):
    older(project)
    report = ok(d.dispatch("storage.project_update", scope="p", dry_run=True))
    assert report["added"] == [PART] and ignore_lines(project) == [".venv/"]
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == [PART]
    lines = ignore_lines(project)
    assert lines[1:] == [*LINES, "", ".venv/"] and lines[0].startswith("# ")
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == []


def test_a_gitignore_that_is_not_there_is_made(d, project):
    (project / ".gitignore").unlink()
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == [PART]
    put(project, ".env")
    assert ".env" not in git(project, "status", "--porcelain", "-uall")


@pytest.mark.parametrize(
    ("text", "added"),
    [
        (".env*\n!.env.example\n", ()),
        ("*.env\n", (".env.*", *EXAMPLES)),
        ("/.env\n", (".env.*", *EXAMPLES)),
        (".env.*\n", (".env",)),
        ("# .env\n", LINES),
        (".env\n!.env\n", (".env.*", *EXAMPLES)),  # somebody wants git to have it
        (".env\n.env.*\n!.env.*\n", ()),  # and the others: then no example needs a line either
        ("!.env.example\n", (".env", ".env.*", *EXAMPLES[1:])),
    ],
)
def test_a_line_that_covers_it_another_way_is_enough(d, project, text, added):
    older(project, text)
    ok(d.dispatch("storage.project_update", scope="p"))
    lines = ignore_lines(project)
    own = text.splitlines()
    assert lines[len(lines) - len(own) :] == own  # below toft's, so what they say last stands
    assert tuple(ln for ln in lines[: len(lines) - len(own)] if ln in LINES) == added
    for _ in range(2):
        put(project, ".env")  # one there asks for no line that is there and undone
        assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == []
        assert ignore_lines(project) == lines


def test_a_nested_env_file_that_the_line_misses_gets_a_line(d, project):
    older(project, "/.env\n/.env.*\n")
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == []
    put(project, "src/p/.env")
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == [PART]
    assert "src/p/.env" not in git(project, "status", "--porcelain", "-uall")


def test_git_is_asked_and_not_the_text_alone(d, project):
    older(project, ".venv/\n")
    put(project, ".git/info/exclude", ".env\n.env.*\n")
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == []


def test_what_only_this_computers_git_leaves_out_is_not_enough(d, project, monkeypatch, tmp_path):
    """The person's own list for every repository: a clone on another computer lacks it."""
    put(tmp_path, "user/.gitconfig", f"[core]\n\texcludesFile = {(tmp_path / 'all').as_posix()}\n")
    put(tmp_path, "all", ".env\n.env.*\n")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "user"))
    older(project, ".venv/\n")
    put(project, ".env")
    assert ".env" not in git(project, "status", "--porcelain", "-uall")  # git does read that list
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == [PART]


def test_the_lines_ends_and_a_last_line_without_one_stay(d, project):
    older(project, ".venv/\r\n*.log")
    ok(d.dispatch("storage.project_update", scope="p"))
    data = (project / ".gitignore").read_bytes()
    assert data.endswith(b"\r\n.venv/\r\n*.log") and data.count(b"\n") == data.count(b"\r\n")


@pytest.mark.parametrize(
    ("text", "before", "after"),
    [
        ("# Rates, 2024\n# by Ann\n\n*.log\n", "# Rates, 2024\n# by Ann\n\n", "\n*.log\n"),
        ("# logs\n*.log\n", "", "\n# logs\n*.log\n"),  # of the line below it, not of the file
        ("\ufeff*.log\n", "\ufeff", "\n*.log\n"),
        ("\ufeff# Rates\n\n*.log\n", "\ufeff# Rates\n\n", "\n*.log\n"),
        ("\n*.log\n", "", "\n*.log\n"),
        ("", "", ""),
    ],
)
def test_the_lines_go_before_the_owners_and_after_what_heads_the_file(
    d, project, text, before, after
):
    older(project, text)
    ok(d.dispatch("storage.project_update", scope="p"))
    now = (project / ".gitignore").read_bytes().decode("utf-8")
    assert now.startswith(before + "# settings and secrets") and now.endswith(
        "\n".join(LINES[-1:]) + "\n" + after
    )
    put(project, ".env")
    assert ".env" not in git(project, "status", "--porcelain", "-uall")


def test_the_lines_of_the_editor_and_of_env_files_are_both_added(d, project):
    older(project, ".venv/\n")
    (project / ".vscode/tasks.json").unlink()
    ok(d.dispatch("storage.project_update", scope="p"))
    lines = ignore_lines(project)
    assert ".vscode/tasks.json" in lines and set(LINES) <= set(lines)
    put(project, ".env")
    left = git(project, "status", "--porcelain", "-uall")
    assert ".vscode/tasks.json" not in left and ".env" not in left


def test_what_the_owner_lets_in_stands_after_an_update(d, project):
    older(project, ".env\n!.env.test\n")
    names = (".env.test", ".env.sample", ".env.template", ".env.example")
    for rel in (*names, ".env", ".env.local"):
        put(project, rel)
    before = git(project, "status", "--porcelain", "-uall")
    result = d.dispatch("storage.project_update", scope="p")
    assert ok(result)["added"] == [PART]
    after = git(project, "status", "--porcelain", "-uall")
    assert all(f"?? {rel}" in before and f"?? {rel}" in after for rel in names)
    assert "?? .env\n" not in after + "\n" and ".env.local" not in after
    (told,) = open_ones(result)  # said, as it holds what it holds; the examples are not
    assert ".env.test" in told.message and "sample" not in told.message


@pytest.mark.parametrize(
    ("rule", "rel"),
    [
        (".gitignore", ".env"),
        ("svc/a/.gitignore", "svc/a/.env"),
        ("my data/.gitignore", "my data/.env"),
    ],
)
def test_an_env_file_that_a_rule_lets_in_is_said_by_name_and_left(d, files, rule, rel):
    """By create, by the update and by the doctor: none of them says that an update ends it."""
    root = cloned(files, ignore=".env\n" if rule != ".gitignore" else ".env\n!.env\n")
    if rule != ".gitignore":
        put(root, rule, "!.env\n")
    put(root, rel)
    results = [d.dispatch("storage.create", scope="fxrates", kind="project")]
    results += [d.dispatch("storage.project_update", scope="fxrates") for _ in range(2)]
    results += [d.dispatch("storage.doctor")]
    for result in results:
        assert ok(result)
        (told,) = open_ones(result)
        assert rel in told.message and "rule" in told.message
        assert "project_update" not in told.hint and SECRET not in said(result)
    assert results[-1].report["env_open"] == [{"scope": "fxrates", "files": [rel]}]
    start = "toft storage git fxrates -- "
    words = shlex.split(told.hint[told.hint.index(start) + len(start) :].split(" says")[0])
    assert git(root, *words).startswith(f"{rule}:")  # what is pasted names the rule


def test_the_doctor_names_an_env_file_that_git_would_take(d, project):
    older(project)
    put(project, "config/.env.prod")
    result = d.dispatch("storage.doctor")
    assert ok(result)["env_open"] == [{"scope": "p", "files": ["config/.env.prod"]}]
    (told,) = open_ones(result)
    assert "config/.env.prod" in told.message and "project_update p" in told.hint
    assert ok(d.dispatch("storage.project_update", scope="p", dry_run=True))
    assert not open_ones(d.dispatch("storage.project_update", scope="p"))
    assert ok(d.dispatch("storage.doctor"))["env_open"] == []


def test_an_update_names_an_env_file_that_git_has_already(d, project):
    """No line of `.gitignore` takes it out."""
    older(project)
    put(project, ".env")
    commit(project, ".env")
    result = d.dispatch("storage.project_update", scope="p")
    assert ok(result) and [w.code for w in result.warnings] == ["ENV_FILE_IN_GIT"]


# -- while git is told to take files ---------------------------------------------------------------


def held_ones(result) -> list:
    return [w for w in result.warnings if w.code == "ENV_FILE_IN_GIT"]


@pytest.mark.parametrize("command", ["add", "stage"])
def test_git_that_was_given_an_env_file_says_so_and_how_to_take_it_out(d, project, command):
    older(project)
    put(project, ".env")
    result = d.dispatch("storage.git", scope="p", args=(command, "."))
    assert ok(result)["exit_code"] == 0  # a warning, never a refusal
    (told,) = held_ones(result)
    assert ".env" in told.message and SECRET not in said(result)
    (told,) = held_ones(d.dispatch("storage.project_status", scope="p"))
    start = "toft storage git p -- "
    words = shlex.split(told.hint[told.hint.index(start) + len(start) :].split(" , then")[0])
    assert not held_ones(d.dispatch("storage.git", scope="p", args=tuple(words)))
    assert ".env" not in staged(project) and (project / ".env").is_file()
    assert not held_ones(d.dispatch("storage.project_status", scope="p"))
    # nor of a command that puts nothing in, or of a project that git has no such file of
    assert not held_ones(d.dispatch("storage.git", scope="p", args=("add", ".gitignore")))


def test_git_that_committed_an_env_file_says_so(d, project, monkeypatch):
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.invalid")
    put(project, ".env")
    git(project, "add", "-f", ".env")
    git(project, "config", "user.name", "t")
    git(project, "config", "user.email", "t@example.invalid")
    result = d.dispatch("storage.git", scope="p", args=("commit", "-q", "-m", "x"))
    assert ok(result) and held_ones(result)
    assert not held_ones(d.dispatch("storage.git", scope="p", args=("status", "--short")))


@pytest.mark.parametrize("operation", ["storage.git", "storage.project_update"])
def test_a_project_whose_folder_is_gone_is_said_to_be(d, project, operation, tmp_path):
    project.rename(tmp_path / "elsewhere")
    given = {"args": ("status",)} if operation == "storage.git" else {}
    e = err(d.dispatch(operation, scope="p", **given), "SCOPE_FOLDER_MISSING")
    assert "bug" not in e.hint and "restore pyproject" not in e.hint


def test_a_gitignore_that_git_cannot_read_is_left_to_the_owner(d, project):
    """What Windows PowerShell 5 writes with `>`: git reads no line of it."""
    (project / ".gitignore").write_bytes(".env\r\n".encode("utf-16"))
    result = d.dispatch("storage.project_update", scope="p")
    report = ok(result)
    assert report["by_hand"] == [PART] and report["added"] == []
    (told,) = result.warnings
    assert "UTF-8" in told.hint and all(line in told.hint for line in LINES)


def test_without_git_the_text_says_it(d, project, monkeypatch):
    monkeypatch.setattr(projects, "find_git", lambda: None)
    older(project, "*.env\n.env.*\n")
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == []
    older(project)
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == [PART]


# -- the doctor, and the list --------------------------------------------------------------------


def test_the_doctor_and_the_list_name_a_project_without_the_lines(d, project):
    assert ok(d.dispatch("storage.doctor"))["project_gaps"] == []
    older(project)
    result = d.dispatch("storage.doctor")
    assert ok(result)["project_gaps"] == [{"scope": "p", "parts": [PART["part"]]}]
    assert ok(d.read("storage.projects"))["projects"][0]["missing"] == [PART["part"]]


@pytest.mark.parametrize("how", ["committed", "staged"])
@pytest.mark.parametrize("rel", [".env", "config/.env.prod", "my data/.env", "src/.ENV"])
def test_the_doctor_names_an_env_file_that_git_has(d, project, how, rel):
    put(project, rel)
    if how == "committed":
        commit(project, rel)
    else:
        git(project, "add", "-f", rel)
    result = d.dispatch("storage.doctor")
    assert ok(result)["env_in_git"] == [{"scope": "p", "files": [rel]}]
    (told,) = [w for w in result.warnings if w.code == "ENV_FILE_IN_GIT"]
    assert rel in told.message and "change" in told.hint and SECRET not in said(result)
    start = "toft storage git p -- "
    words = shlex.split(told.hint[told.hint.index(start) + len(start) :].split(" , then")[0])
    git(project, *words)  # what is pasted takes it out, and the file stays
    assert rel not in staged(project) and (project / rel).is_file()
    assert ok(d.dispatch("storage.doctor"))["env_in_git"] == []


def test_an_example_that_git_has_is_no_finding(d, project):
    for rel in (".env.example", ".env.sample", ".env.template", "envelope.env.py", ".environment"):
        put(project, rel)
        commit(project, rel)
    assert ok(d.dispatch("storage.doctor"))["env_in_git"] == []


def test_a_create_over_a_repository_that_has_an_env_file_says_so(d, files):
    root = cloned(files)
    put(root, ".env")
    commit(root, ".env")
    result = d.dispatch("storage.create", scope="fxrates", kind="project")
    assert ok(result) and [w.code for w in result.warnings] == ["ENV_FILE_IN_GIT"]


def test_a_git_that_cannot_say_is_told_of_its_project_alone(d, files, project):
    ok(d.dispatch("storage.create", scope="q", kind="project"))
    put(files / "q", ".env")
    commit(files / "q", ".env")
    put(project, ".git/index", "no index")
    result = d.dispatch("storage.doctor")
    assert ok(result)["env_in_git"] == [{"scope": "q", "files": [".env"]}]
    (told,) = [w for w in result.warnings if w.code == "GIT_FAILED"]
    assert "p" in told.message and "toft storage git p -- status" in told.hint


def test_a_repository_above_the_project_says_nothing_of_it(d, files, project):
    """The person's dotfiles, say: `.git` of the project is damaged, and git would go on upwards."""
    remove_git(project)
    (project / ".git").mkdir()
    git(files, "init", "-q")
    put(project, ".env")
    result = d.dispatch("storage.doctor")
    assert ok(result)["env_open"] == [] and [w.code for w in result.warnings] == ["GIT_FAILED"]


# -- the other advice to add everything ----------------------------------------------------------


def test_a_project_without_a_commit_is_told_to_keep_its_env_file_out_first(d, files):
    root = files / "new"
    root.mkdir()
    git(root, "init", "-q")
    put(root, ".gitignore", "*.log\n")
    put(root, ".env")
    ok(d.dispatch("storage.create", scope="new", kind="project"))
    e = err(as_(d, "notes", "storage.source", scope="new"), "NO_COMMIT")
    assert ".env" in e.hint and "toft storage project_update new" in e.hint
    assert e.hint.index("project_update") < e.hint.index("git new add") and "add ." not in e.hint
    ok(d.dispatch("storage.project_update", scope="new"))
    e = err(as_(d, "notes", "storage.source", scope="new"), "NO_COMMIT")
    assert "project_update" not in e.hint and ".env" not in e.hint
    git(root, "add", "-f", ".env")
    e = err(as_(d, "notes", "storage.source", scope="new"), "NO_COMMIT")
    assert "rm --cached -- .env" in e.hint and e.hint.index("rm --") < e.hint.index("git new add")
