import enum

from typing_extensions import TypedDict

import halogen

from tests.typed.stub_fixtures import catalog
from tests.typed.stub_fixtures.people import Person


class Status(enum.Enum):
    OPEN = "open"


class Order(halogen.Schema):
    customer = halogen.Attr(Person)
    created = halogen.Attr(halogen.types.ISOUTCDateTime())
    status = halogen.Attr(halogen.types.Enum(Status))
    colour = halogen.Attr(halogen.types.Enum(catalog.Colour))


class Colour(halogen.Schema):
    name = halogen.Attr(halogen.types.String())


class Normalised(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, output=None, **kwargs):
        return {"name": super().deserialize(value, **kwargs)["name"].lower()}


class NoteData(TypedDict):
    text: str


class Note(halogen.Schema[NoteData]):
    text = halogen.Attr(halogen.types.String())


Inline = halogen.Schema(code=halogen.Attr(halogen.types.Int()))
