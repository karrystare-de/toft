"""A kit's `Params` as toft's, and back: what the CLI, a notebook and the completion take for a
kit, made from the fields its script declares.

- A plain field stays as it is: its name, type, default and help. One whose name toft uses
  itself is `kit_<name>`.
- The file it reads (`file: input`) is named like every file toft reads: `scope`, `dir` and
  `name`, or `outside` (`FileSource`'s fields). A second input, and one that takes several
  files, keeps its own name and takes `SCOPE:DIR/NAME` or a path outside toft.
- What it writes (`file: output` and `output_dir`) is one target: `to_scope`, `to_dir`,
  `to_name`, `if_exists`, `dry_run` and `allow_classification` (`DownloadInto`'s). Its own
  `force` is `if_exists`, and the yes/no field that makes a kit write (`writes = "fix"`) is
  whether `to_scope` is given.
- A kit with settings takes `profile`, the vault profile that has them.
"""

from __future__ import annotations

import dataclasses
import math
import re
import threading
import types
import typing
from collections.abc import Callable, Mapping
from dataclasses import MISSING, dataclass
from pathlib import Path
from typing import Any, Literal

from toft.core.config import is_union
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import GLOBAL_FLAG_NAMES, Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch.downloads import DownloadInto
from toft.dispatch.files import FileSource
from toft.dispatch.handler import DISPATCH_KEYWORDS
from toft_toolkit.kits import Kit
from toft_toolkit.script import Script, broken, script_of

SOURCE = ("scope", "dir", "name", "outside")
TARGET = tuple(f.name for f in dataclasses.fields(DownloadInto))
PROFILE = "profile"
FORCE = "force"  # a kit's own "replace what is there"
# the names toft gives a meaning of its own: a kit's field of one is `kit_<name>`
_TAKEN = {*SOURCE, *TARGET, PROFILE, *DISPATCH_KEYWORDS, *GLOBAL_FLAG_NAMES}
_PLAIN = (str, int, float, bool)
_GIVEN_AS = re.compile(r"`\w+` \((--?[\w-]+)\)")  # how a kit's hint names a field: `out` (--out)

_making = threading.RLock()
_made: dict[Path, Shape] = {}


@dataclass(frozen=True)
class Plain:
    """A field toft takes and gives the kit as it is: the kit's name for it and toft's."""

    field: str
    own: str
    low: float | None = None  # its lowest and highest value, where the kit says one
    high: float | None = None
    seconds: bool = False  # a time: above 0


@dataclass(frozen=True)
class Input:
    """A field with a file the kit reads. `own` is toft's field for it, None for the one that
    `scope`, `dir` and `name` (or `outside`) name; `required` when the kit can't run without."""

    field: str
    own: str | None
    many: bool = False
    required: bool = False


@dataclass(frozen=True)
class Output:
    """A field with a file the kit writes, or a `folder` it writes into. `by_hand` works its
    value out from the others' when nobody gives one; `required` when nothing does."""

    field: str
    folder: bool
    required: bool
    by_hand: Callable[[Mapping[str, Any]], Any] | None


@dataclass(frozen=True)
class Shape:
    """How a kit's params and toft's go together: the class toft parses (`params_cls`), and
    where each of the kit's fields comes from."""

    kit: Kit
    script: Script
    params_cls: type[Params]
    plain: tuple[Plain, ...]
    inputs: tuple[Input, ...]
    outputs: tuple[Output, ...]
    switch: str | None  # the kit's yes/no field that makes it write
    words: Mapping[str, str]  # a flag of the kit's own command line -> toft's

    @property
    def primary(self) -> Input | None:
        """The input `scope`, `dir` and `name` name."""
        return next((i for i in self.inputs if i.own is None), None)

    @property
    def file(self) -> Output | None:
        """The output `to_name` names: the file the kit has to be told, else its first."""
        files = [o for o in self.outputs if not o.folder]
        return next((o for o in files if o.by_hand is None), files[0] if files else None)

    @property
    def folder(self) -> Output | None:
        return next((o for o in self.outputs if o.folder), None)

    def in_toft(self, text: str) -> str:
        """`text` of the kit's (a help text, a hint), its flags as toft spells them."""
        if not self.words:
            return text
        return _in_toft(text, self.words)

    def check(self, params: Params) -> None:
        """INVALID_PARAMS for a value outside what the kit says a field takes: `process` only
        gets ones that are in it."""
        for item in self.plain:
            problem = out_of_range(getattr(params, item.own), item.low, item.high, item.seconds)
            if problem is not None:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_PARAMS",
                    f"`{item.own}` {problem}",
                    f"Give {item.own} a number that is, or leave it out for the default.",
                )


def out_of_range(value: Any, low: float | None, high: float | None, seconds: bool) -> str | None:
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


def shape_of(kit: Kit) -> Shape:
    """How `kit`'s params are toft's, its script loaded: made once, so that every call of it
    parses one class. Raises what `script_of` raises, KIT_NOT_READY for an interface toft
    can't serve, and KIT_BROKEN for one that breaks its own rules."""
    script = script_of(kit)
    with _making:
        found = _made.get(kit.script)
        if found is None:
            found = _made[kit.script] = _Maker(script).shape()
        return found


def optional(kind: Any) -> Any:
    """`X` for `X | None`, else `kind` itself."""
    if is_union(kind):
        members = [a for a in typing.get_args(kind) if a is not type(None)]
        if len(members) == 1:
            return members[0]
    return kind


def bounds(meta: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """A field's `range`, as the kit gives it."""
    low, high = meta.get("range", (None, None))
    return low, high


class _Maker:
    """Makes one kit's `Shape`: each of its fields in turn, then the profile."""

    def __init__(self, script: Script) -> None:
        self.script, self.kit = script, script.kit
        assert self.kit.marks is not None  # script_of saw to it
        self.marks = self.kit.marks
        self.fields: list[tuple[str, Any, Any]] = []  # toft's class, as make_dataclass takes it
        self.plain: list[Plain] = []
        self.inputs: list[Input] = []
        self.outputs: list[Output] = []
        self.switch: str | None = None
        self.words: dict[str, str] = {}

    def shape(self) -> Shape:
        items = dataclasses.fields(self.script.params_cls)
        self.outputs = [self._output(f) for f in items if f.metadata.get("file") in _OUTPUTS]
        self._refuse_outputs()
        for item in items:
            self._add(item)
        if self.marks.writes is not False:
            self._target()
        if self.marks.platform is not None:
            self._profile()
        cls = dataclasses.make_dataclass(
            f"{self.kit.name.capitalize()}Params",
            [(name, kind, self._translated(f)) for name, kind, f in self.fields],
            bases=(Params,),
            namespace={"__doc__": f"What {self.kit.operation} is given.", "__module__": __name__},
            frozen=True,
            kw_only=True,
        )
        return Shape(
            self.kit, self.script, cls, tuple(self.plain), tuple(self.inputs),
            tuple(self.outputs), self.switch, types.MappingProxyType(self.words),
        )  # fmt: skip

    def _add(self, item: dataclasses.Field[Any]) -> None:
        kind, marked = self.script.params_types[item.name], item.metadata.get("file")
        flags = item.metadata.get("flags") or (f"--{item.name.replace('_', '-')}",)
        if marked in _OUTPUTS:
            named = "--to-scope SCOPE" + ("" if marked == "output_dir" else " --to-name NAME")
            self._word(flags, named)
        elif marked == "input":
            self._input(item, optional(kind), flags)
        elif item.name == self.marks.writes:
            if kind is not bool:
                raise broken(self.kit, f"has a `{item.name}` that is no yes or no")
            self.switch = item.name
            self._word(flags, "--to-scope SCOPE")
        elif item.name == FORCE and self.outputs:
            self._word(flags, "--if-exists overwrite")
        elif marked is not None:
            raise broken(self.kit, f"marks `{item.name}` as a file that is none toft knows")
        else:
            self._plain(item, kind, flags)

    def _word(self, flags: Any, named: str) -> None:
        self.words.update(dict.fromkeys(flags, named))

    # -- each kind of field ---------------------------------------------------------------

    def _plain(self, item: dataclasses.Field[Any], kind: Any, flags: Any) -> None:
        own, meta = self._own(item.name), item.metadata
        kind = self._kind(item, kind)
        low, high = bounds(meta)
        if "by_hand" in meta and item.default is MISSING and item.default_factory is MISSING:
            kind, given = kind | None, {"default": None}
        elif item.default_factory is not MISSING:
            given = {"default_factory": item.default_factory}
        else:
            given = {} if item.default is MISSING else {"default": item.default}
        self.plain.append(Plain(item.name, own, low, high, bool(meta.get("seconds"))))
        self._word(flags, "--" + own.replace("_", "-"))
        text = _sentence(meta.get("help"), item.name)
        if low is not None:
            text = f"{text[:-1]} ({low} to {high})." if text.endswith(".") else text
        more = {"positional": True} if meta.get("positional") else {}
        if meta.get("unrecorded"):
            more["unrecorded"] = True
        self.fields.append((own, kind, dataclasses.field(**given, metadata={"help": text, **more})))

    def _kind(self, item: dataclasses.Field[Any], kind: Any) -> Any:
        """The type toft takes for a plain field: its own, or any text for a choice the kit
        reads itself (`choices: False`)."""
        one = optional(kind)
        if typing.get_origin(one) is Literal and item.metadata.get("choices", True) is False:
            one = str
        many = typing.get_origin(one) is tuple
        items = [a for a in typing.get_args(one) if a is not Ellipsis] if many else [one]
        if not all(k in _PLAIN or typing.get_origin(k) is Literal for k in items):
            raise broken(self.kit, f"has a `{item.name}` of a type toft can't be given")
        return one | None if is_union(kind) else one

    def _input(self, item: dataclasses.Field[Any], kind: Any, flags: Any) -> None:
        needed = item.default is MISSING and item.default_factory is MISSING
        text, positional = item.metadata.get("help"), bool(item.metadata.get("positional"))
        many = typing.get_origin(kind) is tuple
        if (typing.get_args(kind)[0] if many else kind) is not Path:
            raise broken(self.kit, f"has an input `{item.name}` that is no path")
        if not many and not any(i.own is None for i in self.inputs):
            self.inputs.append(Input(item.name, None, required=needed))
            self._word(flags, "--scope SCOPE --name NAME")
            self._source(_sentence(text, item.name), positional=positional)
            return
        own = self._own(item.name)
        self.inputs.append(Input(item.name, own, many, needed))
        self._word(flags, "--" + own.replace("_", "-"))
        meta: dict[str, Any] = {
            "help": f"{_sentence(text, item.name)[:-1]}: SCOPE:DIR/NAME, or a path outside toft.",
            "outside": Outside(scope_paths=True),
        }
        if positional:
            meta["positional"] = True
        one = tuple[OutsidePath, ...] if many else OutsidePath
        default: dict[str, Any] = {} if needed else {"default": () if many else None}
        self.fields.append(
            (
                own,
                one if needed or many else one | None,
                dataclasses.field(**default, metadata=meta),
            )
        )

    def _source(self, text: str, *, positional: bool) -> None:
        """`FileSource`'s fields for the file it reads. It may be left out here, required or
        not: a refusal then says both ways to name one, as every read's does."""
        for f, kind in _fields_of(FileSource, SOURCE):
            meta = dict(f.metadata)
            if not positional:
                meta.pop("positional", None)
            if f.name == "name":
                meta["help"] = f"{text[:-1]}: its name in the scope, or DIR/NAME."
            if f.name == "outside":
                meta["help"] = "A file outside toft, instead of a scope and a name."
            self.fields.append((f.name, kind, _like(f, meta)))

    def _output(self, item: dataclasses.Field[Any]) -> Output:
        if optional(self.script.params_types[item.name]) is not Path:
            raise broken(self.kit, f"has an output `{item.name}` that is no path")
        by_hand = item.metadata.get("by_hand")
        no_default = item.default is MISSING and item.default_factory is MISSING
        return Output(
            item.name,
            item.metadata["file"] == "output_dir",
            required=no_default and by_hand is None,
            by_hand=by_hand,
        )

    def _refuse_outputs(self) -> None:
        """One target serves one folder, or one file the kit must be told and ones it names
        itself."""
        writes = self.marks.writes is not False
        if writes != bool(self.outputs):
            has = "has no output" if writes else "has an output"
            raise broken(self.kit, f"{has}, which `writes` in its pyproject.toml denies")
        told = [o for o in self.outputs if not o.folder and o.by_hand is None]
        if len(told) > 1 or sum(o.folder for o in self.outputs) > 1:
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "KIT_NOT_READY",
                f"kit {self.kit.name} writes to several places, and an operation has one target",
                f"Run it standalone: {self.kit.standalone} --help",
            )

    def _target(self) -> None:
        """`DownloadInto`'s fields. A kit that only writes when it is told to (`writes` names a
        field), or whose outputs all have a default, takes no `to_scope` when it writes
        none."""
        always = self.marks.writes is True and any(o.required or o.by_hand for o in self.outputs)
        file = self._file()
        named = file is not None and file.required and not any(o.folder for o in self.outputs)
        for f, kind in _fields_of(DownloadInto, TARGET):
            meta, needed = dict(f.metadata), None
            if f.name == "to_scope":
                needed = always
                was = [w for w, new in self.words.items() if new.startswith("--to-scope")]
                meta["was"] = {w: self.words[w] for w in was if w.startswith("--")}
                if not always:
                    kind = kind | None
                    meta["help"] = f"{f.metadata['help'][:-1]}; without it the kit writes no file."
            elif f.name == "to_name":
                needed = named
                kind = str if named else kind
                meta["help"] = self._name_help(file)
            elif f.name == "if_exists" and f"--{FORCE}" in self.words:
                meta["was"] = {**meta.get("was", {}), f"--{FORCE}": "--if-exists overwrite"}
            self.fields.append((f.name, kind, _like(f, meta, needed=needed)))

    def _file(self) -> Output | None:
        files = [o for o in self.outputs if not o.folder]
        return next((o for o in files if o.by_hand is None), files[0] if files else None)

    def _name_help(self, file: Output | None) -> str:
        template = "may use the source's {name}, {stem} and {ext}, and {date} and {time}"
        if file is not None and file.by_hand is not None:
            return f"The file's name (default: the kit's own for it); {template}."
        if file is None:
            return f"Each file's name (default: the kit's own for it); {template} ({{name}} is it)."
        text = _sentence(self._help_of(file.field), file.field)[:-1]
        return f"The file to write: {text[0].lower()}{text[1:]}; {template}."

    def _help_of(self, name: str) -> str | None:
        found = next(f for f in dataclasses.fields(self.script.params_cls) if f.name == name)
        return found.metadata.get("help")

    def _profile(self) -> None:
        platform = self.marks.platform
        text = f"The vault profile with the kit's settings (platform {platform})."
        self.fields.append(
            (
                PROFILE,
                str | None,
                dataclasses.field(default=None, metadata={"help": text, "complete": PROFILE}),
            )
        )

    # -- what they share ------------------------------------------------------------------

    def _own(self, name: str) -> str:
        return f"kit_{name}" if name in _TAKEN else name

    def _translated(self, f: Any) -> Any:
        """A field with the kit's flags in its help as toft spells them, once all are known."""
        meta = dict(f.metadata)
        meta["help"] = _in_toft(meta.get("help", ""), self.words)
        return _like(f, meta)


_OUTPUTS = ("output", "output_dir")


def _fields_of(cls: type, names: tuple[str, ...]) -> list[tuple[Any, Any]]:
    kinds = typing.get_type_hints(cls)
    return [(f, kinds[f.name]) for f in dataclasses.fields(cls) if f.name in names]


def _like(f: Any, meta: Mapping[str, Any], *, needed: bool | None = None) -> Any:
    """A new field like `f`, with `meta`; `needed` True takes its default away, False makes it
    None."""
    if needed is False and f.default is MISSING:
        return dataclasses.field(default=None, metadata=dict(meta))
    if needed or (f.default is MISSING and f.default_factory is MISSING):
        return dataclasses.field(metadata=dict(meta))
    if f.default_factory is not MISSING:
        return dataclasses.field(default_factory=f.default_factory, metadata=dict(meta))
    return dataclasses.field(default=f.default, metadata=dict(meta))


def _sentence(text: Any, name: str) -> str:
    """A field's help as toft writes one: a sentence, from the kit's few words."""
    line = " ".join(text.split()) if isinstance(text, str) else ""
    line = (line or name.replace("_", " ")).rstrip(".")
    return f"{line[0].upper()}{line[1:]}."


def _in_toft(text: str, words: Mapping[str, str]) -> str:
    def swap(found: re.Match[str]) -> str:
        return words.get(found[1], found[0])

    flags = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    if not flags:
        return text
    text = _GIVEN_AS.sub(swap, text)
    return re.sub(rf"(?<![\w-])({flags})(?![\w-])", swap, text)
