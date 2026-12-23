"""A kit in a job whose kernel was killed: the next session moves what the kit wrote into place,
and the kit is not run again (`toft.testing.killed_mid_job`)."""

from __future__ import annotations

from toft.testing import finish_left_jobs, killed_mid_job

from .toolkit_helpers import folder, left_nothing, make_kit, put, tree

HALVES = """
@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True})
    out: Path = field(metadata={"file": "output_dir"})


def process(config, params):
    text = params.file.read_text(encoding="utf-8")
    for number, half in enumerate((text[:2], text[2:]), start=1):
        (params.out / f"half_{number}.txt").write_text(half, encoding="utf-8")
    return {"files": 2}
"""


def test_the_next_session_moves_the_files_a_killed_kernels_kit_left(kits, start):
    make_kit(kits, "halves", HALVES, dependencies=["segno>=1.6,<2"], interface="writes = true")
    s = start()
    source = put(s, "a.txt", "abcd")
    asked = {"scope": "raw", "name": "a.txt", "to_scope": "work", "to_dir": "d"}
    run_id = killed_mid_job(s, "toolkit.halves", **asked)
    assert tree(folder(s, "work")) == {}
    source.unlink()  # the kit could not run again

    (done,) = finish_left_jobs(s)
    assert (done["run_id"], done["status"]) == (run_id, "success")
    assert [(f["to_dir"], f["to_name"], f["action"]) for f in done["files"]] == [
        ("d", "half_1.txt", "written"),
        ("d", "half_2.txt", "written"),
    ]
    assert tree(folder(s, "work")) == {"d/half_1.txt": "ab", "d/half_2.txt": "cd"}
    left_nothing(s)
