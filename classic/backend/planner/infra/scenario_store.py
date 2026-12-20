"""Чтение и запись сценариев: `data/<домен>/scenarios/<id>.json`.

Идентификатор сценария уникален на весь сервис, поэтому загрузка по нему
ищет во всех предметных областях сразу.
"""

from __future__ import annotations

import json
from pathlib import Path

from planner.core.models import Scenario
from planner.infra.paths import DATA_DIR, scenarios_dir


def scenario_path(scenario_id: str, domain: str) -> Path:
    return scenarios_dir(domain) / f"{scenario_id}.json"


def save(scenario: Scenario, directory: Path | None = None) -> Path:
    path = (directory or scenarios_dir(scenario.domain)) / f"{scenario.id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = scenario.model_dump(mode="json", exclude_defaults=False)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def _paths(directory: Path | None) -> list[Path]:
    if directory is not None:
        return sorted(directory.glob("*.json"))
    return sorted(DATA_DIR.glob("*/scenarios/*.json"))


def load(scenario_id: str, directory: Path | None = None) -> Scenario:
    for path in _paths(directory):
        if path.stem == scenario_id:
            return Scenario.model_validate_json(path.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"нет сценария {scenario_id}")


def load_all(directory: Path | None = None) -> list[Scenario]:
    return [
        Scenario.model_validate_json(path.read_text(encoding="utf-8"))
        for path in _paths(directory)
    ]
