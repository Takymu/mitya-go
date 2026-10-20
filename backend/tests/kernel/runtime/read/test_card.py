import sys

import pytest

from planner.kernel.evaluation import Explanation, Recommendation
from planner.kernel.messages import message
from planner.kernel.runtime import day
from planner.kernel.runtime.read import answer
from planner.kernel.settings import Layer
from planner.kernel.views import CardView
from tests.kernel.runtime.test_end_to_end import DAY, DISPATCHER, PLUGINS, module, runtime


def notes(evaluation, view):
    yield Explanation(message("toy-notes", "plan"))
    for engineer_id, route in evaluation.routes.items():
        yield Explanation(message("toy-notes", "route"), engineer_id=engineer_id)
        for visit in route.visits:
            yield Explanation(message("toy-notes", "visit"), order_id=visit.order_id, engineer_id=engineer_id)


def why(evaluation, view):
    yield Explanation(message("toy-advice", "why"), order_id="o1")


def advice(evaluation, view):
    for order_id in ("o1", "o2"):
        yield Recommendation(order_id, message("toy-advice", "today"), "toy-advice.today", {"order": order_id})


TOYS = (
    module("toy-notes", lambda api: api.add("explanations", notes)),
    module("toy-advice", lambda api: (api.add("explanations", why), api.add("recommendations", advice))),
)


@pytest.fixture
def plan(runtime, monkeypatch):
    for toy in TOYS:
        monkeypatch.setitem(sys.modules, toy.__name__, toy)
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-notes", "toy-advice")),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    return day.commit(runtime, request, day.compute(runtime, request))


def card(runtime, plan, **ids):
    return answer(runtime, DISPATCHER, "kernel.card", {"day_id": DAY.id, "plan_id": plan.id, **ids})


def test_order_card_has_only_that_order_rows_in_config_order(runtime, plan):
    found = card(runtime, plan, order_id="o1")

    assert found.explanations == (
        Explanation(message("toy-notes", "visit"), order_id="o1", engineer_id="e1"),
        Explanation(message("toy-advice", "why"), order_id="o1"),
    )
    assert found.recommendations == (
        Recommendation("o1", message("toy-advice", "today"), "toy-advice.today", {"order": "o1"}),
    )


def test_engineer_card_has_only_that_engineer_rows(runtime, plan):
    found = card(runtime, plan, engineer_id="e2")

    assert found.explanations == (
        Explanation(message("toy-notes", "route"), engineer_id="e2"),
        Explanation(message("toy-notes", "visit"), order_id="o2", engineer_id="e2"),
        Explanation(message("toy-notes", "visit"), order_id="o4", engineer_id="e2"),
    )
    assert found.recommendations == ()


def test_plan_card_has_every_plugin_row(runtime, plan):
    found = card(runtime, plan)

    assert len(found.explanations) == 1 + 2 + 4 + 1
    assert [item.order_id for item in found.recommendations] == ["o1", "o2"]


def test_day_without_plan_has_an_empty_card(runtime):
    found = answer(runtime, DISPATCHER, "kernel.card", {"day_id": DAY.id})

    assert found == CardView(explanations=(), recommendations=())
