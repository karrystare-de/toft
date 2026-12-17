"""toft.core.names: the rule a scope segment (and so a runtime's name) follows, and Windows'
rule for a file or folder name. Storage, the runtimes module and the planner validate names
with them, so there is one rule of each."""

from __future__ import annotations

import pytest

from toft.core import names
from toft.core.errors import ErrorCategory, HandlerError


@pytest.mark.parametrize("ok", ["dev", "erp-2", "a.b_c", "0", "x" * 100, "com10", "console"])
def test_a_segment_that_follows_the_rule_is_taken(ok):
    assert names.SEGMENT.fullmatch(ok)
    assert not names.is_reserved(ok)
    assert names.validate_segment(ok) == ok


def refused(segment: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        names.validate_segment(segment)
    assert e.value.code == "INVALID_NAME"
    assert e.value.category is ErrorCategory.INVALID_INPUT
    assert names.SEGMENT_RULE in e.value.hint  # the hint states the whole rule
    assert "ends in a dot" in e.value.hint or "end in a dot" in e.value.hint
    assert names.RESERVED_TEXT in e.value.hint
    assert e.value.hint == names.SEGMENT_HINT  # the rule, and nothing made from the segment
    return e.value


@pytest.mark.parametrize("bad", ["", "Dev", "-x", ".x", "a b", "a/b", "x" * 101, "ab\n"])
def test_a_segment_that_breaks_the_rule_is_refused(bad):
    assert not names.SEGMENT.fullmatch(bad)
    refused(bad)


DEVICES = ["con", "prn", "aux", "nul", "conin$", "conout$", "clock$"]
PORTS = [f"{p}{n}" for p in ("com", "lpt") for n in [*"0123456789", "¹", "²", "³"]]


@pytest.mark.parametrize("device", DEVICES + PORTS)
def test_every_windows_reserved_name_is_refused_in_any_case_and_with_any_extension(device):
    for reserved in (device, device.upper(), device.capitalize(), f"{device}.txt", f"{device}.a.b"):
        assert names.is_reserved(reserved)
        e = refused(reserved)
        if names.SEGMENT.fullmatch(reserved):
            assert "Windows reserved name" in e.message


def test_a_device_name_with_spaces_before_its_dot_is_reserved():
    assert names.is_reserved("con .txt")  # Windows drops the spaces


@pytest.mark.parametrize("fine", ["com10", "lpt", "com", "com¹0", "console", "clock", "nul_"])
def test_names_near_a_reserved_one_are_not_reserved(fine):
    assert not names.is_reserved(fine)


@pytest.mark.parametrize("dotted", ["a.", "data..", "v1.2."])
def test_a_segment_ending_in_a_dot_is_refused(dotted):
    assert names.SEGMENT.fullmatch(dotted)  # the pattern alone would take it
    e = refused(dotted)
    assert "dot" in e.message


@pytest.mark.parametrize("given", ["Hunter2!", "hunter2.", "CON.hunter2", "My hunter2"])
def test_the_refusal_never_echoes_the_segment_or_a_name_made_from_it(given):
    e = refused(given)
    assert "hunter2" not in (e.message + e.hint).lower()


def test_the_refusal_says_what_was_named_and_why():
    with pytest.raises(HandlerError) as e:
        names.validate_segment("CON", "runtime name")
    assert e.value.message == "runtime name is a Windows reserved name"
    assert refused("a.").message == "scope segment ends in a dot, which Windows drops"
    assert refused("A b").message == "scope segment breaks the name rule"


@pytest.mark.parametrize(
    ("text", "fixed"),
    [
        ("Dev", "dev"),
        ("a b", "a-b"),
        ("  My ERP ", "my-erp"),
        ("_x", "x"),
        ("con", "con-1"),
        ("con.txt", "con-1.txt"),  # not con.txt-1: Windows reads that as con too
        ("data.", "data"),
        ("con.", "con-1"),
        ("x" * 99 + ".y", "x" * 99),  # cut to 100, then the dot it ends in
    ],
)
def test_slug_suggests_a_segment_that_follows_the_rule(text, fixed):
    assert names.slug(text) == fixed
    assert names.validate_segment(fixed) == fixed


def test_slug_of_nothing_usable_is_empty():
    assert names.slug("///") == ""


def test_the_rule_text_is_the_pattern():
    assert names.SEGMENT.pattern == names.SEGMENT_RULE


# -- a file or folder name -----------------------------------------------------------------


@pytest.mark.parametrize("ok", ["orders", "Orders 2026", "b.csv", "x" * 255, "é" * 127, "com10"])
def test_a_file_or_folder_name_windows_takes_has_no_problem(ok):
    assert names.name_problem(ok) is None


@pytest.mark.parametrize(
    ("bad", "why"),
    [
        ("", "is empty"),
        (".", "is `.` or `..`"),
        ("..", "is `.` or `..`"),
        ("b.csv:stream", "holds a character no file name may hold"),
        ("b?.csv", "holds a character no file name may hold"),
        ("a\\b", "holds a character no file name may hold"),
        ("a/b", "holds a character no file name may hold"),
        ("nul\x00", "holds a character no file name may hold"),
        ("\udc80", "holds a character no file name may hold"),
        ("b.csv ", "ends in a dot or a space, which Windows drops"),
        ("b.", "ends in a dot or a space, which Windows drops"),
        ("NUL.txt", "is a Windows reserved name"),
        ("com¹", "is a Windows reserved name"),
        ("x" * 256, "is longer than 255 bytes"),
        ("é" * 128, "is longer than 255 bytes"),  # bytes, not characters
    ],
)
def test_a_name_windows_would_refuse_or_change_says_why_never_echoing_it(bad, why):
    assert names.name_problem(bad) == why


def test_the_windows_name_rule_states_the_whole_rule():
    rule = names.WINDOWS_NAME_RULE
    assert names.RESERVED_TEXT in rule and "255 bytes" in rule
    assert "dot or space at the end" in rule and '\\ < > : " | ? *' in rule
