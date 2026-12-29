"""Configs: frozen, keyword-only dataclasses whose fields are validated against their
annotations when they are made. Also the type tests and hints `toft.core.params` shares."""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import types
import typing
from collections.abc import Container, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, Self

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.scoped_paths import OutsidePath


def is_union(annotation: Any) -> bool:
    """Whether `annotation` is a union, in either spelling (`str | None`, `Optional[str]`)."""
    return typing.get_origin(annotation) in (typing.Union, types.UnionType)


def union_members(annotation: Any) -> tuple[Any, ...]:
    """The types a union is made of, or the type itself when it is no union."""
    return typing.get_args(annotation) if is_union(annotation) else (annotation,)


def matches_type(value: Any, annotation: Any) -> bool:
    """True if value matches annotation. A bool is not an int."""
    if annotation is Any or type(value) is annotation:  # most are of the plain type itself
        return True
    if annotation is None or annotation is type(None):
        return value is None
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is Literal:
        return any(value == a and type(value) is type(a) for a in args)
    if is_union(annotation):
        return any(matches_type(value, a) for a in args)
    if is_choice(annotation):
        return isinstance(value, annotation)  # its member: text is made one by as_declared
    if origin is not None and isinstance(origin, type):
        if issubclass(origin, Mapping):
            return isinstance(value, Mapping) and (
                not args
                or all(
                    matches_type(k, args[0]) and matches_type(v, args[1]) for k, v in value.items()
                )
            )
        if issubclass(origin, Sequence) or origin in (set, frozenset):
            if isinstance(value, str | bytes) or not isinstance(value, origin):
                return False
            if origin is tuple and len(args) == 2 and args[1] is Ellipsis:
                return all(matches_type(v, args[0]) for v in value)
            if origin is tuple and args:
                return len(value) == len(args) and all(map(matches_type, value, args))
            return all(matches_type(v, args[0]) for v in value) if args else True
        return isinstance(value, origin)
    if annotation is int or annotation is float:
        if isinstance(value, bool):
            return False
        return isinstance(value, int | float) if annotation is float else isinstance(value, int)
    if isinstance(annotation, type):
        if issubclass(annotation, Sequence) and isinstance(value, str | bytes):
            return annotation in (str, bytes) and isinstance(value, annotation)
        return isinstance(value, annotation)
    return False


@functools.cache
def field_types(cls: type) -> dict[str, Any]:
    """The resolved annotation of each field of `cls`, which must be a frozen, keyword-only
    dataclass of its own: a subclass left undecorated would have its fields go unvalidated,
    and a positional one would let `Port(5)` through."""
    params = cls.__dict__.get("__dataclass_params__")
    if params is None or not (params.frozen and params.kw_only):
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "CLASS_NOT_FROZEN_KW_ONLY",
            f"{cls.__name__} is not a frozen, keyword-only dataclass",
            hint=f"Decorate {cls.__name__} with @dataclass(frozen=True, kw_only=True).",
        )
    try:
        return typing.get_type_hints(cls)
    except Exception as exc:  # any failure to resolve is the class's bug: report it typed
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "CONFIG_TYPES_UNRESOLVED",
            f"{cls.__name__}: cannot resolve field annotations ({type(exc).__name__})",
            hint=f"Import every annotated type at module level in {cls.__module__}.",
        ) from exc


def is_choice(annotation: Any) -> bool:
    """Whether `annotation` is a StrEnum: its members are a field's choices, as a Literal's
    values are."""
    return isinstance(annotation, type) and issubclass(annotation, StrEnum)


def choices_of(annotation: Any) -> tuple[Any, ...] | None:
    """A Literal's values or a StrEnum's members; None for any other type."""
    if typing.get_origin(annotation) is Literal:
        return typing.get_args(annotation)
    return tuple(annotation) if is_choice(annotation) else None


def type_text(annotation: Any) -> str:
    """A field's type as people read it: `int`, `tuple[str, ...]`, `Mapping[str, Path]`,
    `str | None`, `one of a|b`."""
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if (choices := choices_of(annotation)) is not None:
        return "one of " + "|".join(str(a) for a in choices)
    if is_union(annotation):
        return " | ".join(type_text(a) for a in args)
    if annotation is Ellipsis:
        return "..."
    if annotation is None or annotation is type(None):
        return "None"
    if origin is None:
        return getattr(annotation, "__name__", None) or str(annotation).replace("typing.", "")
    name = getattr(origin, "__name__", None) or str(origin)
    return f"{name}[{', '.join(type_text(a) for a in args)}]" if args else name


def mismatch(value: Any, annotation: Any) -> str:
    """`expected tuple[int, ...], got list of str`: the field's whole type, and the type of
    what was given with its items' types (`dict of str to int`), so a wrong item is told from
    a wrong container. Never the values themselves."""
    got = type(value).__name__
    if isinstance(value, list | tuple | set | frozenset) and value:
        got += " of " + _type_names(value)
    elif isinstance(value, Mapping) and value:
        got += f" of {_type_names(value.keys())} to {_type_names(value.values())}"
    return f"expected {type_text(annotation)}, got {got}"


def _type_names(values: Iterable[Any]) -> str:
    return ", ".join(sorted({type(v).__name__ for v in values}))


def field_choices(annotation: Any) -> tuple[Any, ...] | None:
    """A field's choices: its Literal's values or its StrEnum's members, of several one after
    the other (`Status | Literal["all"]`), optional or not (`Literal[...] | None` too), so the CLI
    lists and completes them and a hint names the closest; None when it takes anything else."""
    kept = [choices_of(a) for a in union_members(annotation) if a is not type(None)]
    if not kept or None in kept:
        return None
    return tuple(choice for choices in kept if choices is not None for choice in choices)


def fix_hint(value: Any, annotation: Any, field: str) -> str:
    """How to set `field` right: its choices (and the closest one), what holds its values,
    or its type. Never the value given."""
    if (listed := field_choices(annotation)) is not None:
        choices = [str(a) for a in listed]
        hint = f"Set `{field}` to one of: {', '.join(choices)}."
        near = did_you_mean(value, choices) if isinstance(value, str) else ""
        return f"{hint} {near}" if near else hint
    if _meant_as_list(value, annotation) and (shown := _list_form(annotation, field)):
        return shown
    return f"Set `{field}` to a value of type {type_text(annotation)}."


def _meant_as_list(value: Any, annotation: Any) -> bool:
    """Whether a wrong `value` was meant as the list `annotation` takes: it is a list or a
    tuple (an item is wrong), or the field takes no text, number or bool, so a bare value is
    the usual mistake. A date for `str | Sequence[str]` was meant as no list."""
    if isinstance(value, list | tuple):
        return True
    return not any(a in (str, int, float, bool) for a in union_members(annotation))


def _list_form(annotation: Any, field: str) -> str | None:
    """The hint for a field that takes several values (`Sequence[str]`, `tuple[int, ...]`):
    what holds them, what each one is, and an example, as a bare value or a wrong item is
    the usual mistake."""
    for candidate in union_members(annotation):
        origin = typing.get_origin(candidate) or candidate
        if origin in _HOLDERS:
            return _list_field_hint(field, origin, typing.get_args(candidate))
    return None


# What a field of each type takes: a list stands for a tuple (`as_declared`). Any other
# container (a set) gets the plain type hint, never a list example.
_HOLDERS: dict[Any, str] = {list: "a list", tuple: "a list or tuple", Sequence: "a list or tuple"}


def _list_field_hint(field: str, origin: Any, args: tuple[Any, ...]) -> str:
    if origin is tuple and args and args[-1] is not Ellipsis:  # tuple[str, int]: one of each
        count = f"{len(args)} value" + ("s" if len(args) > 1 else "")
        items = f"{count} ({', '.join(type_text(a) for a in args)})"
        examples = [_example(a) for a in args]
    else:
        item = args[0] if args else Any
        items = "values" if item is Any else type_text(item)
        examples = [_example(item)]
    holder = _HOLDERS[origin]
    if None in examples:
        return f"Set `{field}` to {holder} of {items}."
    return f"Set `{field}` to {holder} of {items}, e.g. `{field}=[{', '.join(examples)}]`."


def _example(element: Any) -> str | None:
    """One value of type `element` as Python writes it; None where no example would be
    right."""
    scalar = {str: '"id"', int: "1", float: "1.0"}.get(element)
    if scalar is not None:
        return scalar
    origin = typing.get_origin(element) or element
    if isinstance(origin, type) and issubclass(origin, Mapping):
        return '{"key": "value"}'
    return None


def as_declared(value: Any, annotation: Any, *, configs: bool = False) -> Any:
    """`value` in the shape `annotation` declares, where it came in another, at any depth: a
    list as a tuple (`ids=[1, 2]` for `tuple[int, ...]`; Python callers and JSON pass lists,
    and a frozen dataclass stays hashable only with the tuple), and with `configs` a mapping
    as a nested Config, built by its `from_dict` (JSON has no configs). A value that already
    matches is kept, so `Options | dict` keeps a dict. Anything else as it is, for
    `matches_type` to refuse; a nested config's own refusal is raised when nothing fits."""
    if matches_type(value, annotation):
        return value
    refused: HandlerError | None = None
    for candidate in union_members(annotation):
        try:
            shaped = _reshaped(value, candidate, configs)
        except HandlerError as exc:  # a mapping that is no good as this config
            refused = refused or exc
            continue
        if matches_type(shaped, candidate):
            return shaped
    if refused is not None:
        raise refused
    return value


def _reshaped(value: Any, annotation: Any, configs: bool) -> Any:
    if configs and isinstance(value, Mapping) and _is_config(annotation):
        return annotation.from_dict(value)
    if annotation is OutsidePath and isinstance(value, str | os.PathLike):
        return OutsidePath(value)  # a path as text: the Dispatcher checks it before it is used
    if is_choice(annotation) and isinstance(value, str) and value in set(annotation):
        return annotation(value)  # a member's value as text: the member
    origin, args = typing.get_origin(annotation) or annotation, typing.get_args(annotation)
    if isinstance(value, list | tuple) and origin in _HOLDERS:
        if origin is tuple and args and args[-1] is not Ellipsis:  # tuple[str, int]
            if len(args) != len(value):
                return value
            items = [as_declared(v, a, configs=configs) for v, a in zip(value, args, strict=True)]
        else:
            item = args[0] if args else Any
            items = [as_declared(v, item, configs=configs) for v in value]
        return tuple(items) if origin is tuple or isinstance(value, tuple) else items
    if isinstance(value, Mapping) and origin in (dict, Mapping) and len(args) == 2:
        return {k: as_declared(v, args[1], configs=configs) for k, v in value.items()}
    return value


def _is_config(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, Config)


def required(f: dataclasses.Field[Any]) -> bool:
    """Whether a dataclass field has no default (or default factory)."""
    return f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING


def field_default(f: dataclasses.Field[Any]) -> Any:
    """A dataclass field's default: its `default`, a fresh value of its `default_factory`,
    or `dataclasses.MISSING` for a required field (never equal to a value given)."""
    if f.default_factory is not dataclasses.MISSING:
        return f.default_factory()
    return f.default


def _refuse_unknown_keys(cls: type, keys: Any) -> None:
    """INVALID_CONFIG for keys `cls` has no field for. It never repeats them: an unknown key
    can be a value typed in the wrong place, a secret even (a profile's connector values). The
    hint names the close field of each, when there is one, and lists them all."""
    valid = [f.name for f in dataclasses.fields(cls)]
    unknown = [str(key) for key in keys if key not in valid]
    if not unknown:
        return
    near = dict.fromkeys(n for key in unknown if (n := did_you_mean(key, valid)))
    count = "unknown field" if len(unknown) == 1 else f"{len(unknown)} unknown fields"
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_CONFIG",
        f"{cls.__name__}: {count}",
        hint=" ".join([*near, f"Valid fields: {', '.join(valid)}."]),
    )


def _refuse_missing(cls: type, data: Mapping[str, Any]) -> None:
    missing = [f.name for f in dataclasses.fields(cls) if required(f) and f.name not in data]
    if missing:
        hints = field_types(cls)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_CONFIG",
            f"{cls.__name__}: missing " + ", ".join(f"`{m}`" for m in missing),
            hint=" ".join(f"Set `{m}` ({type_text(hints[m])})." for m in missing),
        )


@dataclass(frozen=True, kw_only=True)
class Config:
    """Frozen config base; every field is validated against its annotation when it is made.

    Use `from_dict` for a mapping (friendly errors for unknown and missing keys); direct
    construction with a misspelt keyword raises a plain TypeError.
    """

    def __post_init__(self) -> None:
        hints = field_types(type(self))
        for f in dataclasses.fields(self):
            value = as_declared(getattr(self, f.name), hints[f.name])
            object.__setattr__(self, f.name, value)  # frozen: the tuple a list stood for
            if not matches_type(value, hints[f.name]):
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_CONFIG",
                    f"{type(self).__name__}.{f.name}: {mismatch(value, hints[f.name])}",
                    hint=fix_hint(value, hints[f.name], f.name),
                )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Build from a mapping, such as parsed JSON: a list is taken for a tuple and a
        mapping for a nested config, at any depth, since JSON has neither
        (`{"null_values": ["", "NA"]}`)."""
        hints = field_types(cls)
        _refuse_unknown_keys(cls, data)
        _refuse_missing(cls, data)
        return cls(**{k: as_declared(v, hints[k], configs=True) for k, v in data.items()})

    def replace(self, **changes: Any) -> Self:
        """A copy with `changes`, validated again."""
        _refuse_unknown_keys(type(self), changes)
        return dataclasses.replace(self, **changes)  # re-runs __post_init__

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def typed_default(cls: type, name: str) -> str:
    """Field `name`'s default as a person types it back (`--connector KEY=VALUE` reads JSON):
    `10000`, never `10_000`; `null`, `true`, `"text"`."""
    return json.dumps(cls.__dataclass_fields__[name].default)


def at_least(config: Config, name: str, least: int) -> None:
    """INVALID_CONFIG when `config`'s number `name` is below `least`, its hint giving the
    default as it is typed: for a `__post_init__` that bounds a knob."""
    if getattr(config, name) < least:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_CONFIG",
            f"{type(config).__name__}.{name} must be {least} or more",
            f"Set `{name}` to {least} or more (default: {typed_default(type(config), name)}).",
        )


def up_to(config: Config, name: str, most: float) -> None:
    """INVALID_CONFIG unless `config`'s number `name` is above 0 and at most `most`: a time to
    wait, say. False for a NaN too."""
    if not 0 < getattr(config, name) <= most:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_CONFIG",
            f"{type(config).__name__}.{name} must be above 0 and at most {most}",
            f"Set `{name}` to a number above 0, {most} at most (default: "
            f"{typed_default(type(config), name)}).",
        )


@dataclass(frozen=True, kw_only=True)
class ModuleConfig(Config):
    """Base for a module's config (`ModuleSpec.config_cls`)."""

    scope: str | None = dataclasses.field(
        default=None,
        metadata={"help": "The module's own scope's name, for one that keeps files (None: "
                  "ModuleSpec.scope names it)."},
    )  # fmt: skip
    catalog: str | None = dataclasses.field(
        default=None,
        metadata={"help": "The module's catalog's name (None: its catalog is named after it)."},
    )


@dataclass(frozen=True)
class ProfileSetting:
    """A setting of a profile, as a form asks for it. A name that ends in `NAME` stands for each
    that begins as it does (`header_NAME`: `header_accept`)."""

    name: str
    help: str = ""
    example: str = ""
    required: bool = False
    # the needed settings that it stands for, together with the others that say so: `host` and
    # `service` for `dsn`. What says nothing here stands for none
    stands_for: tuple[str, ...] = ()
    # whether it is a whole number, and not a text; None: its platform doesn't say, so it is kept
    # as it is given
    number: bool | None = False


@dataclass(frozen=True, kw_only=True)
class ProfileForm:
    """What a form asks for a profile on a platform: the settings most profiles have, `more`
    that some do, and what its `secret` is, in words (None: such a profile needs none)."""

    settings: tuple[ProfileSetting, ...] = ()
    more: tuple[ProfileSetting, ...] = ()
    secret: str | None = "a password, a key or a token"

    def helps(self) -> dict[str, str]:
        """The help of each setting, by its name: a platform's `profile_settings`, when its form
        names all that there are."""
        return {one.name: one.help for one in (*self.settings, *self.more)}


def is_setting(name: str, known: Container[str]) -> bool:
    """Whether `known`, the names that a platform's settings have, has `name`, or a `prefix_NAME`
    that stands for it."""
    prefix, under, rest = name.partition("_")
    return name in known or bool(under and rest and f"{prefix}_NAME" in known)


@dataclass(frozen=True, kw_only=True)
class ConnectorConfig(Config):
    """Base for engine configs."""

    @classmethod
    def profile_settings(cls) -> Mapping[str, str] | None:
        """The settings a profile on the platform takes, each with its help: `vault.add` and
        `vault.edit` refuse another. None: the plugin says so only where a profile is used."""
        return None

    @classmethod
    def profile_form(cls) -> ProfileForm:
        """What a form asks for a profile on the platform, so the console and a terminal can ask in
        the platform's own words. It refuses nothing: `profile_settings` does."""
        known = cls.profile_settings() or {}
        return ProfileForm(
            settings=tuple(ProfileSetting(n, h, number=None) for n, h in known.items())
        )
