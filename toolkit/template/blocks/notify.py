"""The notify block: sends a message to Slack, Teams, Telegram, email or a webhook, each
read from the carrier's own settings (FILEWATCH_SLACK_WEBHOOK). The alerting utilities carry
it (filewatch, jobnotify, notify, uptimewatch).

A carrier imports smtplib, urllib.request, EmailMessage (from email.message) and StrEnum.
"""

from __future__ import annotations

import json
import smtplib
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from enum import StrEnum
from typing import Any

from kit_util import EXIT_INPUT, SCRIPT_NAME, Env, Report, bad_input, open_url, tls_context

# --- notify block: begin (from template/blocks/notify.py; do not edit) ---
# Every channel reads the carrier's own settings: its name in upper case, then the key.
NOTIFY_PREFIX = SCRIPT_NAME.upper()


@dataclass(frozen=True)
class Channel:
    needs: tuple[str, ...]  # the settings it cannot go without; hints name the first
    secret: str  # the setting scrubbed from every message and output


# The one table of channels: add a channel here, and its sending in send_one.
CHANNELS = {
    "slack": Channel(("SLACK_WEBHOOK",), "SLACK_WEBHOOK"),
    "teams": Channel(("TEAMS_WEBHOOK",), "TEAMS_WEBHOOK"),
    "telegram": Channel(("TELEGRAM_TOKEN", "TELEGRAM_CHAT"), "TELEGRAM_TOKEN"),
    "email": Channel(("SMTP_HOST", "MAIL_TO"), "SMTP_PASSWORD"),
    "webhook": Channel(("WEBHOOK_URL",), "WEBHOOK_URL"),
}
BAD_CHANNEL_HINT = f"Use one of {', '.join(CHANNELS)}."
NO_CHANNEL_HINT = "Fill in one of " + ", ".join(
    f"{NOTIFY_PREFIX}_{channel.needs[0]}" for channel in CHANNELS.values()
)
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *NOTIFY_ERRORS).
NOTIFY_ERRORS = (
    ("BAD_CHANNEL", EXIT_INPUT, "A channel name is not known.", BAD_CHANNEL_HINT),
    ("NO_CHANNEL", EXIT_INPUT, "No channel is set up.", f"{NO_CHANNEL_HINT}."),
)


class Level(StrEnum):
    OK = "ok"
    INFO = "info"
    FAIL = "fail"


LEVEL_MARK = {Level.OK: "OK", Level.INFO: "INFO", Level.FAIL: "FAILED"}


@dataclass
class Message:
    subject: str
    text: str = ""
    level: Level = Level.INFO

    @property
    def title(self) -> str:
        return f"[{LEVEL_MARK[self.level]}] {self.subject}"


def configured(env: Env) -> list[str]:
    """The channels whose settings are filled in, in CHANNELS order."""
    return [
        name
        for name, channel in CHANNELS.items()
        if all(env.get(f"{NOTIFY_PREFIX}_{key}") for key in channel.needs)
    ]


def pick_channels(env: Env, wanted: str) -> list[str]:
    for channel in CHANNELS.values():
        env.secret(f"{NOTIFY_PREFIX}_{channel.secret}")  # scrubbed from now on
    ready = configured(env)
    names = [n.strip().lower() for n in wanted.split(",") if n.strip()] if wanted else ready
    for name in names:
        if name not in CHANNELS:
            raise bad_input("BAD_CHANNEL", f"{name!r} is not a channel.", BAD_CHANNEL_HINT)
        if name not in ready:
            needs = " and ".join(f"{NOTIFY_PREFIX}_{k}" for k in CHANNELS[name].needs)
            raise bad_input(
                "MISSING_SETTING", f"The {name} channel is not set up.", f"Set {needs}."
            )
    if not names:
        raise bad_input("NO_CHANNEL", "No channel is set up.", f"{NO_CHANNEL_HINT}.")
    return names


def post_json(url: str, body: Any, timeout: float) -> None:
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json"})  # fmt: skip
    with open_url(request, timeout) as response:
        response.read()


def smtp_connect(host: str, port: int, mode: str, timeout: float) -> Any:
    context = tls_context()
    if mode == "ssl":
        return smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
    client = smtplib.SMTP(host, port, timeout=timeout)
    if mode == "starttls":
        client.starttls(context=context)
    return client


def send_email(env: Env, message: Message, timeout: float) -> None:
    mode = env.choice(f"{NOTIFY_PREFIX}_SMTP_TLS", ("starttls", "ssl", "none"), "starttls")
    port = env.integer(f"{NOTIFY_PREFIX}_SMTP_PORT", {"ssl": 465, "starttls": 587}.get(mode, 25))
    mail = EmailMessage()
    recipients = env.items(f"{NOTIFY_PREFIX}_MAIL_TO")
    mail["Subject"], mail["To"] = message.title, ", ".join(recipients)
    sender = env.get(f"{NOTIFY_PREFIX}_MAIL_FROM") or env.get(f"{NOTIFY_PREFIX}_SMTP_USER")
    mail["From"] = sender or "toft-kit"
    mail.set_content(message.text or message.subject)
    with smtp_connect(env.text(f"{NOTIFY_PREFIX}_SMTP_HOST"), port, mode, timeout) as client:
        user = env.get(f"{NOTIFY_PREFIX}_SMTP_USER")
        if user:
            client.login(user, env.secret(f"{NOTIFY_PREFIX}_SMTP_PASSWORD") or "")
        client.send_message(mail)


def send_one(env: Env, channel: str, message: Message, timeout: float) -> None:
    text = f"{message.title}\n{message.text}".strip()
    if channel == "slack":
        post_json(env.secret(f"{NOTIFY_PREFIX}_SLACK_WEBHOOK") or "", {"text": text}, timeout)
    elif channel == "teams":
        # Teams workflow ("Post to a channel when a webhook request is received") takes an
        # Adaptive Card; the old connector webhooks accept the same body.
        card = {"type": "AdaptiveCard", "version": "1.4", "$schema":
                "http://adaptivecards.io/schemas/adaptive-card.json", "body": [
                    {"type": "TextBlock", "text": message.title, "weight": "Bolder", "wrap": True},
                    {"type": "TextBlock", "text": message.text or " ", "wrap": True,
                     "fontType": "Monospace"}]}  # fmt: skip
        post_json(
            env.secret(f"{NOTIFY_PREFIX}_TEAMS_WEBHOOK") or "",
            {
                "type": "message",
                "attachments": [
                    {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}
                ],
            },
            timeout,
        )
    elif channel == "telegram":
        token = env.secret(f"{NOTIFY_PREFIX}_TELEGRAM_TOKEN") or ""
        post_json(
            f"https://api.telegram.org/bot{token}/sendMessage",
            {"chat_id": env.text(f"{NOTIFY_PREFIX}_TELEGRAM_CHAT"), "text": text[:4000]},
            timeout,
        )
    elif channel == "email":
        send_email(env, message, timeout)
    else:
        post_json(
            env.secret(f"{NOTIFY_PREFIX}_WEBHOOK_URL") or "",
            {"subject": message.subject, "level": message.level, "text": message.text},
            timeout,
        )


def send_failure(exc: BaseException) -> str:
    """Why a send failed, without the URL (webhook URLs carry their token)."""
    status = getattr(exc, "code", None)
    if isinstance(status, int):
        return f"HTTP {status}"
    reason = getattr(exc, "reason", None) or getattr(exc, "smtp_error", None)
    if isinstance(reason, bytes):
        reason = reason.decode("utf-8", "replace")
    return f"{type(exc).__name__}: {reason}" if reason else type(exc).__name__


def notify(env: Env, channels: list[str], message: Message, report: Report) -> list[dict[str, str]]:
    """Send to every channel; one failing channel does not stop the others."""
    timeout = env.seconds(f"{NOTIFY_PREFIX}_NOTIFY_TIMEOUT", 15.0)
    results = []
    for channel in channels:
        try:
            send_one(env, channel, message, timeout)
            results.append({"channel": channel, "result": "sent"})
        except (OSError, ValueError) as exc:  # URLError, SMTPException and timeouts are OSError
            results.append({"channel": channel, "result": send_failure(exc)})
            report.warn(f"{channel}: not sent ({send_failure(exc)})")
    return results


def all_failed(results: list[dict[str, str]]) -> bool:
    return bool(results) and all(r["result"] != "sent" for r in results)


# --- notify block: end ---
