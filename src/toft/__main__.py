"""The `toft` command. It is the CLI (`toft.cli`), but for what has to be there sooner than the
CLI can be read: `toft capture --window` shows its window first, and `toft --version` needs no
more than the version."""

from __future__ import annotations

import sys
from collections.abc import Sequence

import toft


def main(argv: Sequence[str] | None = None) -> int:
    """What `toft` runs, and how it ends where a person did not wait for it: Ctrl-C as it is still
    read is `interrupted` as any later one is, and a pipe that nobody reads any more (`toft ... |
    head -1`) ends it quietly, with the code of the call, or 1 where that is not known: what prints
    otherwise than by `render.say` gets no further then."""
    words, code = list(sys.argv[1:] if argv is None else argv), 1
    try:
        code = _run(words)
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:  # none for a program without a console
                stream.flush()  # here, where it can still be told that nobody takes it
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        code = 130
    except OSError as exc:
        from toft.core.terminal import leads_nowhere

        gone = [leads_nowhere(stream) for stream in (sys.stdout, sys.stderr) if stream is not None]
        if not any(gone) and not isinstance(exc, BrokenPipeError):
            raise
    # A press in a text that was run as code (each dataclass is made of one) makes Python end as if
    # nobody had caught it, with another exit code. The next such text takes that back.
    exec("")
    return code


def _run(words: list[str]) -> int:
    if (level := _of_window(words)) is not None:
        return _window(*level)
    if words == ["--version"]:
        print(f"toft {toft.__version__}")
        return 0
    from toft.cli.main import main as cli

    try:
        return cli(words)
    except SystemExit as ended:  # argparse's, after its help or an error of its own
        if isinstance(ended.code, int):
            return ended.code
        raise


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
