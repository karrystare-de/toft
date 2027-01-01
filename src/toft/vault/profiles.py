"""The rules of a profile: its name, its settings (never a secret), its environment and
classification, which session environment may use it, and the environment variables a project
gets from it."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from toft.core import ages
from toft.core.ages import own_stamp, time_of
from toft.core.classification import Classification, strictest
from toft.core.descriptions import refuse_secret
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import validate_tenant_name
from toft.core.personal import own_part
from toft.core.redact import holds_credential, is_secret_name
from toft.core.shell import quoted, word
from toft.vault.catalog import ProfileRow, VaultCatalog

PROFILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
SETTING_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")  # a project's <PREFIX>_<SETTING>
_DIGITS = re.compile(r"[0-9]{1,18}")
SCALARS = (str, int, float, bool)
DEFAULT_CLASSIFICATION = Classification.INTERNAL
ADD_HINT = "toft vault add NAME --platform PLATFORM"
# what names a credential in a setting's name (`is_credential_name`)
_WORDS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+")
_CREDENTIAL_WORDS = frozenset(
    {"pw", "pwd", "passcode", "key", "apikey", "userpass", "credential", "credentials"}
)
_CREDENTIAL_STARTS = ("pass", "auth")
_CREDENTIAL_PARTS = ("secret", "token")


def timestamp() -> str:
    """Now, for a change of a profile: it tells this one from every other, and its time is as run
    history writes when a run began (`ages.time_of`), so a test is told from a later change."""
    return own_stamp(ages.now())


def _invalid(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


def _secret_in_settings(message: str) -> HandlerError:
    return _invalid(
        "SECRET_IN_SETTINGS",
        message,
        "Give the credential with --secret - (typed hidden; in Python, the parameter `secret`), "
        "which the vault keeps in the OS keyring, and keep only its plain parts in the settings: "
        "--settings host=db1 --settings user=app.",
    )


def _count(items: list[str], what: str) -> str:
    return f"a {what} is" if len(items) == 1 else f"{len(items)} {what}s are"


def check_profile_name(name: str) -> str:
    """A profile's name, or INVALID_NAME stating the rule (never repeating what was typed). One
    that looks like a token is SECRET_IN_TEXT here, before a row has it: its artifact's register
    refuses it too, and by then the catalog's file holds it."""
    if not PROFILE_NAME.fullmatch(name):
        raise _invalid(
            "INVALID_NAME",
            "the profile's name breaks the name rule",
            "A profile's name is 1-64 letters, digits, '_', '.' or '-', starting with a letter "
            "or digit, e.g. erp-prod.",
        )
    refuse_secret(name, "name")
    return name


def set_secret(name: str) -> str:
    """The command that sets profile `name`'s secret, typed hidden."""
    return f"toft vault edit {name} --secret -"


def set_settings(name: str, settings: Sequence[str]) -> str:
    """The command that gives profile `name` each of `settings`."""
    given = " ".join(f"--settings {one}=VALUE" for one in settings)
    return f"toft vault edit {name} {given}"


def without_settings(name: str, settings: Sequence[str]) -> str:
    """The command that takes each of `settings` away from profile `name`."""
    each = [f"{one}=null" if word(one) == one else quoted(f"{one}=null") for one in settings]
    return " ".join([f"toft vault edit {name}", *(f"--settings {one}" for one in each)])


# `erp-prod`, `proddb01`, `production`, and `prd` as a word (`erp-prd`, `prd01`); no `product`, and
# none that says it is before or beside it (`preprod`, `sub-prod`). `no`, `sub` and `re` end other
# words too (`storeprod`, `pubsub-prod`), so they count as words alone
_BESIDE = ("pre", "non", "not", "(?<![a-z])no", "(?<![a-z])sub", "(?<![a-z])re")
_PROD = re.compile(
    "".join(f"(?<!{one})(?<!{one}[-_. ])" for one in _BESIDE)
    + r"(?:prod(?!u(?!ction))|(?<![a-z])prd(?![a-z]))"
)


def says_production(name: str, settings: Mapping[str, Any]) -> str | None:
    """What of a profile says that it is of production: its `name`, or the setting that does."""
    told = {"name": name, **settings}
    return next(
        (k for k, v in told.items() if isinstance(v, str) and _PROD.search(v.lower())), None
    )


def check_environment_name(environment: str | None) -> str | None:
    """A profile's environment is an environment name (the tenant name rule); '' or None:
    none, so every session uses it. The CLI's flag is `--tag` (`--environment` is the
    session's own). One that looks like a token is refused as a name is (SECRET_IN_TEXT): it is
    listed and shown."""
    if not environment:
        return None
    refuse_secret(environment, "tag")
    return validate_tenant_name(environment, "the tag (an environment name)")


def is_credential_name(name: str) -> bool:
    """Whether a setting's name names a credential: one core redacts (`is_secret_name`); one
    holding `secret` or `token` anywhere; or one with a word (split at `_`, `-`, `.` and
    camelCase) that is pw, pwd, passcode, key, apikey, userpass or credential(s), or starts
    with pass or auth. `keyspace`, `service_name` and `keystore_path` are settings."""
    lower = name.lower()
    if is_secret_name(name) or any(part in lower for part in _CREDENTIAL_PARTS):
        return True
    words = (word.lower() for word in _WORDS.findall(name))
    return any(w in _CREDENTIAL_WORDS or w.startswith(_CREDENTIAL_STARTS) for w in words)


def check_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Settings a profile may keep: names, scalar values, and no credential, by its name or by
    its value (SECRET_IN_SETTINGS: a credential goes to the secret, `--secret -`). Errors name
    a key only once it is known to be a plain name, and never a value."""
    bad = [k for k in settings if not SETTING_NAME.fullmatch(k)]
    if bad:  # never repeated: a name typed wrong may be a value typed in the wrong place
        raise _invalid(
            "INVALID_PARAMS",
            f"{_count(bad, 'setting name')} not letters, digits and _ only",
            "Name each setting like host or service_name: a project gets it as the variable "
            "<PREFIX>_<SETTING>.",
        )
    if any(holds_credential(k) for k in settings):
        raise _secret_in_settings("a setting's name looks like a secret")
    secrets = sorted(k for k in settings if is_credential_name(k))
    if secrets:
        named = ", ".join(f"`{k}`" for k in secrets)
        raise _secret_in_settings(f"settings never hold a secret, and {named} names one")
    held = sorted(k for k, v in settings.items() if isinstance(v, str) and holds_credential(v))
    if held:
        named = ", ".join(f"`{k}`" for k in held)
        raise _secret_in_settings(
            f"settings never hold a secret, and the value of {named} holds a credential (a URL "
            "with a login, a connection string or a token)"
        )
    by_variable: dict[str, list[str]] = {}
    for k in settings:
        by_variable.setdefault(k.upper(), []).append(k)
    twins = [sorted(names) for names in by_variable.values() if len(names) > 1]
    if twins:
        first = twins[0]
        raise _invalid(
            "SETTING_NAME_CLASH",
            "settings "
            + " and ".join(f"`{k}`" for k in first)
            + " differ only in case, and would both be one variable",
            f"Keep one: both become <PREFIX>_{first[0].upper()}. To rename a profile's "
            "setting, remove the old name in the same edit: --settings OLD=null --settings "
            "NEW=VALUE.",
        )
    nested = sorted(k for k, v in settings.items() if not isinstance(v, SCALARS))
    if nested:
        raise _invalid(
            "INVALID_PARAMS",
            f"settings take one text, number or true/false each, not: {', '.join(nested)}",
            "Give each setting one value, e.g. --settings host=db1 --settings port=1521.",
        )
    return dict(settings)


def lacking(form: Mapping[str, Any], settings: Mapping[str, Any]) -> list[str]:
    """The settings that a platform's form needs and `settings` has not. Those that stand for one do
    so together (`host` and `service` for `dsn`): with one of them given, the rest of them is
    missing. The console's form goes by the same rule: `lacks.json` holds what both say."""
    found: list[str] = []
    for one in form["settings"]:
        if not one["required"] or _is_given(settings, one["name"]):
            continue
        for_it = [other["name"] for other in form["more"] if one["name"] in other["stands_for"]]
        left = [name for name in for_it if not _is_given(settings, name)]
        found += [one["name"]] if left == for_it else left
    return list(dict.fromkeys(found))


def by_form(form: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, Any]:
    """`settings`, each as its platform's form says that it is: a text (`user=1234` is the login
    "1234"), or a whole number, also one that came as text. One that the form doesn't name, or
    doesn't say it of, is as it was given, and so is what can be no number."""
    out: dict[str, Any] = {}
    for name, value in settings.items():
        number = _is_number(form, name)
        if number is False and isinstance(value, bool | int | float):
            value = json.dumps(value)  # as it was typed: `true`, 1234, 2.5
        elif number and isinstance(value, str) and _DIGITS.fullmatch(value.strip()):
            value = int(value)
        out[name] = value
    return out


def checked_by_form(form: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, Any]:
    """`settings` as `by_form` has them, or SETTINGS_INVALID for those that can be no number where
    the platform says that they are one. `vault.test` says which numbers do."""
    out = by_form(form, settings)
    if not (wrong := of_another_kind(form, out)):
        return out
    are = "is a whole number" if len(wrong) == 1 else "are whole numbers"
    help_of = {one["name"]: one["help"] for one in (*form["settings"], *form["more"])}
    about = " ".join(f"`{name}`: {help_of[name]}" for name in wrong if help_of.get(name))
    given = " ".join(f"--settings {name}=VALUE" for name in wrong)
    raise _invalid(
        "SETTINGS_INVALID",
        f"{', '.join(f'`{name}`' for name in wrong)} {are}, 0 or more, and what was given is not",
        f"Give digits alone: {given}. {about}".rstrip(),
    )


def of_another_kind(form: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, str]:
    """The `settings` whose value is of another kind than the platform's form says, each with the
    kind that it says, in words."""
    found: dict[str, str] = {}
    for name, value in settings.items():
        number = _is_number(form, name)
        if number and (type(value) is not int or value < 0):  # a bool is an int as well
            found[name] = "a whole number, 0 or more"
        elif number is False and not isinstance(value, str):
            found[name] = "a text"
    return found


def _is_number(form: Mapping[str, Any], name: str) -> bool | None:
    """Whether the form says of setting `name` that it is a whole number, and not a text; None when
    it doesn't say."""
    known = {one["name"]: one["number"] for one in (*form["settings"], *form["more"])}
    said = known.get(name, known.get(f"{name.partition('_')[0]}_NAME"))
    return None if said is None else bool(said)


def _is_given(settings: Mapping[str, Any], name: str) -> bool:
    return settings.get(name) not in (None, "")


def merged(old: Mapping[str, Any], changes: Mapping[str, Any]) -> dict[str, Any]:
    """`old` with `changes` applied: a key with None is removed (`vault.edit`)."""
    out = {**old, **changes}
    return {k: v for k, v in out.items() if v is not None}


def default_classification(
    environment: str | None, by_environment: Mapping[str, Classification]
) -> Classification:
    """A new profile's classification when it is given none: by its environment, or
    internal."""
    if not environment:
        return DEFAULT_CLASSIFICATION
    return by_environment.get(environment, DEFAULT_CLASSIFICATION)


def raised(
    level: Classification, environment: str | None, by: Mapping[str, Classification]
) -> Classification:
    """`level` after the profile moves to `environment`: never lowered, raised to the
    environment's default when that is stricter (lower it on purpose with --classification)."""
    return strictest(level, default_classification(environment, by))


def check_environment(row: ProfileRow, environment: str | None) -> ProfileRow:
    """`row`, if a session with `environment` may use it: a profile with no environment
    resolves in every session, one with an environment only in a session of it (running
    against `prod` is a deliberate choice). PROFILE_WRONG_ENVIRONMENT otherwise."""
    if row.environment is None or row.environment == environment:
        return row
    session = f"this session's is {environment!r}" if environment else "this session has none"
    env = row.environment
    raise HandlerError(
        ErrorCategory.PERMISSION,
        "PROFILE_WRONG_ENVIRONMENT",
        f"profile {row.name!r} is for environment {env!r}, and {session}",
        f"Run it in that environment on purpose: --environment {env} (in Python: "
        f"toft.init(environment={env!r}), or set TOFT_ENVIRONMENT={env}).",
    )


def find(cat: VaultCatalog, name: str) -> ProfileRow:
    """The active profile `name`; PROFILE_ARCHIVED or PROFILE_NOT_FOUND (with a close name)."""
    row = cat.active(name)
    if row is not None:
        return row
    gone = cat.archived(name)
    if gone is not None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "PROFILE_ARCHIVED",
            f"profile {name!r} was archived ({time_of(gone.archived_at)})",
            f"Add it again to use the name: toft vault add {name} --platform {gone.platform}",
        )
    near = did_you_mean(name, cat.names())
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "PROFILE_NOT_FOUND",
        f"no profile {name!r}",
        f"{near} See them: toft vault list; add one: {ADD_HINT}".lstrip(),
    )


def not_copied(name: str) -> HandlerError:
    """PERSONAL_NOT_COPIED: a call in a tenant named one of personal's profiles
    (`personal:NAME`), and a tenant's runs and jobs use only its own (Copy to use)."""
    theirs = own_part(name)
    return HandlerError(
        ErrorCategory.PERMISSION,
        "PERSONAL_NOT_COPIED",
        f"a tenant's runs and jobs use only its own profiles, and `{name}` is personal's",
        f"Add it here and use that: toft vault add {theirs} --platform PLATFORM. Or bring in all "
        "of personal's and their secrets at once: toft --tenant personal vault export --path "
        "FILE, then toft vault import --path FILE --on-conflict skip.",
    )


SUMMARY = (
    "name",
    "platform",
    "environment",
    "classification",
    "settings",
    "connector",
    "has_secret",
    "id",
    "artifact_id",
    "created_at",
    "updated_at",
)


def summary(row: ProfileRow) -> dict[str, Any]:
    """What a report says about a profile: never its secret, only whether it has one."""
    data = row.to_dict()
    return {k: data[k] for k in SUMMARY}


def env_text(value: Any) -> str:
    """A setting as an environment variable's text (true/false for a boolean)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def env_clash(variable: str, first: tuple[str, str], second: tuple[str, str]) -> HandlerError:
    """SECRET_ENV_CLASH: two (prefix, profile) pairs give the same variable; never a value."""
    (p1, n1), (p2, n2) = first, second
    return _invalid(
        "SECRET_ENV_CLASH",
        f"variable {variable} would come from both {p1} (profile {n1!r}) and {p2} (profile {n2!r})",
        "Change a prefix in the project's secrets (then approve them again: toft storage "
        "approve_secrets SCOPE), or rename the setting, so each variable comes from one "
        "profile.",
    )


def secret_env(prefix: str, row: ProfileRow, secret: str | None) -> dict[str, str]:
    """A project's variables from one profile: `<PREFIX>_<SETTING>` (the setting's name in
    upper case) for each setting, and `<PREFIX>_SECRET` when it has a secret."""
    env = {f"{prefix}_{k.upper()}": env_text(v) for k, v in row.settings.items()}
    if secret is not None:
        env[f"{prefix}_SECRET"] = secret
    return env
