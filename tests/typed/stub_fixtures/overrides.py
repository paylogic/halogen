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


class Aliased(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        data = result
        data["extra"] = 1
        return result


class Unpacked(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        result, _ = {"other": 1}, None
        return result


class OtherResult:
    @classmethod
    def deserialize(cls, value, **kwargs):
        return {"other": 1}


class Mixed(OtherResult, halogen.Schema):
    name = halogen.Attr(halogen.types.String())


class Inspected(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        if result["name"] == "" or not result:
            raise halogen.exceptions.ValidationError("Empty name.")
        for key in result:
            assert key
        return result


class ItemMutated(halogen.Schema):
    tags = halogen.Attr(halogen.types.List(halogen.types.String()))

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        result["tags"].append(123)
        return result


class GotItemMutated(halogen.Schema):
    tags = halogen.Attr(halogen.types.List(halogen.types.String()))

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        result.get("tags").append(123)
        return result


class FallbackMutated(halogen.Schema):
    tags = halogen.Attr(halogen.types.List(halogen.types.String()))

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        (result or {}).update(extra=1)
        return result


class ItemIterated(halogen.Schema):
    tags = halogen.Attr(halogen.types.List(halogen.types.List(halogen.types.String())))

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        for tags in result["tags"]:
            tags.append(123)
        return result


class OutputPassed(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        return super().deserialize(value, output={})


class OutputPassedPositionally(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, {})
        return result


class OutputUnpacked(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        return super().deserialize(value, **{"output": {}})


class OutputInMapping(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        extra = {"output": {}}
        return super().deserialize(value, **extra)


class OutputSetInKwargs(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        kwargs["output"] = {}
        return super().deserialize(value, **kwargs)


class KwargsPassedByName(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        add_extra(data=kwargs)
        return super().deserialize(value, **kwargs)


class ImplicitNoneReturn(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    def deserialize(cls, value, **kwargs):
        result = super().deserialize(value, **kwargs)
        if result["name"]:
            return result


class AsyncOverride(halogen.Schema):
    name = halogen.Attr(halogen.types.String())

    @classmethod
    async def deserialize(cls, value, **kwargs):
        return super().deserialize(value, **kwargs)


class NestedOverride(halogen.Schema):
    item = halogen.Attr(Rebuilt)
