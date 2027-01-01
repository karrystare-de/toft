"""toft_kit.envfile: the one reader of a kit's .env, shared by `kit show`, `kit bundle`,
`kit verify`, the README generator and the kit contract."""

from __future__ import annotations

import pytest

from toft_kit.envfile import EnvEntry, is_placeholder, parse_env, read_env
from toft_kit.errors import InvalidInput


def test_entries_keep_the_comment_lines_above_them(tmp_path):
    path = tmp_path / ".env"
    text = "# Database user\n# (case-sensitive)\nDB_USER=<user>\n\nEMPTY=\n"
    path.write_text(text, encoding="utf-8")
    assert read_env(path).entries == (
        EnvEntry("DB_USER", "<user>", "Database user (case-sensitive)"),
        EnvEntry("EMPTY", "", ""),
    )


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("KEY=", ""),
        ("KEY=  # <port>", ""),
        ('KEY="<host>"', "<host>"),
        ("KEY='<host>'  # a comment", "<host>"),
        ("KEY=a#b", "a#b"),
        ("KEY=value  # comment", "value"),
        ("export KEY=value", "value"),
        ('KEY="a b" trailing', '"a b" trailing'),
    ],
)
def test_values_follow_the_scripts_rules(line, value):
    """The same rules as template/kit_common.py's reader, so a check sees what a run reads."""
    assert parse_env(line).entries == (EnvEntry("KEY", value, ""),)


def test_lines_that_are_not_key_value_are_reported_by_number():
    env = parse_env("A=\n# fine\n\nPASSWORD hunter2\n-=x\nB=\n")
    assert env.not_understood == (4, 5)
    assert [entry.key for entry in env.entries] == ["A", "B"]


def test_filled_lists_the_keys_with_real_values():
    env = parse_env('A=\nB=<b>\nC="<c>"\nD=\nE=scott\nF="tiger"\n')
    assert env.filled == ["E", "F"]


@pytest.mark.parametrize(
    "line",
    [
        "# KEY=hunter2", "#KEY=hunter2", "## export KEY = 'hunter2'", "# KEY=hunter2  # the old",
        "# KEY=<password>  # hunter2", "KEY=<password>  # hunter2", "KEY= # hunter2",
        "KEY='<password>' #hunter2", "KEY=# hunter2",
    ],
)  # fmt: skip
def test_a_value_in_a_comment_is_found_by_its_line(line):
    """That is where an old password stands. It is read as the same line without its `#`."""
    env = parse_env(f"# A sentence, which has no value.\nA=\n{line}\n")
    assert env.in_comments == (3,) and env.not_understood == () and env.filled == []


@pytest.mark.parametrize(
    "line",
    [
        "# The port, 5432 as a rule.", "# e.g. HOST=db.example.com", "# KEY=", "# KEY=<password>",
        "KEY=<password>  # <of the database>", "KEY=a#b", "#", "# ---- = ----",
    ],
)  # fmt: skip
def test_a_sentence_and_a_placeholder_in_a_comment_are_fine(line):
    assert parse_env(line).in_comments == ()


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-32", "cp1252"])
def test_one_that_is_not_utf_8_is_said_to_be_that(tmp_path, encoding):
    path = tmp_path / ".env"
    path.write_bytes("# Größe\nKEY=hunter2\n".encode(encoding))
    with pytest.raises(InvalidInput) as err:
        read_env(path)
    assert err.value.code == "ENV_NOT_UTF8" and "UTF-8" in err.value.hint
    assert "hunter2" not in f"{err.value} {err.value.hint}" and err.value.__cause__ is None


def test_a_byte_order_mark_is_not_part_of_the_first_key(tmp_path):
    path = tmp_path / ".env"
    path.write_text("KEY=\n", encoding="utf-8-sig")
    assert [entry.key for entry in read_env(path).entries] == ["KEY"]


@pytest.mark.parametrize(
    "value,ok",
    [
        ("", True),
        ("<user>", True),
        ("<a b>", True),
        ("scott", False),
        ("<a<b>", False),
        ("tiger>", False),
    ],
)
def test_is_placeholder(value, ok):
    assert is_placeholder(value) is ok
