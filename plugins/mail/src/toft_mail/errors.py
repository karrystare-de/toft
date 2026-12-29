"""The mail module's errors (light: no driver). Each names the profile and what was asked for,
never what the server said: its words are its own, and it was sent the secret. Where a way in
needs something of the owner's organisation, the hint says exactly what."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.packages import download_command
from toft.core.shell import word
from toft.dispatch.downloads import listed, shown
from toft.dispatch.http import HttpErrors, NoToken, TokenAccess, status_text
from toft_mail.configs import MailConfig
from toft_mail.settings import LoginKind, OwaSettings

FEATURE = "mail[ews]"
EXCHANGELIB = "5.6.1"  # the version toft is tested with
SHOWN_FOLDERS = 20
_SIGN_IN = "The mail plugin's README, `Sign in once`, has the commands (plugins/mail/README.md)."


def invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


def outside(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.EXTERNAL, code, message, hint)


# -- signing in -----------------------------------------------------------------------------------


def sign_in_required(profile: str) -> HandlerError:
    """SIGN_IN_REQUIRED: `oauth_device`, and nobody has signed in yet. A job asks no one."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "SIGN_IN_REQUIRED",
        f"with profile {profile!r}, nobody has signed in to its mailbox yet, and a call never asks",
        "Sign in once, in a browser, and keep what comes of it as the profile's secret, with "
        f"toft vault edit {word(profile)} --secret -. {_SIGN_IN}",
    )


def token_refused(profile: str, login: LoginKind, answer: NoToken) -> HandlerError:
    """The error for a sign-in Entra ID refused, by OAuth's own word for why."""
    name = word(profile)
    said = f"with profile {profile!r}, {TokenAccess.PLACE} {answer.why}"
    over = ("invalid_grant", "interaction_required", "login_required", "consent_required")
    if login is LoginKind.OAUTH_DEVICE and answer.error in over:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "SIGN_IN_EXPIRED",
            f"{said}: the sign-in it keeps is over, or no longer enough",
            "A sign-in lasts 90 days at most, less when the password changes or an "
            f"administrator ends it. Sign in again: toft vault edit {name} --secret -. {_SIGN_IN}",
        )
    ids = f"`tenant_id` and `client_id` (toft vault show {name})"
    match answer.error:
        case "invalid_client":
            fix = (
                "The client secret is wrong or has run out. Ask the administrator of your "
                "organisation's Entra ID for a new one of the app registration (its value, not "
                f"its id), then: toft vault edit {name} --secret -"
            )
        case "unauthorized_client" | "invalid_request":
            fix = f"Check {ids} against the app registration in Entra ID."
        case _:
            fix = f"Check {ids}, then give the secret again: toft vault edit {name} --secret -"
    return HandlerError(ErrorCategory.PERMISSION, "AUTH_FAILED", said, fix)


def password_refused(profile: str, server: str) -> HandlerError:
    name = word(profile)
    return HandlerError(
        ErrorCategory.PERMISSION,
        "AUTH_FAILED",
        f"with profile {profile!r}, {server} did not accept its user and password",
        f"Check `user` (toft vault show {name}; DOMAIN\\USER as a rule), then give the password "
        f"again: toft vault edit {name} --secret -. A server that takes no NTLM login refuses "
        "every one: its administrator must allow NTLM on Exchange Web Services.",
    )


def _access_denied(profile: str, settings: OwaSettings, said: str) -> HandlerError:
    if settings.login is LoginKind.OAUTH_CLIENT:
        fix = (
            "Ask an Exchange administrator of your organisation for exactly this: RBAC for "
            "Applications in Exchange Online, the role `Application Mail.Read` for the app with a "
            "scope that holds this mailbox. Such a change takes up to 2 hours to hold. It needs no "
            f"Mail.Read in Entra ID, which would open every mailbox. {_SIGN_IN}"
        )
    else:
        fix = (
            "Whoever signed in must be allowed to open this mailbox, and the app registration "
            "needs Microsoft Graph's delegated permission Mail.Read (Mail.Read.Shared for "
            f"another's mailbox). Then sign in again. {_SIGN_IN}"
        )
    show = f"See the profile: toft vault show {word(profile)}."
    return HandlerError(ErrorCategory.PERMISSION, "ACCESS_DENIED", said, f"{fix} {show}")


class MailErrors(HttpErrors):
    """What goes wrong between a job and a mail server of either kind. `fewer` is how the call
    may ask for fewer messages, in options it has (`search.Wanted.fewer`); None for one that asks
    for none, a probe."""

    module = "mail"

    def __init__(self, profile: str, fewer: str | None = None) -> None:
        super().__init__(profile)
        self.fewer, self.less = fewer, fewer or "Run it again"

    def _again(self, said: str) -> str:
        """`said`, a sentence, and how to ask for fewer messages."""
        return said if self.fewer is None else f"{said} {self.fewer}."

    def list_too_long(self, config: MailConfig) -> HandlerError:
        return outside(
            "LIST_TOO_LONG",
            f"with profile {self.profile!r}, finding the messages took longer than "
            f"{config.max_list_s} seconds",
            f"{self.less}, or raise the mail config's `max_list_s`.",
        )

    def no_last_page(self, place: str) -> HandlerError:
        """PAGE_LOOP: a page the server had given before, or more than any mailbox has."""
        return outside(
            "PAGE_LOOP",
            f"with profile {self.profile!r}, the server gives page after page of {place}, and "
            "never the last",
            self._again("Run it again; it may be over by then."),
        )

    def too_large(self, place: str, limit: int, raised_by: str | None) -> HandlerError:
        if raised_by == "max_download_bytes":  # `limit` is what the call had left
            return too_much(self.profile, place)
        return super().too_large(place, limit, raised_by)


class GraphErrors(MailErrors):
    """What goes wrong between a job and Microsoft Graph."""

    server = "Microsoft Graph"
    setting = "graph_url"

    def __init__(self, profile: str, settings: OwaSettings, fewer: str | None = None) -> None:
        super().__init__(profile, fewer)
        self._settings = settings

    def status_refused(self, place: str, status: int, *, login: bool) -> HandlerError:
        said = f"with profile {self.profile!r}, {self.server} answered the request for "
        said += f"{place} with {status_text(status)}"
        if status in (401, 403):
            return _access_denied(self.profile, self._settings, said)
        if status in (404, 410):
            return HandlerError(
                ErrorCategory.NOT_FOUND,
                "MAIL_NOT_FOUND",
                said,
                "It may have been moved or deleted meanwhile: list the messages again (toft mail "
                f"list {word(self.profile)}).",
            )
        if status == 429:
            return outside(
                "RATE_LIMITED",
                said,
                self._again("It takes no more requests for now: run it again in a few minutes."),
            )
        if status >= 500:
            return outside(
                "HTTP_ERROR", said, "It failed on its side: run it again in a few minutes."
            )
        return outside(
            "HTTP_ERROR",
            said,
            f"Check the profile's settings (toft vault show {word(self.profile)}): `mailbox` is "
            "an address in the organisation that `tenant_id` names.",
        )


class EwsErrors(MailErrors):
    """What goes wrong between a job and an organisation's own Exchange server."""

    server = "the Exchange server"
    setting = "server"

    def status_refused(self, place: str, status: int, *, login: bool) -> HandlerError:
        said = f"with profile {self.profile!r}, {self.server} answered the request for "
        said += f"{place} with {status_text(status)}"
        show = f"toft vault show {word(self.profile)}"
        if status == 403:
            return HandlerError(
                ErrorCategory.PERMISSION,
                "ACCESS_DENIED",
                f"with profile {self.profile!r}, {self.server} does not let its user see {place}",
                "Ask your Exchange administrator for exactly this: Exchange Web Services turned "
                "on for the user, and, for a mailbox that is not the user's own, full access to "
                f"it. See which: {show}.",
            )
        if status == 429:
            return outside(
                "RATE_LIMITED",
                f"with profile {self.profile!r}, {self.server} takes no more requests of its user "
                "for now",
                self._again("Run it again in a few minutes."),
            )
        if status >= 500:
            return outside(
                "HTTP_ERROR", said, "It failed on its side: run it again in a few minutes."
            )
        return outside(
            "HTTP_ERROR",
            said,
            f"Check `server` ({show}): the host that answers https://HOST/EWS/Exchange.asmx, "
            "which your Exchange administrator knows.",
        )

    def redirected(self, place: str, status: int, method: str) -> HandlerError:
        return outside(
            "REDIRECTED",
            f"with profile {self.profile!r}, {self.server} sent the request for {place} to another "
            f"address ({status_text(status)}), and the login does not follow it",
            "Give the host that answers for the mailbox itself, which your Exchange "
            f"administrator knows: toft vault edit {word(self.profile)} --settings server=HOST. "
            "A mailbox moved to Exchange Online is a profile on platform owa.",
        )


# -- the mailbox and its folders -----------------------------------------------------------------


def mailbox_not_found(profile: str, server: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "MAILBOX_NOT_FOUND",
        f"with profile {profile!r}, {server} has no such mailbox, or it is none it can open (one "
        "still on your own servers, or a person with no mailbox)",
        f"Check `mailbox` (toft vault show {word(profile)}): its whole address, "
        "NAME@EXAMPLE.COM. A mailbox on your own Exchange servers is a profile on platform ews.",
    )


def own_mailbox_not_found(profile: str, server: str) -> HandlerError:
    """MAILBOX_NOT_FOUND on an Exchange server of the organisation's own."""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "MAILBOX_NOT_FOUND",
        f"with profile {profile!r}, {server} has no such mailbox, or does not let its user open it",
        f"Check `mailbox` (toft vault show {word(profile)}): its whole address, "
        "NAME@EXAMPLE.COM. For a mailbox that is not the user's own, ask your Exchange "
        "administrator for full access to it. One moved to Exchange Online is a profile on "
        "platform owa.",
    )


def own_not_found(profile: str, place: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "MAIL_NOT_FOUND",
        f"with profile {profile!r}, the Exchange server no longer has {place}",
        "It may have been moved or deleted meanwhile: list the messages again (toft mail list "
        f"{word(profile)}).",
    )


def folder_not_found(
    profile: str, asked: str, there: str, names: Sequence[str], inside: Sequence[str] = ()
) -> HandlerError:
    """FOLDER_NOT_FOUND: `asked` is the part of the path that is not in `there` (the path so
    far; none at the top), which holds `names`. `inside` are paths that end in it elsewhere."""
    near = f"Did you mean `{shown(inside[0])}`?" if inside else did_you_mean(asked, names)
    held = f"It holds {listed(names)}." if names else "It holds no folder."
    where = f"in `{there}`" if there else "at the mailbox's top"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FOLDER_NOT_FOUND",
        f"with profile {profile!r}, there is no folder `{asked}` {where}",
        " ".join(p for p in (near, held, "A folder in another is named by its path: "
                                         "--folder Inbox/Invoices.") if p),
    )  # fmt: skip


def too_many_folders(profile: str, there: str, most: int) -> HandlerError:
    where = f"`{there}`" if there else "the mailbox's top"
    return outside(
        "TOO_MANY_FOLDERS",
        f"with profile {profile!r}, {where} holds more than {most:_} folders",
        "Move the messages wanted into a folder of the Inbox, and name that one: --folder "
        "Inbox/Invoices.",
    )


# -- which messages ------------------------------------------------------------------------------


def nothing_matches(what: str, tries: Iterable[str]) -> HandlerError:
    """NOTHING_MATCHES: `what` was looked for, and what may be tried instead."""
    return HandlerError(ErrorCategory.NOT_FOUND, "NOTHING_MATCHES", what, " ".join(tries))


def messages_not_found(profile: str, folder: str, labels: Sequence[str]) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "MESSAGE_NOT_FOUND",
        f"with profile {profile!r}, `{folder}` holds no message {listed(labels)}",
        "A message is looked for in one folder: name the one it is in now (--folder). See what "
        f"is there: toft mail list {word(profile)} --folder {word(folder)}.",
    )


def too_many_messages(profile: str, folder: str, most: int, fewer: str) -> HandlerError:
    return outside(
        "TOO_MANY_MESSAGES",
        f"with profile {profile!r}, `{folder}` holds more than {most:_} messages to look through",
        f"{fewer}, or raise the mail config's `max_messages`.",
    )


def unreadable(profile: str, place: str, why: str) -> HandlerError:
    """ANSWER_UNREADABLE: an answer that is not what the server's own documentation says."""
    return outside(
        "ANSWER_UNREADABLE",
        f"with profile {profile!r}, the answer with {place} {why}",
        f"Check the profile's address (toft vault show {word(profile)}): something else than "
        "Exchange may answer there. Then run it again.",
    )


# -- one attachment ------------------------------------------------------------------------------


def too_many_attachments(profile: str, message: str, most: int) -> HandlerError:
    return outside(
        "TOO_MANY_ATTACHMENTS",
        f"with profile {profile!r}, message {message} has more than {most:_} attachments",
        "Save the ones wanted from the message itself, in Outlook.",
    )


def too_many_found(profile: str, most: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "TOO_MANY_FILES",
        f"with profile {profile!r}, the messages hold more than {most:_} files",
        "Take fewer: --since 30d, --query 'invoice acme' or --attachment '*.csv'.",
    )


def file_too_slow(profile: str, name: str, config: MailConfig) -> HandlerError:
    return outside(
        "FILE_TOO_SLOW",
        f"with profile {profile!r}, {name} took longer than {config.max_file_s} seconds to come",
        "Run it again; for a file that large, raise the mail config's `max_file_s`.",
    )


def too_much(profile: str, name: str) -> HandlerError:
    """TOO_MUCH_DATA while a file comes: the server said it was smaller, or not how large."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "TOO_MUCH_DATA",
        f"with profile {profile!r}, the files come to more than one download brings, {name} with "
        "them",
        "Take fewer (--messages, --attachment '*.csv'), or raise the mail config's "
        "`max_download_bytes`.",
    )


# -- Exchange Web Services -----------------------------------------------------------------------


def exchange_failed(profile: str, place: str, name: str) -> HandlerError:
    """EXCHANGE_ERROR: a failure Exchange has a name for, which is no word of its own."""
    return outside(
        "EXCHANGE_ERROR",
        f"with profile {profile!r}, the Exchange server could not give {place} ({name})",
        "Run it again in a few minutes. If it goes on, tell your Exchange administrator that "
        "name: Microsoft's documentation of Exchange Web Services says what it means.",
    )


def driver_unfamiliar(profile: str, version: str, name: str) -> HandlerError:
    """DRIVER_NOT_SUPPORTED: exchangelib is built otherwise than toft knows it."""
    tested = f"exchangelib=={EXCHANGELIB}"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "DRIVER_NOT_SUPPORTED",
        f"with profile {profile!r}, toft can't hold exchangelib {version} to reading the mailbox, "
        f"and takes nothing from it ({name})",
        f"toft is tested with exchangelib {EXCHANGELIB}: give the runtime that one (toft "
        f"runtimes install NAME --package {word(tested)}).",
    )


def driver_missing() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "DRIVER_MISSING",
        "exchangelib is not installed here, so no ews profile can connect",
        f"A runtime gets {word(FEATURE)} for a profile on ews: download it while online "
        f"({download_command([FEATURE])}) and run the call again.",
    )
