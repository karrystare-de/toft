"""Params of the httpapi module's operations (light: no request is sent)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.classification import Classification
from toft.core.params import Params
from toft.dispatch.files import FileFormat, FileTarget, JsonOptions, ReadOptions
from toft_httpapi.configs import Paginate

PROFILE = {
    "help": "The profile: one on the http platform.",
    "positional": True,
    "complete": "profile",
}
Method = Literal["GET", "POST"]


@dataclass(frozen=True, kw_only=True)
class ProbeParams(Params):
    profile: str = field(metadata=PROFILE)


@dataclass(frozen=True, kw_only=True)
class RequestParams(Params):
    """What a request is made of. Run history keeps the names in `params`, how much `body`
    holds and no bind's value: a key typed in the wrong place is in none of them."""

    profile: str = field(metadata=PROFILE)
    path: str = field(
        metadata={
            "help": "The path, added to the profile's base_url, e.g. v1/orders or "
            "v1/branches/{{branch}}/orders. {{name}} is filled from binds, {{lookup:NAME}} "
            "from a lookup.",
            "positional": True,
        }
    )
    method: Method = field(
        default="GET", metadata={"help": "GET, or POST for an API that is asked with a body."}
    )
    params: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "The query's parameters, e.g. since=2026-01-01; a list gives one more than "
            "once.",
            "names_only": True,
        },
    )
    body: Mapping[str, Any] | Sequence[Any] | None = field(
        default=None,
        metadata={"help": "The body of a POST: a JSON object or a list.", "unrecorded": True},
    )
    binds: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "The values of the {{name}}s in path, params and body, by name, e.g. "
            "branch=HN: text, numbers, true/false or null. Run history, logs and errors never "
            "keep them."
        },
    )
    repeat_post: bool = field(
        default=False,
        metadata={
            "help": "This POST only reads, so it may be sent again after a 429, a 5xx or a "
            "dropped connection, as a GET is."
        },
    )


@dataclass(frozen=True, kw_only=True)
class SourceParams(ReadOptions, RequestParams):
    """What the fetch verbs read: a request, how its next page is asked for, and how the
    answer is read."""

    paginate: Paginate | dict[str, Any] | None = field(
        default=None,
        metadata={
            "help": "How the next page is asked for, as JSON (default: there is one page), e.g. "
            '{"style": "link_header"}, {"style": "cursor", "path": "meta.next", "param": '
            '"cursor"}, {"style": "offset", "param": "offset", "limit_param": "limit"} or '
            '{"style": "page", "param": "page"}.'
        },
    )
    format: FileFormat | None = field(
        default=None,
        metadata={
            "help": "The answer is a file of this format: download it, then read it with files' "
            "options (csv, excel, ...). Default: JSON pages."
        },
    )

    def paging(self) -> Paginate | None:
        value = self.paginate
        return Paginate.from_dict(value) if isinstance(value, Mapping) else value

    def json_options(self) -> JsonOptions:
        return self.json if isinstance(self.json, JsonOptions) else JsonOptions.from_dict(self.json)


@dataclass(frozen=True, kw_only=True)
class DownloadParams(RequestParams, FileTarget):
    """`httpapi.download`'s: a request, and where its file goes."""

    to_name: str | None = field(
        default=None,
        metadata={
            "help": "The file name (default: the name the API gives in Content-Disposition, else "
            "the path's last part). May use {date}, {time} and {run_id}, and that name's "
            "{name}, {stem} and {ext}."
        },
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Write into a scope below the profile's level, up to this one, for this call."
        },
    )
