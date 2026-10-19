"""Кого держать под аварии: кандидаты, целый резерв, старшие с потолком работ и правило целевого времени реакции."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

from planner.kernel.api import View
from planner.kernel.records import ORDER_ADDED, Engineer, Event, Order, Point, Vehicle
from planner.kernel.vocabulary import DAY_MIN

ARRIVAL = (600, 1200)
EMERGENCY_MIN = 80
URGENT = "urgent"
SYNTHETIC = "synthetic-engineers"


@dataclass(frozen=True)
class Candidate:
    """Инженер с навыком аварий на смене: минуты и метры от его старта до каждой утренней заявки."""

    engineer: Engineer
    minutes: tuple[int, ...]
    metres: tuple[int, ...]

    def reach(self, target_min: int) -> float:
        """Доля утренних адресов, до которых он доезжает не дольше target_min."""
        return sum(minutes <= target_min for minutes in self.minutes) / len(self.minutes) if self.minutes else 0.0


@dataclass(frozen=True)
class Reserve:
    """Целый резерв, потолки обычных работ старших и итог правила target: доля в пределах цели, запас, лучшая доля."""

    held: tuple[Candidate, ...] = ()
    ceilings: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    share: float | None = None
    margin_min: int = 0
    best: float | None = None


def blocking(servers: int, load: float) -> float:
    """Эрланг B: доля аварий, которые застают все servers резервов занятыми при предложенной нагрузке load."""
    found = 1.0
    for server in range(1, servers + 1):
        found = load * found / (server + load * found)
    return found


def covered(reach: float, servers: int, load: float) -> float:
    """Доля аварий в пределах цели при servers резервах, если план без резерва цели не даёт."""
    return reach * (1 - blocking(servers, load))


def whole(reaches: Sequence[float], load: float, share: float) -> int:
    """Наименьшее число целых резервов из кандидатов по убыванию досягаемости, при котором доля не ниже share."""
    for servers in range(1, len(reaches) + 1):
        if covered(reaches[servers - 1], servers, load) >= share:
            return servers
    return len(reaches)


def is_urgent(order: Order | None) -> bool:
    """Авария: заявка с приоритетом urgent."""
    return order is not None and order.fields.get("priority") == URGENT


def morning(view: View) -> tuple[Order, ...]:
    """Заявки дня без события order-added, с точкой, по id: от них резерв не меняется при пересчёте."""
    added = {event.data.get("order_id") for event in view.all(Event) if event.kind == ORDER_ADDED}
    orders = (order for order in view.all(Order) if order.id not in added and order.point is not None)
    return tuple(sorted(orders, key=lambda order: order.id))


def shift(engineer: Engineer) -> tuple[int, int]:
    """Смена из полей shift_start и shift_end в минутах дня, без них весь день."""
    return int(engineer.fields.get("shift_start", 0)), int(engineer.fields.get("shift_end", DAY_MIN))


def candidates(view: View, skill: str, modes: Sequence[str] | None = None) -> tuple[Candidate, ...]:
    """Инженеры штата в строю с навыком skill на смене всё окно аварий: минуты и метры до утренних заявок."""
    points = tuple(order.point for order in morning(view))
    away = _away(view)
    chosen = [
        engineer
        for engineer in sorted(view.all(Engineer), key=lambda engineer: engineer.id)
        if skill in engineer.fields.get("skills", ()) and _on_duty(engineer) and engineer.id not in away
    ]
    starts = {engineer.id: view.start_point(engineer) for engineer in chosen}
    by_mode: dict[str, list[Engineer]] = {}
    for engineer in chosen:
        if starts[engineer.id] is not None and (modes is None or mode_of(view, engineer) in modes):
            by_mode.setdefault(mode_of(view, engineer), []).append(engineer)
    found = (
        candidate
        for mode, engineers in by_mode.items()
        for candidate in _rows(view, mode, engineers, [starts[engineer.id].point for engineer in engineers], points)
    )
    return tuple(sorted(found, key=lambda candidate: candidate.engineer.id))


def mode_of(view: View, engineer: Engineer) -> str:
    """Вид транспорта инженера: машины парка, если задана, иначе свой."""
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode


def _away(view: View) -> set[str]:
    closed = {engineer_id for engineer_id, state in view.day.engineers.items() if state.closed}
    return closed | set(view.query(SYNTHETIC, "ids", {}) or ())


def _on_duty(engineer: Engineer) -> bool:
    start, end = shift(engineer)
    return start <= ARRIVAL[0] and end >= ARRIVAL[1]


def _rows(
    view: View, mode: str, engineers: Sequence[Engineer], starts: Sequence[Point], points: Sequence[Point]
) -> tuple[Candidate, ...]:
    matrix = view.travel(mode, (*starts, *points))
    if matrix is None:
        return ()
    first = len(starts)
    return tuple(
        Candidate(engineer, matrix.time_min[row][first:], matrix.distance_m[row][first:])
        for row, engineer in enumerate(engineers)
    )


def full(view: View, skill: str, count: int) -> Reserve:
    """Режим full, как в rv2: автомобилисты с навыком, ближайшие ко всем утренним заявкам, первые count."""
    return Reserve(held=nearest_cars(view, skill)[:count])


def partial(view: View, skill: str, count: int, load_cap_min: int, margin_min: int) -> Reserve:
    """Режим partial: те же ближайшие count автомобилистов работают, но обычных работ у них не больше потолка."""
    seniors = nearest_cars(view, skill)[:count]
    return Reserve(ceilings=MappingProxyType({
        senior.engineer.id: _ceiling(senior.engineer, load_cap_min, margin_min) for senior in seniors
    }))


def nearest_cars(view: View, skill: str) -> tuple[Candidate, ...]:
    """Автомобилисты с навыком по сумме метров до утренних заявок, затем по id."""
    cars = candidates(view, skill, ("car",))
    return tuple(sorted(cars, key=lambda candidate: (sum(candidate.metres), candidate.engineer.id)))


def target(view: View, skill: str, target_min: int, share: float, per_day: float) -> Reserve:
    """Режим target: досягаемость, число целых резервов по Эрлангу B и общий запас старших λ x B(c, a) x S."""
    found = candidates(view, skill)
    qualified = sorted(
        (candidate for candidate in found if candidate.reach(target_min) >= share),
        key=lambda candidate: (-candidate.reach(target_min), _mean(candidate.minutes), candidate.engineer.id),
    )
    if not qualified:
        return Reserve(best=max((candidate.reach(target_min) for candidate in found), default=0.0))
    service = _mean(qualified[0].minutes) + emergency_min(view)
    load = per_day * service / (ARRIVAL[1] - ARRIVAL[0])
    servers = whole([candidate.reach(target_min) for candidate in qualified], load, share)
    held, seniors = tuple(qualified[:servers]), qualified[servers:]
    margin = math.ceil(per_day * blocking(servers, load) * service)
    each = math.ceil(margin / len(seniors)) if seniors else 0
    return Reserve(
        held=held,
        ceilings=MappingProxyType({senior.engineer.id: _ceiling(senior.engineer, DAY_MIN, each) for senior in seniors}),
        share=covered(held[-1].reach(target_min), servers, load),
        margin_min=margin,
    )


def emergency_min(view: View) -> float:
    """Средняя длительность утренних аварий, без них норматив 80 минут."""
    minutes = [view.duration(order) for order in morning(view) if is_urgent(order)]
    known = [value for value in minutes if value is not None]
    return _mean(known) if known else EMERGENCY_MIN


def _ceiling(engineer: Engineer, load_cap_min: int, margin_min: int) -> int:
    start, end = shift(engineer)
    return max(0, min(load_cap_min, end - start - margin_min))


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0
