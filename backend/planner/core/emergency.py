"""Фактическая точка разворота и обязательный первый аварийный визит."""

from planner.core import geometry
from planner.core.models import Point, TravelTrace
from planner.core.timeutil import hhmm_to_min, min_to_hhmm
from planner.core.travel import haversine_km
from planner.core.validate import Geo, check_static, evaluate_route


def cut_path(path, share):
    share = max(0, min(1, share))
    lengths = [haversine_km(*a, *b) for a, b in zip(path, path[1:])]
    remaining = sum(lengths) * share
    result = [path[0]]
    for i, length in enumerate(lengths):
        if remaining <= length:
            part = remaining / length if length else 0
            a, b = path[i], path[i + 1]
            result.append([a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part])
            return result
        result.append(path[i + 1])
        remaining -= length
    return result


def dispatch(scenario, old_geo, plan, frozen, order_id, at_min, lunch):
    from planner.core.replan import _departure_min, _frozen_start, remap_starts
    import copy
    alternatives = {}
    order = scenario.orders_by_id[order_id]
    for engineer in scenario.engineers:
        state = frozen.starts.get(engineer.id)
        if state is None or state.closed or check_static(engineer, order):
            continue
        candidate = copy.deepcopy(state)
        route = plan.routes_by_engineer.get(engineer.id)
        if route:
            for index, stop in enumerate(route.stops):
                departure = _departure_min(stop, hhmm_to_min(route.stops[index - 1].finish) if index else None)
                if not (departure <= at_min < hhmm_to_min(stop.start)):
                    continue
                # Уже принятый аварийный выезд не вытесняем обычным разворотом.
                if old_geo.orders[stop.order_id].attributes.get("reported_live"):
                    break
                locked = [s for s in candidate.locked_stops if hhmm_to_min(s.finish) <= at_min]
                candidate = _frozen_start(old_geo, engineer, locked, candidate.lunch_break, at_min)
                candidate.available_min = max(candidate.available_min, plan.engineer_status.get(engineer.id, {}).get("delay_until", 0))
                candidate.travel_history = list(route.travel_history)
                previous = stop.travel_origin
                if previous is None:
                    previous = old_geo.orders[route.stops[index - 1].order_id] if index else engineer.start
                start_coords = previous.coords if previous.has_coords else scenario.office.coords
                finish = old_geo.orders[stop.order_id].coords
                # Диспетчеризация не ждёт сетевого сервиса: только снимок или кэш.
                line = stop.travel_path or geometry._cached_line([start_coords, finish])
                source = stop.path_source if stop.travel_path else "road"
                if not line:
                    line = [[*start_coords], [*finish]]
                    source = "estimated"
                line = [[*start_coords], *line, [*finish]]
                arrival = hhmm_to_min(stop.arrival)
                paused = 0
                if route.lunch_break:
                    paused = max(0, min(at_min, hhmm_to_min(route.lunch_break.finish)) - max(departure, hhmm_to_min(route.lunch_break.start)))
                elapsed = min(stop.travel_min, max(0, at_min - departure - paused))
                fraction = min(1, elapsed / stop.travel_min) if stop.travel_min else 1
                prefix = cut_path(line, fraction)
                trace = TravelTrace(started_at=min_to_hhmm(departure), finished_at=min_to_hhmm(at_min),
                                    distance_km=round(stop.travel_km * fraction, 3), travel_min=elapsed,
                                    wait_min=max(0, at_min - arrival), arrived_at=min_to_hhmm(min(arrival, at_min)),
                                    path=prefix, interrupted_order_id=stop.order_id, source=source)
                candidate.travel_history.append(trace)
                candidate.distance_km += sum(t.distance_km for t in candidate.travel_history)
                candidate.travel_min += sum(t.travel_min for t in candidate.travel_history)
                candidate.wait_min += sum(t.wait_min for t in candidate.travel_history)
                key = f"position:{engineer.id}"
                scenario.waypoints[key] = Point(address=f"Текущее положение в {min_to_hhmm(at_min)}", lat=prefix[-1][0], lon=prefix[-1][1])
                candidate.position_key = key
                break
        alternatives[engineer.id] = candidate
    geo = Geo(scenario)
    options = []
    for engineer_id, state in alternatives.items():
        if state.position_key:
            state.node = geo.waypoint_index[state.position_key]
        elif state.locked_stops:
            state.node = geo.node(state.locked_stops[-1].order_id)
        else:
            state.node = geo.start_node(geo.engineers[engineer_id])
        route, violations = evaluate_route(geo, geo.engineers[engineer_id], [order_id], state, lunch=lunch)
        if not violations:
            stop = route.stops[-1]
            quality = {"excellent": 0, "good": 1, "lower": 2}[geo.engineers[engineer_id].rating_tier] if plan.params.objective == "rating_priority" else 0
            options.append((stop.start, quality, route.distance_km - state.distance_km, engineer_id))
    if options:
        engineer_id = min(options)[-1]
        chosen = alternatives[engineer_id]
        released = {s.order_id for s in frozen.starts[engineer_id].locked_stops} - {s.order_id for s in chosen.locked_stops}
        frozen.pool = list(dict.fromkeys([*frozen.pool, *released]))
        frozen.locked_count -= len(released)
        chosen.required_first = order_id
        frozen.starts[engineer_id] = chosen
    remap_starts(geo, frozen)
    return geo
