from typing_extensions import TypedDict

import halogen


class FirstData(TypedDict):
    value: str


class SecondData(TypedDict):
    value: str


class ThirdData(TypedDict):
    value: str


class FourthData(TypedDict):
    value: str


class First(halogen.Schema[FirstData]):
    value = halogen.Attr(halogen.types.String())


class Second(halogen.Schema[SecondData]):
    value = halogen.Attr(halogen.types.String())


class Third(halogen.Schema[ThirdData]):
    value = halogen.Attr(halogen.types.String())


class Fourth(halogen.Schema[FourthData]):
    value = halogen.Attr(halogen.types.String())
