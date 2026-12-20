"""Отзывы о выполненной работе и изменение факторов рабочего дня."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from planner.api import lookup
from planner.api.schemas import ClockTime, PlanResponse
from planner.api.store import PlanRecord, next_plan_id, store
from planner.core import baseline, explain, metrics, personnel, solver
from planner.core.duration import with_duration
from planner.core.execution import locked_ids, manual_starts
from planner.core.home import prepare_starts
from planner.core.models import ObjectFactors
from planner.core.timeutil import hhmm_to_min
from planner.core.validate import Geo, evaluate, best_insertion

router = APIRouter()


class CompletionRequest(BaseModel):
    at_time: ClockTime


class FeedbackRequest(BaseModel):
    stars: int = Field(ge=1, le=5, strict=True)
    comment: str = Field(default="", max_length=1000)


class FactorsRequest(BaseModel):
    factors: ObjectFactors
    at_time: ClockTime | None = None


class StartRequest(BaseModel):
    mode: str = Field(pattern="^(existing|office|home)$")
    at_time: ClockTime | None = None


class RecoveryRequest(BaseModel):
    action: Literal["today", "tomorrow"]
    agreed: bool = False
    operation_id: str | None = Field(default=None, max_length=120)
    at_time: ClockTime | None = None


def _active(record):
    current = store.current(record.scenario.id)
    if current and current.id != record.id:
        raise HTTPException(409, "План изменился. Выберите актуальный вариант.")


def _engineer(record: PlanRecord, engineer_id: str):
    engineer = record.scenario.engineers_by_id.get(engineer_id)
    if engineer is None:
        raise HTTPException(404, "Специалист не найден.")
    return engineer.model_copy(update={"workforce_id": engineer.workforce_id or personnel.workforce_id(record.scenario)})


@router.get("/api/plans/{plan_id}/engineers/{engineer_id}/rating")
def engineer_rating(plan_id: str, engineer_id: str) -> dict:
    record = lookup.record(plan_id)
    return personnel.rating(_engineer(record, engineer_id))


@router.get("/api/plans/{plan_id}/orders/{order_id}/completion")
def get_completion(plan_id: str, order_id: str) -> dict:
    record = lookup.record(plan_id)
    if order_id not in record.scenario.orders_by_id:
        raise HTTPException(404, "Заявка не найдена.")
    work = personnel.completion(record.scenario, order_id)
    return {"completion": work, "feedback": personnel.feedback_for(work["id"]) if work else None}


@router.post("/api/plans/{plan_id}/orders/{order_id}/complete")
def complete_order(plan_id: str, order_id: str, request: CompletionRequest) -> dict:
    with store.lock:
        return _complete_order(plan_id, order_id, request)


def _complete_order(plan_id: str, order_id: str, request: CompletionRequest) -> dict:
    record = lookup.record(plan_id)
    existing = personnel.completion(record.scenario, order_id)
    if existing:
        active = store.current(record.scenario.id)
        if active and active.id == record.id:
            record.edited_at = max(record.edited_at or "00:00", request.at_time)
            record.operation_key = "completion-boundary"
            store.put(record)
        return {"completion": existing, "feedback": personnel.feedback_for(existing["id"])}
    _active(record)
    route = next((route for route in record.plan.routes if order_id in route.order_ids), None)
    if route is None:
        raise HTTPException(409, "Неназначенную или отменённую заявку нельзя завершить.")
    stop = next(stop for stop in route.stops if stop.order_id == order_id)
    if hhmm_to_min(request.at_time) < hhmm_to_min(stop.finish):
        raise HTTPException(409, f"Работа ещё не завершена: расчётное окончание {stop.finish}.")
    order = record.scenario.orders_by_id[order_id]
    if order.attributes.get("cancelled_at"):
        raise HTTPException(409, "Отменённую заявку нельзя завершить.")
    engineer = _engineer(record, route.engineer_id)
    work = personnel.complete(record.scenario, order_id, engineer, stop.finish, record.id)
    record.edited_at = request.at_time
    record.operation_key = "completion-boundary"
    store.put(record)
    return {"completion": work, "feedback": None}


@router.put("/api/completions/{completion_id}/feedback")
def save_feedback(completion_id: str, request: FeedbackRequest) -> dict:
    try:
        return personnel.leave_feedback(completion_id, request.stars, request.comment)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.delete("/api/completions/{completion_id}/feedback")
def withdraw_feedback(completion_id: str) -> dict:
    try:
        personnel.withdraw_feedback(completion_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"feedback": None}


def _changed(record: PlanRecord, working, key: str, at_time: str | None = None, assignment=None, params=None) -> PlanResponse:
    params = params or record.plan.params
    geo = Geo(working)
    starts = manual_starts(geo, record.plan, at_time)
    locked = locked_ids(starts)
    assignment = assignment if assignment is not None else {route.engineer_id: [oid for oid in route.order_ids if oid not in locked] for route in record.plan.routes}
    routes, violations = evaluate(geo, assignment, starts, lunch=record.plan.params.lunch)
    if violations:
        pending = [o.id for o in working.orders if o.id not in locked and not o.attributes.get("cancelled_at") and not o.attributes.get("postponed_until")]
        edited = solver.plan(
            working, geo, params, starts=starts, order_ids=pending,
            previous=record.plan.assignment,
        )
        edited.event = record.plan.event
        edited.planned_from = record.plan.planned_from
    else:
        from planner.core.reasons import diagnose_all
        edited = record.plan.model_copy(deep=True)
        edited.params = params.model_copy(deep=True)
        edited.routes = routes
        assigned = {stop.order_id for route in routes for stop in route.stops}
        edited.unassigned = diagnose_all(geo, [o.id for o in working.orders if o.id not in assigned and not o.attributes.get("cancelled_at")], routes, starts, edited.params.lunch)
        edited.metrics = metrics.compute(working, routes, edited.unassigned)
    edited.id = next_plan_id()
    edited.origin = "manual"
    edited.parent_plan_id = record.id
    edited.event_history = list(record.plan.event_history)
    edited.engineer_status = {eid: dict(status) for eid, status in record.plan.engineer_status.items()}
    edited.metrics.rating_priority = edited.params.objective == "rating_priority"
    for item in edited.unassigned:
        order = working.orders_by_id[item.order_id]
        if order.attributes.get("postponed_until"):
            item.reason = f"Передана на {order.attributes['postponed_until']} после согласования с клиентом"
            item.detail = "Очередь следующего дня: исполнитель и время ещё не назначены."
    explain.attach(geo, edited, starts)
    changed = PlanRecord(
        plan=edited, scenario=working, baseline=baseline.plan(working, geo, params=edited.params),
        variants=list(record.variants), family_id=record.family_id, operation_key=key,
        edited_at=at_time,
    )
    store.put(changed)
    store.select(changed.id)
    return lookup.plan_response(changed)


@router.post("/api/plans/{plan_id}/orders/{order_id}/recovery", response_model=PlanResponse)
def recover_order(plan_id: str, order_id: str, request: RecoveryRequest) -> PlanResponse:
    from planner.api.candidates import nearest_window
    with store.lock:
        record = lookup.record(plan_id)
        key = f"recovery:{plan_id}:{order_id}:{request.action}"
        previous = store.operation(request.operation_id, key)
        if previous:
            return lookup.plan_response(previous)
        _active(record)
        if not request.agreed:
            raise HTTPException(409, "Изменение клиентского окна требует согласования с клиентом.")
        if order_id not in {item.order_id for item in record.plan.unassigned}:
            raise HTTPException(409, "Рекомендация доступна для неназначенной заявки.")
        working = record.scenario.model_copy(deep=True)
        order = working.orders_by_id[order_id]
        if order.attributes.get("cancelled_at") or personnel.completion(working, order_id):
            raise HTTPException(409, "Эта заявка уже закрыта.")
        assignment = None
        if request.action == "tomorrow":
            order.attributes["postponed_until"] = (date.fromisoformat(working.date) + timedelta(days=1)).isoformat()
        else:
            nearest = nearest_window(record.geo, record.plan, order_id, request.at_time)
            if not nearest["available"]:
                raise HTTPException(409, nearest["text"])
            order.window_start, order.window_end = nearest["window_start"], nearest["window_end"]
            order.attributes["agreed_window"] = {"start": order.window_start, "end": order.window_end}
            geo = Geo(working)
            starts = manual_starts(geo, record.plan, request.at_time)
            locked = locked_ids(starts)
            assignment = {route.engineer_id: [oid for oid in route.order_ids if oid not in locked] for route in record.plan.routes}
            engineer = geo.engineers[nearest["engineer_id"]]
            current = assignment.get(engineer.id, [])
            found = best_insertion(geo, engineer, current, order_id, starts.get(engineer.id), lunch=record.plan.params.lunch)
            if found is None:
                raise HTTPException(409, "Свободное окно изменилось. Обновите рекомендацию.")
            assignment[engineer.id] = [*current[:found[0]], order_id, *current[found[0]:]]
        response = _changed(record, working, key, request.at_time, assignment)
        store.remember_operation(request.operation_id, key, response.optimized.id)
        return response


@router.post("/api/plans/{plan_id}/orders/{order_id}/factors", response_model=PlanResponse)
def update_factors(plan_id: str, order_id: str, request: FactorsRequest) -> PlanResponse:
    with store.lock:
        record = lookup.record(plan_id)
        _active(record)
        if order_id not in record.scenario.orders_by_id:
            raise HTTPException(404, "Заявка не найдена.")
        if personnel.completion(record.scenario, order_id) or order_id in locked_ids(manual_starts(record.geo, record.plan, request.at_time)):
            raise HTTPException(409, "У начатой или завершённой работы нельзя менять длительность.")
        working = record.scenario.model_copy(deep=True)
        order = working.orders_by_id[order_id]
        if order.base_tech_min is None:
            raise HTTPException(422, "Техническое время и оформление не разделены в исходных данных. Сначала уточните норматив; коэффициент к общей длительности не применяется.")
        order.object_factors = request.factors.model_copy(update={"source": "manual"})
        locked = locked_ids(manual_starts(record.geo, record.plan, request.at_time))
        working.orders = [item if item.id in locked else with_duration(item, True) for item in working.orders]
        return _changed(record, working, f"factors:{order_id}", request.at_time, params=record.plan.params.model_copy(update={"variable_duration": True}))


@router.post("/api/plans/{plan_id}/engineers/{engineer_id}/start", response_model=PlanResponse)
def update_start(plan_id: str, engineer_id: str, request: StartRequest) -> PlanResponse:
    with store.lock:
        record = lookup.record(plan_id)
        _active(record)
        _engineer(record, engineer_id)
        if request.at_time is not None or record.plan.event is not None or manual_starts(record.geo, record.plan):
            raise HTTPException(409, "Начало смены можно изменить до запуска исполнения дня.")
        working = record.scenario.model_copy(deep=True)
        overrides = {e.id: e.start_mode if e.start_mode in ("office", "home") else "existing" for e in working.engineers}
        overrides[engineer_id] = request.mode
        prepare_starts(working, "existing", overrides)
        response = _changed(record, working, f"start:{engineer_id}")
        changed = lookup.record(response.optimized.id)
        changed.plan.params.start_overrides = overrides
        store.put(changed)
        return lookup.plan_response(changed)
