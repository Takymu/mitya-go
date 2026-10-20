"""Профили штата, синтетические инженеры блоками X, G, G, L и раунды расчёта над движком в одном бюджете времени."""

from __future__ import annotations

import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType

from planner.kernel import KERNEL
from planner.kernel.api import Attempt, Outcome, View
from planner.kernel.changes import Block, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import Engineer
from planner.kernel.vocabulary import DAY_MIN, RouteSpec

BLOCK = ("X", "G", "G", "L")
RATED = {"X": "excellent", "G": "good", "L": "lower"}
Made = tuple[tuple["Clone", Engineer], ...]


@dataclass(frozen=True)
class Clone:
    """Синтетический инженер плана: инженер штата, по которому сделан, класс X, G или L и раунд, где добавлен."""

    id: str
    prototype: str
    tier: str
    round: int


@dataclass(frozen=True)
class Run:
    """Итог раундов в дне: сколько раундов прошло, сколько синтетических занято и упёрся ли расчёт в предел."""

    id: str
    rounds: int
    clones: int
    limit_reached: bool
    maximum: int | None = None


@dataclass(frozen=True)
class Profile:
    """Профиль штата: инженеры с одним транспортом, окном, вместимостью, стартом и заявками; первый это прототип."""

    prototype: Engineer
    mode: str
    orders: frozenset[str]
    members: tuple[str, ...]


def profiles_of(view: View) -> tuple[Profile, ...]:
    """Профили инженеров штата по сведённому словарю вида; синтетические инженеры прототипами не бывают."""
    instance = view.instance()
    synthetic = {clone.id for clone in view.all(Clone)}
    found: dict[tuple[object, ...], Profile] = {}
    for spec in instance.routes:
        engineer = view.get(Engineer, spec.id)
        if engineer is None or spec.id in synthetic:
            continue
        start = view.start_point(engineer)
        orders = frozenset(order.id for order in instance.orders if order.allowed is None or spec.id in order.allowed)
        capacity = tuple(sorted(spec.capacity.items()))
        key = (spec.mode, _shift(view, spec), capacity, start.point if start else None, orders)
        known = found.get(key, Profile(engineer, spec.mode, orders, ()))
        found[key] = replace(known, members=(*known.members, spec.id))
    return tuple(found.values())


def _shift(view: View, spec: RouteSpec) -> tuple[int, int]:
    """Окно маршрута, как у синтетической копии: готовность после начатых визитов профиль не делит."""
    start, end = (spec.window.start, spec.window.end) if spec.window else (0, DAY_MIN)
    state = view.day.engineers.get(spec.id)
    return (view.day.at if state is not None and start <= state.free_at else start, end)


def rounds_of(
    attempt: Attempt, view: View, profiles: Sequence[Profile], maximum: int, max_rounds: int, min_round_s: int
) -> Outcome | Block:
    """Сначала штат; клоны остаются только при улучшении ярусов до числа инженеров, в общем бюджете времени."""
    started = time.monotonic()
    priority = view.query("rating", "priority", {}) is True
    rated = (view.query("rating", "tiers", {}) or {}) if priority else {}
    known = tuple(view.all(Clone))
    room = maximum - sum(1 for _ in view.all(Engineer))
    made: Made = ()
    min_round_s = min(min_round_s, max(1, view.kernel.time_limit_s // 2))
    budget = view.kernel.time_limit_s
    if max_rounds > 1:
        budget = max(min_round_s, math.ceil(budget / 2))
    outcome = attempt(time_limit_s=budget)
    if isinstance(outcome, Block):
        return outcome
    wanted = _wanted(profiles, known, outcome, rated)
    done, limited = 1, False
    tiers = view.kernel.tiers
    if "engineers" in tiers:
        tiers = tiers[:tiers.index("engineers")]
    while done < max_rounds:
        if not wanted:
            break
        left = math.ceil(view.kernel.time_limit_s - (time.monotonic() - started))
        new, short = _clones(profiles, wanted, (*known, *(clone for clone, _ in made)), done, room - len(made))
        limited = limited or short
        if left < min_round_s or not new:
            break
        budget = left if done == max_rounds - 1 else max(min_round_s, left // 2)
        answer = attempt([Put(record) for pair in (*made, *new) for record in pair], outcome.solution.routes, budget)
        if isinstance(answer, Block):
            if answer.reason == message(KERNEL, "cancelled"):
                return answer
            break
        done += 1
        before = tuple(outcome.evaluation.cost.get(tier, 0) for tier in tiers)
        after = tuple(answer.evaluation.cost.get(tier, 0) for tier in tiers)
        if after >= before:
            break
        outcome, made = answer, (*made, *new)
        wanted = _wanted(profiles, (*known, *(clone for clone, _ in made)), outcome, rated)
    return _finish(outcome, made, done, limited, maximum, view)


def grown(evaluation: Evaluation, view: View) -> tuple[Clone, ...]:
    """Синтетические инженеры вида, у которых в оценке есть визиты."""
    return tuple(
        clone for clone in view.all(Clone) if clone.id in evaluation.routes and evaluation.routes[clone.id].visits
    )


def _clones(
    profiles: Sequence[Profile], wanted: Mapping[str, int], known: Sequence[Clone], round_number: int, room: int
) -> tuple[Made, bool]:
    made: list[tuple[Clone, Engineer]] = []
    for profile in profiles:
        start = max((_index(clone) for clone in known if clone.prototype == profile.prototype.id), default=0)
        for index in range(start + 1, start + len(BLOCK) * wanted.get(profile.prototype.id, 0) + 1):
            if len(made) >= room:
                return tuple(made), True
            made.append(_clone(profile, index, round_number))
    return tuple(made), False


def _index(clone: Clone) -> int:
    return int(clone.id.rsplit("-", 1)[1][1:])


def _clone(profile: Profile, index: int, round_number: int) -> tuple[Clone, Engineer]:
    prototype = profile.prototype
    tier = BLOCK[(index - 1) % len(BLOCK)]
    engineer = Engineer(
        id=f"R-{prototype.id}-{tier}{index:03}",
        name=f"{prototype.name} · {tier}{index}",
        mode=profile.mode,
        fields={**prototype.fields, "rating_tier": RATED[tier]},
    )
    return Clone(engineer.id, prototype.id, tier, round_number), engineer


def _wanted(
    profiles: Sequence[Profile], known: Sequence[Clone], outcome: Outcome, rated: Mapping[str, str]
) -> dict[str, int]:
    routes = outcome.plan.routes
    wanted = {}
    for profile in profiles:
        own = [clone for clone in known if clone.prototype == profile.prototype.id]
        unplaced = [order_id for order_id in outcome.evaluation.unassigned if order_id in profile.orders]
        short = math.ceil(len(unplaced) / len(BLOCK)) if all(routes.get(clone.id) for clone in own) else 0
        blocks = max(short, _below_excellent(profile, own, routes, rated))
        if blocks:
            wanted[profile.prototype.id] = blocks
    return wanted


def _below_excellent(
    profile: Profile, own: Sequence[Clone], routes: Mapping[str, Sequence[str]], rated: Mapping[str, str]
) -> int:
    if not rated or not all(routes.get(clone.id) for clone in own if clone.tier == "X"):
        return 0
    tiers = {**{member: rated.get(member) for member in profile.members}, **{c.id: RATED[c.tier] for c in own}}
    return sum(1 for engineer_id, tier in tiers.items() if routes.get(engineer_id) and tier != "excellent")


def _finish(outcome: Outcome, made: Made, rounds: int, limited: bool, maximum: int, view: View) -> Outcome:
    routes = outcome.plan.routes
    kept = tuple((clone, engineer) for clone, engineer in made if routes.get(clone.id))
    idle = {clone.id for clone, _ in made} - {clone.id for clone, _ in kept}
    plan = replace(
        outcome.plan,
        routes={key: value for key, value in routes.items() if key not in idle},
        time_limit_s=view.kernel.time_limit_s,
    )
    timed = {key: value for key, value in outcome.evaluation.routes.items() if key not in idle}
    evaluation = replace(outcome.evaluation, routes=MappingProxyType(timed))
    run = Run(view.day.day_id, rounds, len(kept), limited and bool(outcome.evaluation.unassigned), maximum)
    changes = (*(Put(engineer) for _, engineer in kept), *(Put(clone) for clone, _ in kept), Put(run))
    return replace(outcome, plan=plan, evaluation=evaluation, changes=changes)
