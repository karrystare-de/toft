"""The check digits block: the checksum of a Vietnamese tax code (mã số thuế, MST) and the
Luhn checksum of card and account numbers. piiscan and vnid check them, and masker and
fakedata make fake codes that pass.

A carrier imports nothing more for it.
"""

from __future__ import annotations

# --- check digits block: begin (from template/blocks/check_digits.py; do not edit) ---

# Weights of a tax code's first nine digits; the tenth is 10 minus their sum mod 11.
MST_WEIGHTS = (31, 29, 23, 19, 17, 13, 7, 5, 3)


def mst_check_digit(first9: str) -> int:
    """The tenth digit of a tax code that starts with ``first9``; 10 means no code does."""
    return 10 - sum(int(d) * w for d, w in zip(first9, MST_WEIGHTS, strict=True)) % 11


def luhn_ok(digits: str) -> bool:
    """Whether ``digits``, a card or account number, passes the Luhn check."""
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char) * (2 if index % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


# --- check digits block: end ---
