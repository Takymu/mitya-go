"""Правило зависимостей: ядро не знает о предметных областях.

Главная цель рефакторинга (docs/REFACTORING.md §0) проверяется одним
утверждением: ни один модуль `planner/` не импортирует пакет плагина.
Пока рефакторинг не дошёл до этапа 2g, тест помечен xfail — он показывает,
сколько мест ещё осталось, и покраснеет ровно тогда, когда правило начнёт
выполняться и пометку надо будет снять.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import planner

CORE_ROOT = Path(planner.__file__).resolve().parent

#: Пакеты плагинов: всё, что называется planner_<домен>.
PLUGIN_PREFIX = "planner_"

#: Модули предметной области, которые на этапе 2 уедут в плагин билайна.
#: Пока они лежат внутри `planner/`, ядру запрещено ссылаться и на них.
DOMAIN_MODULES = {
    "planner.ingest.beeline",
    "planner.ingest.normatives",
    "planner.ingest.engineers",
    "planner.ingest.equipment",
    "planner.ingest.demo",
    "planner.core.control",
}

#: Ядро — это core, infra и api. `ingest/` и `cli` доменные до этапа 2g.
CORE_PACKAGES = ("core", "infra", "api")


def core_modules() -> list[Path]:
    return sorted(
        path
        for package in CORE_PACKAGES
        for path in (CORE_ROOT / package).rglob("*.py")
        if (CORE_ROOT / package).is_dir()
    )


def imported_names(path: Path) -> set[str]:
    """Что модуль импортирует — с учётом импортов внутри функций."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def offenders() -> list[str]:
    found: list[str] = []
    for path in core_modules():
        relative = path.relative_to(CORE_ROOT.parent).as_posix()
        for name in sorted(imported_names(path)):
            if name.startswith(PLUGIN_PREFIX):
                found.append(f"{relative}: {name}")
            elif any(name == module or name.startswith(module + ".") for module in DOMAIN_MODULES):
                found.append(f"{relative}: {name}")
    return found


@pytest.mark.xfail(reason="снимается на этапе 2g рефакторинга", strict=False)
def test_core_does_not_import_domain_code():
    found = offenders()
    assert not found, "ядро ссылается на предметную область:\n" + "\n".join(found)


def test_the_check_itself_works():
    """Тест-страховка: проверка действительно обходит модули и видит импорты."""
    modules = core_modules()
    assert len(modules) > 10, "не нашли модулей ядра — проверка бессмысленна"
    assert any("solver.py" in path.name for path in modules)
    assert "planner.core.models" in imported_names(CORE_ROOT / "core" / "solver.py")
