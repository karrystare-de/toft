"""The notify block: sends a message to Slack, Teams, Telegram, email or a webhook, each
read from <PREFIX>_... settings, so every utility keeps its own prefix. The alerting
utilities carry it (filewatch, jobnotify, notify, uptimewatch).

A carrier imports smtplib, urllib.request and EmailMessage (from email.message).
"""

from __future__ import annotations

import json
import smtplib
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any

from kit_util import EXIT_INPUT, SCRIPT_NAME, Env, Report, bad_input, tls_context

# --- notify block: begin (from template/blocks/notify.py; do not edit) ---
# Every channel reads <PREFIX>_... settings, so each utility keeps its own prefix.

CHANNELS = ("slack", "teams", "telegram", "email", "webhook")
NOTIFY_SETTINGS = {
    "slack": ("SLACK_WEBHOOK",), "teams": ("TEAMS_WEBHOOK",),
    "telegram": ("TELEGRAM_TOKEN", "TELEGRAM_CHAT"), "email": ("SMTP_HOST", "MAIL_TO"),
    "webhook": ("WEBHOOK_URL",)}  # fmt: skip
LEVEL_MARK = {"ok": "OK", "info": "INFO", "fail": "FAILED"}
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *NOTIFY_ERRORS). A carrier's
# prefix is its name in upper case (FILEWATCH_SLACK_WEBHOOK).
NOTIFY_PREFIX = SCRIPT_NAME.upper()
NOTIFY_ERRORS = (
    ("BAD_CHANNEL", EXIT_INPUT, "A channel name is not known.",
     "Use slack, teams, telegram, email or webhook."),
    ("NO_CHANNEL", EXIT_INPUT, "No channel is set up.",
     f"Fill in {NOTIFY_PREFIX}_SLACK_WEBHOOK, {NOTIFY_PREFIX}_TEAMS_WEBHOOK, "
     f"{NOTIFY_PREFIX}_TELEGRAM_TOKEN, {NOTIFY_PREFIX}_SMTP_HOST or {NOTIFY_PREFIX}_WEBHOOK_URL."),
)  # fmt: skip


@dataclass
class Message:
    subject: str
    text: str = ""
    level: str = "info"  # ok, info or fail

    @property
    def title(self) -> str:
        return f"[{LEVEL_MARK.get(self.level, 'INFO')}] {self.subject}"


def configured(env: Env, prefix: str) -> list[str]:
    """The channels whose settings are filled in, in CHANNELS order."""
    return [c for c in CHANNELS if all(env.get(f"{prefix}_{k}") for k in NOTIFY_SETTINGS[c])]


def pick_channels(env: Env, prefix: str, wanted: str) -> list[str]:
    for key in ("SLACK_WEBHOOK", "TEAMS_WEBHOOK", "TELEGRAM_TOKEN", "SMTP_PASSWORD", "WEBHOOK_URL"):
        env.secret(f"{prefix}_{key}")  # scrubbed from every message and output from now on
    ready = configured(env, prefix)
    names = [n.strip().lower() for n in wanted.split(",") if n.strip()] if wanted else ready
    for name in names:
        if name not in CHANNELS:
            raise bad_input("BAD_CHANNEL", f"{name!r} is not a channel.",
                            f"Use {', '.join(CHANNELS)}.")  # fmt: skip
        if name not in ready:
            needs = " and ".join(f"{prefix}_{k}" for k in NOTIFY_SETTINGS[name])
            raise bad_input(
                "MISSING_SETTING", f"The {name} channel is not set up.", f"Set {needs}."
            )
    if not names:
        raise bad_input(
            "NO_CHANNEL",
            "No channel is set up.",
            f"Fill in {prefix}_SLACK_WEBHOOK, {prefix}_TEAMS_WEBHOOK, "
            f"{prefix}_TELEGRAM_TOKEN, {prefix}_SMTP_HOST or {prefix}_WEBHOOK_URL.",
        )
    return names


def open_url(request: Any, timeout: float) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310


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


def send_email(env: Env, prefix: str, message: Message, timeout: float) -> None:
    mode = env.choice(f"{prefix}_SMTP_TLS", ("starttls", "ssl", "none"), "starttls")
    port = env.integer(f"{prefix}_SMTP_PORT", {"ssl": 465, "starttls": 587}.get(mode, 25))
    mail = EmailMessage()
    recipients = env.items(f"{prefix}_MAIL_TO")
    mail["Subject"], mail["To"] = message.title, ", ".join(recipients)
    mail["From"] = env.get(f"{prefix}_MAIL_FROM") or env.get(f"{prefix}_SMTP_USER") or "toft-kit"
    mail.set_content(message.text or message.subject)
    with smtp_connect(env.text(f"{prefix}_SMTP_HOST"), port, mode, timeout) as client:
        user = env.get(f"{prefix}_SMTP_USER")
        if user:
            client.login(user, env.secret(f"{prefix}_SMTP_PASSWORD") or "")
        client.send_message(mail)


def send_one(env: Env, prefix: str, channel: str, message: Message, timeout: float) -> None:
    text = f"{message.title}\n{message.text}".strip()
    if channel == "slack":
        post_json(env.secret(f"{prefix}_SLACK_WEBHOOK") or "", {"text": text}, timeout)
    elif channel == "teams":
        # Teams workflow ("Post to a channel when a webhook request is received") takes an
        # Adaptive Card; the old connector webhooks accept the same body.
        card = {"type": "AdaptiveCard", "version": "1.4", "$schema":
                "http://adaptivecards.io/schemas/adaptive-card.json", "body": [
                    {"type": "TextBlock", "text": message.title, "weight": "Bolder", "wrap": True},
                    {"type": "TextBlock", "text": message.text or " ", "wrap": True,
                     "fontType": "Monospace"}]}  # fmt: skip
        post_json(
            env.secret(f"{prefix}_TEAMS_WEBHOOK") or "",
            {
                "type": "message",
                "attachments": [
                    {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}
                ],
            },
            timeout,
        )
    elif channel == "telegram":
        token = env.secret(f"{prefix}_TELEGRAM_TOKEN") or ""
        post_json(
            f"https://api.telegram.org/bot{token}/sendMessage",
            {"chat_id": env.text(f"{prefix}_TELEGRAM_CHAT"), "text": text[:4000]},
            timeout,
        )
    elif channel == "email":
        send_email(env, prefix, message, timeout)
    else:
        post_json(
            env.secret(f"{prefix}_WEBHOOK_URL") or "",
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


def notify(env: Env, prefix: str, channels: list[str], message: Message,
           report: Report) -> list[dict[str, str]]:  # fmt: skip
    """Send to every channel; one failing channel does not stop the others."""
    timeout = env.seconds(f"{prefix}_NOTIFY_TIMEOUT", 15.0)
    results = []
    for channel in channels:
        try:
            send_one(env, prefix, channel, message, timeout)
            results.append({"channel": channel, "result": "sent"})
        except (OSError, ValueError) as exc:  # URLError, SMTPException and timeouts are OSError
            results.append({"channel": channel, "result": send_failure(exc)})
            report.warn(f"{channel}: not sent ({send_failure(exc)})")
    return results


def all_failed(results: list[dict[str, str]]) -> bool:
    return bool(results) and all(r["result"] != "sent" for r in results)


# --- notify block: end ---
