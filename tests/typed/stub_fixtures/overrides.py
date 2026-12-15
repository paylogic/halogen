import halogen


class Validated(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        if not result.get("name"):
            raise halogen.exceptions.ValidationError("Empty name.")
        return result


class ValidatedChild(Validated):
    @classmethod
    def deserialize(cls, value, **kwargs):
        return super().deserialize(value, **kwargs)


class Mutated(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        result["upper"] = result["name"].upper()
        return result


class Rebuilt(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        return {"name": super().deserialize(value, **kwargs)["name"]}


class Reassigned(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        result = dict(result, extra=1)
        return result


class ChildOfRebuilt(Rebuilt):
    @classmethod
    def deserialize(cls, value, **kwargs):
        return super().deserialize(value, **kwargs)


class Popped(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        result.pop("name")
        return result


def add_extra(data):
    data["extra"] = 1


class PassedOn(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        add_extra(data=result)
        return result
