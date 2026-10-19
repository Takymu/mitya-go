"""kernel.card: объяснения и рекомендации для карточки инспектора."""

from __future__ import annotations

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import CardArgs, CardView


def read(runtime: Runtime, actor: Actor, args: CardArgs) -> CardView | Rejected:
    """view.explain и точка recommendations по оценке плана, строки только этой заявки или инженера; plan.missing."""
    raise NotImplementedError
