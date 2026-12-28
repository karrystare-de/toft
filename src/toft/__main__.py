"""The `toft` command. It is the CLI (`toft.cli`), but for what has to be there sooner than the
CLI can be read: `toft capture --window` shows its window first, and `toft --version` needs no
more than the version."""

from __future__ import annotations

import sys
from collections.abc import Sequence

import toft


def main(argv: Sequence[str] | None = None) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    if (level := _of_window(words)) is not None:
        return _window(*level)
    if words == ["--version"]:
        print(f"toft {toft.__version__}")
        return 0
    from toft.cli.main import main as cli

    return cli(words)


def _of_window(words: list[str]) -> tuple[str | None] | None:
    """The level that `toft capture --window` names, if any; None for every other command, and for
    one that the CLI has to explain or to refuse."""
    match words:
        case ["capture", "--window"]:
            return (None,)
        case (
            ["capture", "--window", "--tenant", name]
            | ["capture", "--tenant", name, "--window"]
            | ["--tenant", name, "capture", "--window"]
        ):
            return None if name.startswith("-") else (name,)
    return None


def _window(level: str | None) -> int:
    from toft.capture import start
    from toft.core.errors import HandlerError
    from toft.core.tenant import toft_home

    try:
        if not start.run(toft_home(), level):
            print(start.WAS_OPEN)
    except HandlerError as exc:
        from toft.cli.render import render
        from toft.dispatch import failed_result

        return render(failed_result("capture", exc), as_json=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
