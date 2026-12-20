"""Предметная область из YAML — для тех, кому хватает описания без кода.

Это библиотека, а не предметная область: объекта `DOMAIN` здесь нет,
и реестр ядра её не показывает. Область на её основе — пакет
`planner_<домен>` с файлом `domain.yaml` и одной строкой:

    DOMAIN = planner_generic.load(Path(__file__).with_name("domain.yaml"))

Как написать свою область — docs/PLUGINS.md.
"""

from __future__ import annotations

from planner_generic.domain import (
    GenericDomain,
    GenericJob,
    GenericWorker,
    build,
    load,
    load_spec,
)

__all__ = ["GenericDomain", "GenericJob", "GenericWorker", "build", "load", "load_spec"]
