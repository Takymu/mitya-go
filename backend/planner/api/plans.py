"""Построение планов, фоновые расчёты, события дня и карточки заявок."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import StreamingResponse

from planner.api import lookup
from planner.api.jobs import jobs
from planner.api.schemas import (
    VARIANT_KEYS,
    VARIANT_TITLES,
    EventRequest,
    PlanRequest,
    PlanResponse,
    ReplanResponse,
    RenameSavedRequest,
    SelectRequest,
    VariantOut,
)
from planner.api.store import PlanRecord, next_plan_id, store
from planner.core import baseline as baseline_module
from planner.core import cancel
from planner.core import explain as explain_module
from planner.core import metrics as metrics_module
from planner.core import replan as replan_module
from planner.core import solver
from planner.core.models import Event, Metrics, Plan, PlanParams, Scenario
from planner.core.preparation import prepare
from planner.core.validate import Geo
from planner.ingest import engineers as engineers_module

router = APIRouter()


@router.post("/api/plans", response_model=PlanResponse)
def create_plan(request: PlanRequest) -> PlanResponse:
    return _create_plan(request)


@router.post("/api/plans/jobs")
def create_plan_job(request: PlanRequest) -> dict[str, str]:
    lookup.load_scenario(request.scenario_id)
    return {"job_id": jobs.submit(lambda progress: _create_plan(request, progress))}


@router.post("/api/plans/jobs/{job_id}/cancel")
def cancel_plan_job(job_id: str) -> dict[str, str]:
    try:
        jobs.cancel(job_id)
    except KeyError:
        raise HTTPException(404, f"Расчёт {job_id} не найден") from None
    return {"status": "cancelled"}


@router.get("/api/plans/jobs/{job_id}/events")
def plan_job_events(job_id: str) -> StreamingResponse:
    try:
        job = jobs.get(job_id)
    except KeyError:
        raise HTTPException(404, f"Расчёт {job_id} не найден") from None
    return StreamingResponse(
        job.stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@router.get("/api/scenarios/{scenario_id}/baseline", response_model=Metrics)
def scenario_baseline(scenario_id: str, engineer_count: int | None = None, variable_duration: bool = False, start_mode: Literal["existing", "office", "home"] = "existing") -> Metrics:
    """Показатели базового варианта до расчёта, чтобы KPI сравнивались с базой сразу."""
    working = prepare(_resized_working_copy(scenario_id, engineer_count), PlanParams(variable_duration=variable_duration, start_mode=start_mode))
    return baseline_module.plan(working, Geo(working)).metrics


@router.get("/api/plans/current", response_model=PlanResponse | None)
def current_plan(scenario_id: str) -> PlanResponse | None:
    current = store.current(scenario_id)
    return lookup.plan_response(current) if current else None


@router.get("/api/plans/{plan_id}", response_model=PlanResponse)
def get_plan(plan_id: str) -> PlanResponse:
    return lookup.plan_response(lookup.record(plan_id))


@router.patch("/api/plans/{plan_id}", response_model=PlanResponse)
def rename_plan(plan_id: str, request: RenameSavedRequest) -> PlanResponse:
    name = request.name.strip()
    if not name:
        raise HTTPException(422, "Укажите название плана.")
    lookup.record(plan_id)
    return lookup.plan_response(store.rename(plan_id, name))


@router.delete("/api/plans/{plan_id}")
def delete_plan(plan_id: str) -> dict[str, str]:
    lookup.record(plan_id)
    try:
        store.delete(plan_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return {"deleted": plan_id}


@router.post("/api/plans/{plan_id}/baseline", response_model=PlanResponse)
def materialize_baseline(plan_id: str) -> PlanResponse:
    with store.lock:
        source = lookup.record(plan_id)
        baseline = source.baseline or lookup.plan_response(source).baseline
        if not store.has(baseline.id):
            store.put(PlanRecord(
                plan=baseline, scenario=source.scenario, baseline=baseline,
                variants=source.variants, family_id=source.family_id,
                selected_plan_id=source.selected_plan_id,
            ), make_current=False)
        return get_plan(baseline.id)


@router.post("/api/plans/{plan_id}/select", response_model=PlanResponse)
def select_plan(plan_id: str, request: Annotated[SelectRequest | None, Body()] = None) -> PlanResponse:
    with store.lock:
        target = lookup.record(plan_id)
        from planner.core import personnel
        if request and request.reset_execution:
            params = target.plan.params.model_copy(update={"objective": "auto" if len(target.variants) > 1 else target.plan.params.objective})
            return _create_plan(PlanRequest(scenario_id=target.scenario.id, params=params))
        active = store.current(target.scenario.id)
        if active and active.scenario.execution_id != target.scenario.execution_id:
            raise HTTPException(409, "Этот вариант относится к другому запуску дня. Откройте актуальный план или явно начните день заново.")
        if active and not (request and request.reset_execution):
            past = active.plan.event_history or ([active.plan.event] if active.plan.event else [])
            future = target.plan.event_history or ([target.plan.event] if target.plan.event else [])
            if future[:len(past)] != past:
                raise HTTPException(409, "Этот вариант относится к состоянию до применённого события. Сначала явно сбросьте исполнение дня.")
        for work in personnel.facts(target.scenario):
            if target.plan.assignment.get(work["order_id"]) != work["engineer_id"]:
                raise HTTPException(409, "Этот вариант меняет исполнителя уже завершённой работы.")
        key = f"select:{plan_id}:{request.from_plan_id}:{request.undo}" if request else ""
        if request:
            try:
                previous = store.operation(request.operation_id, key)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
            if previous:
                return lookup.plan_response(previous)
        if request and request.undo:
            if not request.from_plan_id or store.undo_target(request.from_plan_id) != plan_id:
                raise HTTPException(409, "Это состояние нельзя восстановить отменой переноса.")
            source = lookup.record(request.from_plan_id)
            if source.family_id != target.family_id or source.selected_plan_id != source.id:
                raise HTTPException(409, "План изменился. Откройте актуальный вариант перед отменой.")
            if request.at_time != source.edited_at:
                raise HTTPException(409, "Время исполнения изменилось. Перенос уже нельзя отменить прежним снимком.")
        store.select(plan_id)
        if request:
            store.remember_operation(request.operation_id, key, plan_id)
        return get_plan(plan_id)


@router.post("/api/plans/{plan_id}/events", response_model=ReplanResponse)
def apply_event(plan_id: str, event: Annotated[EventRequest, Body()]) -> ReplanResponse:
    return _apply_event(plan_id, event)


@router.post("/api/plans/{plan_id}/events/jobs")
def apply_event_job(plan_id: str, event: Annotated[EventRequest, Body()]) -> dict[str, str]:
    lookup.record(plan_id)
    return {"job_id": jobs.submit(lambda progress: _apply_event(plan_id, event, progress))}


@router.get("/api/plans/{plan_id}/explain/{order_id}")
def explain_order(plan_id: str, order_id: str) -> dict:
    record = lookup.record(plan_id)

    card = record.plan.explanations.get(order_id)
    if card is not None:
        return {"assigned": True, **card}

    for unassigned in record.plan.unassigned:
        if unassigned.order_id == order_id:
            return {
                "assigned": False,
                "order_id": order_id,
                "reason_code": unassigned.reason_code.value,
                "reason": unassigned.reason,
                "detail": unassigned.detail,
            }

    raise HTTPException(404, f"Заявки {order_id} нет в плане {plan_id}")


def _resized_working_copy(scenario_id: str, engineer_count: int | None) -> Scenario:
    working = lookup.load_scenario(scenario_id).model_copy(deep=True)
    if not engineer_count or engineer_count == len(working.engineers):
        return working

    try:
        engineers_module.resize(
            working, engineer_count, region_id=lookup.config_region(working.id)
        )
    except engineers_module.InvariantError as exc:
        raise HTTPException(422, str(exc)) from None
    return working


def _variants_of(keys: tuple[str, ...], plans: list[Plan]) -> list[VariantOut]:
    return [
        VariantOut(key=key, title=VARIANT_TITLES.get(key, key), plan_id=plan.id, metrics=plan.metrics)
        for key, plan in zip(keys, plans)
    ]


def _create_plan(request: PlanRequest, on_progress=None) -> PlanResponse:
    working = prepare(_resized_working_copy(request.scenario_id, request.engineer_count), request.params)
    from planner.core.execution import manual_starts, locked_ids
    starts = None
    order_ids = None
    source = lookup.record(request.resume_plan_id) if request.resume_plan_id else None
    execution_time = None
    if source:
        current = store.current(request.scenario_id)
        if source.scenario.id != request.scenario_id or not current or current.id != source.id:
            raise HTTPException(409, "Продолжать можно только текущий план выбранного участка.")
        execution_time = request.at_time or source.edited_at or source.plan.planned_from
        if execution_time < max(source.plan.planned_from, source.edited_at or "00:00"):
            raise HTTPException(409, "Время продолжения раньше зафиксированного исполнения.")
        overrides = {e.id: e.start_mode if e.start_mode in ("home", "office") else "existing" for e in source.scenario.engineers}
        working = prepare(source.scenario, request.params.model_copy(update={"start_overrides": overrides}))
        starts = manual_starts(source.geo, source.plan, execution_time)
        if request.params.objective != "rating_priority" and request.params.workforce_mode != "expandable":
            committed = {eid for eid, state in starts.items() if state.locked_stops or state.travel_history}
            working.engineers = [e for e in working.engineers if not e.reserve or e.id in committed]
            starts = {eid: state for eid, state in starts.items() if eid in working.engineers_by_id}
        locked = locked_ids(starts)
        working.orders = [source.scenario.orders_by_id[o.id].model_copy(deep=True) if o.id in locked else o for o in working.orders]
        order_ids = [o.id for o in working.orders if o.id not in locked and not o.attributes.get("cancelled_at") and not o.attributes.get("postponed_until")]
    else:
        working.execution_id = uuid4().hex
    geo = Geo(working)

    if source:
        from planner.core.replan import Frozen, remap_starts
        remap_starts(geo, Frozen(starts, order_ids, 0))
        attempts = [solver.plan(working, geo, request.params, starts=starts, order_ids=order_ids, previous=source.plan.assignment, on_progress=on_progress)]
        best = attempts[0]
        keys = (best.params.objective,)
        best.parent_plan_id = source.id
        best.event = source.plan.event
        best.event_history = list(source.plan.event_history)
        best.engineer_status = dict(source.plan.engineer_status)
    elif request.params.objective == "auto":
        keys = VARIANT_KEYS
        attempts = solver.parallel_plans(
            working, request.params, solver.AUTO_OBJECTIVES, "optimized", on_progress=on_progress
        )
        cancel.check()
        attempts.append(solver.balance(
            working, geo, request.params, attempts[1], "balanced", on_progress=on_progress
        ))
        best = attempts[solver.best_index(attempts[: len(solver.AUTO_OBJECTIVES)])]
    else:
        keys = (request.params.objective,)
        attempts = [solver.plan(working, geo, request.params, on_progress=on_progress)]
        best = attempts[0]
    cancel.check()

    for attempt in attempts:
        attempt.id = next_plan_id()
        explain_module.attach(geo, attempt, starts)
    variants = _variants_of(keys, attempts)
    base = baseline_module.plan(working, geo, plan_id=f"{best.id}-base", params=request.params)

    encoded_variants = [variant.model_dump(mode="json") for variant in variants]
    for attempt in attempts:
        store.put(PlanRecord(
            plan=attempt, scenario=working, baseline=base, variants=encoded_variants,
            selected_plan_id=best.id,
            edited_at=execution_time,
        ), make_current=False)
    store.select(best.id, reason="continue_day" if source else "start_day")

    return PlanResponse(
        optimized=best,
        baseline=base,
        comparison=metrics_module.compare(best.metrics, base.metrics),
        control=lookup.control_reference(working, best),
        scenario=working,
        variants=variants,
        execution_time=execution_time,
    )


def _event_objectives(record: PlanRecord) -> tuple[str, ...]:
    """Цели, по которым считались варианты исходного планирования."""
    keys = tuple(item["key"] for item in record.variants)
    if keys:
        return keys
    objective = record.plan.params.objective
    return VARIANT_KEYS if objective == "auto" else (objective,)


def _recommended_index(record: PlanRecord, objectives: tuple[str, ...], plans: list[Plan]) -> int:
    """Вариант с целью исходного плана, иначе лучший по заявкам, инженерам и километрам."""
    return solver.best_index(plans)


def _apply_event(plan_id: str, event: Event, on_progress=None) -> ReplanResponse:
    import hashlib
    key = f"event:{plan_id}:{event.model_dump_json()}"
    operation_id = "event-" + hashlib.sha256(key.encode()).hexdigest()
    with store.lock:
        previous = store.operation(operation_id, key)
        if previous and previous.diff:
            return ReplanResponse(plan=previous.plan, diff=previous.diff, scenario=previous.scenario, variants=previous.variants)
        record = lookup.record(plan_id)
        current = store.current(record.scenario.id)
        if current and current.id != plan_id:
            raise HTTPException(409, "План изменился. Примените событие к актуальному состоянию.")
        if record.selected_plan_id not in (None, plan_id):
            raise HTTPException(409, "План изменился. Примените событие к актуальному варианту.")
        result = _calculate_event(plan_id, event, on_progress)
        store.remember_operation(operation_id, key, result.plan.id)
        return result


def _calculate_event(plan_id: str, event: Event, on_progress=None) -> ReplanResponse:
    record = lookup.record(plan_id)
    from planner.core import personnel
    completed_until = max((work["finished_at"] for work in personnel.facts(record.scenario)), default="00:00")
    if event.time < completed_until:
        raise HTTPException(409, f"Уже подтверждены работы до {completed_until}. Событие не может менять выполненное прошлое.")
    if event.time < (record.edited_at or "00:00"):
        raise HTTPException(409, "Время события раньше уже исполненной части дня.")
    working = record.scenario.model_copy(deep=True)
    geo = Geo(working)
    objectives = _event_objectives(record)
    plan_ids = [next_plan_id() for _ in objectives]

    try:
        results = replan_module.replan_variants(
            working, record.plan, event, objectives, plan_ids, geo, on_progress=on_progress,
        )
    except replan_module.ReplanError as exc:
        raise HTTPException(409, str(exc)) from None

    plans = [new_plan for new_plan, _ in results]
    best = _recommended_index(record, objectives, plans)
    variants = _variants_of(objectives, plans)

    encoded_variants = [variant.model_dump(mode="json") for variant in variants]
    for new_plan, diff in results:
        store.put(PlanRecord(
            plan=new_plan, scenario=working, baseline=record.baseline, diff=diff,
            variants=encoded_variants, selected_plan_id=plans[best].id,
        ))

    return ReplanResponse(
        plan=plans[best], diff=results[best][1], scenario=working, variants=variants
    )
