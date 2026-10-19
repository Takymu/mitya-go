"""kernel.tree: папки, проекты и планы для левой панели."""

from __future__ import annotations

from planner.kernel.changes import Actor
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import NoArgs, PlanTree


def read(runtime: Runtime, actor: Actor, args: NoArgs) -> PlanTree | Rejected:
    """store.days по дате, папки по Day.folder, планы дня по порядку создания, показатели из оценки плана."""
    raise NotImplementedError
