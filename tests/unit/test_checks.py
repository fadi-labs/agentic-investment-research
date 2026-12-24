"""Plant violations in a copy of the project and run the real checks on it."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
PACKAGE = "agentic_investment_research"

LINT = ("ruff", "check", ".")
FORMAT = ("ruff", "format", "--check", ".")
TYPES = ("mypy", "src")
TESTS = ("pytest",)
LAYERING = ("lint-imports",)

FRAMEWORKS = (
    "agent_framework",
    "azure",
    "openai",
    "sqlalchemy",
    "alembic",
    "psycopg",
    "httpx",
    "opentelemetry",
)

# The import table in specs/001-developer-tooling-ci/spec.md
ALLOWED_IMPORTS: dict[str, set[str]] = {
    "domain": set(),
    "application": {"domain"},
    "agents": {"application", "domain"},
    "infrastructure": {"application", "domain"},
    "orchestration": {"agents", "application", "domain"},
    "interfaces": {
        "agents",
        "application",
        "domain",
        "infrastructure",
        "orchestration",
    },
}
FORBIDDEN_PAIRS = [
    (importer, imported)
    for importer, allowed in ALLOWED_IMPORTS.items()
    for imported in ALLOWED_IMPORTS
    if imported != importer and imported not in allowed
]


class Project:
    """A temporary copy of the project settings and source."""

    def __init__(self, root: Path) -> None:
        self.root = root
        shutil.copy(ROOT / "pyproject.toml", root)
        shutil.copytree(
            ROOT / "src", root / "src", ignore=shutil.ignore_patterns("__pycache__")
        )

    def plant(self, path: str, text: str) -> Path:
        """Write a file inside the package."""
        return self.write(f"src/{PACKAGE}/{path}", text)

    def write(self, path: str, text: str) -> Path:
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")
        return file

    def run(self, check: tuple[str, ...]) -> tuple[int, str]:
        """Return the exit code and the output with whitespace collapsed."""
        if check == TYPES:
            self._seed_type_cache()
        # Not through `uv run`, which could use the network
        tool = shutil.which(check[0], path=Path(sys.executable).parent)
        assert tool, f"{check[0]} is not installed"
        result = subprocess.run(
            [tool, *check[1:]],
            check=False,
            cwd=self.root,
            # PYTHONPATH: otherwise import-linter checks the real package
            env={
                **os.environ,
                "PYTHONPATH": str(self.root / "src"),
                "PYTHONIOENCODING": "utf8",
            },
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )
        return result.returncode, " ".join((result.stdout + result.stderr).split())

    def _seed_type_cache(self) -> None:
        """Start mypy from the project's own cache, when there is one.

        Without it each copy type-checks every library again, which takes long enough
        to pass the timeout on a busy machine. mypy compares each cached file with the
        source, so a stale cache costs time and never changes the result.
        """
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        cache = ROOT / ".mypy_cache" / version
        if cache.is_dir():
            shutil.copytree(cache, self.root / ".mypy_cache" / version)


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)


@pytest.mark.parametrize("check", [LINT, FORMAT, TYPES, LAYERING], ids=" ".join)
def test_unmodified_copy_passes(project: Project, check: tuple[str, ...]) -> None:
    code, output = project.run(check)

    assert code == 0, output


def test_lint_rejects_unused_import(project: Project) -> None:
    project.plant("interfaces/planted.py", "import os\n")

    code, output = project.run(LINT)

    assert code == 1, output
    assert "F401" in output
    assert "planted.py" in output


def test_format_rejects_bad_formatting_without_changing_the_file(
    project: Project,
) -> None:
    file = project.plant("interfaces/planted.py", "x  =  1\n")

    code, output = project.run(FORMAT)

    assert code == 1, output
    assert "planted.py" in output
    assert file.read_text(encoding="utf-8") == "x  =  1\n"


def test_lint_rejects_folder_without_init_file(project: Project) -> None:
    # import-linter cannot see such a folder
    project.plant("shared/planted.py", "")

    code, output = project.run(LINT)

    assert code == 1, output
    assert "INP001" in output
    assert "planted.py" in output


def test_lint_rejects_datetime_without_timezone(project: Project) -> None:
    project.plant(
        "interfaces/planted.py",
        "from datetime import datetime\n\nNOW = datetime.now()\n",
    )

    code, output = project.run(LINT)

    assert code == 1, output
    assert "DTZ005" in output
    assert "planted.py" in output


@pytest.mark.parametrize(
    ("source", "error"),
    [
        ("def planted():\n    return 1\n", "[no-untyped-def]"),
        ('def planted() -> int:\n    return "1"\n', "[return-value]"),
    ],
    ids=["no type hints", "wrong return type"],
)
def test_types_rejects_function(project: Project, source: str, error: str) -> None:
    project.plant("interfaces/planted.py", source)

    code, output = project.run(TYPES)

    assert code == 1, output
    assert error in output
    assert "planted.py" in output


def test_tests_reject_false_assertion(project: Project) -> None:
    project.write("tests/test_good.py", "def test_good() -> None:\n    assert True\n")
    code, output = project.run(TESTS)
    assert code == 0, output

    project.write("tests/test_bad.py", "def test_bad() -> None:\n    assert 1 == 2\n")
    code, output = project.run(TESTS)

    assert code == 1, output
    assert "FAILED tests/test_bad.py::test_bad" in output


def test_tests_fail_when_none_are_collected(project: Project) -> None:
    project.write("tests/unit/.gitkeep", "")

    code, output = project.run(TESTS)

    assert code == pytest.ExitCode.NO_TESTS_COLLECTED, output
    assert "no tests ran" in output


@pytest.mark.parametrize("layer", ALLOWED_IMPORTS)
def test_layer_package_exists(layer: str) -> None:
    assert (ROOT / "src" / PACKAGE / layer / "__init__.py").is_file()


def test_layering_accepts_all_allowed_imports_together(project: Project) -> None:
    for importer, allowed in ALLOWED_IMPORTS.items():
        if importer == "interfaces":
            # Only this module may import infrastructure
            project.plant(
                "interfaces/composition.py", f"import {PACKAGE}.infrastructure\n"
            )
            allowed = allowed - {"infrastructure"}
        imports = [f"import {PACKAGE}.{imported}\n" for imported in sorted(allowed)]
        project.plant(f"{importer}/planted.py", "".join(imports))

    code, output = project.run(LAYERING)

    assert code == 0, output


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("interfaces/cli/planted.py", "interfaces.cli.planted"),
        ("interfaces/web/__init__.py", "interfaces.web"),
        ("interfaces/__init__.py", "interfaces"),
    ],
)
def test_layering_rejects_infrastructure_outside_composition(
    project: Project, path: str, module: str
) -> None:
    imported = f"{PACKAGE}.infrastructure.settings.loader"
    project.plant(path, f"import {imported}\n")

    code, output = project.run(LAYERING)

    assert code == 1, output
    assert f"{PACKAGE}.{module} -> {imported} (l.1)" in output


def test_there_are_17_forbidden_pairs() -> None:
    assert len(FORBIDDEN_PAIRS) == 17


@pytest.mark.parametrize(("importer", "imported"), FORBIDDEN_PAIRS)
def test_layering_rejects_forbidden_import(
    project: Project, importer: str, imported: str
) -> None:
    project.plant(f"{importer}/planted.py", f"import {PACKAGE}.{imported}\n")

    code, output = project.run(LAYERING)

    assert code == 1, output
    assert f"{PACKAGE}.{importer}.planted -> {PACKAGE}.{imported} (l.1)" in output


@pytest.mark.parametrize(
    "source",
    [
        "from .. import application\n",
        f"def planted() -> None:\n    import {PACKAGE}.application\n",
        "from typing import TYPE_CHECKING\n\n"
        f"if TYPE_CHECKING:\n    import {PACKAGE}.application\n",
    ],
    ids=["relative", "in function", "TYPE_CHECKING"],
)
def test_layering_counts_every_kind_of_import(project: Project, source: str) -> None:
    project.plant("domain/planted.py", source)

    code, output = project.run(LAYERING)

    assert code == 1, output
    assert f"{PACKAGE}.domain.planted -> {PACKAGE}.application" in output


@pytest.mark.parametrize(
    ("path", "module"), [("common.py", "common"), ("shared/__init__.py", "shared")]
)
def test_layering_rejects_module_beside_the_layers(
    project: Project, path: str, module: str
) -> None:
    project.plant(path, "")

    code, output = project.run(LAYERING)

    assert code == 1, output
    assert f"not listed as layers: - {PACKAGE}.{module} " in output


@pytest.mark.parametrize(
    ("layer", "package"),
    [
        *[
            (layer, package)
            for layer in ("domain", "application")
            for package in FRAMEWORKS
        ],
        ("domain", "pydantic"),
    ],
)
def test_layering_rejects_forbidden_package(
    project: Project, layer: str, package: str
) -> None:
    project.plant(f"{layer}/planted.py", f"import {package}\n")

    code, output = project.run(LAYERING)

    assert code == 1, output
    assert f"{PACKAGE}.{layer}.planted -> {package} (l.1)" in output


def test_layering_accepts_pydantic_in_application(project: Project) -> None:
    project.plant("application/planted.py", "import pydantic\n")

    code, output = project.run(LAYERING)

    assert code == 0, output


def test_layering_shows_chain_to_indirectly_imported_package(project: Project) -> None:
    # Through the root package, so that only the package rule breaks
    project.plant("__init__.py", "import httpx\n")
    project.plant("domain/planted.py", f"import {PACKAGE}\n")

    code, output = project.run(LAYERING)

    assert code == 1, output
    assert (
        f"{PACKAGE}.domain.planted -> {PACKAGE} (l.1) {PACKAGE} -> httpx (l.1)"
        in output
    )


def folders_without_init_file(package: Path) -> list[str]:
    """Return the folders with Python code at any depth but no `__init__.py`."""
    folders = {
        folder
        for file in package.rglob("*.py")
        if "__pycache__" not in file.parts
        for folder in file.relative_to(package).parents
    }
    return sorted(
        folder.as_posix()
        for folder in folders
        if not (package / folder / "__init__.py").is_file()
    )


def test_every_source_folder_has_init_file() -> None:
    # import-linter cannot see below such a folder, and INP001 misses it if it has only subfolders
    assert folders_without_init_file(ROOT / "src" / PACKAGE) == []


@pytest.mark.parametrize(
    ("path", "folder"),
    [("domain/a/b/__init__.py", "domain/a"), ("shared/sub/__init__.py", "shared")],
    ids=["inside a layer", "beside the layers"],
)
def test_nested_package_below_folder_without_init_file_is_found(
    project: Project, path: str, folder: str
) -> None:
    project.plant(path, f"import {PACKAGE}.infrastructure\n")

    assert folders_without_init_file(project.root / "src" / PACKAGE) == [folder]


def test_leftover_cache_folder_is_ignored(project: Project) -> None:
    project.plant("domain/removed/__pycache__/old.cpython-313.pyc", "")

    assert folders_without_init_file(project.root / "src" / PACKAGE) == []
