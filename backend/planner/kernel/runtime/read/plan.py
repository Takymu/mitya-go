"""kernel.plan: план дня с плановым расписанием валидатора для Планирования, Дня и трея KPI."""

from __future__ import annotations

from dataclasses import replace

from planner.kernel import KERNEL
from planner.kernel.api import StartPoint
from planner.kernel.changes import REDO, UNDO, Actor, Change, Entry, Put, move_target, redo_target
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.messages import Message, message
from planner.kernel.records import Day, DayState, Engineer, Event, Order, Plan, Vehicle
from planner.kernel.runtime.commands import Rejected, clock_s
from planner.kernel.runtime.day import SELECTED, apply_events, plan_changes, schedule, state_at
from planner.kernel.runtime.store import day_state
from planner.kernel.runtime.view import Runtime, RuntimeView, open_view
from planner.kernel.settings import merge_layers
from planner.kernel.views import Edit, EngineerView, OrderView, PlanArgs, PlanView, Unplaced
from planner.kernel.vocabulary import Instance


def read(runtime: Runtime, actor: Actor, args: PlanArgs) -> PlanView | Rejected:
    """План plan_id или выбранный, оценка из кэша или view.evaluate, instance, start_point, explain, журнал."""
    view = open_plan(runtime, actor, args.day_id, args.plan_id)
    if isinstance(view, Rejected):
        return view
    plan = view.plan
    evaluation = schedule(runtime, view.records, plan) if plan else Evaluation(routes={}, unassigned=view.day.pool)
    instance = view.instance()
    entries = runtime.store.journal(view.day.day_id) if plan else ()
    plan_id = plan.id if plan else ""
    edits = tuple(_edit(entry) for entry in entries if _is_edit(entry, plan_id))
    facts = tuple(kind.cls for kind in view.registry.record_types() if kind.plan_fact)
    return PlanView(
        day=view.get(Day, view.day.day_id),
        plan=plan,
        orders=tuple(order_view(order, instance) for order in view.all(Order)),
        engineers=tuple(engineer_view(view, engineer, instance) for engineer in view.all(Engineer)),
        routes=dict(evaluation.routes),
        unassigned=_unplaced(view, evaluation),
        violations=evaluation.violations,
        metrics=evaluation.metrics,
        instance_hash=plan.instance_id if plan else "",
        edits=edits,
        undo=_edit_at(tuple(_edit(entry) for entry in entries), move_target(entries, actor, plan_id, facts)),
        redo=_edit_at(edits, redo_target(entries, actor)),
    )


def open_plan(runtime: Runtime, actor: Actor, day_id: str, plan_id: str | None) -> RuntimeView | Rejected:
    """Вид плана plan_id или выбранного в минуту planned_from, иначе дня в часы дня; day.missing, plan.missing."""
    day = next((item for item in runtime.store.days() if item.id == day_id), None)
    if day is None:
        return Rejected(reasons=(message(KERNEL, "day.missing", day=day_id),))
    records = runtime.store.records(day_id)
    selected = next((item for item in records.all(Plan) if item.status == SELECTED), None)
    plan = selected if plan_id is None else records.get(Plan, plan_id)
    if plan is not None:
        state, changes = _plan_state(runtime, plan)
        return replace(open_view(runtime, actor, state, plan.params, plan), changes=changes)
    if plan_id is not None:
        return Rejected(reasons=(message(KERNEL, "plan.missing", plan=plan_id),))
    state = state_at(runtime, day_id, clock_s(runtime, day))
    return open_view(runtime, actor, state, merge_layers((runtime.deployer,)))


def _plan_state(runtime: Runtime, plan: Plan) -> tuple[DayState, tuple[Change, ...]]:
    """Входы расчёта или последней правки версии с черновыми слоями, перенесёнными выбором в день."""
    entries = runtime.store.journal(plan.day_id)
    basis = max((entry.seq for entry in entries if _is_edit(entry, plan.id)), default=plan.basis)
    changes = plan_changes(runtime, plan, basis)
    records = runtime.store.records(plan.day_id, plan.id, basis, changes)
    state = apply_events(day_state(records, {}, plan.planned_from * 60, basis), tuple(records.all(Event)))
    return state, changes


def start_of(view: RuntimeView, engineer: Engineer) -> StartPoint | None:
    """Старт как в сборке: положение в состоянии дня, иначе start-point; готовность не раньше free_at или минуты дня."""
    state = view.day.engineers.get(engineer.id)
    start = StartPoint(state.position) if state and state.position else view.start_point(engineer)
    if start is None:
        return None
    return replace(start, ready_at=max(state.free_at if state else view.day.at, start.ready_at or 0))


def mode_of(view: RuntimeView, engineer: Engineer) -> str:
    """Вид транспорта инженера: Vehicle.mode, если задана машина, иначе Engineer.mode."""
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode


def order_view(order: Order, instance: Instance) -> OrderView:
    spec = next((item for item in instance.orders if item.id == order.id), None)
    return OrderView(
        id=order.id,
        point=order.point,
        fields=dict(order.fields),
        window=spec.window if spec else None,
        service_min=spec.service_min if spec else None,
    )


def engineer_view(view: RuntimeView, engineer: Engineer, instance: Instance) -> EngineerView:
    start = start_of(view, engineer)
    spec = next((item for item in instance.routes if item.id == engineer.id), None)
    return EngineerView(
        id=engineer.id,
        name=engineer.name,
        mode=mode_of(view, engineer),
        vehicle_id=engineer.vehicle_id,
        fields=dict(engineer.fields),
        start=start.point if start else None,
        ready_at=start.ready_at if start else None,
        window=spec.window if spec else None,
    )


def _unplaced(view: RuntimeView, evaluation: Evaluation) -> tuple[Unplaced, ...]:
    lines = view.explain(evaluation) if view.plan and evaluation.unassigned else ()
    return tuple(Unplaced(order_id=order_id, reason=_reason(lines, order_id)) for order_id in evaluation.unassigned)


def _reason(lines: tuple[Explanation, ...], order_id: str) -> Message | None:
    return next((line.message for line in lines if line.order_id == order_id), None)


def _is_edit(entry: Entry, plan_id: str) -> bool:
    """Запись меняет план командой плагина, отменой или повтором; расчёт и выбор базы не правка."""
    edit = entry.action in (UNDO, REDO) or not entry.action.startswith(f"{KERNEL}.")
    return edit and any(_plan_of(change) == plan_id for change in entry.changes)


def _plan_of(change: Change) -> str | None:
    if isinstance(change, Put):
        return change.record.id if isinstance(change.record, Plan) else None
    return change.id if change.kind is Plan else None


def _edit_at(edits: tuple[Edit, ...], seq: int | None) -> Edit | None:
    """Правка этого плана с номером seq: цель отмены или повтора в другом плане здесь не предлагается."""
    return next((edit for edit in edits if edit.seq == seq), None)


def _edit(entry: Entry) -> Edit:
    return Edit(seq=entry.seq, at=entry.at, actor=entry.actor, action=entry.action, reverts=entry.reverts)
