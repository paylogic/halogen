"""Tests for writing and checking the stub files of a package."""

import itertools
import json
import shutil
import subprocess
import textwrap
from pathlib import Path
from typing import Callable, Dict

import pytest

import halogen
from halogen.stubgen import HEADER, HandWrittenStubError, import_modules, main, outdated_stubs, write_stubs

SCHEMAS = """\
import halogen


class Person(halogen.Schema):
    name = halogen.Attr(halogen.types.String())
"""

_package_numbers = itertools.count()


@pytest.fixture
def make_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[Dict[str, str]], str]:
    """Return a function that writes a package with the given files and returns its importable name."""
    monkeypatch.syspath_prepend(str(tmp_path))

    def make(files: Dict[str, str]) -> str:
        name = f"stubgen_package_{next(_package_numbers)}"
        for relative, source in {"__init__.py": "", **files}.items():
            path = tmp_path / name / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(source), encoding="utf-8")
        return name

    return make


@pytest.fixture
def typecheck_stubs(tmp_path: Path) -> Callable[[str, str], None]:
    pyrefly = shutil.which("pyrefly")
    if pyrefly is None:
        pytest.skip("Pyrefly is installed by tox -e py39-typecheck")

    def check(package: str, source: str) -> None:
        typings = tmp_path / "typings"
        write_stubs(import_modules([package]), typings)
        caller = tmp_path / "caller.py"
        caller.write_text(textwrap.dedent(source), encoding="utf-8")
        config = tmp_path / "pyrefly.toml"
        search_path = [typings, tmp_path, Path(halogen.__file__).resolve().parents[1]]
        config.write_text(f"search-path = {json.dumps([str(path) for path in search_path])}\n", encoding="utf-8")

        result = subprocess.run(
            [pyrefly, "check", "--config", str(config), str(caller)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    return check


def test_typechecks_generated_async_generator(
    make_package: Callable[[Dict[str, str]], str], typecheck_stubs: Callable[[str, str], None]
) -> None:
    package = make_package(
        {
            "schemas.py": SCHEMAS
            + """
from typing import AsyncIterator

async def stream() -> AsyncIterator[str]:
    yield "Ada"
"""
        }
    )

    typecheck_stubs(
        package,
        f"""\
        from typing import AsyncIterator
        from typing_extensions import assert_type
        from {package}.schemas import stream

        assert_type(stream(), AsyncIterator[str])

        async def collect() -> list[str]:
            return [name async for name in stream()]
        """,
    )


def test_typechecks_generated_generic_helper(
    make_package: Callable[[Dict[str, str]], str], typecheck_stubs: Callable[[str, str], None]
) -> None:
    package = make_package(
        {
            "schemas.py": SCHEMAS
            + """
from datetime import date
from typing import TypeVar

Text = TypeVar("Text", str, bytes)
Day = TypeVar("Day", bound="date")


def keep(values: list[Text]) -> list[Text]:
    return values


def same_day(value: Day) -> Day:
    return value
"""
        }
    )

    typecheck_stubs(
        package,
        f"""\
        from datetime import date, datetime
        from typing_extensions import assert_type
        from {package}.schemas import keep, same_day

        assert_type(keep(["Ada"]), list[str])
        assert_type(keep([b"Ada"]), list[bytes])
        assert_type(same_day(date.today()), date)
        assert_type(same_day(datetime.now()), datetime)
        """,
    )


def test_write_stubs_writes_stub_next_to_each_schema_module(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schemas.py": SCHEMAS, "helpers.py": "VALUE = 1\n"})

    written = write_stubs(import_modules([package]))

    assert written == [tmp_path / package / "schemas.pyi"]
    assert "class Person(halogen.Schema[PersonData]): ..." in written[0].read_text(encoding="utf-8")


def test_write_stubs_preserves_annotated_helpers_and_dispatch(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package(
        {
            "schemas.py": """\
        from __future__ import annotations

        from pathlib import Path
        from typing import ClassVar, Optional

        import halogen


        class PresetConfig(halogen.Schema):
            name = halogen.Attr(halogen.types.String())

            @classmethod
            def build(cls, name: str) -> Path:
                return Path(name)


        class WritePreset(halogen.Schema):
            config_schema: ClassVar[type[PresetConfig]] = PresetConfig


        PRESETS: dict[str, type[WritePreset]] = {"preset": WritePreset}


        def build_state(name: str, /, *, source: Optional[Path] = None) -> Path:
            return source if source is not None else PRESETS[name].config_schema.build(name)
        """,
        }
    )

    written = write_stubs(import_modules([package]), tmp_path / "typings")
    stub = next(path for path in written if path.suffix == ".pyi").read_text(encoding="utf-8")

    assert "class PresetConfig(halogen.Schema[PresetConfigData]):" in stub
    assert "    @classmethod\n    def build(cls, name: str) -> Path: ..." in stub
    assert "    config_schema: ClassVar[type[PresetConfig]]" in stub
    assert "PRESETS: dict[str, type[WritePreset]]" in stub
    assert "def build_state(name: str, /, *, source: Optional[Path] = ...) -> Path: ..." in stub


def test_write_stubs_removes_generated_stub_of_module_without_schemas(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"helpers.py": "VALUE = 1\n", "helpers.pyi": f"{HEADER}\nVALUE: int\n"})

    removed = write_stubs(import_modules([package]))

    assert removed == [tmp_path / package / "helpers.pyi"]
    assert not removed[0].exists()


def test_write_stubs_keeps_hand_written_stub(make_package: Callable[[Dict[str, str]], str], tmp_path: Path) -> None:
    package = make_package({"helpers.py": "VALUE = 1\n", "helpers.pyi": "VALUE: int\n"})

    changed = write_stubs(import_modules([package]))

    assert changed == []
    assert (tmp_path / package / "helpers.pyi").exists()


def test_write_stubs_for_one_module_keeps_stubs_of_other_modules(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"a.py": SCHEMAS, "b.py": SCHEMAS})
    write_stubs(import_modules([package]))

    changed = write_stubs(import_modules([f"{package}.a"]))

    assert changed == []
    assert (tmp_path / package / "b.pyi").exists()


def test_write_stubs_for_one_module_removes_its_stub_when_it_has_no_schemas(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"helpers.py": "VALUE = 1\n", "helpers.pyi": f"{HEADER}\nVALUE: int\n"})

    removed = write_stubs(import_modules([f"{package}.helpers"]))

    assert removed == [tmp_path / package / "helpers.pyi"]


def test_outdated_stubs_lists_missing_and_changed_stubs(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"a.py": SCHEMAS, "b.py": SCHEMAS, "b.pyi": f"{HEADER}\nold\n"})

    outdated = outdated_stubs(import_modules([package]))

    assert outdated == [tmp_path / package / "a.pyi", tmp_path / package / "b.pyi"]


def test_outdated_stubs_empty_after_writing(make_package: Callable[[Dict[str, str]], str]) -> None:
    modules = import_modules([make_package({"schemas.py": SCHEMAS})])
    write_stubs(modules)

    outdated = outdated_stubs(modules)

    assert outdated == []


def test_main_check_fails_when_stubs_are_outdated(make_package: Callable[[Dict[str, str]], str]) -> None:
    package = make_package({"schemas.py": SCHEMAS})

    result = main([package, "--check"])

    assert result == 1


def test_main_check_passes_after_writing_stubs(make_package: Callable[[Dict[str, str]], str]) -> None:
    package = make_package({"schemas.py": SCHEMAS})
    main([package])

    result = main([package, "--check"])

    assert result == 0


def test_import_modules_skips_modules_matching_exclude_pattern(make_package: Callable[[Dict[str, str]], str]) -> None:
    package = make_package({"schemas.py": SCHEMAS, "wsgi/__init__.py": "raise RuntimeError('side effect')\n"})

    modules = import_modules([package], exclude=["*.wsgi"])

    assert [module.__name__ for module in modules] == [package, f"{package}.schemas"]


def test_write_stubs_writes_stub_into_stub_package_of_output_dir(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"api/schemas.py": SCHEMAS, "api/__init__.py": ""})
    output_dir = tmp_path / "typings"

    write_stubs(import_modules([package]), output_dir=output_dir)

    assert (output_dir / f"{package}-stubs" / "api" / "schemas.pyi").is_file()
    assert not (tmp_path / package / "api" / "schemas.pyi").exists()


def test_write_stubs_removes_generated_stub_of_deleted_module_from_output_dir(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schemas.py": SCHEMAS})
    output_dir = tmp_path / "typings"
    stale = output_dir / f"{package}-stubs" / "deleted.pyi"
    stale.parent.mkdir(parents=True)
    stale.write_text(f"{HEADER}\nVALUE: int\n", encoding="utf-8")

    changed = write_stubs(import_modules([package]), output_dir=output_dir)

    assert stale in changed
    assert not stale.exists()


@pytest.mark.parametrize("separate", [False, True], ids=["inline", "output-dir"])
def test_stubgen_detects_and_removes_deleted_subpackage_unless_excluded(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path, separate: bool
) -> None:
    package = make_package({})
    modules = import_modules([package])
    output_dir = tmp_path / "typings" if separate else None
    root = output_dir / f"{package}-stubs" if output_dir else tmp_path / package
    deleted = root / "old" / "models"
    deleted.mkdir(parents=True)
    stale = [deleted / "__init__.pyi", deleted / "person.pyi"]
    for path in stale:
        path.write_text(f"{HEADER}\n", encoding="utf-8")

    assert outdated_stubs(modules, output_dir, exclude=[f"{package}.old"]) == []
    assert write_stubs(modules, output_dir, exclude=[f"{package}.old"]) == []
    assert outdated_stubs(modules, output_dir) == stale
    assert write_stubs(modules, output_dir) == stale
    assert not any(path.exists() for path in stale)


def test_write_stubs_marks_stub_package_in_output_dir_as_partial(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schemas.py": SCHEMAS})
    output_dir = tmp_path / "typings"

    write_stubs(import_modules([package]), output_dir=output_dir)

    assert (output_dir / f"{package}-stubs" / "py.typed").read_text(encoding="utf-8") == "partial\n"


def test_main_check_with_output_dir_passes_after_writing_stubs(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schemas.py": SCHEMAS})
    output_dir = str(tmp_path / "typings")
    main([package, "--output-dir", output_dir])

    result = main([package, "--output-dir", output_dir, "--check"])

    assert result == 0


def test_write_stubs_refuses_to_overwrite_hand_written_stub_of_schema_module(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schemas.py": SCHEMAS, "schemas.pyi": "Person: object\n"})
    modules = import_modules([package])

    with pytest.raises(HandWrittenStubError) as error:
        write_stubs(modules)

    assert error.value.paths == [tmp_path / package / "schemas.pyi"]
    assert (tmp_path / package / "schemas.pyi").read_text(encoding="utf-8") == "Person: object\n"


def test_main_fails_without_writing_when_a_stub_is_hand_written(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    package = make_package({"a.py": SCHEMAS, "b.py": SCHEMAS, "b.pyi": "Person: object\n"})

    result = main([package])

    assert result == 1
    assert not (tmp_path / package / "a.pyi").exists()
    assert f"{tmp_path / package / 'b.pyi'}" in capsys.readouterr().err


def test_main_check_fails_when_a_stub_is_hand_written(
    make_package: Callable[[Dict[str, str]], str], capsys: pytest.CaptureFixture[str]
) -> None:
    package = make_package({"schemas.py": SCHEMAS, "schemas.pyi": "Person: object\n"})

    result = main([package, "--check"])

    assert result == 1
    assert "schemas.pyi" in capsys.readouterr().err


def test_main_keeps_generated_stub_of_excluded_module(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schema.py": SCHEMAS, "other.py": SCHEMAS})
    main([package])

    checked = main([package, "--exclude", f"{package}.schema", "--check"])
    main([package, "--exclude", f"{package}.schema"])

    assert checked == 0
    assert (tmp_path / package / "schema.pyi").exists()


def test_main_keeps_generated_stub_of_excluded_module_in_output_dir(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schema.py": SCHEMAS, "other.py": SCHEMAS})
    output_dir = str(tmp_path / "typings")
    main([package, "--output-dir", output_dir])

    main([package, "--output-dir", output_dir, "--exclude", f"{package}.schema"])

    assert (tmp_path / "typings" / f"{package}-stubs" / "schema.pyi").exists()


def test_write_stubs_writes_stub_of_top_level_module_into_its_own_stub_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    name = f"stubgen_module_{next(_package_numbers)}"
    (tmp_path / f"{name}.py").write_text(SCHEMAS, encoding="utf-8")
    output_dir = tmp_path / "typings"

    written = write_stubs(import_modules([name]), output_dir=output_dir)

    assert written == [output_dir / f"{name}-stubs" / "__init__.pyi", output_dir / f"{name}-stubs" / "py.typed"]


def test_write_stubs_skips_excluded_module_among_given_modules(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schema.py": SCHEMAS, "other.py": SCHEMAS})

    written = write_stubs(import_modules([package]), exclude=[f"{package}.schema"])

    assert written == [tmp_path / package / "other.pyi"]


def test_outdated_stubs_skips_excluded_module_among_given_modules(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schema.py": SCHEMAS, "other.py": SCHEMAS})

    outdated = outdated_stubs(import_modules([package]), exclude=[f"{package}.schema"])

    assert outdated == [tmp_path / package / "other.pyi"]


def test_write_stubs_skips_submodules_of_excluded_package_among_given_modules(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"sub/__init__.py": "", "sub/schema.py": SCHEMAS, "other.py": SCHEMAS})

    written = write_stubs(import_modules([package]), exclude=[f"{package}.sub"])

    assert written == [tmp_path / package / "other.pyi"]


def test_write_stubs_imports_generic_origins_and_avoids_local_typed_dict_collisions(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package(
        {
            "other.py": """\
                class Payload:
                    pass
                """,
            "schemas.py": """\
                from typing import Literal, Mapping, Tuple
                from typing_extensions import TypedDict
                import halogen
                from .other import Payload as ExternalPayload

                class Payload(TypedDict):
                    tag: Literal["a", "b"]
                    counts: Mapping[str, Tuple[int, ...]]

                class ExternalType(halogen.types.Type[ExternalPayload]):
                    pass

                class First(halogen.Schema):
                    ext = halogen.Attr(ExternalType())

                class Second(halogen.Schema[Payload]):
                    tag = halogen.Attr(halogen.types.String())
                """,
        }
    )

    [stub_path] = write_stubs(import_modules([package]))
    stub = stub_path.read_text(encoding="utf-8")

    assert "from typing import Any, Literal\n" in stub
    assert "from collections.abc import Mapping\n" in stub
    assert f"from {package}.other import Payload as Payload_2\n" in stub
    assert "    ext: Payload_2\n" in stub
    assert "    tag: Literal['a', 'b']\n" in stub
    assert "    counts: Mapping[str, tuple[int, ...]]\n" in stub
    assert "class Payload(TypedDict):\n" in stub
