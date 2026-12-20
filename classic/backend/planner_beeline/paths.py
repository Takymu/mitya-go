"""Где лежат данные билайна: настройки, исходная выгрузка, сценарии."""

from __future__ import annotations

from planner.infra.paths import domain_dir, scenarios_dir

DOMAIN_DIR = domain_dir("beeline")
CONFIG_DIR = DOMAIN_DIR / "config"
RAW_DIR = DOMAIN_DIR / "raw"
SCENARIOS_DIR = scenarios_dir("beeline")
