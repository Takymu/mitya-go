"""Правило зависимостей: ядро не знает о предметных областях.

Главная цель рефакторинга (docs/REFACTORING.md §0) проверяется одним
утверждением: ни один модуль пакета `planner/` — ни вычислительное ядро,
ни инфраструктура, ни API, ни командная строка — не импортирует пакет
плагина. Плагины ядро находит само, через `planner.core.registry`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import planner

CORE_ROOT = Path(planner.__file__).resolve().parent

#: Пакеты плагинов: всё, что называется planner_<домен>.
PLUGIN_PREFIX = "planner_"

def core_modules() -> list[Path]:
    """Весь пакет `planner/`: ядро, инфраструктура, API и командная строка."""
    return sorted(path for path in CORE_ROOT.rglob("*.py") if "__pycache__" not in path.parts)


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
    return found


def test_core_does_not_import_domain_code():
    found = offenders()
    assert not found, "ядро ссылается на предметную область:\n" + "\n".join(found)


def test_the_check_itself_works():
    """Тест-страховка: проверка действительно обходит модули и видит импорты."""
    modules = core_modules()
    assert len(modules) > 10, "не нашли модулей ядра — проверка бессмысленна"
    assert any("solver.py" in path.name for path in modules)
    assert "planner.core.models" in imported_names(CORE_ROOT / "core" / "solver.py")
