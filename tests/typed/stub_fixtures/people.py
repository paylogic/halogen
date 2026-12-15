import halogen


class Person(halogen.Schema):
    name = halogen.Attr(halogen.types.String())
    nickname = halogen.Attr(halogen.types.Nullable(halogen.types.String()), required=False)
