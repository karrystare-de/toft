"""A tool's error table, read from RULES or KNOWN_ERRORS."""

from __future__ import annotations

import types

from toft_kit.errortable import ErrorRow, error_rows


def test_known_errors_come_first_then_every_rules_row():
    module = types.SimpleNamespace(
        KNOWN_ERRORS={"ORA-1": (3, "Bad login.", "Check X_USER.")},
        RULES=(
            (r"a", "A", 1, "First.", "Check X_HOST."),
            (r"b", "A", 1, "Second pattern.", "Check X_PORT."),
        ),
    )
    assert error_rows(module) == [
        ErrorRow(code="ORA-1", exit_code=3, message="Bad login.", hint="Check X_USER."),
        ErrorRow(code="A", exit_code=1, message="First.", hint="Check X_HOST."),
        ErrorRow(code="A", exit_code=1, message="Second pattern.", hint="Check X_PORT."),
    ]


def test_a_module_without_a_table_has_no_rows():
    assert error_rows(types.SimpleNamespace()) == []
