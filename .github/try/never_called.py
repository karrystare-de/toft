"""pytest plugin: the functions that tests put in a name's place (monkeypatch.setattr) and that nothing
called while the test ran, by the line that puts them there. Those that are there to fail when called
are left out. One JSON line each in $NEVER_CALLED.<worker>."""

import json
import os
import sys
import types

import pytest

MON, TOOL = sys.monitoring, 4
calls, places = set(), {}  # the ids of codes that ran; (file, line, name) -> codes put there
kept = []  # keeps the codes alive, so that no id is used twice
real = pytest.MonkeyPatch.setattr


def ran(code, offset):
    calls.add(id(code))


def codes_in(code):
    yield code
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            yield from codes_in(const)


def is_guard(code):
    names = {n for c in codes_in(code) for n in c.co_names}
    return bool(names & {"AssertionError", "fail"})


def setattr_(self, target, name, value=pytest.MonkeyPatch, *rest, **more):
    if value is pytest.MonkeyPatch:
        result = real(self, target, name, *rest, **more)
        fake, what = name, str(target)
    else:
        result = real(self, target, name, value, *rest, **more)
        fake, what = value, f"{getattr(target, '__name__', type(target).__name__)}.{name}"
    fake = getattr(fake, "__func__", fake)
    fake = getattr(fake, "__wrapped__", fake)
    if isinstance(fake, types.FunctionType) and not is_guard(fake.__code__):
        code, at = fake.__code__, sys._getframe(1)
        if "tests" in code.co_filename:
            MON.set_local_events(TOOL, code, MON.events.PY_START)
            kept.append(code)
            key = (os.path.relpath(at.f_code.co_filename), at.f_lineno, what)
            places.setdefault(key, set()).add(id(code))
    return result


def pytest_configure(config):
    MON.use_tool_id(TOOL, "never-called")
    MON.register_callback(TOOL, MON.events.PY_START, ran)
    pytest.MonkeyPatch.setattr = setattr_


def pytest_sessionfinish(session):
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    with open(f"{os.environ['NEVER_CALLED']}.{worker}", "w", encoding="utf-8") as out:
        for (file, line, what), codes in places.items():
            print(json.dumps([file.replace("\\", "/"), line, what, bool(codes & calls)]), file=out)
