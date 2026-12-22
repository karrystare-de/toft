"""toft.core.config: frozen, keyword-only configs, validated when they are made."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

import pytest

from toft.core.config import (
    Config,
    ConnectorConfig,
    ModuleConfig,
    at_least,
    matches_type,
    up_to,
)
from toft.core.errors import ErrorCategory, HandlerError


@dataclass(frozen=True, kw_only=True)
class Inner(Config):
    port: int = 1


@dataclass(frozen=True, kw_only=True)
class Outer(Config):
    name: str = "x"
    mode: Literal["a", "b"] = "a"
    tags: tuple[str, ...] = ()
    inner: Inner = Inner()
    opt: str | None = None


def refused(make) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        make()
    assert e.value.code == "INVALID_CONFIG"
    assert e.value.category is ErrorCategory.INVALID_INPUT
    return e.value


def test_a_config_is_frozen_and_keyword_only():
    config = Outer()
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.name = "y"  # type: ignore[misc]
    with pytest.raises(TypeError):
        Inner(2)  # type: ignore[misc]


def test_a_wrongly_typed_field_names_the_class_field_and_expected_type():
    e = refused(lambda: Outer(name=3))
    assert "Outer.name: expected str, got int" in e.message
    assert e.hint == "Set `name` to a value of type str."


def test_a_bool_is_not_an_int():
    refused(lambda: Inner(port=True))
    assert not matches_type(True, int)
    assert not matches_type(True, float)
    assert matches_type(True, bool)


def test_a_nested_config_is_validated():
    refused(lambda: Outer(inner={"port": 1}))
    refused(lambda: Outer(mode="c"))
    assert Outer(tags=("a",), opt=None).to_dict()["inner"] == {"port": 1}


def test_replace_validates_again():
    config = Outer()
    assert config.replace(name="y").name == "y"
    refused(lambda: config.replace(name=1))


def test_module_config_adds_scope_and_catalog():
    assert ModuleConfig().scope is None and ModuleConfig().catalog is None
    assert ModuleConfig(scope="notebooks", catalog="notebook").scope == "notebooks"
    e = refused(lambda: ModuleConfig(catalog=1))
    assert "ModuleConfig.catalog: expected str | None, got int" in e.message


def test_connector_config_is_the_base_for_engine_configs():
    @dataclass(frozen=True, kw_only=True)
    class OracleConfig(ConnectorConfig):
        service: str
        port: int = 1521

    assert issubclass(ConnectorConfig, Config)
    assert OracleConfig.from_dict({"service": "ERP"}) == OracleConfig(service="ERP")
    assert "OracleConfig.port" in refused(lambda: OracleConfig(service="ERP", port="x")).message


def test_a_literal_hint_lists_the_choices_and_suggests_the_closest():
    e = refused(lambda: Outer(mode="aa"))
    assert e.hint == "Set `mode` to one of: a, b. Did you mean `a`?"
    assert "aa" not in e.hint and "aa" not in e.message


def test_from_dict_and_replace_refuse_an_unknown_key_with_the_close_name():
    """An unknown key is never repeated: it could be a value typed in the wrong place (a
    secret, say). The hint names a close field only when there is one, and lists them all."""
    assert Outer.from_dict({"name": "z"}).name == "z"
    e = refused(lambda: Outer.from_dict({"nmae": "z"}))
    assert e.message == "Outer: unknown field"
    assert e.hint == "Did you mean `name`? Valid fields: name, mode, tags, inner, opt."
    e = refused(lambda: Outer.from_dict({"nmae": "z", "S3cretValue": 1, "mdoe": "a"}))
    assert e.message == "Outer: 3 unknown fields"
    assert e.hint.startswith("Did you mean `name`? Did you mean `mode`? Valid fields:")
    assert "S3cretValue" not in e.message + e.hint
    e = refused(lambda: Outer().replace(nmae="z"))
    assert "Did you mean `name`?" in e.hint
    e = refused(lambda: Outer.from_dict({"zzz": "z"}))
    assert e.hint == "Valid fields: name, mode, tags, inner, opt."


def test_bare_mapping_and_sequence_take_any_items():
    assert matches_type({"a": 1}, Mapping) and matches_type([1], Sequence)
    assert not matches_type("s", Sequence)


def test_unresolved_annotations_are_an_internal_error():
    @dataclass(frozen=True, kw_only=True)
    class Bad(Config):
        x: Missing = 1  # noqa: F821

    with pytest.raises(HandlerError) as e:
        Bad()
    assert e.value.code == "CONFIG_TYPES_UNRESOLVED"
    assert e.value.category is ErrorCategory.INTERNAL


def test_from_dict_takes_a_json_list_for_a_tuple_field():
    assert Outer.from_dict({"tags": ["a", "b"]}).tags == ("a", "b")
    e = refused(lambda: Outer.from_dict({"name": ["a"]}))  # only where the field is a tuple
    assert "Outer.name" in e.message
    refused(lambda: Outer.from_dict({"tags": ["a", 1]}))  # the items are still validated


def test_a_list_is_taken_for_a_tuple_field_however_the_config_is_built():
    """Built in Python (`CsvOptions(null_values=["", "NA"])`) or replaced, as from JSON: a
    list where the field is a tuple is taken as the tuple, so the config stays hashable."""
    assert Outer(tags=["a", "b"]).tags == ("a", "b")
    assert Outer().replace(tags=["c"]).tags == ("c",)
    assert hash(Outer(tags=["a"])) == hash(Outer(tags=("a",)))


def test_a_list_of_wrong_items_for_a_tuple_field_is_refused_naming_its_shape():
    e = refused(lambda: Outer(tags=["a", 1]))
    assert "Outer.tags: expected tuple[str, ...], got list of int, str" in e.message
    assert e.hint == 'Set `tags` to a list or tuple of str, e.g. `tags=["id"]`.'


@dataclass(frozen=True, kw_only=True)
class Needs(Config):
    service: str
    port: int = 1521


def test_from_dict_names_a_missing_required_field():
    """A connector config may have fields without a default: a mapping without them is
    INVALID_CONFIG naming each, not a bare TypeError."""
    assert Needs.from_dict({"service": "ERP"}).port == 1521
    e = refused(lambda: Needs.from_dict({"port": 1}))
    assert e.message == "Needs: missing `service`"
    assert e.hint == "Set `service` (str)."


@dataclass(frozen=True, kw_only=True)
class Shapes(Config):
    names: frozenset[str] = frozenset()
    one: tuple[str] = ("a",)


def test_a_list_example_is_offered_only_where_a_list_is_taken():
    e = refused(lambda: Shapes(names=["id"]))  # a list is no set
    assert e.message == "Shapes.names: expected frozenset[str], got list of str"
    assert e.hint == "Set `names` to a value of type frozenset[str]."
    e = refused(lambda: Shapes(one=["a", "b"]))
    assert e.hint == 'Set `one` to a list or tuple of 1 value (str), e.g. `one=["id"]`.'


@dataclass(frozen=True, kw_only=True)
class OneOrMany(Config):
    value: str | int | None | Sequence[str] = None


def test_a_field_that_takes_a_scalar_too_gets_the_list_example_only_for_a_list():
    """A value of no type the field takes (a date) was not meant as a list, when the field
    takes text or a number too: its hint names the field's type, never a list's shape."""
    e = refused(lambda: OneOrMany(value=date(2026, 12, 22)))
    assert e.hint == "Set `value` to a value of type str | int | None | Sequence[str]."
    e = refused(lambda: OneOrMany(value=["a", 1]))  # a list with a wrong item: a list was meant
    assert e.hint == 'Set `value` to a list or tuple of str, e.g. `value=["id"]`.'


@dataclass(frozen=True, kw_only=True)
class Deep(Config):
    groups: tuple[tuple[str, ...], ...] = ()
    pairs: tuple[tuple[str, int], ...] = ()
    inner: Inner = Inner()
    inners: tuple[Inner, ...] = ()
    maybe: Inner | None = None
    either: Inner | dict[str, int] | None = None


def test_from_dict_reads_json_at_any_depth():
    """JSON has no tuples and no configs: a list stands for a tuple and an object for a
    nested config, however deep, so a config read from JSON equals the one built in Python."""
    deep = Deep.from_dict(
        {
            "groups": [["a", "b"], []],
            "pairs": [["a", 1]],
            "inner": {"port": 2},
            "inners": [{"port": 3}, {}],
            "maybe": {"port": 5},
        }
    )
    assert deep == Deep(
        groups=(("a", "b"), ()),
        pairs=(("a", 1),),
        inner=Inner(port=2),
        inners=(Inner(port=3), Inner()),
        maybe=Inner(port=5),
    )
    assert hash(deep) == hash(Deep.from_dict(deep.to_dict()))
    assert Deep.from_dict({"either": {"port": 6}}).either == {"port": 6}  # a dict is taken


def test_a_mapping_of_configs_is_read_from_json():
    @dataclass(frozen=True, kw_only=True)
    class Named(Config):
        by_name: Mapping[str, Inner] = dataclasses.field(default_factory=dict)

    assert Named.from_dict({"by_name": {"a": {"port": 7}}}).by_name == {"a": Inner(port=7)}


def test_a_nested_config_from_json_is_refused_like_its_own():
    e = refused(lambda: Deep.from_dict({"inners": [{"prt": 2}]}))
    assert e.message == "Inner: unknown field"
    assert e.hint.startswith("Did you mean `port`?")
    e = refused(lambda: Deep.from_dict({"inner": {"port": "x"}}))
    assert e.message == "Inner.port: expected int, got str"


def test_nested_lists_are_taken_for_nested_tuples_in_python_too():
    assert Deep(groups=[["a"], ("b",)]).groups == (("a",), ("b",))
    refused(lambda: Deep(inner={"port": 1}))  # only from_dict reads a mapping as a config


def shape_refused(make, name: str) -> None:
    with pytest.raises(HandlerError) as e:
        make()
    assert e.value.code == "CLASS_NOT_FROZEN_KW_ONLY"
    assert e.value.category is ErrorCategory.INTERNAL
    assert e.value.message == f"{name} is not a frozen, keyword-only dataclass"
    assert e.value.hint == f"Decorate {name} with @dataclass(frozen=True, kw_only=True)."


def test_a_config_that_is_not_keyword_only_is_refused():
    @dataclass(frozen=True)
    class Positional(Config):
        port: int = 1

    shape_refused(lambda: Positional(5), "Positional")
    shape_refused(lambda: Positional(port=5), "Positional")
    shape_refused(lambda: Positional.from_dict({"port": 5}), "Positional")


def test_a_config_subclass_without_its_own_dataclass_is_refused():
    class Undecorated(Config):
        port: int = 1

    shape_refused(Undecorated, "Undecorated")
    shape_refused(lambda: Undecorated.from_dict({"port": 5}), "Undecorated")


@dataclass(frozen=True, kw_only=True)
class _Knobs(ConnectorConfig):
    batch: int = 10_000
    timeout_ms: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "batch", 1)


def test_at_least_refuses_a_value_below_with_its_default_as_it_is_typed():
    with pytest.raises(HandlerError) as e:
        _Knobs(batch=0)
    assert (e.value.code, e.value.message) == ("INVALID_CONFIG", "_Knobs.batch must be 1 or more")
    assert e.value.hint == "Set `batch` to 1 or more (default: 10000)."  # not 10_000: JSON
    assert _Knobs(batch=1).batch == 1


@dataclass(frozen=True, kw_only=True)
class _Patient(ConnectorConfig):
    timeout_s: float = 30

    def __post_init__(self) -> None:
        super().__post_init__()
        up_to(self, "timeout_s", 3600)


@pytest.mark.parametrize("seconds", [0, -1, 3600.5, float("nan"), float("inf")])
def test_up_to_refuses_what_is_not_above_zero_and_within_the_most(seconds):
    with pytest.raises(HandlerError) as e:
        _Patient(timeout_s=seconds)
    said = "_Patient.timeout_s must be above 0 and at most 3600"
    assert (e.value.code, e.value.message) == ("INVALID_CONFIG", said)
    assert e.value.hint == "Set `timeout_s` to a number above 0, 3600 at most (default: 30)."


def test_up_to_takes_the_most_itself():
    assert _Patient(timeout_s=3600).timeout_s == 3600 and _Patient(timeout_s=0.5)


def test_field_default_is_a_field_s_default_its_factory_s_or_missing():
    """One place reads a dataclass field's default: describe, describe_config and files'
    options all use it."""
    import dataclasses

    from toft.core.config import field_default

    @dataclasses.dataclass(kw_only=True)
    class Shape:
        name: str
        sides: int = 4
        tags: list[str] = dataclasses.field(default_factory=lambda: ["flat"])

    name, sides, tags = dataclasses.fields(Shape)
    assert field_default(name) is dataclasses.MISSING
    assert field_default(sides) == 4
    assert field_default(tags) == ["flat"] and field_default(tags) is not field_default(tags)
