"""Плагин fleet-size: меньше инженеров при том же покрытии и вариант с заданным числом инженеров."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextvars import ContextVar

from pydantic import BaseModel, Field

from planner.kernel import FROZEN
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.manifest import Manifest
from planner.kernel.terms import Allowed, Constraint, FixedPrice, Objective
from planner.kernel.vocabulary import Instance, OrderSpec

ENGINEERS = "engineers"
CHOOSING = ContextVar("fleet_size_choosing", default=False)


class Settings(BaseModel):
    """min_engineers: каждый выведенный инженер стоит единицу яруса инженеров; engineers: число инженеров варианта."""

    model_config = FROZEN

    min_engineers: bool = True
    engineers: int | None = Field(default=None, ge=1)


MANIFEST = Manifest(
    id="fleet-size",
    version="1.0.0",
    contract="1.1",
    uses=("fixed-price", "allowed"),
    settings=Settings.model_json_schema(),
    i18n="fleet-size",
)


def register(api: PluginApi) -> None:
    """Вклады плагина."""
    api.add("objective", objective)
    api.add("constraints", constraints)


def objective(view: View, nodes: Nodes) -> Iterator[Objective]:
    """Цена единица за инженера, который ещё не работал сегодня; у работавшего вывод уже состоялся."""
    settings = Settings.model_validate(view.settings)
    if not settings.min_engineers or settings.engineers is not None:
        return
    for engineer_id in nodes.start_node:
        if not started(view, engineer_id):
            yield FixedPrice(engineer_id, ENGINEERS, 1)


def constraints(view: View, nodes: Nodes) -> Iterator[Constraint]:
    """Заданное число инженеров: заявки достаются только инженерам варианта, пробег считается внутри них."""
    count = Settings.model_validate(view.settings).engineers
    if count is None or CHOOSING.get():
        return
    instance = without_crew(view)
    synthetic = set(view.query("synthetic-engineers", "ids", {}) or ())
    own = instance.model_copy(update={"routes": tuple(spec for spec in instance.routes if spec.id not in synthetic)})
    crew = chosen(view, nodes, count, own) | synthetic
    for order_id in nodes.order_node:
        yield Allowed(order_id, crew)


def without_crew(view: View) -> Instance:
    """Сборка без выбора плагина: какие маршруты есть и кого пускают к заявкам другие плагины."""
    token = CHOOSING.set(True)
    try:
        return view.instance()
    finally:
        CHOOSING.reset(token)


def chosen(view: View, nodes: Nodes, count: int, instance: Instance) -> frozenset[str]:
    """Работавшие остаются; до count по одному добирают открывающих больше покрытия, затем занятых в основе, ближних."""
    crew = {spec.id for spec in instance.routes if started(view, spec.id)}
    routes = view.plan.routes if view.plan else {}
    rest = sorted(
        (spec.id for spec in instance.routes if spec.id not in crew),
        key=lambda engineer_id: (-len(routes.get(engineer_id, ())), nearest_order_m(nodes, engineer_id), engineer_id),
    )
    on_route = frozenset(spec.id for spec in instance.routes)
    able = {spec.id: on_route if spec.allowed is None else on_route & set(spec.allowed) for spec in instance.orders}
    waiting = [spec for spec in instance.orders if not able[spec.id] & crew]
    for _ in range(min(count - len(crew), len(rest))):
        best = max(rest, key=lambda engineer_id: opened(instance.tiers, waiting, able, engineer_id))
        crew.add(best)
        rest.remove(best)
        waiting = [spec for spec in waiting if best not in able[spec.id]]
    return frozenset(crew)


def opened(
    tiers: Sequence[str], waiting: Sequence[OrderSpec], able: Mapping[str, frozenset[str]], engineer_id: str
) -> tuple[int, ...]:
    """Что инженер открывает экипажу: заявки без цены непостановки, затем их цены по ярусам."""
    taken = [spec.drop for spec in waiting if engineer_id in able[spec.id]]
    return (sum(not drop for drop in taken), *(sum(drop.get(tier, 0) for drop in taken) for tier in tiers))


def nearest_order_m(nodes: Nodes, engineer_id: str) -> int:
    """Метры от старта инженера до ближней заявки по любому виду транспорта."""
    start = nodes.start_node[engineer_id]
    distances = (
        matrix.distance_m[start][node] for matrix in nodes.travel.values() for node in nodes.order_node.values()
    )
    return min(distances, default=0)


def started(view: View, engineer_id: str) -> bool:
    """У инженера есть замороженные визиты дня."""
    state = view.day.engineers.get(engineer_id)
    return bool(state and state.done)
