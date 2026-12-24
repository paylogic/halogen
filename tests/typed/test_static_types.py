"""Type checkers infer what halogen types and schemas deserialize.

``assert_type`` does nothing at runtime; ``tox -e py39-typecheck`` runs pyright on this file.
"""

import datetime
import decimal
import enum
from typing import Any, Dict, List, Optional

from typing_extensions import TypedDict, assert_type

import halogen


class Colour(enum.Enum):
    RED = "red"


class Money:
    def __init__(self, currency: str, amount: decimal.Decimal) -> None:
        self.currency = currency
        self.amount = amount


class PersonData(TypedDict):
    name: str


class Person(halogen.Schema[PersonData]):
    name = halogen.Attr(halogen.types.String())


class Untyped(halogen.Schema):
    name = halogen.Attr(halogen.types.String())


def test_types_deserialize_to_their_python_type() -> None:
    assert_type(halogen.types.String().deserialize("Ada"), str)
    assert_type(halogen.types.Int().deserialize("1"), int)
    assert_type(halogen.types.ISODateTime().deserialize("2020-01-01T00:00:00"), datetime.datetime)
    assert_type(halogen.types.ISOUTCDateTime().deserialize("2020-01-01T00:00:00Z"), datetime.datetime)
    assert_type(halogen.types.ISOUTCDate().deserialize("2020-01-01"), datetime.date)
    assert_type(halogen.types.Enum(Colour).deserialize("RED"), Colour)
    assert_type(halogen.types.Amount(["EUR"], Money).deserialize("EUR1"), Money)
    assert_type(halogen.types.Nullable(halogen.types.Int()).deserialize(None), Optional[int])
    assert_type(halogen.types.List(halogen.types.Int()).deserialize([1]), List[int])
    assert_type(halogen.types.List(Person).deserialize([{"name": "Ada"}]), List[PersonData])


def test_boolean_deserialization_does_not_promise_bool() -> None:
    assert_type(halogen.types.Boolean().deserialize("true"), object)
    assert_type(halogen.types.Boolean().deserialize([]), object)


def test_schema_deserializes_to_its_typed_dict() -> None:
    assert_type(Person.deserialize({"name": "Ada"}), PersonData)
    assert_type(Person.deserialize({"name": "Ada"}, output={}), None)
    assert_type(Person.serialize({"name": "Ada"}), Dict[str, Any])


def test_schema_returns_optional_data_for_optional_output() -> None:
    def deserialize(output: Optional[Dict[str, Any]]) -> None:
        assert_type(Person.deserialize({"name": "Ada"}, output=output), Optional[PersonData])

    deserialize(None)
    deserialize({})


def test_embedded_accepts_schema_class() -> None:
    class LinkedPerson(Person):
        self = halogen.Link()

    assert_type(halogen.Embedded(LinkedPerson), halogen.Embedded)
    assert_type(halogen.Embedded(halogen.types.List(LinkedPerson)), halogen.Embedded)


class Total:
    def __init__(self, total: int) -> None:
        self.total = total
        self.not_a_schema_attribute = None


class Order(halogen.Schema):
    total = halogen.Attr(halogen.types.Int())

    @halogen.attr(halogen.types.Int())
    def doubled(order):
        # A getter's first parameter is the serialized object, not the schema.
        assert_type(order.total, Any)
        assert_type(order.not_a_schema_attribute, Any)
        return order.total * 2


def test_schema_attribute_on_instance_is_any() -> None:
    assert_type(Order.serialize(Total(1)), Dict[str, Any])
