"""Предметная область «сантехники»: аварийные и плановые вызовы.

Пример области без кода: всё описано в `domain.yaml`, а пакет только
отдаёт ядру собранный по нему объект `DOMAIN`. Генератор демонстрационного
дня — `python -m planner_plumbers.generate` (docs/PLUGINS.md).
"""

from __future__ import annotations

from pathlib import Path

from planner_generic import load

DOMAIN = load(Path(__file__).with_name("domain.yaml"))
