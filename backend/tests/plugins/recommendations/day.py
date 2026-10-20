"""Маленький день на настоящем исполнении базы: слой деплойера из файла, игрушки теста базы и игрушка окон клиента."""

import json
import sys
from functools import cache

from planner.kernel.changes import Actor, CommandCall, Put
from planner.kernel.records import Day, Engineer, Order, Plan, Point
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.terms import OrderWindow

from tests.kernel.runtime.test_end_to_end import TOYS, module

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
DAY = Day(id="d1", date="2026-10-19")
WINDOW = {"window_start": {"type": "integer"}, "window_end": {"type": "integer"}}
PLUGINS = (
    "toy-start",
    "toy-travel",
    "toy-duration",
    "toy-coverage",
    "toy-engine",
    "toy-windows",
    "recommendations",
    "execution-facts",
)
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"workforce_id": "vostok"}),
    Engineer(id="e2", name="Петров", mode="car", fields={"workforce_id": "vostok"}),
)
LATE = {"window_start": 480, "window_end": 500}
ORDERS = (
    Order(id="o1", point=Point(55.76, 37.60)),
    Order(id="o2", point=Point(55.77, 37.60)),
    Order(id="o3", point=Point(55.78, 37.60)),
    Order(id="o4", point=Point(55.79, 37.60), fields=LATE),
)
ROUTES = {"e1": ("o1", "o2"), "e2": ("o3",)}


def windows(view, nodes):
    """Окно клиента из полей заявки."""
    for order_id in nodes.order_node:
        fields = view.get(Order, order_id).fields
        if "window_start" in fields:
            yield OrderWindow(order_id, fields["window_start"], fields["window_end"])


WINDOWS = module(
    "toy-windows", lambda api: api.add("constraints", windows), uses=("order-window",), fields={"order": WINDOW}
)


def make_runtime(tmp_path, monkeypatch, orders=ORDERS, settings=None, engineers=ENGINEERS, toys=(), clock=CLOCK):
    """Runtime со слоем деплойера из файла и игрушками toys; день, инженеры, заявки и выбранный план ROUTES."""
    for plugin in (*TOYS, WINDOWS, *toys):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    plugins = (*PLUGINS, *(toy.MANIFEST.id for toy in toys))
    config = tmp_path / "deployer.json"
    config.write_text(json.dumps({"plugins": plugins, "settings": settings or {}}), encoding="utf-8")
    deployer = loader.deployer_layer(config)
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    runtime = Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: clock)
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, engineers), *map(Put, orders)], CLOCK)
    params = day.params_for(runtime, ())
    plan = Plan(id="p1", day_id=DAY.id, version=1, routes=ROUTES, params=params, basis=1, status="selected")
    store.apply(DAY.id, DISPATCHER, "kernel.select", [Put(plan)], CLOCK)
    return runtime


def plan(runtime):
    """Выбранный план дня в его последней версии."""
    return runtime.store.records(DAY.id).get(Plan, "p1")


def view_at(runtime, minute):
    """Вид базы с выбранным планом в минуту дня."""
    chosen = plan(runtime)
    return open_view(
        runtime, DISPATCHER, day.state_at(runtime, DAY.id, minute * 60, plan_id="p1"), chosen.params, chosen
    )


def collected(runtime, point, minute=480):
    """Ответы точки оценки (recommendations или explanations) по выбранному плану, как их собирает карточка."""
    view = view_at(runtime, minute)
    evaluation = view.evaluate(plan(runtime).routes)
    answers = loader.collect(
        view.registry, point, view.scoped, lambda reader, scoped: tuple(reader(evaluation, scoped))
    )
    return [line for _, lines in answers for line in lines]


def run(runtime, name, args, at=None, with_plan=True, plan_id="p1", actor=DISPATCHER):
    """Команда через базу от лица actor: с планом plan_id и его версией или только с днём."""
    request = f"{name}:{len(runtime.store.journal(DAY.id))}"
    if with_plan:
        current = runtime.store.records(DAY.id).get(Plan, plan_id)
        call = CommandCall(
            name=name, args=args, plan_id=current.id, expected_version=current.version, at=at, request_id=request
        )
    else:
        call = CommandCall(name=name, args=args, day_id=DAY.id, at=at, request_id=request)
    return commands.execute(runtime, call, actor)


def ask(runtime, name, args):
    """Запрос через базу по выбранному плану дня."""
    return commands.ask(runtime, name, {"day_id": DAY.id, **args}, DISPATCHER)
