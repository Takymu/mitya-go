"""Настраиваемые допущения второго этапа."""

from __future__ import annotations

from functools import lru_cache

import yaml

from planner.paths import CONFIG_DIR


@lru_cache(maxsize=1)
def settings() -> dict:
    return yaml.safe_load((CONFIG_DIR / "stage2.yaml").read_text(encoding="utf-8"))
