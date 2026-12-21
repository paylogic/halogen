from __future__ import annotations

from typing_extensions import NotRequired, Required, TypedDict

import halogen


class Forward(halogen.Schema["Record"]):
    name = halogen.Attr(halogen.types.String())


class Record(TypedDict):
    name: str


class NicknamedData(TypedDict):
    name: str
    nickname: NotRequired[str]


class Nicknamed(halogen.Schema[NicknamedData]):
    name = halogen.Attr(halogen.types.String())
    nickname = halogen.Attr(halogen.types.String(), required=False)


class NamedData(TypedDict, total=False):
    name: Required[str]
    nickname: str


class Named(halogen.Schema[NamedData]):
    name = halogen.Attr(halogen.types.String())
    nickname = halogen.Attr(halogen.types.String(), required=False)
