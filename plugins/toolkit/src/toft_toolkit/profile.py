"""A kit's `Config`, filled from a vault profile: each field from the profile's setting of its
name (`[tool.kit.interface] settings` maps names that differ), each secret field from the
profile's secret.

One secret field takes the whole secret; several take a JSON object with a text for each, by
the fields' names. Every part is marked secret in the call it is read in (`mark_secret`), so
neither the call's log nor run history keeps it. A refusal names the setting or the field,
never a value. A plan reads the settings alone: the secret goes from the ticket to the job.
"""

from __future__ import annotations

import dataclasses
import json
import math
import typing
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

from toft.core.config import matches_type, required, type_text
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.profiles import (
    Profile,
    job_profile,
    job_secret,
    known_settings,
    level_of,
    no_secret,
    planned_profile,
    settings_invalid,
)
from toft_toolkit.kits import Kit
from toft_toolkit.params import optional
from toft_toolkit.script import Script, not_ready

if TYPE_CHECKING:
    from toft.dispatch import HandlerContext, Planner

type KitProfile = Profile[dict[str, Any], None]  # its settings: `Config` fields, no secret


def planned(name: str, script: Script, planner: Planner) -> KitProfile:
    """The profile while planning: its settings read and tested, its secret and the feature of
    its platform planned, except in a dry run, which reads nothing through it."""
    return planned_profile(name, planner, _reading(script), dry_run=planner.call_dry_run)


def in_call(name: str, script: Script, context: HandlerContext) -> KitProfile:
    """The profile where the kit runs."""
    return job_profile(name, context, _reading(script))


def config_values(
    script: Script, profile: KitProfile | None, context: HandlerContext
) -> tuple[Mapping[str, Any], tuple[str, ...]]:
    """What the kit's `Config` is made with, and the secret texts in it. Without a profile, its
    defaults; PROFILE_REQUIRED when a setting has none."""
    if profile is None:
        lacking = [f.name for f in _fields(script) if required(f)]
        if lacking:
            raise _needs_profile(script.kit, lacking)
        return {}, ()
    secrets = {f.name: f for f in _fields(script) if f.metadata.get("secret")}
    if not secrets:
        return profile.settings, ()
    text = job_secret(profile.name, context)
    parts = _parts(script.kit, profile.name, secrets, text)
    for part in parts.values():
        context.mark_secret(part)
    return {**profile.settings, **parts}, tuple(parts.values())


def _fields(script: Script) -> tuple[dataclasses.Field[Any], ...]:
    return dataclasses.fields(script.config_cls)


def _reading(script: Script) -> Any:
    """How a profile's answer becomes the settings of this kit (`profiles.ReadProfile`)."""

    def read(name: str, resolved: Mapping[str, Any]) -> KitProfile:
        kit = script.kit
        assert kit.marks is not None  # script_of saw to it
        wanted, platform = kit.marks.platform, resolved.get("platform")
        if platform != wanted:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_A_KIT_PROFILE",
                f"profile {name!r} is on platform {platform!r}, and kit {kit.name} takes one on "
                f"{wanted!r}",
                f"Add one: toft vault add NAME --platform {wanted}; toft vault list shows each "
                "profile's platform.",
            )
        settings = resolved.get("settings") or {}
        found = _settings(script, name, settings, str(wanted))
        needs = [f.name for f in _fields(script) if f.metadata.get("secret") and required(f)]
        if needs and not resolved.get("has_secret"):
            raise no_secret(name, f"has no secret, which kit {kit.name} needs ({needs[0]})")
        return Profile(name, found, None, level_of(resolved))

    return read


def _settings(
    script: Script, profile: str, settings: Mapping[str, Any], platform: str
) -> dict[str, Any]:
    """The `Config` fields the profile's settings fill, each of its field's type."""
    marks = script.kit.marks
    assert marks is not None
    plain = [f for f in _fields(script) if not f.metadata.get("secret")]
    keys = {f.name: marks.settings.get(f.name, f.name) for f in plain}
    if platform == script.kit.name:  # a profile of its own: a setting it does not know is a slip
        known_settings(profile, settings, platform, list(keys.values()))
    found: dict[str, Any] = {}
    for f in plain:
        key = keys[f.name]
        value = settings.get(key)
        if value is None:
            if required(f):
                fix = f"--settings {key}=VALUE"
                raise settings_invalid(profile, f"its settings have no `{key}`", fix)
            continue
        found[f.name] = _value(profile, key, value, script.config_types[f.name], f.metadata)
    return found


def _out_of_range(value: Any, low: float | None, high: float | None, seconds: bool) -> str | None:
    """What a number must be when `value` is not that (`must be 1 to 5000`); None when it is, or
    is no number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value):
        return "must be a finite number"
    if seconds and value <= 0:
        return "is a number of seconds, above 0"
    if low is not None and high is not None and not low <= value <= high:
        return f"must be {low} to {high}"
    return None


def _bounds(meta: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """A field's `range`, as the kit gives it."""
    low, high = meta.get("range", (None, None))
    return low, high


def _value(profile: str, key: str, value: Any, kind: Any, meta: Mapping[str, Any]) -> Any:
    """A setting as its field's type: a whole number for a number, a list for a tuple."""
    one = optional(kind)
    if one is float and isinstance(value, int) and not isinstance(value, bool):
        value = float(value)
    if typing.get_origin(one) is tuple and isinstance(value, list):
        value = tuple(value)
    if not matches_type(value, one):
        choices = typing.get_args(one) if typing.get_origin(one) is Literal else ()
        fix = f"--settings {key}={choices[0] if choices else 'VALUE'}"
        raise settings_invalid(profile, f"its `{key}` setting is not {type_text(one)}", fix)
    problem = _out_of_range(value, *_bounds(meta), bool(meta.get("seconds")))
    if problem is not None:
        raise settings_invalid(profile, f"its `{key}` setting {problem}", f"--settings {key}=N")
    return value


def _parts(
    kit: Kit, profile: str, fields: Mapping[str, dataclasses.Field[Any]], text: str | None
) -> dict[str, str]:
    """The secret of each secret field, from the profile's one secret."""
    if text is None:
        return {}  # each has a default: the plan refused the rest
    if len(fields) == 1:
        return {next(iter(fields)): text}
    names = ", ".join(fields)
    try:
        found = json.loads(text)
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, dict):
        why = f"has several secret settings ({names}), and profile {profile!r} holds one text"
    elif unknown := [k for k in found if k not in fields]:
        why = (
            f"has several secret settings ({names}), and the secret of profile {profile!r} "
            f"names {len(unknown)} other(s)"
        )
    elif bad := [n for n in found if not isinstance(found[n], str)]:
        why = f"takes a text for each of its secret settings, and `{bad[0]}` is none"
    elif lacking := [n for n, f in fields.items() if n not in found and required(f)]:
        why = f"needs `{lacking[0]}`, which the secret of profile {profile!r} does not have"
    else:
        return dict(found)
    exc = not_ready(kit, why)
    exc.hint = (
        f"Make the secret one JSON object, with a text for each of {names}, read from a prompt "
        f"or a pipe: toft vault edit {word(profile)} --secret -. {exc.hint}"
    )
    raise exc


def _needs_profile(kit: Kit, lacking: list[str]) -> HandlerError:
    assert kit.marks is not None
    platform = kit.marks.platform or kit.name
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PROFILE_REQUIRED",
        f"kit {kit.name} needs a profile for its settings ({', '.join(lacking)})",
        f"Pass profile=NAME; to make one: toft vault add NAME --platform {platform}",
    )
