"""Поиск плагинов предметной области (docs/REFACTORING.md §2).

Ядро не импортирует плагины: оно их находит. Два способа, в порядке
предпочтения:

1. точка входа `planner.domains` в метаданных установленного пакета —
   так плагин может жить в отдельном репозитории и ставиться отдельно;
2. обход модулей на `sys.path`, чьё имя начинается на `planner_` —
   так работает разработка из исходников, когда `pip install -e .`
   ещё не выполнен.

Оба способа дают один и тот же результат: объект `DOMAIN` из пакета.
"""

from __future__ import annotations

import importlib
import pkgutil
from functools import cache

from planner.core.domain import DomainPlugin
from planner.core.models import Scenario

ENTRY_POINT_GROUP = "planner.domains"
PACKAGE_PREFIX = "planner_"


class DomainError(RuntimeError):
    """Домен не найден или найден не тот."""


@cache
def all_domains() -> dict[str, DomainPlugin]:
    """Все доступные предметные области по их идентификаторам."""
    found: dict[str, DomainPlugin] = {}

    from importlib.metadata import entry_points

    for entry in entry_points(group=ENTRY_POINT_GROUP):
        domain = entry.load()
        found[domain.id] = domain

    for module in pkgutil.iter_modules():
        if not module.name.startswith(PACKAGE_PREFIX):
            continue
        package = importlib.import_module(module.name)
        domain = getattr(package, "DOMAIN", None)
        if domain is not None and domain.id not in found:
            found[domain.id] = domain

    return found


def register(domain: DomainPlugin) -> None:
    """Добавить предметную область вручную, без пакета `planner_*`.

    Нужно тестам ядра, у которых своя игрушечная область, и сервису,
    который встраивает ядро и собирает область на лету.
    """
    all_domains()[domain.id] = domain


def unregister(domain_id: str) -> None:
    """Убрать область, добавленную `register`; неизвестный id — не ошибка."""
    all_domains().pop(domain_id, None)


def get(domain_id: str) -> DomainPlugin:
    domains = all_domains()
    if domain_id not in domains:
        known = ", ".join(sorted(domains)) or "ни одной"
        raise DomainError(f"нет предметной области «{domain_id}»; доступны: {known}")
    return domains[domain_id]


def resolve(scenario: Scenario) -> DomainPlugin:
    """Предметная область сценария — по полю `Scenario.domain`."""
    if scenario.domain:
        return get(scenario.domain)
    return default(f"сценарий «{scenario.id}» не говорит, к какой относится")


def default(ambiguity: str = "непонятно, какую взять") -> DomainPlugin:
    """Единственная предметная область, если она одна."""
    domains = all_domains()
    if not domains:
        raise DomainError(
            "не найдено ни одной предметной области: ожидался пакет "
            f"«{PACKAGE_PREFIX}<домен>» с объектом DOMAIN"
        )
    if len(domains) == 1:
        return next(iter(domains.values()))
    raise DomainError(f"областей несколько ({', '.join(sorted(domains))}), а {ambiguity}")
