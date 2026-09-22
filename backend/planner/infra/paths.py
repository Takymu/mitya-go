"""Пути проекта. Единственное место, где зашита структура каталогов.

Данные каждой предметной области лежат в `data/<домен>/`: настройки,
исходные выгрузки и собранные сценарии. Общие для всех кэши — геокодер,
OSRM, геометрия маршрутов — в `data/cache/`: адрес и дорога одинаковы
для инженера связи и для сантехника.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
RUNTIME_DIR = ROOT / "runtime"
PLANS_DIR = RUNTIME_DIR / "plans"


def domain_dir(domain_id: str) -> Path:
    """Данные предметной области: `data/<домен>/`."""
    return DATA_DIR / domain_id


def scenarios_dir(domain_id: str) -> Path:
    return domain_dir(domain_id) / "scenarios"


def ensure_dirs() -> None:
    for path in (CACHE_DIR, PLANS_DIR):
        path.mkdir(parents=True, exist_ok=True)


def _from_dotenv(env_name: str) -> str | None:
    path = ROOT / ".env"
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == env_name:
            return value.strip().strip('"').strip("'") or None
    return None


def read_secret(env_name: str, *filenames: str) -> str | None:
    """Ключ из переменной окружения, из .env или из файла в корне (всё в .gitignore)."""
    import os

    value = os.environ.get(env_name)
    if value and value.strip():
        return value.strip()
    value = _from_dotenv(env_name)
    if value:
        return value
    for name in filenames:
        candidate = ROOT / name
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8").strip()
            if text:
                return text.splitlines()[0].strip()
    return None
