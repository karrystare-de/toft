"""``python -m toft_kit.fetch URL FILE``: a download in a program of its own, which whoever waits
for it can end at once, also while the network hangs. It says what went wrong in two words: the kind
of error and its number."""

from __future__ import annotations

import sys
from pathlib import Path

from toft_kit.downloads import copy_url


def main(url: str, dest: str) -> int:
    try:
        copy_url(url, Path(dest))
    except OSError as exc:
        print(type(exc).__name__, exc.errno or 0, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
