"""Tests for writing TypedDict source code for halogen schemas."""

import textwrap
from typing import Any

import pytest
from typing_extensions import TypedDict

import halogen
from halogen.typing import main, typed_dict_source


class Address(halogen.Schema):
    city = halogen.Attr(halogen.types.String())


class Customer(halogen.Schema):
    self = halogen.Link(attr=lambda value: "/customers/1")
    name = halogen.Attr(halogen.types.String())
    nickname = halogen.Attr(halogen.types.Nullable(halogen.types.String()), required=False)
    addresses = halogen.Attr(halogen.types.List(Address))
    note = halogen.Attr(halogen.types.Type())


def test_typed_dict_source_describes_deserialized_data_of_schemas() -> None:
    source = typed_dict_source([Address, Customer])

    assert source == textwrap.dedent("""\
        class AddressData(TypedDict):
            city: str


        class CustomerData(TypedDict):
            name: str
            nickname: NotRequired[Optional[str]]
            addresses: list[AddressData]
            note: Any
        """)


def test_typed_dict_source_writes_nested_schemas_before_schemas_that_use_them() -> None:
    source = typed_dict_source([Customer, Address])

    assert source.index("class AddressData") < source.index("class CustomerData")


class AddressRecord(TypedDict):
    city: str


class TypedAddress(halogen.Schema[AddressRecord]):
    city = halogen.Attr(halogen.types.String())


@pytest.mark.parametrize(
    ("nested", "annotation"),
    [
        pytest.param(TypedAddress, "AddressRecord", id="declared-typed-dict"),
        pytest.param(Address, "dict[str, Any]", id="schema-outside-batch"),
    ],
)
def test_typed_dict_source_refers_to_nested_schema_outside_batch(nested: Any, annotation: str) -> None:
    class Shipment(halogen.Schema):
        destination = halogen.Attr(nested)

    source = typed_dict_source([Shipment])

    assert source == f"class ShipmentData(TypedDict):\n    destination: {annotation}\n"


def test_main_prints_typed_dicts_for_schemas_defined_in_module(capsys: pytest.CaptureFixture) -> None:
    main([__name__, "--suffix", "Payload"])

    assert capsys.readouterr().out.startswith("class AddressPayload(TypedDict):\n    city: str\n")
