"""Tests for writing TypedDict source code for halogen schemas."""

import sys
import textwrap
from types import ModuleType
from typing import Any, Callable, Literal, Mapping, Optional, Tuple, Union, get_type_hints

import pytest
from typing_extensions import Annotated, TypedDict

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


def test_typed_dict_source_does_not_promise_boolean_values() -> None:
    class Settings(halogen.Schema):
        enabled = halogen.Attr(halogen.types.Boolean(), default=False)
        visible = halogen.Attr(halogen.types.Boolean(), required=False)

    class Request(halogen.Schema):
        settings = halogen.Attr(Settings)
        flags = halogen.Attr(halogen.types.List(halogen.types.Boolean()))

    source = typed_dict_source([Request, Settings])

    assert source == textwrap.dedent("""\
        class SettingsData(TypedDict):
            enabled: object
            visible: NotRequired[object]


        class RequestData(TypedDict):
            settings: SettingsData
            flags: list[object]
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


def test_typed_dict_source_types_value_as_any_when_callable_default_declares_no_return_type() -> None:
    class Tagged(halogen.Schema):
        tags = halogen.Attr(halogen.types.List(halogen.types.String()), default=lambda: None)

    source = typed_dict_source([Tagged])

    assert "    tags: Any\n" in source


needs_union_operator = pytest.mark.skipif(sys.version_info < (3, 10), reason="`X | Y` needs Python 3.10")


@needs_union_operator
@pytest.mark.parametrize(
    ("annotation", "rendered"),
    [
        pytest.param("int | None", "Optional[int]", id="optional"),
        pytest.param("int | str", "Union[int, str]", id="union"),
    ],
)
def test_typed_dict_source_renders_union_operator_like_typing_union(annotation: str, rendered: str) -> None:
    class Custom(halogen.types.Type):
        def deserialized_type(self) -> Any:
            return eval(annotation)

    class Value(halogen.Schema):
        value = halogen.Attr(Custom())

    source = typed_dict_source([Value])

    assert f"    value: {rendered}\n" in source


def test_typed_dict_source_adds_default_without_required_keys_of_nested_schema() -> None:
    class Shipment(halogen.Schema):
        address = halogen.Attr(Address, default={})

    source = typed_dict_source([Address, Shipment])

    assert "    address: Union[AddressData, dict]\n" in source


def _recursive_tree(default: Any) -> Any:
    class Tree(halogen.Schema):
        name = halogen.Attr(halogen.types.String())

    child = halogen.Attr(halogen.types.Nullable(Tree), default=default)
    child.name = "child"
    Tree.__attrs__["child"] = child
    return Tree


@pytest.fixture
def generated_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = ModuleType("generated_typed_dicts")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    vars(module).update(TypedDict=TypedDict, Optional=Optional, Union=Union)
    return module


@pytest.mark.parametrize(
    ("default", "other_type"),
    [
        (None, type(None)),
        ({"name": "leaf", "child": None}, dict),
        ({"name": "leaf", "child": 1}, dict),
    ],
)
def test_typed_dict_source_handles_schema_that_nests_itself(
    default: Any, other_type: type, generated_module: ModuleType
) -> None:
    tree = _recursive_tree(default)

    exec(typed_dict_source([tree]), vars(generated_module))

    data = generated_module.TreeData
    assert get_type_hints(data)["child"] == Union[data, other_type]


def test_typed_dict_source_handles_recursive_list_schema(generated_module: ModuleType) -> None:
    class Node(halogen.Schema):
        name = halogen.Attr(halogen.types.String())

    children = halogen.Attr(halogen.types.List(Node))
    children.name = "children"
    Node.__attrs__["children"] = children

    exec(typed_dict_source([Node]), vars(generated_module))

    data = generated_module.NodeData
    assert get_type_hints(data)["children"] == list[data]


@pytest.mark.parametrize(
    ("annotation", "rendered"),
    [
        pytest.param(Literal["a", 1], "Literal['a', 1]", id="literal"),
        pytest.param(Tuple[int, ...], "tuple[int, ...]", id="variadic-tuple"),
        pytest.param(Callable[[int, str], bool], "Callable[[int, str], bool]", id="callable"),
        pytest.param(Mapping[str, int], "Mapping[str, int]", id="mapping"),
        pytest.param(Annotated[str, "meta", "extra"], "str", id="user-annotated"),
    ],
)
def test_typed_dict_source_renders_complex_typing_constructs(annotation: Any, rendered: str) -> None:
    class Custom(halogen.types.Type):
        def deserialized_type(self) -> Any:
            return annotation

    class Value(halogen.Schema):
        value = halogen.Attr(Custom())

    source = typed_dict_source([Value])

    assert f"    value: {rendered}\n" in source


def test_typed_dict_source_rejects_none_for_nested_nullable_attr_with_non_none_default() -> None:
    class Child(halogen.Schema):
        age = halogen.Attr(halogen.types.Nullable(halogen.types.Int()), default=0)

    class Parent(halogen.Schema):
        child = halogen.Attr(Child, default={"age": None})

    source = typed_dict_source([Child, Parent])

    assert "    child: Union[ChildData, dict]\n" in source


def test_typed_dict_source_uses_functional_syntax_for_non_identifier_keys() -> None:
    Weird = halogen.Schema(
        **{
            "first-name": halogen.Attr(halogen.types.String()),
            "from": halogen.Attr(halogen.types.String(), required=False),
        }
    )
    Weird.__name__ = "Weird"

    source = typed_dict_source([Weird])

    assert source == textwrap.dedent("""\
        WeirdData = TypedDict(
            "WeirdData",
            {
                'first-name': str,
                'from': NotRequired[str],
            },
        )
        """)
