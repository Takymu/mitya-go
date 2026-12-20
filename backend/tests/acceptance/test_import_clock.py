import pytest

from tests.acceptance.conftest import BASE, placed


@pytest.mark.slow
def test_builtin_demo_plans_all_orders_without_setting_day_clock(client):
    day_id = client.load("demo")
    settings = {"kernel": {"engine": "engine-ortools", "time_limit_s": 3, "no_improve_s": 1}}

    computed = client.compute(day_id, plugins=BASE, settings=settings)
    plan = client.plan(day_id, computed["plan_id"])

    assert len(placed(plan)) == 66
    assert [note for note in plan["plan"]["notes"] if note["key"] == "kernel.window.closed"] == []
