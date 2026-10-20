"""Расширяемый резерв и допустимое распределение с приоритетом качества."""

from time import monotonic

from planner.core import cancel, personnel
from planner.core.models import Priority
from planner.core.home import synthetic_home
from planner.core.stage2_config import settings
from planner.core.validate import check_static, evaluate_route


def expand(scenario) -> dict:
    originals = [e for e in scenario.engineers if not e.reserve]
    profiles = {}
    for engineer in originals:
        key = (tuple(sorted(engineer.skills)), engineer.transport, engineer.shift_start,
               engineer.shift_end, engineer.start.coords)
        profiles.setdefault(key, engineer)
    count = len([o for o in scenario.orders if not o.attributes.get("cancelled_at")])
    cap = int(settings()["reserve"]["maximum_engineers"])
    existing = {e.id for e in scenario.engineers}
    # N работников каждого профиля: примерно 25% отличных, 50% хороших, 25% остальных.
    # Никакого лимита исходного штата; технический предел публикуется отдельно.
    tiers = ["X", "G", "G", "L"]
    for index in range(count):
        for prototype in profiles.values():
            tier = tiers[index % len(tiers)]
            identifier = f"R-{prototype.id}-{tier}{index + 1:03}"
            if identifier in existing:
                continue
            if len(scenario.engineers) >= cap:
                break
            clone = prototype.model_copy(deep=True, update={
                "id": identifier, "name": f"Резерв {prototype.name} · {tier}{index + 1}",
                "reserve": True,
            })
            clone.home = synthetic_home(scenario, clone)
            if clone.start_mode == "home" and clone.home is not None:
                clone.start = clone.home.model_copy(deep=True)
            scenario.engineers.append(clone)
            existing.add(identifier)
        else:
            continue
        break
    personnel.prepare_ratings(scenario)
    required = len(originals) + len(profiles) * count
    return {"workforce": "expandable", "profiles": len(profiles),
            "available_engineers": len(scenario.engineers), "capacity_bound": required,
            "technical_limit": cap, "technical_limit_reached": required > cap,
            "optimality_proven": False, "reserve_mix": "25% excellent / 50% good / 25% lower",
            "method": "Последовательная допустимая вставка: покрытие по приоритетам, класс рейтинга, число занятых, пробег. Глобальный оптимум не доказан."}


def solve(geo, params, starts, order_ids, previous, on_progress):
    from planner.core.solver import SolveResult
    starts = starts or {}
    locked = {s.order_id for state in starts.values() for s in state.locked_stops}
    pool = [geo.orders[oid] for oid in (order_ids if order_ids is not None else geo.orders)
            if oid not in locked and not geo.orders[oid].attributes.get("cancelled_at") and not geo.orders[oid].attributes.get("postponed_until")]
    pinned = set(params.required_orders)
    pool.sort(key=lambda o: (o.id not in pinned, 1 if o.priority is Priority.URGENT else o.priority_tier,
                             o.window_end_min, o.window_start_min, o.id))
    assignment = {e.id: [] for e in geo.scenario.engineers}
    required = {state.required_first: eid for eid, state in starts.items() if state.required_first}
    for oid, eid in required.items():
        assignment[eid] = [oid]
    pool = [o for o in pool if o.id not in required]
    omitted = []
    started = monotonic()
    tier = {"excellent": 0, "good": 1, "lower": 2}
    for index, order in enumerate(pool):
        cancel.check()
        if monotonic() - started > params.time_limit_s:
            omitted.extend(o.id for o in pool[index:])
            break
        best = None
        seen_unused = set()
        for engineer in geo.scenario.engineers:
            state = starts.get(engineer.id)
            if (state and state.closed) or check_static(engineer, order):
                continue
            current = assignment[engineer.id]
            active = bool(current or (state and state.locked_stops))
            signature = (tuple(sorted(engineer.skills)), engineer.transport, engineer.shift_start,
                         engineer.shift_end, engineer.start.coords, engineer.rating_tier,
                         state.available_min if state else engineer.shift_start_min,
                         state.node if state else geo.start_node(engineer))
            if not active:
                if signature in seen_unused:
                    continue
                seen_unused.add(signature)
            before = evaluate_route(geo, engineer, current, state, lunch=params.lunch)[0]
            # Срочный выезд всегда первый свободный визит.
            first = 1 if state and state.required_first else 0
            positions = [first] if order.attributes.get("reported_live") else range(first, len(current) + 1)
            for position in positions:
                trial = [*current[:position], order.id, *current[position:]]
                route, violations = evaluate_route(geo, engineer, trial, state, lunch=params.lunch)
                if violations:
                    continue
                stop = next(s for s in route.stops if s.order_id == order.id)
                response = stop.start if order.attributes.get("reported_live") else ""
                rank = (response, tier[engineer.rating_tier], 0 if active else 1,
                        round(route.distance_km - before.distance_km, 3), engineer.id, position)
                if best is None or rank < best[0]:
                    best = (rank, engineer.id, trial)
        if best:
            assignment[best[1]] = best[2]
        else:
            omitted.append(order.id)
        if on_progress and (index % 8 == 0 or index == len(pool) - 1):
            on_progress({"elapsed_s": round(monotonic() - started, 2), "variant": "rating_priority",
                         "assigned": len(locked) + index + 1 - len(omitted), "total": len(geo.orders),
                         "engineers_used": sum(bool(v) for v in assignment.values()), "distance_km": 0,
                         "routes": {eid: [*([s.order_id for s in starts[eid].locked_stops] if eid in starts else []), *ids] for eid, ids in assignment.items() if ids}})
    return SolveResult(assignment, omitted)
