"""Симулятор поля в базе: факты окна по выбранному плану и ответ клиента; день считается раз на версию плана."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from planner.kernel.api import View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import Message, message
from planner.kernel.records import (
    INTERRUPTED,
    Engineer,
    Order,
    Point,
    Route,
    StatusFact,
    Vehicle,
)
from planner.plugins.field_sim.simulator import (
    ACCEPTED,
    FORGOT_VISIT,
    NOT_HOME,
    PLUGIN,
    Coords,
    Crew,
    Fact,
    Leg,
    Settings,
    Simulated,
    Times,
    simulate,
    window,
)

CAR = "car"
SELECTED = "selected"
KEPT_DAYS = 8


@dataclass(frozen=True)
class FieldSim:
    """Источник simulator и объяснения: день симуляции хранится по дню, плану, версии и настройкам."""

    days: dict[tuple, Simulated] = field(default_factory=dict, compare=False, repr=False)
    lock: threading.Lock = field(default_factory=threading.Lock, compare=False, repr=False)

    def facts(self, since_s: int, until_s: int, view: View) -> Sequence[Fact]:
        """Факты окна [since_s, until_s) по выбранному плану; выключен или плана нет: ничего."""
        simulated = self.simulated(view, since_s)
        return window(simulated.facts, since_s, until_s) if simulated else ()

    def explain(self, evaluation: Evaluation, view: View) -> Iterator[Explanation]:
        """Строка об ответе клиента у каждого визита выбранного плана, который часы дня уже симулировали."""
        settings = Settings.model_validate(view.settings)
        simulated = self.days.get(_key(view, settings)) if view.plan and view.plan.status == SELECTED else None
        for times in simulated.visits if simulated else ():
            text = answer_text(times, view.day.at_s, settings)
            yield Explanation(text, order_id=times.order_id, engineer_id=times.engineer_id, topic="customer")

    def simulated(self, view: View, now_s: int) -> Simulated | None:
        """День симуляции версии плана из памяти, иначе расчёт по её плановому расписанию и фактам дня в now_s."""
        settings = Settings.model_validate(view.settings)
        key = _key(view, settings)
        if key is None:
            return None
        with self.lock:
            if key not in self.days:
                while len(self.days) >= KEPT_DAYS:
                    self.days.pop(next(iter(self.days)))
                schedule = view.evaluate(view.plan.routes, only=())
                self.days[key] = simulate(crews(view, schedule, settings.seed), settings, now_s)
            return self.days[key]


def _key(view: View, settings: Settings) -> tuple | None:
    """День, план, версия и настройки симуляции; выключен или плана нет: None."""
    plan = view.plan
    return (plan.day_id, plan.id, plan.version, settings) if settings.enabled and plan else None


def answer_text(times: Times, now_s: int, settings: Settings) -> Message:
    """Ответ клиента в секунду now_s: подтвердил, ждём или почему нет (по приезде, а "нет дома" после прерывания)."""
    if times.outcome == ACCEPTED and times.accepted_at_s is not None and times.accepted_at_s <= now_s:
        return message(PLUGIN, "answer.accepted", at=times.accepted_at_s // 60)
    known_s = times.finish_s if times.outcome == NOT_HOME else times.arrival_s
    if times.outcome == ACCEPTED or known_s > now_s:
        return message(PLUGIN, "answer.waiting")
    if times.outcome == NOT_HOME:
        return message(PLUGIN, "answer.not-home", wait=settings.wait_min)
    if times.outcome == FORGOT_VISIT:
        return message(PLUGIN, "answer.forgot-visit", late=times.late_s // 60)
    return message(PLUGIN, "answer.forgot-button")


def crews(view: View, evaluation: Evaluation, seed: int) -> list[Crew]:
    """Инженеры плана со всеми визитами от старта дня; шаги, которые уже есть в дне, остаются на своих секундах."""
    reached = _reached(view)
    found = []
    for route in evaluation.routes.values():
        engineer = view.get(Engineer, route.engineer_id)
        legs = _legs(view, engineer, route, seed, reached) if engineer else ()
        if legs:
            found.append(Crew(route.engineer_id, legs, route.break_span, mode_of(view, engineer) == CAR))
    return found


def _reached(view: View) -> dict[tuple[str, str], dict[str, int]]:
    """Секунды шагов нынешней попытки визита по фактам дня; прерванная попытка не в счёт."""
    found: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for fact in sorted(view.all(StatusFact), key=lambda fact: fact.at_s):
        steps = found[fact.engineer_id, fact.order_id]
        if fact.status == INTERRUPTED:
            steps.clear()
        else:
            steps[fact.status] = fact.at_s
    return found


def _legs(
    view: View, engineer: Engineer, route: Route, seed: int, reached: dict[tuple[str, str], dict[str, int]]
) -> tuple[Leg, ...]:
    """Визиты с ломаной от точки выезда до адреса, местом машины от arrival:car и шагами из дня."""
    stops = [
        (visit, order.point) for visit in route.visits if (order := view.get(Order, visit.order_id)) and order.point
    ]
    start = view.start_point(engineer)
    origin = start.point if start else (stops[0][1] if stops else None)
    if origin is None:
        return ()
    mode = mode_of(view, engineer)
    points = (origin, *(point for _, point in stops))
    lines = view.path(mode, points)
    return tuple(
        Leg(
            visit,
            (_coords(begin), *line, _coords(point)),
            _park(view, mode, point, visit.arrive, seed),
            reached.get((engineer.id, visit.order_id), {}),
        )
        for (visit, point), line, begin in zip(stops, lines, points)
    )


def _park(view: View, mode: str, point: Point, at: int, seed: int) -> Coords | None:
    if mode != CAR:
        return None
    place = view.arrival(mode, point, at, seed).park
    return _coords(place) if place else None


def _coords(point: Point) -> Coords:
    return point.lat, point.lon


def mode_of(view: View, engineer: Engineer) -> str:
    """Вид транспорта инженера: машина парка, если задана, иначе свой."""
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode
