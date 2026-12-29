"""The httpapi module's errors (light: no request is sent). What every HTTP client says is
`toft.dispatch.http`'s (`HttpErrors`): each names the profile, the place (`page 3`, `the file`)
and the status, never the server's words. Each hint says how to fix it."""

from __future__ import annotations

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch.http import HttpErrors, status_text


def invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


def outside(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.EXTERNAL, code, message, hint)


class ApiErrors(HttpErrors):
    """An API's errors, in this module's words."""

    module = "httpapi"
    server = "the API"
    setting = "base_url"
    less = "Ask for less at a time (paginate with a limit, a filter in params)"

    def too_many_redirects(self, place: str, most: int) -> HandlerError:
        error = super().too_many_redirects(place, most)
        error.hint = "The API sends the call in a circle: check `path` against its documentation."
        return error

    def status_refused(self, place: str, status: int, *, login: bool) -> HandlerError:
        """The error for an answer that is no success. `login`: the profile sends a secret."""
        said = f"with profile {self.profile!r}, the API answered {place} with {status_text(status)}"
        name = word(self.profile)
        if status in (401, 403):
            fix = (
                f"Check how it logs in (its `login`: toft vault show {name}), then give its secret "
                f"again: toft vault edit {name} --secret -. A 403 can also mean this login may not "
                "read that path."
                if login
                else "The profile logs in with nothing. Say how it does: toft vault edit "
                f"{name} --secret - --settings login=bearer"
            )
            return HandlerError(ErrorCategory.PERMISSION, "ACCESS_DENIED", said, fix)
        if status in (404, 410):
            return HandlerError(
                ErrorCategory.NOT_FOUND,
                "HTTP_NOT_FOUND",
                said,
                f"Check `path` and the profile's `base_url` (toft vault show {name}): the path is "
                "added to it.",
            )
        if status == 429:
            return outside(
                "RATE_LIMITED",
                said,
                "The API takes no more requests for now: run it again later, or ask for larger "
                "pages.",
            )
        if status >= 500:
            return outside(
                "HTTP_ERROR", said, "The API failed on its side: run it again in a few minutes."
            )
        return outside(
            "HTTP_ERROR",
            said,
            "The API refused the request: check `method`, `params` and `body` against its "
            "documentation.",
        )
