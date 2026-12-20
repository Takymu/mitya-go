from dataclasses import replace

import pytest
from planner.core.models import PlanParams
from planner.core.preparation import prepare
from planner.ingest import store

from tests.plugins.duration_normative.kernel import (
    NORMATIVE,
    VARIABLE,
    from_scenario,
    make_runtime,
    view_of,
)

REGIONS = ("demo", "vostok", "yugo-vostok", "yugocentr")


def current(scenario, variable):
    """Длительности заявок, которые даёт старая подготовка сценария к расчёту."""
    prepared = prepare(scenario, PlanParams(variable_duration=variable))
    return {item.id: item.duration_min for item in prepared.orders}


def durations(tmp_path, monkeypatch, orders, plugins):
    view = view_of(make_runtime(tmp_path, monkeypatch, orders), plugins)
    return {item.id: view.duration(item) for item in orders}


def without_duration(order):
    return replace(order, fields={name: value for name, value in order.fields.items() if name != "duration_min"})


@pytest.mark.parametrize("region", REGIONS)
def test_scenario_normatives_equal_what_the_current_code_gives(tmp_path, monkeypatch, region):
    scenario = store.load(region)
    orders = [without_duration(from_scenario(item)) for item in scenario.orders]

    assert durations(tmp_path, monkeypatch, orders, NORMATIVE) == current(scenario, False)


@pytest.mark.parametrize("region", REGIONS)
def test_scenario_variable_durations_equal_what_the_current_code_gives(tmp_path, monkeypatch, region):
    scenario = store.load(region)
    orders = [from_scenario(item) for item in scenario.orders]

    assert durations(tmp_path, monkeypatch, orders, VARIABLE) == current(scenario, True)


def test_variable_duration_changes_some_demo_orders():
    demo = store.load("demo")

    assert current(demo, True) != current(demo, False)
