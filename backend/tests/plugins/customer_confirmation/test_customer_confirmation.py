import asyncio
from dataclasses import replace

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from planner.kernel.changes import REDO, UNDO, Actor, CommandCall, Committed, Put
from planner.kernel.records import Day, Engineer, Order, Plan, Point
from planner.kernel.runtime import commands, day, http, read
from planner.kernel.runtime.store import open_store
from planner.kernel.vocabulary import Window
from planner.plugins.customer_confirmation import Confirmation, Settings
from planner.plugins.tags import OrderTag

from tests.kernel.runtime.test_end_to_end import module
from tests.plugins.time_windows.kernel import CLOCK, DAY, DISPATCHER, TOYS, make_runtime, params, view_of

ID = "customer-confirmation"
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"shift_start": 660, "shift_end": 1080}),
    Engineer(id="e2", name="Петров", mode="car", fields={"shift_start": 960, "shift_end": 1200}),
)
ORDER = Order(id="o1", point=Point(55.76, 37.60), fields={"window_start": 600, "window_end": 900})


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, ENGINEERS, (ORDER,), engines=(ID, "manual-edit"))


@pytest.fixture
def plan(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime))
    made = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, made.id)
    return stored_plan(runtime, made.id)


def stored_plan(runtime, plan_id):
    return runtime.store.records(DAY.id).get(Plan, plan_id)


def command(runtime, name="confirm", plan=None, actor=DISPATCHER, **args):
    current = stored_plan(runtime, plan.id) if plan else None
    seq = len(runtime.store.journal(DAY.id))
    call = CommandCall(
        name=f"{ID}.{name}" if name not in (UNDO, REDO, "manual-edit.move") else name,
        day_id=DAY.id,
        plan_id=plan.id if plan else None,
        expected_version=current.version if current else None,
        request_id=f"{name}:{seq}:{args}",
        args=args,
    )
    return commands.execute(runtime, call, actor)


def plan_view(runtime, plan):
    return read.answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": plan.id})


def window(runtime, settings=None, replanning=False):
    view = replace(view_of(runtime, settings), replanning=replanning)
    return next(spec for spec in view.instance().orders if spec.id == ORDER.id).window


def confirmation(runtime):
    return runtime.store.records(DAY.id).get(Confirmation, ORDER.id)


def test_plugin_is_inert_until_confirmed_and_keeps_actor_time_metadata(runtime):
    assert window(runtime) == Window(start=600, end=900)
    actor = Actor(kind="session", id="dispatcher-2")

    result = command(runtime, order_id=ORDER.id, at_min=720, actor=actor)

    assert isinstance(result, Committed)
    assert confirmation(runtime) == Confirmation(ORDER.id, 720, actor, CLOCK)
    assert window(runtime) == Window(start=690, end=750)


@pytest.mark.parametrize(("at_min", "expected"), [(600, (600, 630)), (900, (870, 900))])
@pytest.mark.parametrize("replanning", [False, True])
def test_confirmation_intersects_official_edges_even_when_rescheduling(runtime, at_min, expected, replanning):
    assert isinstance(command(runtime, order_id=ORDER.id, at_min=at_min), Committed)

    assert window(runtime, {"time-windows": {"reschedule": True}}, replanning) == Window(
        start=expected[0], end=expected[1]
    )


def test_zero_and_asymmetric_tolerances_apply_to_the_confirmed_minute(runtime):
    command(runtime, order_id=ORDER.id, at_min=720)

    assert window(runtime, {ID: {"before_min": 0, "after_min": 0}}) == Window(start=720, end=720)
    assert window(runtime, {ID: {"before_min": 10, "after_min": 50}}) == Window(start=710, end=770)


@pytest.mark.parametrize("at_min", [599, 901])
def test_time_outside_official_window_is_rejected_with_russian_reason(runtime, at_min):
    result = command(runtime, order_id=ORDER.id, at_min=at_min)

    assert isinstance(result, commands.Rejected)
    assert result.reasons[0].key == "customer-confirmation.outside-window"
    assert view_of(runtime).text(result.reasons[0]) == (
        "Подтверждённое время должно быть в окне клиента 10:00-15:00 по заявке o1"
    )
    assert confirmation(runtime) is None


def test_cancel_restores_official_window_and_repeated_cancel_is_inert(runtime):
    command(runtime, order_id=ORDER.id, at_min=720)

    removed = command(runtime, "cancel", order_id=ORDER.id)
    repeated = command(runtime, "cancel", order_id=ORDER.id)

    assert isinstance(removed, Committed) and isinstance(repeated, Committed)
    assert removed.seq == repeated.seq
    assert confirmation(runtime) is None
    assert window(runtime) == Window(start=600, end=900)


def test_day_journal_undo_restores_replaced_confirmation_and_cancel(runtime):
    command(runtime, order_id=ORDER.id, at_min=720)
    command(runtime, order_id=ORDER.id, at_min=750)
    command(runtime, UNDO)
    assert confirmation(runtime).at_min == 720
    command(runtime, "cancel", order_id=ORDER.id)

    result = command(runtime, UNDO)

    assert isinstance(result, Committed)
    assert confirmation(runtime).at_min == 720


def test_confirmation_is_scoped_to_its_day(runtime):
    other = Day(id="d2", date="2026-10-20")
    runtime.store.apply(other.id, DISPATCHER, "kernel.import", [Put(other), Put(ORDER)], CLOCK)

    command(runtime, order_id=ORDER.id, at_min=720)

    assert runtime.store.records(other.id).get(Confirmation, ORDER.id) is None


@pytest.mark.parametrize("with_plan_id", [False, True])
def test_conflicting_confirmation_is_saved_and_exposed_without_replanning(runtime, plan, with_plan_id):
    before = plan_view(runtime, plan)
    result = command(runtime, plan=plan if with_plan_id else None, order_id=ORDER.id, at_min=600)

    current = plan_view(runtime, plan)
    card = read.answer(runtime, DISPATCHER, "kernel.card", {"day_id": DAY.id, "order_id": ORDER.id})

    assert isinstance(result, Committed)
    assert current.plan.version == before.plan.version + 1
    assert current.plan.routes == before.plan.routes
    assert len(list(runtime.store.records(DAY.id).all(Plan))) == 1
    assert confirmation(runtime).at_min == 600
    assert any(item.message.key == "kernel.violation.order-window" for item in current.violations)
    assert any(item.message.key == "customer-confirmation.violated" for item in card.explanations)
    assert current.undo.action == "customer-confirmation.confirm"
    assert not commands.operations(runtime).states


def test_plan_undo_and_redo_accept_conflicting_confirmation_and_cancel(runtime, plan):
    command(runtime, plan=plan, order_id=ORDER.id, at_min=600)
    undone = command(runtime, UNDO, plan=plan)
    assert isinstance(undone, Committed)
    assert confirmation(runtime) is None
    assert not plan_view(runtime, plan).violations

    redone = command(runtime, REDO, plan=plan)
    assert isinstance(redone, Committed)
    assert confirmation(runtime).at_min == 600
    assert plan_view(runtime, plan).violations

    removed = command(runtime, "cancel", plan=plan, order_id=ORDER.id)
    assert isinstance(removed, Committed)
    assert not plan_view(runtime, plan).violations

    restored = command(runtime, UNDO, plan=plan)
    assert isinstance(restored, Committed)
    assert confirmation(runtime).at_min == 600
    assert plan_view(runtime, plan).violations

    command(runtime, REDO, plan=plan)
    assert confirmation(runtime) is None
    assert not plan_view(runtime, plan).violations


def test_day_only_cancel_rechecks_and_day_undo_restores_the_conflict(runtime, plan):
    command(runtime, order_id=ORDER.id, at_min=600)

    removed = command(runtime, "cancel", order_id=ORDER.id)

    assert isinstance(removed, Committed)
    assert not plan_view(runtime, plan).violations
    restored = command(runtime, UNDO)
    assert isinstance(restored, Committed)
    assert confirmation(runtime).at_min == 600
    assert plan_view(runtime, plan).violations


def test_day_undo_and_redo_restore_confirmation_on_an_unselected_candidate(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime))
    made = day.commit(runtime, request, day.compute(runtime, request))
    plan = stored_plan(runtime, made.id)
    command(runtime, plan=plan, order_id=ORDER.id, at_min=600)
    command(runtime, "cancel", plan=plan, order_id=ORDER.id)

    restored = command(runtime, UNDO)

    assert isinstance(restored, Committed)
    assert confirmation(runtime).at_min == 600
    assert plan_view(runtime, plan).violations
    assert stored_plan(runtime, plan.id).status == plan.status
    redone = command(runtime, REDO)
    assert isinstance(redone, Committed)
    assert confirmation(runtime) is None
    assert not plan_view(runtime, plan).violations


def test_day_undo_reverts_a_newer_tag_before_candidate_confirmation(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ENGINEERS, (ORDER,), engines=(ID, "manual-edit", "tags"))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime))
    made = day.commit(runtime, request, day.compute(runtime, request))
    plan = stored_plan(runtime, made.id)
    command(runtime, plan=plan, order_id=ORDER.id, at_min=600)
    tagged = commands.execute(
        runtime,
        CommandCall(
            name="tags.add", day_id=DAY.id, request_id="add-tag",
            args={"target_kind": "order", "target_id": ORDER.id, "tag": "Уточнить адрес"},
        ),
        DISPATCHER,
    )
    assert isinstance(tagged, Committed)

    undone_tag = command(runtime, UNDO)

    assert isinstance(undone_tag, Committed)
    assert not tuple(runtime.store.records(DAY.id).all(OrderTag))
    assert confirmation(runtime).at_min == 600
    undone_confirmation = command(runtime, UNDO)
    assert isinstance(undone_confirmation, Committed)
    assert confirmation(runtime) is None
    assert not plan_view(runtime, plan).violations


def test_confirmation_and_current_violation_survive_store_reload(runtime, plan, tmp_path):
    command(runtime, plan=plan, order_id=ORDER.id, at_min=600)
    registry = runtime.registry(runtime.deployer.plugins)
    runtime.store.close()
    reopened = replace(runtime, store=open_store(tmp_path / "store", registry.record_types()))

    assert confirmation(reopened) == Confirmation(ORDER.id, 600, DISPATCHER, CLOCK)
    assert plan_view(reopened, plan).violations


def test_ordinary_manual_edit_still_rejects_new_violations(runtime, plan):
    result = command(runtime, "manual-edit.move", plan=plan, order_id=ORDER.id, engineer_id="e2", position=0)

    assert isinstance(result, commands.Rejected)
    assert result.violations[0].message.key == "kernel.violation.order-window"
    assert stored_plan(runtime, plan.id).routes == plan.routes


def test_fact_opt_in_does_not_allow_simultaneously_changing_routes(tmp_path, monkeypatch):
    def change_routes(args, view):
        return [
            Put(Confirmation(ORDER.id, 600, view.actor, view.now)),
            Put(replace(view.plan, routes={"e2": (ORDER.id,)})),
        ]

    plugin = module("toy-fact-edit", lambda api: api.add("commands", change_routes, "change"))
    runtime = make_runtime(tmp_path, monkeypatch, ENGINEERS, (ORDER,), toys=(*TOYS, plugin), engines=(ID,))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params(runtime))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    view = view_of(runtime, plan=plan)
    changes = tuple(change_routes({}, view))

    rejected = commands._refused(view, "kernel", commands._versioned(changes, plan, view.records))

    assert isinstance(rejected, commands.Rejected)
    assert rejected.violations


@pytest.mark.parametrize("name", ["before_min", "after_min"])
@pytest.mark.parametrize("value", [-1, 1.5, True])
def test_settings_require_nonnegative_whole_minutes(name, value):
    with pytest.raises(ValidationError):
        Settings.model_validate({name: value})


@pytest.mark.parametrize("value", [-1, 1440, 1441, 1.5, True, "720", None])
def test_confirm_requires_a_valid_whole_minute_of_day(runtime, value):
    result = command(runtime, order_id=ORDER.id, at_min=value)

    assert isinstance(result, commands.Rejected)
    assert result.reasons[0].key == "customer-confirmation.args.confirm"
    assert confirmation(runtime) is None


@pytest.mark.parametrize(
    ("name", "args", "key"),
    [
        ("confirm", {}, "args.confirm"),
        ("confirm", {"order_id": "", "at_min": 720}, "args.confirm"),
        ("confirm", {"order_id": "missing", "at_min": 720}, "order.unknown"),
        ("confirm", {"order_id": "o1", "at_min": 720, "extra": True}, "args.confirm"),
        ("cancel", {}, "args.cancel"),
        ("cancel", {"order_id": "missing"}, "order.unknown"),
    ],
)
def test_invalid_command_arguments_are_localized(runtime, name, args, key):
    result = command(runtime, name, **args)

    assert isinstance(result, commands.Rejected)
    assert result.reasons[0].key == f"customer-confirmation.{key}"


def test_order_without_an_official_window_cannot_be_confirmed(runtime):
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(replace(ORDER, fields={}))], CLOCK)

    result = command(runtime, order_id=ORDER.id, at_min=720)

    assert isinstance(result, commands.Rejected)
    assert result.reasons[0].key == "customer-confirmation.window.missing"


def test_http_confirmation_surfaces_current_conflict_and_cancel_restores_window(runtime, plan):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))

    async def requests():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers={"X-Session": "s1"}
        ) as client:
            body = {
                "name": "customer-confirmation.confirm",
                "plan_id": plan.id,
                "expected_version": plan.version,
                "request_id": "http-confirm",
                "args": {"order_id": ORDER.id, "at_min": 600},
            }
            confirmed = await client.post("/api/commands", json=body)
            assert confirmed.status_code == 200, confirmed.text
            current = await client.post("/api/queries/kernel.plan", json={"day_id": DAY.id})
            assert current.status_code == 200, current.text
            assert current.json()["violations"][0]["message"]["key"] == "kernel.violation.order-window"
            card = await client.post("/api/queries/kernel.card", json={"day_id": DAY.id, "order_id": ORDER.id})
            assert card.status_code == 200, card.text
            assert any(
                item["message"]["key"] == "customer-confirmation.violated" for item in card.json()["explanations"]
            )
            refused = await client.post(
                "/api/commands",
                json={
                    **body,
                    "request_id": "http-outside",
                    "expected_version": confirmed.json()["version"],
                    "args": {"order_id": ORDER.id, "at_min": 901},
                },
            )
            assert refused.status_code == 422
            assert refused.json()["detail"]["reasons"][0]["key"] == "customer-confirmation.outside-window"
            cancelled = await client.post(
                "/api/commands",
                json={
                    **body,
                    "name": "customer-confirmation.cancel",
                    "request_id": "http-cancel",
                    "expected_version": confirmed.json()["version"],
                    "args": {"order_id": ORDER.id},
                },
            )
            assert cancelled.status_code == 200, cancelled.text
            restored = await client.post("/api/queries/kernel.plan", json={"day_id": DAY.id})
            assert restored.status_code == 200, restored.text
            assert restored.json()["violations"] == []
            assert restored.json()["orders"][0]["window"] == {"start": 600, "end": 900}

    asyncio.run(requests())
