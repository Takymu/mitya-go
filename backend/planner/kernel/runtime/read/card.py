"""kernel.card: объяснения и рекомендации для карточки инспектора."""

from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType

from planner.kernel.changes import Actor
from planner.kernel.runtime import loader
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.day import schedule
from planner.kernel.runtime.read.plan import open_plan
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import CardArgs, CardView


def read(runtime: Runtime, actor: Actor, args: CardArgs) -> CardView | Rejected:
    """view.explain и точка recommendations по оценке плана, строки только этой заявки или инженера; plan.missing."""
    view = open_plan(runtime, actor, args.day_id, args.plan_id)
    if isinstance(view, Rejected):
        return view
    if view.plan is None:
        return CardView(explanations=(), recommendations=())
    evaluation = schedule(runtime, view.records, view.plan)
    sealed = replace(
        evaluation, routes=MappingProxyType(dict(evaluation.routes)), cost=MappingProxyType(dict(evaluation.cost))
    )
    advised = loader.collect(
        view.registry, "recommendations", view.scoped, lambda recommender, scoped: tuple(recommender(sealed, scoped))
    )
    return CardView(
        explanations=tuple(line for line in view.explain(evaluation) if _fits(args, line.order_id, line.engineer_id)),
        recommendations=tuple(item for _, items in advised for item in items if _fits(args, item.order_id, None)),
    )


def _fits(args: CardArgs, order_id: str | None, engineer_id: str | None) -> bool:
    """Строка карточки заявки, инженера или, без обоих, всего плана."""
    return args.order_id in (None, order_id) and args.engineer_id in (None, engineer_id)
