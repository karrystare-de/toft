"""The `toft` command line."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

import toft


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="toft")
    parser.add_argument("--version", action="store_true", help="print toft's version and exit")
    args = parser.parse_args(argv)
    if args.version:
        print(f"toft {toft.__version__}")
    else:
        parser.print_help()
    return 0
