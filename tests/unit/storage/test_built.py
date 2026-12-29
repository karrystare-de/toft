"""No sdist and no wheel with a `.env` in it stays in `dist/`, whatever backend put it there: a
build that made one fails, and names the files. Of an older one the doctor says so, by its name."""

# the fixtures of the tests beside it, and tests that take them
# ruff: noqa: F401, F811

from __future__ import annotations

import io
import random
import tarfile
import zipfile
from pathlib import Path

import pytest

from toft.storage import built

from .conftest import err, ok
from .test_project_lifecycle import d, fake, home, project, syncs

SECRET = "hunter2-in-a-dotenv"
SDIST, WHEEL = "p-0.1.0.tar.gz", "p-0.1.0-py3-none-any.whl"
CLEAN = ("p/__init__.py", "p/.env.example", "p/envelope.env.py")


def archive(at: Path, *names: str) -> None:
    at.parent.mkdir(exist_ok=True)
    data = f"PASSWORD={SECRET}\n".encode()
    if at.name.endswith(".whl"):
        with zipfile.ZipFile(at, "w") as wheel:
            for name in names:
                wheel.writestr(name, data)
        return
    with tarfile.open(at, "w:gz") as sdist:
        for name in names:
            info = tarfile.TarInfo(f"p-0.1.0/{name}")
            info.size = len(data)
            sdist.addfile(info, io.BytesIO(data))


def builds(**files: tuple[str, ...]):
    """A build that makes an sdist and a wheel, or one of them, of these files."""

    def build(call) -> None:
        out = Path(call.argv[call.argv.index("--out-dir") + 1])
        for name, held in files.items():
            archive(out / {"sdist": SDIST, "wheel": WHEEL}[name], *held)

    return build


def in_dist(project: Path) -> set[str]:
    return {p.name for p in (project / "dist").iterdir()}


@pytest.mark.parametrize(
    ("files", "stays"),
    [
        ({"sdist": (*CLEAN, ".env"), "wheel": CLEAN}, {WHEEL}),
        ({"sdist": CLEAN, "wheel": (*CLEAN, "p/.env.prod")}, {SDIST}),
        ({"sdist": ("src/p/.ENV",), "wheel": ("p/.env",)}, set()),
    ],
)
def test_what_holds_an_env_file_is_not_kept(d, project, fake, syncs, files, stays):
    archive(project / "dist/p-0.0.9.tar.gz", ".env")  # of an earlier build: it is not its work
    fake.does["build"] = builds(**files)
    result = d.dispatch("storage.build", scope="p")
    e = err(result, "ENV_FILE_IN_BUILD")
    assert in_dist(project) == {"p-0.0.9.tar.gz", *stays}
    for name in {SDIST, WHEEL} - stays:
        assert name in e.message
    for held in files.values():
        assert all((f"{name}" in e.message) is (name not in CLEAN) for name in held)
    assert "p-0.0.9" not in e.message and "toft storage project_update p" in e.hint
    assert "global-exclude .env*" in e.hint
    assert SECRET not in str(result.to_dict())


def test_a_build_with_nothing_of_that_kind_is_kept(d, project, fake, syncs):
    fake.does["build"] = builds(sdist=CLEAN, wheel=CLEAN)
    report = ok(d.dispatch("storage.build", scope="p"))
    assert report["built"] == [f"dist/{WHEEL}", f"dist/{SDIST}"]


def test_an_sdist_whose_wheel_failed_is_looked_at_too(d, project, fake, syncs):
    fake.does["build"] = builds(sdist=(".env",))
    fake.exits["build"] = 1
    err(d.dispatch("storage.build", scope="p"), "ENV_FILE_IN_BUILD")
    assert in_dist(project) == set()


def test_a_build_that_was_ended_leaves_none_either(d, project, fake, syncs):
    def ended(call) -> None:
        builds(sdist=(".env",), wheel=CLEAN)(call)
        raise KeyboardInterrupt

    fake.does["build"] = ended
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.build", scope="p")
    assert in_dist(project) == {WHEEL}


def test_one_that_cannot_be_deleted_is_named_as_there(d, project, fake, syncs, monkeypatch):
    from toft.core.scoped_paths import ScopedPath

    fake.does["build"] = builds(sdist=(".env",))
    real = ScopedPath.unlink

    def unlink(self, **given) -> None:
        if self.name == SDIST:
            raise PermissionError(13, "held open")
        real(self, **given)

    monkeypatch.setattr(ScopedPath, "unlink", unlink)
    e = err(d.dispatch("storage.build", scope="p"), "ENV_FILE_IN_BUILD")
    assert "could not be deleted" in e.message and "toft deleted" not in e.message


def test_the_doctor_names_an_older_file_that_holds_one(d, project, monkeypatch):
    archive(project / "dist" / SDIST, ".env")
    archive(project / "dist" / WHEEL, *CLEAN)
    (project / "dist/notes.zip").write_bytes(b"no archive")
    result = d.dispatch("storage.doctor")
    assert ok(result)["env_in_build"] == [{"scope": "p", "files": [f"dist/{SDIST}"]}]
    (told,) = [w for w in result.warnings if w.code == "ENV_FILE_IN_BUILD"]
    assert SDIST in told.message and ".env" in told.message and WHEEL not in told.message
    assert SECRET not in str(result.to_dict())
    # an sdist too large to be unpacked in a moment is passed over; a wheel says its names at once
    monkeypatch.setattr(built, "QUICK", 10)
    assert ok(d.dispatch("storage.doctor"))["env_in_build"] == []
    archive(project / "dist" / WHEEL, "p/.env")
    assert ok(d.dispatch("storage.doctor"))["env_in_build"][0]["files"] == [f"dist/{WHEEL}"]


@pytest.mark.parametrize("kind", ["gz", "bz2", "xz"])
def test_an_archive_that_is_damaged_inside_ends_no_doctor(d, project, kind):
    """It opens as one, and fails as it is read on: each kind has an error of its own for that."""
    whole = project / f"dist/p-0.0.1.tar.{kind}"
    whole.parent.mkdir(exist_ok=True)
    with tarfile.open(whole, f"w:{kind}") as sdist:
        for name in ("p-0.0.1/data.bin", "p-0.0.1/.env"):
            info = tarfile.TarInfo(name)
            info.size = 400_000
            sdist.addfile(info, io.BytesIO(random.Random(name).randbytes(info.size)))
    data = whole.read_bytes()
    cut = len(data) // 2
    whole.write_bytes(data[:cut] + bytes(255 - b for b in data[cut:]))
    assert ok(d.dispatch("storage.doctor"))["env_in_build"] == []
