"""Describe the data halogen schemas deserialize as TypedDicts.

A schema declares its TypedDict with ``class Person(halogen.Schema[PersonData])``. Type checkers then know what
``Person.deserialize`` returns, but they cannot check that ``PersonData`` matches the attributes of ``Person``.
``find_mismatches`` checks that at runtime, for use in a test, and ``typed_dict_source`` writes a first version of
the TypedDicts. Both follow what ``Schema.deserialize`` does: links are skipped, an attribute without a default that
is not required may be left out, and a default, unconverted, replaces ``None`` and a missing key.

Declare TypedDicts with ``typing_extensions.TypedDict`` so ``NotRequired`` keys are known on Python 3.9 and 3.10.
Neither function can see changes a schema makes by overriding ``deserialize``.
"""

import argparse
import enum
import importlib
import inspect
import keyword
import sys
import types
from functools import partial
from typing import (
    AbstractSet,
    Any,
    Callable,
    ClassVar,
    Dict,
    Final,
    FrozenSet,
    Iterator,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
    cast,
)

import typing_extensions
from typing_extensions import (
    Annotated,
    NotRequired,
    Required,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from halogen.schema import Attr, Link, Schema, _Schema, _SchemaType
from halogen.types import Type as HalogenType, resolve_type_argument

_NONE = type(None)
# The type of `X | Y` unions, from Python 3.10.
_UNION_TYPE = getattr(types, "UnionType", Union)
_LITERALS = (Literal, typing_extensions.Literal)
_EMPTY_CONTAINERS = (list, dict, set, frozenset, tuple)
# From typing_extensions 4.9.
_READ_ONLY = getattr(typing_extensions, "ReadOnly", Annotated)


def declared_typed_dict(schema: Type[_Schema[Any]]) -> Optional[type]:
    """Return the TypedDict a schema declares with ``Schema[TypedDict]``, or None when it declares none.

    A subclass that does not parametrize a schema base inherits the TypedDict of that base.
    """
    typed_dict = resolve_type_argument(schema, _Schema)
    return None if typed_dict is Any else typed_dict


def render(
    annotation: Any,
    schema_names: Mapping[type, str] = {},
    class_name: Optional[Callable[[type], str]] = None,
    *,
    type_var_name: Optional[Callable[[TypeVar], str]] = None,
) -> str:
    """Return the source code for a type annotation.

    Args:
        annotation: The annotation to render.
        schema_names: Names to use for the data of schemas that declare no TypedDict; any other such schema is
            rendered as ``dict[str, Any]``.
        class_name: Returns the name to write for a class; the bare class name by default.
        type_var_name: Returns the name to write for a type variable; its bare name by default.
    """
    if annotation is _NONE:
        return "None"
    if annotation is Any:
        return "Any"
    if annotation is Ellipsis:
        return "..."
    if type_var_name is not None and isinstance(annotation, TypeVar):
        return type_var_name(annotation)

    render_item = partial(render, schema_names=schema_names, class_name=class_name, type_var_name=type_var_name)
    if isinstance(annotation, list):
        return f"[{', '.join(map(render_item, annotation))}]"

    origin = _origin(annotation)
    if origin is None:
        if class_name is not None and isinstance(annotation, type):
            return class_name(annotation)
        return getattr(annotation, "__name__", repr(annotation))

    arguments = get_args(annotation)
    if origin is Annotated:
        schema = _annotated_schema(annotation)
        if schema is not None:
            return schema_names.get(schema) or render_item(arguments[0])
        return render_item(arguments[0])
    if origin in _LITERALS:
        rendered_args = ", ".join(
            f"{render_item(type(arg))}.{arg.name}" if isinstance(arg, enum.Enum) else repr(arg) for arg in arguments
        )
        return f"Literal[{rendered_args}]"
    if origin is Union and len(arguments) == 2 and _NONE in arguments:
        [nested] = [argument for argument in arguments if argument is not _NONE]
        return f"Optional[{render_item(nested)}]"
    if origin is tuple and not arguments:
        return "tuple[()]"

    if origin is Union:
        name = "Union"
    elif origin is ClassVar:
        name = "ClassVar"
    elif origin is Final:
        name = "Final"
    elif class_name is not None and isinstance(origin, type):
        name = class_name(cast(type, origin))
    else:
        name = getattr(origin, "__name__", repr(origin))
    return f"{name}[{', '.join(map(render_item, arguments))}]"


def find_mismatches(schema: Type[_Schema[Any]]) -> List[str]:
    """Describe where a schema and the TypedDict it declares disagree.

    Returns:
        One message per mismatch; empty when the TypedDict matches the schema.
    """
    typed_dict = declared_typed_dict(schema)
    if typed_dict is None:
        return [f"{schema.__name__} declares no TypedDict."]

    hints = get_type_hints(typed_dict)
    required_keys = _required_keys(typed_dict)
    attrs = _deserialized_attrs(schema)
    mismatches = []
    for name, attr in attrs.items():
        if name not in hints:
            mismatches.append(f"{typed_dict.__name__} lacks key {name!r}.")
            continue

        typed_as_required = name in required_keys
        if typed_as_required and not _always_returned(attr):
            mismatches.append(
                f"{typed_dict.__name__} key {name!r} must be NotRequired: {schema.__name__} may leave it out."
            )
        elif _always_returned(attr) and not typed_as_required:
            mismatches.append(
                f"{typed_dict.__name__} key {name!r} must be required: {schema.__name__} always returns it."
            )

        returned = _returned_type(attr)
        if not _is_compatible(hints[name], returned):
            mismatches.append(
                f"{typed_dict.__name__} key {name!r} is {render(hints[name])}, "
                f"but {schema.__name__} returns {render(returned)}."
            )

    for key in hints:
        if key not in attrs:
            mismatches.append(f"{typed_dict.__name__} has key {key!r}, which {schema.__name__} does not return.")

    return mismatches


def typed_dict_source(schemas: Sequence[Type[_Schema[Any]]], suffix: str = "Data") -> str:
    """Return source code for TypedDicts that describe what the schemas deserialize.

    Each TypedDict is named after its schema plus ``suffix``. Nested schemas from ``schemas`` refer to each
    other's TypedDict and are written first, because TypedDict annotations are evaluated when the class is created.
    The source needs ``Any``, ``Optional``, ``NotRequired``, ``TypedDict`` and the referenced classes imported.
    """
    schema_names = {schema: f"{schema.__name__}{suffix}" for schema in schemas}
    defined: Set[type] = set()
    blocks = []
    for schema in _dependencies_first(schemas):
        blocks.append(_typed_dict_block(schema, schema_names, defined))
        defined.add(schema)
    return "\n\n\n".join(blocks) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Print TypedDicts for the schemas defined in a module: ``python -m halogen.typing package.module``."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("module", help="Dotted path of the module that defines the schemas.")
    parser.add_argument("--suffix", default="Data", help="Suffix for the TypedDict names (default: %(default)s).")
    arguments = parser.parse_args(argv)

    module = importlib.import_module(arguments.module)
    schemas = [
        value
        for _, value in inspect.getmembers(module, lambda value: isinstance(value, _SchemaType))
        if value.__module__ == module.__name__ and value is not Schema
    ]
    sys.stdout.write(typed_dict_source(schemas, suffix=arguments.suffix))


def _origin(annotation: Any) -> Any:
    """Return the origin of an annotation, the same for ``Union[X, Y]`` and ``X | Y``."""
    origin = get_origin(annotation)
    return Union if origin is _UNION_TYPE else origin


def _required_keys(typed_dict: type) -> FrozenSet[str]:
    """Return the keys of a TypedDict that are required.

    Unlike ``__required_keys__`` this also reads ``Required`` and ``NotRequired`` from postponed annotations
    (``from __future__ import annotations``), which the TypedDict class cannot see when it is created.
    """
    required = set(typed_dict.__required_keys__)
    for key, annotation in get_type_hints(typed_dict, include_extras=True).items():
        qualifier = _key_qualifier(annotation)
        if qualifier is Required:
            required.add(key)
        elif qualifier is NotRequired:
            required.discard(key)
    return frozenset(required)


def _key_qualifier(annotation: Any) -> Any:
    """Return ``Required`` or ``NotRequired`` when it wraps a TypedDict annotation, else None."""
    origin = get_origin(annotation)
    if origin in (Required, NotRequired):
        return origin
    if origin in (Annotated, _READ_ONLY):
        return _key_qualifier(get_args(annotation)[0])
    return None


def _deserialized_attrs(schema: Type[_Schema[Any]]) -> Dict[str, Attr]:
    # Deserialization skips links, so they never appear in the result.
    return {attr.name: attr for attr in schema.__attrs__.values() if not isinstance(attr, Link)}


def _always_returned(attr: Attr) -> bool:
    return attr.required or hasattr(attr, "default")


def _returned_type(attr: Attr) -> Any:
    """Return the type an attribute adds to the deserialized data, taking its default into account."""
    if not HalogenType.is_type(attr.attr_type):
        return Any
    returned = attr.attr_type.deserialized_type()
    if not hasattr(attr, "default") or returned is Any:
        return returned

    default = _default(attr)

    # A missing key returns the default without converting it, and the default replaces None.
    members = [member for member in _union_members(returned) if member is not _NONE]
    if callable(default):
        default_type = _callable_return_type(default)
        if default_type is Any:
            return Any
        covered = any(_is_type_covered_by(default_type, member) for member in members)
    else:
        default_type = type(default)
        covered = any(_value_matches(default, member) for member in members)

    if not covered:
        members.append(default_type)
    return Union[tuple(members)]


def _default(attr: Attr) -> Any:
    default = attr.default
    if any(default is container for container in _EMPTY_CONTAINERS):
        # Calling a builtin container class has no side effects, and its value can be checked like any other.
        return default()
    return default


def _annotated_schema(annotation: Any) -> Optional[Type[_Schema[Any]]]:
    """Return the schema attached to halogen's ``Annotated[Dict[str, Any], schema]``, or None."""
    if get_origin(annotation) is Annotated:
        arguments = get_args(annotation)
        if len(arguments) == 2 and isinstance(arguments[1], _SchemaType):
            return cast(Type[_Schema[Any]], arguments[1])
    return None


def _attr_accepts(attr: Attr, value: Any) -> bool:
    """Tell whether a value is of the type an attribute adds to the deserialized data.

    Unlike ``_returned_type`` this does not check the attribute's default against its type, so a schema that nests
    itself is only followed as deep as the value goes.
    """
    if not HalogenType.is_type(attr.attr_type):
        return True
    returned = attr.attr_type.deserialized_type()
    if not hasattr(attr, "default"):
        return _value_matches(value, returned)
    if returned is Any:
        return True

    members = [member for member in _union_members(returned) if member is not _NONE]
    if any(_value_matches(value, member) for member in members):
        return True

    default = _default(attr)
    default_type = _callable_return_type(default) if callable(default) else type(default)
    return default_type is Any or _value_matches(value, default_type)


def _callable_return_type(default: Callable[[], Any]) -> Any:
    """Return what a callable default returns; ``Any`` when it does not declare it."""
    if isinstance(default, type):
        return default
    try:
        return get_type_hints(default).get("return", Any)
    except (NameError, TypeError):
        return Any


def _union_members(annotation: Any) -> Sequence[Any]:
    return get_args(annotation) if _origin(annotation) is Union else (annotation,)


def _is_type_covered_by(default_type: Any, member: Any) -> bool:
    """Tell whether every value of the default's type is a value of a member of the attribute type.

    Only plain classes are compared: the items of a container type and the keys of a TypedDict are not known.
    """
    if default_type == member:
        return True
    if get_args(member) or is_typeddict(member):
        return False
    return isinstance(default_type, type) and isinstance(member, type) and issubclass(default_type, member)


def _value_matches(value: Any, annotation: Any) -> bool:
    """Tell whether a value, such as a default, is of the type an annotation describes, items and keys included."""
    if annotation is Any:
        return True
    origin = _origin(annotation)
    arguments = get_args(annotation)
    if origin is Union:
        return any(_value_matches(value, argument) for argument in arguments)
    if origin is Annotated:
        schema = _annotated_schema(annotation)
        if schema is None:
            return _value_matches(value, arguments[0])
        attrs = _deserialized_attrs(schema)
        return (
            isinstance(value, dict)
            and {name for name, attr in attrs.items() if _always_returned(attr)} <= value.keys()
            and all(key in attrs and _attr_accepts(attrs[key], item) for key, item in value.items())
        )
    if is_typeddict(annotation):
        return _items_match(value, get_type_hints(annotation), _required_keys(annotation))
    if origin is None:
        return isinstance(annotation, type) and isinstance(value, annotation)

    if not isinstance(origin, type) or not isinstance(value, origin):
        return False
    if isinstance(value, dict) and len(arguments) == 2:
        key_type, value_type = arguments
        return all(_value_matches(key, key_type) and _value_matches(item, value_type) for key, item in value.items())
    if isinstance(value, tuple):
        if len(arguments) == 2 and arguments[1] is Ellipsis:
            return all(_value_matches(item, arguments[0]) for item in value)
        return len(value) == len(arguments) and all(map(_value_matches, value, arguments))
    if isinstance(value, (list, set, frozenset)) and len(arguments) == 1:
        return all(_value_matches(item, arguments[0]) for item in value)
    return False


def _items_match(value: Any, hints: Mapping[str, Any], required_keys: AbstractSet[str]) -> bool:
    return (
        isinstance(value, dict)
        and required_keys <= value.keys()
        and all(key in hints and _value_matches(item, hints[key]) for key, item in value.items())
    )


def _is_compatible(declared: Any, returned: Any) -> bool:
    """Tell whether a declared annotation matches the type the schema returns; ``Any`` matches everything."""
    if get_origin(declared) is Annotated:
        declared = get_args(declared)[0]
    if get_origin(returned) is Annotated:
        returned = get_args(returned)[0]
    if returned is Any or declared is Any:
        return True
    if _origin(declared) != _origin(returned):
        return False
    if get_origin(declared) is None:
        return declared == returned

    declared_arguments, returned_arguments = get_args(declared), get_args(returned)
    if len(declared_arguments) != len(returned_arguments):
        return False
    if _origin(declared) is Union:
        # Union arguments have no order.
        return all(any(_is_compatible(d, r) for r in returned_arguments) for d in declared_arguments) and all(
            any(_is_compatible(d, r) for d in declared_arguments) for r in returned_arguments
        )
    return all(_is_compatible(d, r) for d, r in zip(declared_arguments, returned_arguments))


def _referenced_schemas(annotation: Any) -> Iterator[type]:
    """Yield the schemas without a TypedDict whose data the annotation contains."""
    if get_origin(annotation) is Annotated:
        schema = _annotated_schema(annotation)
        if schema is not None:
            yield schema
            return
        yield from _referenced_schemas(get_args(annotation)[0])
        return
    for argument in get_args(annotation):
        yield from _referenced_schemas(argument)


def _dependencies_first(schemas: Sequence[Type[_Schema[Any]]]) -> List[Type[_Schema[Any]]]:
    ordered: List[Type[_Schema[Any]]] = []
    seen = set()

    def visit(schema: Type[_Schema[Any]]) -> None:
        if schema in seen:
            return
        seen.add(schema)
        for attr in _deserialized_attrs(schema).values():
            for referenced in _referenced_schemas(_returned_type(attr)):
                if referenced in schemas:
                    visit(referenced)
        ordered.append(schema)

    for schema in schemas:
        visit(schema)
    return ordered


def _typed_dict_source_block(name: str, fields: Sequence[Tuple[str, str]]) -> str:
    """Format a TypedDict definition, using functional syntax when any key is not a valid identifier."""
    if all(key.isidentifier() and not keyword.iskeyword(key) for key, _ in fields):
        lines = [f"class {name}(TypedDict):"]
        for key, annotation in fields:
            lines.append(f"    {key}: {annotation}")
        if len(lines) == 1:
            lines.append("    pass")
        return "\n".join(lines)

    lines = [f'{name} = TypedDict(\n    "{name}",\n    {{']
    for key, annotation in fields:
        lines.append(f"        {key!r}: {annotation},")
    lines.append("    },\n)")
    return "\n".join(lines)


def _typed_dict_block(schema: Type[_Schema[Any]], schema_names: Mapping[type, str], defined: AbstractSet[type]) -> str:
    fields = []
    for name, attr in _deserialized_attrs(schema).items():
        returned = _returned_type(attr)
        annotation = render(returned, schema_names)
        # Quote the whole annotation for cyclic references so PEP 585 containers like list[...] resolve on Python 3.9.
        if any(ref in schema_names and ref not in defined for ref in _referenced_schemas(returned)):
            annotation = repr(annotation)
        if not _always_returned(attr):
            annotation = f"NotRequired[{annotation}]"
        fields.append((name, annotation))
    return _typed_dict_source_block(schema_names[schema], fields)


if __name__ == "__main__":
    main()
