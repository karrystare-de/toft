"""What toft knows of a kit without its script: `[tool.kit]`, read once when the plugin loads."""

from __future__ import annotations

import pytest

from toft.core.shell import word
from toft_toolkit.kits import Marks, kits_of

from .toolkit_helpers import make_kit


def test_a_kit_is_what_its_file_says(tmp_path):
    make_kit(
        tmp_path,
        "qrcode",
        dependencies=["segno>=1.6,<2"],
        interface='writes = true\nplatform = "qrcode"\nsettings = { size = "module_size" }',
    )
    (kit,) = kits_of(tmp_path)

    assert (kit.name, kit.kind, kit.title) == ("qrcode", "utility", "Qrcode")
    assert kit.script == tmp_path / "toolkit" / "utils" / "qrcode" / "qrcode.py"
    assert kit.marks == Marks(True, "qrcode", {"size": "module_size"}) and kit.ready
    assert (kit.runs_in, kit.feature) == ("runtime", "toolkit[qrcode]")
    assert kit.shown == "toolkit/utils/qrcode/qrcode.py"  # as a message says it
    folder = (tmp_path / "toolkit/utils/qrcode").as_posix()
    assert kit.standalone == f"uv run --project {word(folder)} {word(folder + '/qrcode.py')}"


@pytest.mark.parametrize(
    ("dependencies", "runs_in"),
    [
        ([], "main"),
        (["requests>=2.31,<3", "defusedxml>=0.7,<0.8"], "main"),
        (["DuckDB>=1.1,<3"], "main"),
        (["cryptography>=43,<52", "segno>=1.6,<2"], "runtime"),
        (["requests[socks]>=2.31,<3"], "runtime"),  # main has requests alone
        (["pywin32>=306,<400; sys_platform == 'win32'"], "runtime"),
        (["requests-ntlm>=1.2,<2"], "runtime"),  # not `requests` with something after it
        (["not a requirement ]"], "runtime"),
        ([""], "runtime"),
    ],
)
def test_where_a_kit_runs_is_worked_out_from_what_it_needs(tmp_path, dependencies, runs_in):
    make_kit(tmp_path, "one", dependencies=dependencies)
    (kit,) = kits_of(tmp_path)
    assert kit.runs_in == runs_in


def test_a_kit_with_no_interface_is_listed_and_not_ready(tmp_path):
    make_kit(tmp_path, "old", interface=None)
    (kit,) = kits_of(tmp_path)
    assert kit.marks is None and not kit.ready and kit.problem is None


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("[project\n", "can't be read (TOMLDecodeError)"),
        ("[tool.kit]\n", "has no [project] table"),
        ('[project]\nname="k"\nversion="1"\n', "has no [tool.kit] table"),
        ('[project]\nname="k"\nversion="1"\ndependencies="x"\n[tool.kit]\n', "`dependencies`"),
        ('[project]\nname="k"\nversion="1"\n[tool.kit]\ninterface = 1\n', "no table"),
        ('[project]\nname="k"\nversion="1"\n[tool.kit.interface]\nwrite = true\n', "`write`"),
        ('[project]\nname="k"\nversion="1"\n[tool.kit.interface]\nwrites = 1\n', "`writes`"),
        ('[project]\nname="k"\nversion="1"\n[tool.kit.interface]\nplatform = "A b"\n', "platform"),
        ('[project]\nname="k"\nversion="1"\n[tool.kit.interface]\nsettings = {a = 1}\n', "pairs"),
    ],
)
def test_a_broken_file_breaks_only_its_own_kit(tmp_path, text, said):
    make_kit(tmp_path, "bad", text=text)
    make_kit(tmp_path, "good")
    kits = kits_of(tmp_path)

    assert list(kits.by_name) == ["bad", "good"] and kits.by_name["good"].ready
    bad = kits.by_name["bad"]
    assert not bad.ready and bad.problem.code == "BAD_PROCESSOR"
    assert said in bad.problem.message and "toolkit/utils/bad/pyproject.toml" in bad.problem.message
    assert "git checkout -- toolkit/utils/bad/pyproject.toml" in bad.problem.hint
    assert kits.problems() == (bad.problem,)


def test_a_folder_that_can_name_no_operation_is_left_out_and_said(tmp_path):
    """One that shared a name with the toolkit's own operation, or with another kit, would
    stop the whole plugin from registering."""
    make_kit(tmp_path, "list")
    make_kit(tmp_path, "9lives")
    make_kit(tmp_path, "Upper")
    make_kit(tmp_path, "twice", where="tools")
    make_kit(tmp_path, "twice", where="utils")
    kits = kits_of(tmp_path)

    assert list(kits.by_name) == ["twice"] and kits.by_name["twice"].kind == "tool"
    said = [(p.code, p.message.split(" ")[0]) for p in kits.left_out]
    assert sorted(said) == [
        ("KIT_LEFT_OUT", "toolkit/utils/9lives"),
        ("KIT_LEFT_OUT", "toolkit/utils/Upper"),
        ("KIT_LEFT_OUT", "toolkit/utils/list"),
        ("KIT_LEFT_OUT", "toolkit/utils/twice"),
    ]


def test_no_checkout_has_no_kits():
    assert list(kits_of(None)) == []
