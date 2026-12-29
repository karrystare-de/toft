"""Connector configs: which plugin owns a connector platform, and `<module>.connector_schema`.

A module that connects to something lists its `ConnectorConfig` classes in
`ModuleSpec.connector_configs` (platform -> class) and adds `connector_schema_handler(name)` to
its handlers: one core implementation, never a copy per plugin. The operation checks a
profile's connector values where the class lives (`from_dict`, with the core's close-name
hint), and the names of its settings when the class says which there are
(`profile_settings`), so the vault checks them by child dispatch, never by importing a plugin.
It also gives what a form asks for a profile there (`profile_form`), for the console.
A platform has one owner: a second module that names it is refused when it registers.
`platform_owner` is the one owner lookup: the planner adds the owner's engine feature for a
profile (`<plugin>[<platform>]`), and the vault finds the owner's schema and probe with it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.core.config import (
    ConnectorConfig,
    field_default,
    field_types,
    is_setting,
    required,
    type_text,
)
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean, with_names
from toft.core.params import Params
from toft.dispatch.handler import Handler, Outcome, Request
from toft.dispatch.module import ModuleSpec
from toft.dispatch.wire import to_json

LOCAL = "local"  # the old platform of files on this machine: storage.copy_in brings them in


@dataclass(frozen=True, kw_only=True)
class ConnectorSchemaParams(Params):
    platform: str = field(
        metadata={"help": "The platform, e.g. oracle.", "positional": True, "complete": "platform"}
    )
    values: Mapping[str, Any] | None = field(
        default=None,
        metadata={
            "help": "Connector values to test (a profile's `connector`); none: only list.",
            "names_only": True,  # a person typed them: a secret may be in the wrong place
        },
    )
    settings: Mapping[str, Any] | None = field(
        default=None,
        metadata={
            "help": "Settings to test the names of (a profile's `settings`).",
            "names_only": True,
        },
    )


class ConnectorSchema(Handler):
    """List a platform's connector fields and settings; test the ones given (vault.add, vault.edit).

    The settings are there only for a platform whose class says them (`profile_settings`)."""

    params_cls = ConnectorSchemaParams
    safety_tier = "S0"
    hidden = True  # the vault's child; a person sees the fields in vault errors and docs
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        spec = next((s for s in self.context.dispatcher.modules() if s.name == self.module), None)
        configs = {} if spec is None else spec.connector_configs
        cls = configs.get(p.platform)
        if cls is None:
            raise _unknown(self.module, p.platform, sorted(configs))
        if p.values is not None:
            cls.from_dict(p.values)  # INVALID_CONFIG with a close name, never the key
        fields = to_json(describe_config(cls), f"the fields of {cls.__name__}")
        form = to_json(dataclasses.asdict(cls.profile_form()), f"the form of {cls.__name__}")
        report: dict[str, Any] = {"platform": p.platform, "fields": fields, "form": form}
        known = cls.profile_settings()
        if known is not None:
            _refuse_unknown(p.platform, p.settings or {}, known)
            report["settings"] = [{"name": n, "help": h} for n, h in known.items()]
        return Outcome(report=report)


def _refuse_unknown(platform: str, settings: Mapping[str, Any], known: Mapping[str, str]) -> None:
    """SETTINGS_INVALID for the settings no profile on `platform` takes, whose values nothing would
    ever read: all of them at once."""
    unknown = [name for name in settings if not is_setting(name, known)]
    if not unknown:
        return
    named = ", ".join(f"`{name}`" for name in unknown)
    are = "is no setting" if len(unknown) == 1 else "are no settings"
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SETTINGS_INVALID",
        f"{named} {are} of a profile on {platform}",
        with_names("", unknown, known, "Settings")
        if known
        else f"A profile on {platform} takes no settings, only its secret (--secret -).",
    )


def connector_schema_handler(module: str) -> type[Handler]:
    """`<module>.connector_schema`, for a module's `ModuleSpec.handlers`."""
    attrs = {
        "__doc__": ConnectorSchema.__doc__,
        "__module__": __name__,
        "name": f"{module}.connector_schema",
        "module": module,
    }
    return type(f"ConnectorSchema_{module}", (ConnectorSchema,), attrs)


def describe_config(cls: type[ConnectorConfig]) -> list[dict[str, Any]]:
    """Each field of a connector config: its name, type, default and help (its `help`
    metadata), in declaration order."""
    hints = field_types(cls)
    out = []
    for f in dataclasses.fields(cls):
        out.append(
            {
                "name": f.name,
                "type": type_text(hints[f.name]),
                "default": None if required(f) else field_default(f),
                "help": f.metadata.get("help", ""),
            }
        )
    return out


def refuse_connector_without_schema(spec: ModuleSpec) -> None:
    """CONNECTOR_SCHEMA_MISSING: a module that provides a platform lists its
    `<module>.connector_schema` (`connector_schema_handler`), through which the vault tests a
    profile's connector values. `Dispatcher.register` asks this of every module."""
    op = f"{spec.name}.connector_schema"
    if spec.connector_configs and op not in {h.name for h in spec.handlers}:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "CONNECTOR_SCHEMA_MISSING",
            f"module {spec.name!r} provides platform(s) {', '.join(spec.connector_configs)}, "
            f"but no {op}",
            f"List toft.dispatch.connector_schema_handler({spec.name!r}) in the module's "
            "handlers: the vault tests a profile's connector values through it.",
        )


def refuse_connector_without_default(spec: ModuleSpec) -> None:
    """CONNECTOR_FIELD_WITHOUT_DEFAULT: a profile's `connector` values are tuning knobs it may
    leave out, so every connector field has a default; connection details (host, service)
    go in its settings. `Dispatcher.register` asks this of every module."""
    for platform, cls in spec.connector_configs.items():
        missing = [f.name for f in dataclasses.fields(cls) if required(f)]
        if missing:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "CONNECTOR_FIELD_WITHOUT_DEFAULT",
                f"module {spec.name!r}, platform {platform!r}: {cls.__name__} has no default "
                "for " + ", ".join(f"`{m}`" for m in missing),
                "Give each connector field a default: a profile may leave every connector "
                "value out. Put connection details (host, service, user) in the profile's "
                "settings instead.",
            )


def refuse_owned_platform(spec: ModuleSpec, registered: Iterable[ModuleSpec]) -> None:
    """PLATFORM_EXISTS: `spec` provides a platform one of the `registered` modules does. A
    platform has one owner, whose settings, engine feature and probe its profiles use.
    `Dispatcher.register` asks this of every module."""
    for owner in registered:
        for platform in spec.connector_configs:
            if platform in owner.connector_configs:
                raise HandlerError(
                    ErrorCategory.INTERNAL,
                    "PLATFORM_EXISTS",
                    f"module {spec.name!r} provides platform {platform!r}, and {owner.name!r} "
                    "already does",
                    f"One module owns a platform, and `{owner.name}` has {platform!r}: reach it "
                    f"through `{owner.name}`'s operations, or give `{spec.name}`'s profiles a "
                    "platform of its own.",
                )


def platform_owner(modules: Sequence[ModuleSpec], platform: Any, profile: str | None) -> ModuleSpec:
    """The module whose connector configs hold `platform`, the platform of profile `profile` (None:
    of none, somebody asked about the platform);
    PROFILE_PLATFORM_UNOWNED, naming the owned platforms (a close one first), when none does,
    or PLATFORM_REMOVED for `local`. A platform that is not text is named by its type only."""
    owned = sorted({p for spec in modules for p in spec.connector_configs})
    if isinstance(platform, str):
        for spec in modules:  # one at most (`refuse_owned_platform`)
            if platform in spec.connector_configs:
                return spec
        if platform == LOCAL:
            raise platform_removed(profile)
        found = f"platform {platform!r}, which no installed plugin provides"
        near = did_you_mean(platform, owned)
    else:
        found, near = f"a platform that is not text ({type(platform).__name__})", ""
    listed = (
        f"Platforms here: {', '.join(owned)} (Tab after --platform completes them)."
        if owned
        else "No installed plugin provides a platform yet."
    )
    hint = f"{near} {listed} For another platform, install the plugin that provides it."
    hint = hint.lstrip()
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PROFILE_PLATFORM_UNOWNED",
        f"no installed plugin provides a platform {platform!r}"
        if profile is None
        else f"profile {profile!r} has {found}",
        hint,
    )


def platform_removed(profile: str | None) -> HandlerError:
    """PLATFORM_REMOVED: `profile` is on `local`, a platform toft's predecessor had (None: somebody
    asked about that platform). An old export can hold one, and so can a vault whose plugin for
    `local` was removed."""
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PLATFORM_REMOVED",
        f"toft has no platform {LOCAL!r}"
        if profile is None
        else f"profile {profile!r} has platform {LOCAL!r}, which toft does not have",
        "Local files need no profile: copy them into a storage scope, e.g. toft storage "
        "copy-in SCOPE PATH, and read them from there.",
    )


def _unknown(module: str, platform: str, known: list[str]) -> HandlerError:
    near = did_you_mean(platform, known)
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "UNKNOWN_PLATFORM",
        f"module {module!r} has no platform {platform!r}",
        f"{near} Platforms of `{module}`: {', '.join(known) or '(none)'}.".lstrip(),
    )
