"""Вторая предметная область: сантехники из одного YAML (docs/REFACTORING.md §8 п.5)."""

from __future__ import annotations

import json

from planner.core import registry, solver
from planner.core.models import PlanParams
from planner.core.validate import Geo
from planner_plumbers import DOMAIN
from planner_plumbers.generate import generate

FAST = PlanParams(objective="min_distance", time_limit_s=5)


def test_domain_is_found_by_registry():
    assert registry.get("plumbers") is DOMAIN
    assert DOMAIN.vocabulary.worker.nom == "сантехник"


def test_generator_is_reproducible():
    first, second = generate(seed=7), generate(seed=7)
    assert first.model_dump() == second.model_dump()
    assert len(first.jobs) == 40 and len(first.workers) == 6
    assert first.domain == "plumbers"


def test_scenario_survives_json_roundtrip():
    scenario = generate()
    again = type(scenario).model_validate_json(scenario.model_dump_json())
    assert type(again.jobs[0]) is DOMAIN.job_model
    assert again.model_dump() == scenario.model_dump()


def test_plan_serves_emergencies_and_speaks_plumber():
    scenario = generate()
    plan = solver.plan(scenario, Geo(scenario), FAST)
    assigned = {stop.job_id for route in plan.routes for stop in route.stops}
    emergencies = {j.id for j in scenario.jobs if j.priority_class == "emergency"}
    assert emergencies <= assigned, "аварии обслуживаются в первую очередь"
    assert len(assigned) >= 30

    text = json.dumps(plan.model_dump(mode="json"), ensure_ascii=False).lower()
    for word in ("инженер", "заявк", "бригад"):
        assert word not in text, f"в плане сантехников слово «{word}»"
