"""Tests for checking a schema against the TypedDict it declares."""

import collections.abc
import datetime
import sys
import decimal
import enum
from typing import Any, Callable, Dict, Generic, List, Literal, Optional, Type, TypeVar, Union

import pytest
from typing_extensions import Annotated, NotRequired, TypedDict

import halogen
from halogen.typing import find_mismatches

from tests.typed.stub_fixtures import postponed


class PersonData(TypedDict):
    name: str
    age: int


class Person(halogen.Schema[PersonData]):
    name = halogen.Attr(halogen.types.String())
    age = halogen.Attr(halogen.types.Int())


def test_find_mismatches_empty_when_typed_dict_matches_schema() -> None:
    mismatches = find_mismatches(Person)

    assert mismatches == []


class NameOnlyData(TypedDict):
    name: str


def test_find_mismatches_reports_attribute_missing_from_typed_dict() -> None:
    class Partial(halogen.Schema[NameOnlyData]):
        name = halogen.Attr(halogen.types.String())
        age = halogen.Attr(halogen.types.Int())

    mismatches = find_mismatches(Partial)

    assert mismatches == ["NameOnlyData lacks key 'age'."]


def test_find_mismatches_reports_key_the_schema_does_not_return() -> None:
    class NameOnly(halogen.Schema[PersonData]):
        name = halogen.Attr(halogen.types.String())

    mismatches = find_mismatches(NameOnly)

    assert mismatches == ["PersonData has key 'age', which NameOnly does not return."]


def test_find_mismatches_ignores_links_because_deserialize_skips_them() -> None:
    class Linked(halogen.Schema[PersonData]):
        self = halogen.Link(attr=lambda value: "/people/1")
        name = halogen.Attr(halogen.types.String())
        age = halogen.Attr(halogen.types.Int())

    mismatches = find_mismatches(Linked)

    assert mismatches == []


def test_find_mismatches_reports_schema_without_typed_dict() -> None:
    class Untyped(halogen.Schema):
        name = halogen.Attr(halogen.types.String())

    mismatches = find_mismatches(Untyped)

    assert mismatches == ["Untyped declares no TypedDict."]


class OptionalAgeData(TypedDict):
    name: str
    age: NotRequired[int]


def test_find_mismatches_reports_optional_attribute_typed_as_required() -> None:
    class OptionalAge(halogen.Schema[PersonData]):
        name = halogen.Attr(halogen.types.String())
        age = halogen.Attr(halogen.types.Int(), required=False)

    mismatches = find_mismatches(OptionalAge)

    assert mismatches == ["PersonData key 'age' must be NotRequired: OptionalAge may leave it out."]


def test_find_mismatches_reports_required_attribute_typed_as_not_required() -> None:
    class RequiredAge(halogen.Schema[OptionalAgeData]):
        name = halogen.Attr(halogen.types.String())
        age = halogen.Attr(halogen.types.Int())

    mismatches = find_mismatches(RequiredAge)

    assert mismatches == ["OptionalAgeData key 'age' must be required: RequiredAge always returns it."]


def test_find_mismatches_treats_attribute_with_default_as_always_returned() -> None:
    class DefaultAge(halogen.Schema[PersonData]):
        name = halogen.Attr(halogen.types.String())
        age = halogen.Attr(halogen.types.Int(), required=False, default=18)

    mismatches = find_mismatches(DefaultAge)

    assert mismatches == []


def test_find_mismatches_reports_key_with_other_type_than_attribute() -> None:
    class NumericName(halogen.Schema[PersonData]):
        name = halogen.Attr(halogen.types.Int())
        age = halogen.Attr(halogen.types.Int())

    mismatches = find_mismatches(NumericName)

    assert mismatches == ["PersonData key 'name' is str, but NumericName returns int."]


class Colour(enum.Enum):
    RED = "red"


class Money:
    def __init__(self, currency: str, amount: decimal.Decimal) -> None:
        self.currency = currency
        self.amount = amount


def _single_value_schema(attr: halogen.Attr, annotation: Any) -> Type[halogen.Schema]:
    typed_dict = TypedDict("ValueData", {"value": annotation})  # type: ignore[misc]

    class Value(halogen.Schema[typed_dict]):  # type: ignore[valid-type]
        value = attr

    return Value


@pytest.mark.parametrize(
    ("attr_type", "annotation"),
    [
        pytest.param(halogen.types.Boolean(), object, id="boolean"),
        pytest.param(halogen.types.ISODateTime(), datetime.datetime, id="iso-datetime"),
        pytest.param(halogen.types.ISOUTCDateTime(), datetime.datetime, id="iso-utc-datetime"),
        pytest.param(halogen.types.ISOUTCDate(), datetime.date, id="iso-utc-date"),
        pytest.param(halogen.types.Enum(Colour), Colour, id="enum"),
        pytest.param(halogen.types.Amount(["EUR"], Money), Money, id="amount"),
        pytest.param(halogen.types.Nullable(halogen.types.Int()), Optional[int], id="nullable"),
        pytest.param(halogen.types.List(halogen.types.Int()), List[int], id="typing-list"),
        pytest.param(halogen.types.List(halogen.types.Int()), list[int], id="builtin-list"),
        pytest.param(halogen.types.List(Person), List[PersonData], id="list-of-typed-schemas"),
        pytest.param(Person, PersonData, id="typed-schema"),
        pytest.param(halogen.Schema(name=halogen.Attr()), Dict[str, Any], id="untyped-schema"),
        pytest.param(halogen.types.Type(), str, id="untyped-type"),
    ],
)
def test_find_mismatches_accepts_annotation_matching_attribute_type(attr_type: Any, annotation: Any) -> None:
    schema = _single_value_schema(halogen.Attr(attr_type), annotation)

    mismatches = find_mismatches(schema)

    assert mismatches == []


@pytest.mark.parametrize(
    ("attr_type", "annotation", "returned"),
    [
        pytest.param(halogen.types.Nullable(halogen.types.Int()), int, "Optional[int]", id="nullable-as-plain"),
        pytest.param(halogen.types.Int(), Optional[int], "int", id="plain-as-nullable"),
        pytest.param(halogen.types.Boolean(), bool, "object", id="boolean-as-bool"),
        pytest.param(halogen.types.List(halogen.types.Int()), List[str], "list[int]", id="list-item"),
        pytest.param(Person, NameOnlyData, "PersonData", id="other-typed-dict"),
    ],
)
def test_find_mismatches_reports_annotation_not_matching_attribute_type(
    attr_type: Any, annotation: Any, returned: str
) -> None:
    schema = _single_value_schema(halogen.Attr(attr_type), annotation)

    [mismatch] = find_mismatches(schema)

    assert mismatch.endswith(f"but Value returns {returned}.")


class _OperatorNullableInt(halogen.types.Type):
    def deserialized_type(self) -> Any:
        return eval("int | None")


def _unknown() -> str:
    return "unknown"


@pytest.mark.parametrize(
    ("attr", "annotation"),
    [
        pytest.param(halogen.Attr(halogen.types.Int(), default=None), Optional[int], id="none-default"),
        pytest.param(
            halogen.Attr(halogen.types.Nullable(halogen.types.Int()), default=0), int, id="nullable-with-value-default"
        ),
        pytest.param(
            halogen.Attr(halogen.types.Nullable(halogen.types.Int()), default=lambda: None),
            Optional[int],
            id="nullable-with-callable-default",
        ),
        pytest.param(halogen.Attr(halogen.types.Int(), default="unknown"), Union[int, str], id="default-of-other-type"),
        pytest.param(
            halogen.Attr(halogen.types.Int(), default=_unknown), Union[int, str], id="callable-default-of-other-type"
        ),
        pytest.param(
            halogen.Attr(halogen.types.Nullable(halogen.types.Int()), default=_unknown),
            Union[int, str],
            id="callable-default-replaces-none",
        ),
        pytest.param(
            halogen.Attr(halogen.types.List(halogen.types.Int()), default=list), List[int], id="class-default"
        ),
        pytest.param(
            halogen.Attr(halogen.types.List(halogen.types.Int()), default=[1]), List[int], id="container-default"
        ),
        pytest.param(halogen.Attr(Person, default={"name": "Roald", "age": 1}), PersonData, id="typed-dict-default"),
    ],
)
def test_find_mismatches_includes_default_in_returned_type(attr: halogen.Attr, annotation: Any) -> None:
    schema = _single_value_schema(attr, annotation)

    mismatches = find_mismatches(schema)

    assert mismatches == []


@pytest.mark.parametrize(
    ("attr", "annotation", "returned"),
    [
        pytest.param(halogen.Attr(halogen.types.Int(), default="unknown"), int, "Union[int, str]", id="other-type"),
        pytest.param(
            halogen.Attr(halogen.types.List(halogen.types.Int()), default=["unknown"]),
            List[int],
            "Union[list[int], list]",
            id="container-with-items-of-other-type",
        ),
        pytest.param(
            halogen.Attr(Person, default={}), PersonData, "Union[PersonData, dict]", id="typed-dict-without-keys"
        ),
        pytest.param(
            halogen.Attr(Person, default=dict), PersonData, "Union[PersonData, dict]", id="typed-dict-from-class"
        ),
    ],
)
def test_find_mismatches_reports_default_not_matching_attribute_type(
    attr: halogen.Attr, annotation: Any, returned: str
) -> None:
    schema = _single_value_schema(attr, annotation)

    [mismatch] = find_mismatches(schema)

    assert mismatch.endswith(f"but Value returns {returned}.")


PersonDataT = TypeVar("PersonDataT", bound=NameOnlyData)


class GenericPerson(halogen.Schema[PersonDataT]):
    name = halogen.Attr(halogen.types.String())


def test_find_mismatches_checks_subclass_against_typed_dict_bound_to_generic_base() -> None:
    class AgedPerson(GenericPerson[PersonData]):
        age = halogen.Attr(halogen.types.Int())

    mismatches = find_mismatches(AgedPerson)

    assert mismatches == []


def test_find_mismatches_checks_unparametrized_subclass_against_inherited_typed_dict() -> None:
    class Named(halogen.Schema[NameOnlyData]):
        name = halogen.Attr(halogen.types.String())

    class Aged(Named):
        age = halogen.Attr(halogen.types.Int())

    mismatches = find_mismatches(Aged)

    assert mismatches == ["NameOnlyData lacks key 'age'."]


def test_find_mismatches_reports_generic_schema_without_bound_typed_dict() -> None:
    mismatches = find_mismatches(GenericPerson)

    assert mismatches == ["GenericPerson declares no TypedDict."]


@pytest.mark.skipif(sys.version_info < (3, 10), reason="`X | Y` needs Python 3.10")
@pytest.mark.parametrize(
    ("attr_type", "annotation"),
    [
        pytest.param(halogen.types.Nullable(halogen.types.Int()), "int | None", id="declared-with-operator"),
        pytest.param(_OperatorNullableInt(), "Optional[int]", id="returned-with-operator"),
    ],
)
def test_find_mismatches_treats_union_operator_like_typing_union(attr_type: Any, annotation: str) -> None:
    schema = _single_value_schema(halogen.Attr(attr_type), eval(annotation))

    mismatches = find_mismatches(schema)

    assert mismatches == []


def test_find_mismatches_resolves_forward_reference_in_declaring_module() -> None:
    class Child(postponed.Forward):
        pass

    assert find_mismatches(Child) == []


@pytest.mark.parametrize("schema", [postponed.Nicknamed, postponed.Named])
def test_find_mismatches_reads_required_keys_of_postponed_annotations(schema: Type[halogen.Schema]) -> None:
    mismatches = find_mismatches(schema)

    assert mismatches == []


def test_find_mismatches_resolves_multi_parameter_generic_schema_and_type() -> None:
    U = TypeVar("U")
    T = TypeVar("T")

    class TaggedType(halogen.types.Type[T], Generic[U, T]):
        pass

    class IntTag(TaggedType[str, int]):
        pass

    class TaggedSchema(halogen.Schema[PersonDataT], Generic[U, PersonDataT]):
        name = halogen.Attr(halogen.types.String())

    class Concrete(TaggedSchema[str, PersonData]):
        age = halogen.Attr(IntTag())

    assert find_mismatches(Concrete) == []


def test_deserialized_type_rebinds_reused_type_variable_in_generic_base() -> None:
    T = TypeVar("T")

    class Base(halogen.types.Type[T]):
        pass

    class Many(Base[list[T]]):
        pass

    class Ints(Many[int]):
        pass

    assert Ints().deserialized_type() == list[int]


def test_deserialized_type_ignores_unparametrized_generic_mixin_before_concrete_base() -> None:
    T = TypeVar("T")

    class Base(halogen.types.Type[T]):
        pass

    class Left(Base[T]):
        pass

    class Right(Base[int]):
        pass

    class Child(Left, Right):
        pass

    assert Child().deserialized_type() is int


def test_deserialized_type_prefers_concrete_base_over_unbound_container() -> None:
    T = TypeVar("T")

    class Base(halogen.types.Type[T]):
        pass

    class Left(Base[list[T]]):
        pass

    class Right(Base[list[int]]):
        pass

    class Child(Left, Right):
        pass

    assert Child().deserialized_type() == list[int]


def test_deserialized_type_returns_any_for_unbound_container() -> None:
    T = TypeVar("T")

    class Unbound(halogen.types.Type[list[T]]):
        pass

    assert Unbound().deserialized_type() is Any


def test_deserialized_type_keeps_unparametrized_generic_class() -> None:
    T = TypeVar("T")

    class Box(Generic[T]):
        pass

    class BoxType(halogen.types.Type[Box]):
        pass

    class Base(halogen.types.Type[T]):
        pass

    class WithBox(Base[Box]):
        pass

    assert BoxType().deserialized_type() is Box
    assert WithBox().deserialized_type() is Box


def test_find_mismatches_checks_list_of_unparametrized_generic_class() -> None:
    T = TypeVar("T")

    class Box(Generic[T]):
        pass

    class BoxList(halogen.types.Type[list[Box]]):
        pass

    schema = _single_value_schema(halogen.Attr(BoxList()), str)

    assert find_mismatches(schema) == ["ValueData key 'value' is str, but Value returns list[Box]."]


def test_deserialized_type_substitutes_only_explicit_type_arguments() -> None:
    T = TypeVar("T")

    class Box(Generic[T]):
        pass

    class Base(halogen.types.Type[tuple[list[Box], Box[T]]]):
        pass

    class Child(Base[int]):
        pass

    assert Child().deserialized_type() == tuple[list[Box], Box[int]]


_Tree = List["_Tree"]


def test_deserialized_type_stops_expanding_recursive_forward_references() -> None:
    class TreeType(halogen.types.Type["_Tree"]):
        pass

    assert TreeType().deserialized_type() == _Tree


class _ForwardTarget:
    pass


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (Optional["_ForwardTarget"], Optional[_ForwardTarget]),
        (list["_ForwardTarget"], list[_ForwardTarget]),
        (Optional[dict[str, "_ForwardTarget"]], Optional[dict[str, _ForwardTarget]]),
        (Callable[["_ForwardTarget"], int], Callable[[_ForwardTarget], int]),
        (collections.abc.Callable[["_ForwardTarget"], int], collections.abc.Callable[[_ForwardTarget], int]),
        (Annotated[list["_ForwardTarget"], "label"], Annotated[list[_ForwardTarget], "label"]),
        (tuple[Literal["key"], "_ForwardTarget"], tuple[Literal["key"], _ForwardTarget]),
    ],
)
def test_deserialized_type_resolves_nested_forward_reference(annotation: Any, expected: Any) -> None:
    class Custom(halogen.types.Type[annotation]):
        pass

    assert Custom().deserialized_type() == expected


@pytest.mark.skipif(sys.version_info < (3, 10), reason="`X | Y` needs Python 3.10")
def test_deserialized_type_resolves_forward_reference_in_union() -> None:
    class Custom(halogen.types.Type[list["_ForwardTarget"] | None]):
        pass

    assert Custom().deserialized_type() == Optional[list[_ForwardTarget]]


def test_find_mismatches_handles_amount_with_factory_function() -> None:
    def make_money(currency: str, amount: decimal.Decimal) -> Money:
        return Money(currency, amount)

    schema = _single_value_schema(halogen.Attr(halogen.types.Amount(["EUR"], make_money)), Money)
    assert find_mismatches(schema) == []

    unannotated = _single_value_schema(
        halogen.Attr(halogen.types.Amount(["EUR"], lambda c, a: Money(c, a))),
        str,
    )
    assert find_mismatches(unannotated) == []


def test_find_mismatches_handles_user_annotated_types() -> None:
    class MetaString(halogen.types.Type):
        def deserialized_type(self) -> Any:
            return Annotated[str, "meta", "extra"]

    schema = _single_value_schema(halogen.Attr(MetaString(), default="ok"), str)
    assert find_mismatches(schema) == []
