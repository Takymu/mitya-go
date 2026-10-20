from dataclasses import replace
from types import SimpleNamespace

import pytest

from planner.kernel.changes import Delete, Entry, Put, move_target
from planner.kernel.messages import message
from planner.kernel.records import Order, Plan, Point, RecordType
from planner.kernel.settings import VariantParams
from planner.plugins.duration_variable import PLUGIN, register, set_factors
from planner.plugins.duration_variable.model import Factors

from tests.kernel.fakes import FakeView


ORDER = Order("o1", Point(55.74, 37.65), fields={"skill": "connection"})
STALE = message(PLUGIN, "stale", order=ORDER.id)
PLAN = Plan(id="p1", day_id="day", version=1, routes={}, params=VariantParams())


def record_types():
    contributions = []
    register(SimpleNamespace(add=lambda point, contribution, key="": contributions.append(contribution)))
    return [item for item in contributions if isinstance(item, RecordType)]


@pytest.mark.parametrize(
    ("plan", "manual", "factors", "notes"),
    [
        (PLAN, None, {"floor": 12, "elevator": False}, (STALE,)),
        (replace(PLAN, notes=(STALE,)), Factors("o1", floor=12, elevator=False), {"floor": 3}, (STALE,)),
        (PLAN, None, {"floor": 3, "elevator": True}, ()),
        (replace(PLAN, notes=(STALE,)), Factors("o1", floor=12, elevator=False), None, (STALE,)),
    ],
    ids=["first-edit", "already-stale", "unchanged-duration", "clear-manual"],
)
def test_each_factor_edit_is_in_the_plan_undo_stack(plan, manual, factors, notes):
    view = FakeView(
        records=(ORDER, *((manual,) if manual else ())),
        plan=plan,
        settings={"synthesize": False},
        services={
            "query": lambda *args: {"tech_min": 60, "docs_min": 10},
            "duration": lambda order: 91 if manual else 70,
        },
    )

    changes = set_factors({"order_id": ORDER.id, "factors": factors}, view)
    entry = Entry(1, view.day.day_id, view.actor, f"{PLUGIN}.set-factors", tuple(changes), (), view.now)
    plan_facts = [item.cls for item in record_types() if item.plan_fact]

    assert move_target([entry], view.actor, plan.id, plan_facts) == entry.seq
    assert move_target([entry], view.actor, "other-plan", plan_facts) is None
    assert [change.record.notes for change in changes if isinstance(change, Put) and isinstance(change.record, Plan)] == [notes]
    if factors is None:
        assert Delete(Factors, ORDER.id) in changes
    else:
        assert any(isinstance(change, Put) and isinstance(change.record, Factors) for change in changes)


def test_a_day_factor_edit_does_not_touch_a_plan():
    view = FakeView(
        records=(ORDER,),
        settings={"synthesize": False},
        services={"query": lambda *args: {"tech_min": 60, "docs_min": 10}, "duration": lambda order: 70},
    )

    changes = set_factors({"order_id": ORDER.id, "factors": {"floor": 12}}, view)

    assert changes == [Put(Factors(ORDER.id, floor=12))]
