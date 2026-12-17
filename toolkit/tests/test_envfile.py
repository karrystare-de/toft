"""toft_kit.envfile: the one reader of a kit's .env, shared by `kit show`, `kit bundle`,
`kit verify`, the README generator and the kit contract."""

from __future__ import annotations

import pytest

from toft_kit.envfile import EnvEntry, is_placeholder, parse_env, read_env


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
        ("KEY=  # default 5432", ""),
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
    env = parse_env('A=\nB=<b>\nC="<c>"\nD=  # default 1\nE=scott\nF="tiger"\n')
    assert env.filled == ["E", "F"]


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
