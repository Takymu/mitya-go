"""Ручное переназначение заявок диспетчером и допустимые варианты перестановки."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from planner.api import candidates as candidates_module
from planner.api import lookup
from planner.api.schemas import ClockTime, ManualRequest, PlanResponse
from planner.api.store import PlanRecord, next_plan_id, store
from planner.core import explain as explain_module
from planner.core import metrics as metrics_module
from planner.core import personnel
from planner.core.execution import locked_ids, manual_starts
from planner.core.models import Plan, ReasonCode, Route, Unassigned
from planner.core.reasons import diagnose, extra_engineers_needed
from planner.core.validate import Geo, StartState, best_insertion, evaluate, first_blocking_violation

router = APIRouter()


@router.get("/api/plans/{plan_id}/candidates/{order_id}")
def get_candidates(plan_id: str, order_id: str, at_time: ClockTime | None = None) -> list[dict]:
    """Допустимые перестановки заявки и их влияние на два маршрута."""
    record = lookup.record(plan_id)
    if order_id not in record.geo.orders:
        raise HTTPException(404, f"Заявки {order_id} нет в сценарии")
    return candidates_module.list_candidates(record.geo, record.plan, order_id, at_time)


@router.get("/api/plans/{plan_id}/nearest/{order_id}")
def get_nearest_window(plan_id: str, order_id: str, at_time: ClockTime | None = None) -> dict:
    """Ближайшее другое окно, которое можно предложить клиенту по неназначенной заявке."""
    record = lookup.record(plan_id)
    if order_id not in record.geo.orders:
        raise HTTPException(404, f"Заявки {order_id} нет в сценарии")
    return candidates_module.nearest_window(record.geo, record.plan, order_id, at_time)


@router.post("/api/plans/{plan_id}/manual", response_model=PlanResponse)
def manual_assign(plan_id: str, request: ManualRequest) -> PlanResponse:
    """Ручное переназначение заявки."""
    with store.lock:
        return _apply_manual(plan_id, request)


def _apply_manual(plan_id: str, request: ManualRequest) -> PlanResponse:
    record = lookup.record(plan_id)
    key = f"manual:{plan_id}:{request.order_id}:{request.engineer_id}:{request.position}:{request.at_time}"
    try:
        previous = store.operation(request.operation_id, key)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    if previous:
        return lookup.plan_response(previous)
    current = store.current(record.scenario.id)
    if current and current.id != record.id:
        raise HTTPException(409, "План изменился. Откройте актуальное состояние.")
    if request.expected_plan_id and (
        request.expected_plan_id != plan_id or record.selected_plan_id not in (None, plan_id)
    ):
        raise HTTPException(409, "План уже изменился. Повторите действие в актуальном варианте.")
    geo = record.geo
    starts = manual_starts(geo, record.plan, request.at_time)
    assignment = _manual_assignment(record, request, starts)

    routes, violations = evaluate(
        geo, assignment, starts, allow_late=record.plan.params.allow_reschedule and bool(starts),
        lunch=record.plan.params.lunch,
    )
    if violations:
        raise HTTPException(422, "; ".join(v.text for v in violations[:3]))

    if {route.engineer_id: route.order_ids for route in routes} == {route.engineer_id: route.order_ids for route in record.plan.routes}:
        return lookup.plan_response(record)

    edited = _edited_plan(record, request, routes, starts)
    edited_record = PlanRecord(
        plan=edited, scenario=record.scenario, baseline=record.baseline, diff=record.diff,
        variants=list(record.variants), selected_plan_id=edited.id,
        _geo=record._geo, _geo_key=record._geo_key,
        family_id=record.family_id, operation_id=request.operation_id, operation_key=key,
        edited_at=request.at_time,
    )
    store.put(edited_record)
    store.select(edited.id)

    return lookup.plan_response(edited_record)


def _manual_assignment(
    record: PlanRecord, request: ManualRequest, starts: dict[str, StartState] | None = None,
) -> dict[str, list[str]]:
    geo = record.geo
    if request.order_id not in geo.orders:
        raise HTTPException(404, f"Заявки {request.order_id} нет в сценарии")
    starts = starts if starts is not None else manual_starts(geo, record.plan, request.at_time)
    locked = locked_ids(starts)
    if request.order_id in locked:
        raise HTTPException(409, "Начатый или выполненный визит нельзя перенести или снять с маршрута.")
    if personnel.completion(record.scenario, request.order_id):
        raise HTTPException(409, "Работа уже завершена. Её фактического исполнителя нельзя изменить.")

    assignment = {route.engineer_id: [oid for oid in route.order_ids if oid not in locked] for route in record.plan.routes}
    for order_ids in assignment.values():
        if request.order_id in order_ids:
            order_ids.remove(request.order_id)

    if request.engineer_id is not None:
        _insert_order(record, geo, request, assignment, starts)

    return assignment


def _insert_order(
    record: PlanRecord, geo: Geo, request: ManualRequest, assignment: dict[str, list[str]],
    starts: dict[str, StartState] | None = None,
) -> None:
    if request.engineer_id not in geo.engineers:
        raise HTTPException(404, f"Инженера {request.engineer_id} нет в сценарии")
    current = assignment.setdefault(request.engineer_id, [])
    state = (starts or {}).get(request.engineer_id)
    if state and state.closed:
        raise HTTPException(409, "Инженер недоступен для новых назначений.")

    if request.position != "best":
        offset = len(state.locked_stops) if state else 0
        if int(request.position) < offset:
            raise HTTPException(409, "Нельзя поставить заявку перед уже начатыми визитами.")
        position = max(0, min(int(request.position) - offset, len(current)))
        current.insert(position, request.order_id)
        return

    engineer = geo.engineers[request.engineer_id]
    lunch = record.plan.params.lunch
    found = best_insertion(geo, engineer, current, request.order_id, state, lunch=lunch)
    if found is None:
        blocking = first_blocking_violation(geo, engineer, current, request.order_id, state, lunch=lunch)
        raise HTTPException(
            422,
            blocking.text if blocking else
            f"{engineer.name} не может взять заявку {request.order_id}",
        )
    current.insert(found[0], request.order_id)


def _manual_unassigned(
    record: PlanRecord, request: ManualRequest, routes: list[Route], starts=None,
) -> list[Unassigned]:
    geo = record.geo
    assigned = {stop.order_id for route in routes for stop in route.stops}

    unassigned: list[Unassigned] = []
    for order in record.scenario.orders:
        if order.id in assigned:
            continue
        if order.id == request.order_id and request.engineer_id is None:
            unassigned.append(
                Unassigned(
                    order_id=order.id,
                    reason_code=ReasonCode.MANUAL,
                    reason="снята с маршрута вручную диспетчером",
                )
            )
        else:
            unassigned.append(diagnose(geo, order, routes, starts, lunch=record.plan.params.lunch))

    return unassigned


def _edited_plan(record: PlanRecord, request: ManualRequest, routes: list[Route], starts=None) -> Plan:
    unassigned = _manual_unassigned(record, request, routes, starts)

    edited = record.plan.model_copy(deep=True)
    edited.id = next_plan_id()
    edited.origin = "manual"
    edited.parent_plan_id = record.plan.id
    edited.routes = routes
    edited.unassigned = unassigned
    edited.metrics = metrics_module.compute(
        record.scenario, routes, unassigned, extra_engineers_needed(record.geo, unassigned)
    )
    edited.metrics.rating_priority = edited.params.objective == "rating_priority"
    explain_module.attach(record.geo, edited, starts)

    return edited
