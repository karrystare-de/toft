"""The secret variables block: which environment variables to hide when a utility shows them,
by name and by the shape of the value. envaudit and snapshot carry it, so a variable one hides
the other hides too.

A name says secret when it holds password, secret, token, key, credential, auth, cookie,
session, private, sig, webhook or dsn, or the word pat (GITHUB_PAT, but not PATH). A value
says secret when it is a token with a known prefix (GitHub, GitLab, Slack, OpenAI, Stripe,
Google, npm, PyPI, Hugging Face, SendGrid, AWS key ids, JWTs), a webhook URL (it works without
a login, so the URL is the secret) or a URL with a login or a secret in its query.

A carrier imports re and kit_util's embedded_secrets and url_login for it.
"""

from __future__ import annotations

import re

from kit_util import embedded_secrets, url_login

# --- secret variables block: begin (from template/blocks/secret_variables.py; do not edit) ---

SECRET_VARIABLE = re.compile(
    r"pass(word|wd)?|pwd|secret|token|key|credential|auth|cookie|session|private|sig|webhook"
    r"|dsn|(?:^|_)pat(?:$|_)",
    re.IGNORECASE,
)
# Names that hold one of the words above but no secret: the current folder and X/SSH sockets.
NOT_SECRET_VARIABLES = frozenset({"PWD", "OLDPWD", "XAUTHORITY", "SSH_AUTH_SOCK", "KEYTIMEOUT"})
_TOKEN = (
    r"(?:gh[pousr]_|github_pat_|glpat-|xox[abposr]-|sk-|sk_live_|rk_live_|AIza|ya29\.|npm_"
    r"|pypi-|hf_|SG\.)[\w.-]{6,}|(?:AKIA|ASIA)[A-Z0-9]{16}"
    r"|eyJ[\w-]{4,}\.eyJ[\w-]{2,}\.[\w-]{8,}"
)
_WEBHOOK = (
    r"https://(?:hooks\.slack\.com/|[\w.-]*webhook\.office\.com/|outlook\.office\.com/webhook/"
    r"|(?:discord|discordapp)\.com/api/webhooks/|chat\.googleapis\.com/|api\.telegram\.org/bot)"
    r"\S*"
)
SECRET_SHAPE = re.compile(rf"^(?:{_TOKEN})$|^{_WEBHOOK}")
# The same shapes inside a line of text, such as a log line.
SECRET_IN_TEXT = re.compile(rf"\b(?:{_TOKEN})|{_WEBHOOK}")


def secret_variable(name: str, extra: tuple[str, ...] = ()) -> bool:
    """Whether a variable of this name carries a secret; ``extra`` adds words to hide."""
    if name.upper() in NOT_SECRET_VARIABLES:
        return False
    lowered = name.lower()
    return bool(SECRET_VARIABLE.search(name)) or any(w.lower() in lowered for w in extra if w)


def secret_value(value: str) -> bool:
    """Whether a value is a secret whatever its name: a token or webhook URL of a known shape,
    or a URL with a login or a secret in its query."""
    value = value.strip()
    if SECRET_SHAPE.search(value):
        return True
    return "://" in value and (bool(url_login(value)[0]) or bool(embedded_secrets(value)))


def hidden_variable(name: str, value: str, extra: tuple[str, ...] = ()) -> bool:
    """Whether to show this variable's value as hidden."""
    return bool(value) and (secret_variable(name, extra) or secret_value(value))


# --- secret variables block: end ---
