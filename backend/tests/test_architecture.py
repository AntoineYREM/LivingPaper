"""The rule of dependencies between layers (hexagonal architecture), as in the .NET ArchitectureTests: the application depends on the
domain only, the adapters on the application and the domain, and only the web layer wires everything together."""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "livingpaper"

ALLOWED = {
    "domain": {"domain"},
    "application": {"domain", "application"},
    "infrastructure": {"domain", "application", "infrastructure"},
    "persistence": {"domain", "application", "persistence"},
    "web": {"domain", "application", "infrastructure", "persistence", "web"},
    # The evaluation tool wires the layers as the site does (it reads the configuration of the site); nothing imports it.
    "evals": {"domain", "application", "infrastructure", "persistence", "web", "evals"},
}

# What the inner layers may not use: a web framework, a template engine, the server.
FRAMEWORKS = {"fastapi", "starlette", "jinja2", "uvicorn", "markupsafe"}


def imports_of(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


@pytest.mark.parametrize("layer", sorted(ALLOWED))
def test_each_layer_only_imports_what_it_may(layer: str) -> None:
    wrong = []
    for path in (PACKAGE / layer).rglob("*.py"):
        for name in imports_of(path):
            parts = name.split(".")
            if parts[0] == "livingpaper" and len(parts) > 1 and parts[1] not in ALLOWED[layer]:
                wrong.append(f"{path.name} imports {name}")
            if layer in {"domain", "application"} and parts[0] in FRAMEWORKS:
                wrong.append(f"{path.name} imports {name}")

    assert wrong == []


def test_the_domain_has_no_dependency_at_all() -> None:
    third_party = {"pydantic", "pydantic_settings", *FRAMEWORKS}
    used = {name.split(".")[0] for path in (PACKAGE / "domain").rglob("*.py") for name in imports_of(path)}

    assert used & third_party == set()
