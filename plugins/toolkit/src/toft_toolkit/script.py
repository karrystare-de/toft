"""A kit's script, loaded: only when its operation is described, planned or run.

A script is loaded from the checkout by its path, in main and in a worker alike, and once in a
process. It imports nothing but the standard library at its top (the kit contract holds it to
that): what it needs is imported as it works. Anything a script raises while it loads, an exit
included, is KIT_BROKEN for that kit alone, naming the exception's type and never its words;
it is not kept, so a script that was fixed loads the next time. What it prints meanwhile goes
to stderr, never to stdout, where a command's `--json` document goes.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import inspect
import sys
import threading
import traceback
import types
import typing
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.core import checkout
from toft.core.errors import CODE_PATTERN, ErrorCategory, HandlerError
from toft.dispatch import scrubbed
from toft_toolkit.kits import Kit, usable

_loading = threading.RLock()
_loaded: dict[Path, Script] = {}


@dataclass(frozen=True)
class Failure:
    """What a kit's `ERRORS` table says of one code: the same words whatever happened, so run
    history can keep them."""

    meaning: str
    hint: str


@dataclass(frozen=True)
class Script:
    """A kit's interface: its `Config`, its `Params`, `process` and the error it raises, with
    the fields of the two classes and the types they are given."""

    kit: Kit
    config_cls: type
    params_cls: type
    process: Callable[..., Any]
    error_cls: type[Exception]
    failures: Mapping[str, Failure]
    config_types: Mapping[str, Any]
    params_types: Mapping[str, Any]

    @property
    def settings(self) -> dict[str, dataclasses.Field[Any]]:
        """The fields a vault profile's settings fill, by the setting's name."""
        assert self.kit.marks is not None  # script_of saw to it
        names = self.kit.marks.settings
        return {names.get(f.name, f.name): f for f in self._config() if not _secret(f)}

    @property
    def secrets(self) -> dict[str, dataclasses.Field[Any]]:
        """The fields a profile's secret fills, by name."""
        return {f.name: f for f in self._config() if _secret(f)}

    def _config(self) -> tuple[dataclasses.Field[Any], ...]:
        return dataclasses.fields(self.config_cls)


def _secret(f: dataclasses.Field[Any]) -> bool:
    return bool(f.metadata.get("secret"))


def script_of(kit: Kit) -> Script:
    """The interface of `kit`, its script loaded the first time. The kit's own problem when
    its file can't be used, KIT_INDEX_STALE when that changed since the index was written,
    KIT_NOT_READY for one with no interface, KIT_BROKEN when the script can't be loaded or
    lacks what the interface needs."""
    if kit.problem is not None:
        raise kit.problem
    with _loading:  # two calls at once load it once
        found = _loaded.get(kit.script)
        if found is None:
            usable(kit)
            if kit.marks is None:
                raise not_ready(kit, "has no interface toft can call yet")
            found = _loaded[kit.script] = _interface(kit, _module(kit))
        return found


def not_ready(kit: Kit, why: str) -> HandlerError:
    """KIT_NOT_READY: toft can't run `kit` as it is, and how to run it without toft."""
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "KIT_NOT_READY",
        f"kit {kit.name} {why}",
        f"Run it standalone: {kit.standalone} --help",
    )


def broken(kit: Kit, why: str) -> HandlerError:
    """KIT_BROKEN: the kit's script does not keep the interface its `pyproject.toml` says."""
    where = kit.shown
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "KIT_BROKEN",
        f"kit {kit.name}: {where} {why}",
        f"Fix the script (the interface: toolkit/utils/README.md), or restore it from git: "
        f"git checkout -- {where}",
    )


def _module(kit: Kit) -> types.ModuleType:
    """The script as a module, `main()` not run."""
    name = f"toft_kit_{kit.name}"
    spec = importlib.util.spec_from_file_location(name, kit.script)
    if spec is None or spec.loader is None or not kit.script.is_file():
        raise broken(kit, "is missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # where its dataclasses look their module up
    try:
        with scrubbed():
            spec.loader.exec_module(module)
    except (Exception, SystemExit) as exc:
        del sys.modules[name]
        raise _not_loaded(kit, exc) from None
    except BaseException:
        del sys.modules[name]
        raise
    return module


def _not_loaded(kit: Kit, exc: BaseException) -> HandlerError:
    return broken(kit, f"can't be loaded ({type(exc).__name__}{line_of(exc, kit)})")


def slip(kit: Kit) -> HandlerError | None:
    """KIT_BROKEN, as the kit's first call would say it, for a script that is gone or that
    Python can't compile; None for any other. Nothing of the script runs."""
    if not kit.script.is_file():
        return broken(kit, "is missing")
    try:
        checkout.refuse_unreadable(kit.script)
    except Exception as exc:
        return _not_loaded(kit, exc)
    return None


def line_of(exc: BaseException, kit: Kit) -> str:
    """The script's line `exc` came from, when it is known."""
    if isinstance(exc, SyntaxError):
        return f", line {exc.lineno}" if exc.lineno else ""
    frames = traceback.extract_tb(exc.__traceback__)
    lines = [f.lineno for f in frames if f.filename == str(kit.script)]
    return f", line {lines[-1]}" if lines else ""


def _interface(kit: Kit, module: types.ModuleType) -> Script:
    def held(name: str, kind: str, ok: Callable[[Any], bool]) -> Any:
        found = getattr(module, name, None)
        if not ok(found):
            raise broken(kit, f"has no `{name}`, {kind}")
        return found

    def record(found: Any) -> bool:
        return isinstance(found, type) and dataclasses.is_dataclass(found)

    config_cls = held("Config", "a dataclass of its settings", record)
    params_cls = held("Params", "a dataclass of what a run is given", record)
    process = held("process", "the function toft calls", inspect.isfunction)
    error_cls = held(
        "UtilError",
        "the error a run that fails raises",
        lambda e: isinstance(e, type) and issubclass(e, Exception),
    )
    try:
        config_types = typing.get_type_hints(config_cls)
        params_types = typing.get_type_hints(params_cls)
    except Exception as exc:  # a name its annotations use and the script lacks
        raise broken(kit, f"has fields whose types can't be read ({type(exc).__name__})") from None
    failures = _failures(getattr(module, "ERRORS", ()))
    return Script(
        kit, config_cls, params_cls, process, error_cls, failures, config_types, params_types
    )


def _failures(rows: Any) -> dict[str, Failure]:
    """The kit's `ERRORS` rows, `(code, exit code, meaning, hint)`: the first of each code. A
    row that is none is passed over: its code then says nothing more."""
    found: dict[str, Failure] = {}
    for row in rows if isinstance(rows, tuple | list) else ():
        if not (isinstance(row, tuple | list) and len(row) == 4):
            continue
        code, _, meaning, hint = row
        if isinstance(code, str) and isinstance(meaning, str) and isinstance(hint, str):
            found.setdefault(code, Failure(meaning, hint))
    return found


def failure_code(code: object) -> str:
    """A code a kit raised, as toft keeps one; KIT_FAILED for what is none."""
    return code if isinstance(code, str) and CODE_PATTERN.fullmatch(code) else "KIT_FAILED"
