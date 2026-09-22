"""Нормализатор адресов. Все примеры взяты из реальной выгрузки."""

import pytest

from planner.infra.address import normalize


def test_all_real_addresses_parse():
    """На всей выгрузке у каждого адреса должны определиться улица и дом."""
    from planner_beeline import ingest as beeline
    from planner_beeline.paths import RAW_DIR

    if not RAW_DIR.is_dir():
        pytest.skip("нет data/beeline/raw")
    for scenario in beeline.load_all():
        for job in scenario.jobs:
            result = normalize(job.address)
            assert result.street, job.address
            assert result.house, job.address
            assert result.city in ("Москва", "Домодедово", "Кашира", "Ступино"), job.address
