"""Handlers of the echo test plugin (light: no driver at import time). Each is a fixture for
one part of a runtime call: routing (`say`; `shout` prints), the worker's clean set of
variables (`env`) and its stdin (`stdin`), answered reads (`ask_path`), deferred writes
(`register`), refusals (`sneak`), child runs (`nested`), secrets (`secret`), and the plugin side
of `toft vault test` (`probe`) and of the vault's connector checks (`connector_schema`)."""

from __future__ import annotations

import os
import sys

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Planner, Request, connector_schema_handler
from toft_echo.params import (
    NameParams,
    OperationParams,
    ProfileParams,
    SayParams,
    ScopeParams,
    ShoutParams,
)


class _Echo(Handler):
    module = "echo"
    params_cls = SayParams
    safety_tier = "S0"
    runs_in = "runtime"


class Say(_Echo):
    """Say the text back (a fixture for runtime routing).

    With `shout`, say it in capitals and print it too: a fixture for a plugin that prints.
    """

    name = "echo.say"
    params_cls = ShoutParams

    def on_handle(self, request: Request) -> Outcome:
        text = request.params.text
        if request.params.shout:
            text = text.upper()
            # print() and a raw write to file descriptor 1, as a driver might: in a worker
            # neither may reach the channel
            print(f"echo: {text}", flush=True)
            raw = f"echo (fd 1): {text}\n"
            os.write(1, raw.encode("utf-8"))
        return Outcome(report={"text": text})


class Env(_Echo):
    """List the names of the environment variables the call sees, never their values.

    A fixture for the worker's clean set of variables.
    """

    name = "echo.env"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"names": sorted(os.environ)})


class Stdin(_Echo):
    """Report what input() and sys.stdin.read() give (a fixture for the worker's stdin)."""

    name = "echo.stdin"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        # in a worker both reads end at once (the null device), never on the channel's bytes
        try:
            line: str | None = input()
        except EOFError:
            line = None
        return Outcome(report={"input": line, "read": sys.stdin.read()})


class AskPath(_Echo):
    """Report main's storage.path answer for a scope (a fixture for answered reads)."""

    name = "echo.ask_path"
    params_cls = ScopeParams

    @classmethod
    def plan(cls, params: ScopeParams, planner: Planner) -> None:
        planner.ask("storage.path", scope=params.scope)

    def on_handle(self, request: Request) -> Outcome:
        answer = self.context.dispatch("storage.path", scope=request.params.scope)
        return Outcome(report=dict(answer.report))


class Register(_Echo):
    """Register an echo artifact after the call (a fixture for deferred writes)."""

    name = "echo.register"
    params_cls = NameParams
    safety_tier = "S1"

    @classmethod
    def plan(cls, params: NameParams, planner: Planner) -> None:
        planner.defer("artifacts.register", type="echo", name=params.name)

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("artifacts.register", type="echo", name=request.params.name)
        return Outcome(report=dict(res.report))


class Sneak(_Echo):
    """Call an operation the plan never declared (a fixture for NOT_GRANTED)."""

    name = "echo.sneak"
    params_cls = OperationParams

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch(request.params.operation)
        return Outcome()


class Nested(_Echo):
    """Say the text through a child echo.say (a fixture for child runs)."""

    name = "echo.nested"

    @classmethod
    def plan(cls, params: SayParams, planner: Planner) -> None:
        planner.child("echo.say", text=params.text)

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("echo.say", text=request.params.text)
        return Outcome(report={"said": res.report["text"]})


class Secret(_Echo):
    """Report the length of a profile's secret, never the secret (a fixture for secrets)."""

    name = "echo.secret"
    params_cls = ProfileParams

    def on_handle(self, request: Request) -> Outcome:
        name = request.params.profile
        secret = self.context.dispatch("vault.secret", name=name).report["secret"]
        if secret is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NO_SECRET",
                f"profile {name!r} has no secret to measure",
                f"Give it one: toft vault edit {name} --secret -",
            )
        return Outcome(report={"length": len(secret)})


class Probe(_Echo):
    """Check a profile on the echo platform: whether its secret came, never the secret.

    The plugin side of `toft vault test` (a fixture for it): the profile is planned like any
    profile field, and the runtime reads the vault's answers from its ticket."""

    name = "echo.probe"
    params_cls = ProfileParams
    history_keys = ("platform", "ok", "has_secret")

    def on_handle(self, request: Request) -> Outcome:
        name = request.params.profile
        platform = self.context.dispatch("vault.resolve", name=name).report["platform"]
        secret = self.context.dispatch("vault.secret", name=name).report["secret"]
        return Outcome(report={"platform": platform, "ok": True, "has_secret": secret is not None})


HANDLERS: tuple[type[Handler], ...] = (
    Say,
    Env,
    Stdin,
    AskPath,
    Register,
    Sneak,
    Nested,
    Secret,
    Probe,
    connector_schema_handler("echo"),
)
