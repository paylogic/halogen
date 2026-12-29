"""Halogen basic types."""

import collections.abc
import datetime
import decimal
import enum
import sys
import types
import typing
from typing import Any, Callable, Generic, Iterable, Optional, TypeVar, Union

import dateutil.parser
import isodate
import pytz
import typing_extensions

from .exceptions import ValidationError

if typing.TYPE_CHECKING:
    from .schema import _Schema


T = TypeVar("T")
E = TypeVar("E", bound=enum.Enum)
A = TypeVar("A")


def resolve_type_argument(cls: type, generic: type) -> Any:
    """Return the type argument ``cls`` binds for the type parameter of ``generic``, or ``Any`` if it binds none.

    The nearest parametrized base wins, so ``class Name(String)`` resolves ``str`` through ``String(Type[str])``.
    """
    # Map each intermediate base class to the concrete TypeVar bindings passed to it by subclasses.
    # Scoped per class because the same TypeVar can be rebound at each MRO step (e.g. Many[int] -> Base[list[T]]).
    bindings: typing.Dict[type, typing.Dict[TypeVar, Any]] = {}
    for klass in cls.__mro__:
        substitutions = bindings.get(klass, {})
        # Walk __orig_bases__ directly on klass so inherited generic bases are only processed on their declaring class.
        for base in klass.__dict__.get("__orig_bases__", ()):
            origin = typing.get_origin(base)
            if not (isinstance(origin, type) and issubclass(origin, generic)):
                continue
            # Resolve forward references in klass's module and substitute TypeVars bound by subclasses of klass.
            args = tuple(_resolve_annotation(arg, klass, substitutions) for arg in typing.get_args(base))
            if origin is generic and len(args) == 1:
                # Found a direct parametrization of `generic`; return the first concrete one in MRO order.
                if _is_concrete(args[0]):
                    return args[0]
            else:
                # Intermediate generic base: forward concrete arguments down to `origin` for when we visit it later.
                params = getattr(origin, "__parameters__", ())
                if len(params) == len(args):
                    origin_bindings = bindings.setdefault(origin, {})
                    for param, arg in zip(params, args):
                        # Only record concrete bindings so an unparametrized mixin earlier in the MRO cannot block
                        # a concrete specialization; setdefault lets the nearest concrete subclass win.
                        if _is_concrete(arg):
                            origin_bindings.setdefault(param, arg)
    return Any


def _is_concrete(annotation: Any) -> bool:
    if isinstance(annotation, TypeVar):
        return False
    # Python 3.9 includes Box's own parameters in list[Box].__parameters__ even though Box is bare.
    if typing.get_origin(annotation) is None:
        return True
    return all(_is_concrete(arg) for arg in getattr(annotation, "__args__", ()))


def _resolve_annotation(arg: Any, owner: Optional[type], substitutions: typing.Mapping[TypeVar, Any]) -> Any:
    if owner is not None and isinstance(arg, (str, typing.ForwardRef)):
        module = sys.modules.get(owner.__module__)
        globalns = vars(module) if module is not None else {}
        holder = types.SimpleNamespace(__annotations__={"arg": arg})
        arg = typing_extensions.get_type_hints(holder, globalns=globalns, localns={}, include_extras=True)["arg"]
        # Substitute type variables but don't expand recursive references left by get_type_hints again.
        owner = None
    if isinstance(arg, TypeVar):
        return substitutions.get(arg, arg)

    origin = typing.get_origin(arg)
    if origin is None or origin in (typing.Literal, typing_extensions.Literal):
        return arg
    # Unlike get_args, __args__ flattens Callable parameters and omits Annotated metadata.
    # Python 3.9 leaves strings in built-in generics unresolved even with get_type_hints.
    args = getattr(arg, "__args__", ())
    resolved = tuple(_resolve_annotation(inner, owner, substitutions) for inner in args)
    if resolved == args:
        return arg
    if hasattr(arg, "copy_with"):
        return arg.copy_with(resolved)
    if origin is getattr(types, "UnionType", None):
        return Union[resolved]
    if origin is collections.abc.Callable and isinstance(typing.get_args(arg)[0], list):
        return origin[list(resolved[:-1]), resolved[-1]]
    return origin[resolved]


class Type(Generic[T]):
    """Base class for creating types.

    The type parameter is the Python type that ``deserialize`` returns.
    """

    def __init__(self, validators=None, *args, **kwargs):
        """Type constructor.

        :param validators: A list of :class:`halogen.validators.Validator` objects that check the validity of the
            deserialized value. Validators raise :class:`halogen.exception.ValidationError` exceptions when
            value is not valid.
        """
        self.validators = [] if validators is None else list(validators)

    def serialize(self, value: Any, **kwargs: Any) -> Any:
        """Serialization of value."""
        return value

    def deserialize(self, value: Any, **kwargs: Any) -> T:
        """Deserialization of value.

        :return: Deserialized value.
        :raises: :class:`halogen.exception.ValidationError` exception if value is not valid.
        """
        validation_exceptions = []
        for validator in self.validators:
            try:
                validator.validate(value, **kwargs)
            except ValidationError as e:
                validation_exceptions.append(e)

        if len(validation_exceptions) > 0:
            raise ValidationError(validation_exceptions)

        return value

    def deserialized_type(self) -> Any:
        """Return the Python type that ``deserialize`` returns, or ``Any`` when it is not known.

        Override it when the type depends on constructor arguments.
        """
        return resolve_type_argument(type(self), Type)

    @staticmethod
    def is_type(value):
        """Determine if value is an instance or subclass of the class Type."""
        if isinstance(value, type):
            return issubclass(value, Type)
        return isinstance(value, Type)


class List(Type[typing.List[T]]):
    """List type for Halogen schema attribute."""

    def __init__(
        self,
        item_type: Union["Type[T]", "typing.Type[_Schema[T]]", None] = None,
        allow_scalar: bool = False,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        """Create a new List.

        :param item_type: Item type or schema.
        :param allow_scalar: Automatically convert scalar value to the list.
        """
        super().__init__(*args, **kwargs)
        self.item_type = item_type or Type()
        self.allow_scalar = allow_scalar

    def deserialized_type(self) -> Any:
        return typing.List[self.item_type.deserialized_type()]

    def serialize(self, value, **kwargs):
        """Serialize every item of the list."""
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")
        return super().serialize([self.item_type.serialize(val, **kwargs) for val in value], **kwargs)

    def deserialize(self, value: Any, **kwargs: Any) -> typing.List[T]:
        """Deserialize every item of the list."""
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        if not isinstance(value, (list, tuple)):
            if self.allow_scalar:
                value = [value]
            else:
                raise ValidationError('"{}" is not a list'.format(value))
        value = super().deserialize(value)
        result = []
        errors = []

        for index, val in enumerate(value):
            try:
                result.append(self.item_type.deserialize(val, **kwargs))
            except ValidationError as exc:
                exc.index = index
                errors.append(exc)
        if errors:
            raise ValidationError(errors)
        return super().deserialize(result, **kwargs)


class ISODateTime(Type[datetime.datetime]):
    """ISO-8601 datetime schema type."""

    type = "datetime"
    message = "'{val}' is not a valid ISO-8601 datetime"

    def serialize(self, value, **kwargs):
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        return super().serialize(value.isoformat(), **kwargs)

    def deserialize(self, value: Any, **kwargs: Any) -> datetime.datetime:
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        value = value() if callable(value) else value
        try:
            dateutil.parser.parse(value)
            value = getattr(isodate, "parse_{0}".format(self.type))(value)
        except (isodate.ISO8601Error, ValueError):
            raise ValueError(self.message.format(val=value))

        return super().deserialize(value)


class _ISOUTCType(Type[T]):
    """Base for ISO-8601 types in UTC timezone; subclasses set ``type`` to the ``isodate`` parser to use."""

    type: str
    message: str

    def format_as_utc(self, value):
        """Format UTC times."""
        if isinstance(value, datetime.datetime):
            if value.tzinfo is not None:
                value = value.astimezone(pytz.UTC)
            value = value.replace(microsecond=0)
        return value.isoformat().replace("+00:00", "Z")

    def serialize(self, value, **kwargs):
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        return super().serialize(self.format_as_utc(value), **kwargs)

    def deserialize(self, value: Any, **kwargs: Any) -> T:
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        value = value() if callable(value) else value
        try:
            dateutil.parser.parse(value)
            value = getattr(isodate, "parse_{0}".format(self.type))(value)
        except (isodate.ISO8601Error, ValueError):
            raise ValueError(self.message.format(val=value))

        return super().deserialize(value)


class ISOUTCDateTime(_ISOUTCType[datetime.datetime]):
    """ISO-8601 datetime schema type in UTC timezone."""

    type = "datetime"
    message = "'{val}' is not a valid ISO-8601 datetime"


class ISOUTCDate(_ISOUTCType[datetime.date]):
    """ISO-8601 date schema type in UTC timezone."""

    type = "date"
    message = "'{val}' is not a valid ISO-8601 date"


class String(Type[str]):
    """String schema type."""

    def serialize(self, value, **kwargs):
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")
        return super().serialize(str(value), **kwargs)

    def deserialize(self, value: Any, **kwargs: Any) -> str:
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")
        return super().deserialize(str(value), **kwargs)


class Int(Type[int]):
    """Int schema type."""

    def serialize(self, value, **kwargs):
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")
        return super().serialize(int(value), **kwargs)

    def deserialize(self, value: Any, **kwargs: Any) -> int:
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")
        try:
            value = int(value)
        except ValueError:
            raise ValueError("'{val}' is not an integer".format(val=value))
        return super().deserialize(value, **kwargs)


class Boolean(Type[object]):
    """Boolean schema type."""

    def serialize(self, value, **kwargs):
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")
        return super().serialize(bool(value), **kwargs)

    def deserialize(self, value: object, **kwargs: Any) -> object:
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        if isinstance(value, int):
            if value not in (0, 1):
                raise ValueError("'{val}' is not 1 or 0".format(val=value))
            value = bool(value)

        if isinstance(value, str):
            str_value = str(value).lower()
            if str_value not in ("0", "1", "true", "false"):
                raise ValueError("'{val}' is not 1, 0, true or false".format(val=value))

            if str_value == "true":
                value = True
            elif str_value == "false":
                value = False
            else:
                value = int(str_value)
                value = bool(value)

        return super().deserialize(value, **kwargs)


class Amount(Type[A]):
    """Amount (money) schema type."""

    err_unknown_currency = "'{currency}' is not a valid currency."

    def __init__(self, currencies: Iterable[str], amount_class: Callable[..., A], **kwargs: Any) -> None:
        """Initialize new instance of Amount.

        :param currencies: list of all possible currency codes.
        :param amount_class: class for the Amount deserialized value.
        """
        self.currencies = currencies
        self.amount_class = amount_class
        super().__init__(**kwargs)

    def deserialized_type(self) -> Any:
        if isinstance(self.amount_class, type):
            return self.amount_class
        try:
            return typing.get_type_hints(self.amount_class).get("return", Any)
        except (NameError, TypeError):
            return Any

    def amount_object_to_dict(self, amount) -> dict[str, str]:
        """Return the dictionary representation of an Amount object.

        Amount object must have amount and currency properties and as_tuple method which will return (currency, amount)
        and as_quantized method to quantize amount property.

        :param amount: instance of Amount object

        :return: dict with amount and currency keys.
        """
        currency, amount = (
            amount.as_quantized(digits=2).as_tuple()
            if not isinstance(amount, dict)
            else (amount["currency"], amount["amount"])
        )
        if currency not in self.currencies:
            raise ValueError(self.err_unknown_currency.format(currency=currency))
        return {
            "amount": str(amount),
            "currency": str(currency),
        }

    def serialize(self, value, **kwargs):
        """Serialize amount.

        :param value: Amount value.

        :return: Converted amount.
        """
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        return super().serialize(self.amount_object_to_dict(value), **kwargs)

    def deserialize(self, value: Any, **kwargs: Any) -> A:
        """Deserialize the amount.

        :param value: Amount in CURRENCYAMOUNT or {"currency": CURRENCY, "amount": AMOUNT} format. For example EUR35.50
            or {"currency": "EUR", "amount": "35.50"}

        :return: A paylogic Amount object.
        :raises ValidationError: when amount can"t be deserialzied
        :raises ValidationError: when amount has more than 2 decimal places
        """
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        if isinstance(value, str):
            currency = value[:3]
            amount = value[3:]
        elif isinstance(value, dict):
            if set(value.keys()) != set(("currency", "amount")):
                raise ValueError("Amount object has to have currency and amount fields.")
            amount = value["amount"]
            currency = value["currency"]
        else:
            raise ValueError("Value cannot be parsed to Amount.")

        if currency not in self.currencies:
            raise ValueError(self.err_unknown_currency.format(currency=currency))

        try:
            amount = decimal.Decimal(amount).normalize()
        except decimal.InvalidOperation:
            raise ValueError("'{amount}' cannot be parsed to decimal.".format(amount=amount))

        if amount.as_tuple().exponent < -2:
            raise ValueError("'{amount}' has more than 2 decimal places.".format(amount=amount))

        try:
            value = self.amount_class(currency=currency, amount=amount)
        except (ValueError, ValidationError):
            raise
        except Exception as exc:
            raise ValueError("Value cannot be parsed to Amount.") from exc
        return super().deserialize(value)


class Nullable(Type[Optional[T]]):
    """Nullable type."""

    def __init__(self, nested_type: Union["Type[T]", "typing.Type[_Schema[T]]"], *args: Any, **kwargs: Any) -> None:
        self.nested_type = nested_type
        super().__init__(*args, **kwargs)

    def deserialized_type(self) -> Any:
        return Optional[self.nested_type.deserialized_type()]

    def serialize(self, value: Optional[Any], **kwargs):
        if value is None:
            return None
        return self.nested_type.serialize(value, **kwargs)

    def deserialize(self, value: Optional[Any], **kwargs: Any) -> Optional[T]:
        if value is None:
            return None
        return self.nested_type.deserialize(value, **kwargs)


class Enum(Type[E]):
    """Enum schema type for enum.Enum."""

    def __init__(
        self,
        enum_type: typing.Type[E],
        use_values: bool = False,
        *args,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        if not issubclass(enum_type, enum.Enum):
            raise TypeError("Must be subclass of enum.Enum.")
        self.enum_type = enum_type
        self.use_values = use_values

    def deserialized_type(self) -> Any:
        return self.enum_type

    def serialize(self, value: Optional[enum.Enum], **kwargs):
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        value = value.value if self.use_values else value.name

        return super().serialize(value, **kwargs)

    def deserialize(self, value: Optional[str], **kwargs: Any) -> E:
        if value is None:
            raise ValueError("None passed, use Nullable type for nullable values")

        if self.use_values:
            value = self.enum_type(value)
        else:
            try:
                value = self.enum_type[value]
            except KeyError:
                raise ValueError(f"Unknown enum key: {value}")

        return super().deserialize(value, **kwargs)
