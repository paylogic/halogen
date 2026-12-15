"""Tests for writing and checking the stub files of a package."""

import itertools
import textwrap
from pathlib import Path
from typing import Callable, Dict

import pytest

from halogen.stubgen import HEADER, import_modules, main, outdated_stubs, write_stubs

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


def test_write_stubs_writes_stub_next_to_each_schema_module(
    make_package: Callable[[Dict[str, str]], str], tmp_path: Path
) -> None:
    package = make_package({"schemas.py": SCHEMAS, "helpers.py": "VALUE = 1\n"})

    written = write_stubs(import_modules([package]))

    assert written == [tmp_path / package / "schemas.pyi"]
    assert "class Person(halogen.Schema[PersonData]): ..." in written[0].read_text(encoding="utf-8")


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

