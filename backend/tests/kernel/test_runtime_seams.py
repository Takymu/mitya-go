import importlib
import pkgutil

import pytest

import planner.kernel.runtime
from planner.kernel.api import View
from planner.kernel.changes import Actor
from planner.kernel.records import DayState, Order
from planner.kernel.settings import KernelSettings
from tests.kernel.fakes import FakeView

SEAMS = {"loader", "store", "assembly", "validator", "view", "day", "commands", "http"}


def test_fake_view_serves_the_view_protocol():
    order = Order(id="o1", point=None)
    view = FakeView(records=(order,), services={"duration": lambda given: 30})
    data = {name for name, member in vars(View).items() if isinstance(member, property)}
    services = {name for name, member in vars(View).items() if callable(member) and not name.startswith("_")}

    assert data == {
        "actor", "day", "plan", "events", "replanning", "settings", "kernel", "supports", "now", "base_url", "cancel"
    }
    assert view.base_url == ""
    assert all(callable(getattr(view, name)) for name in services)
    assert isinstance(view.actor, Actor) and isinstance(view.day, DayState) and isinstance(view.kernel, KernelSettings)
    assert not view.cancel.is_set()
    assert view.get(Order, "o1") == order and view.all(Order) == (order,)
    assert view.duration(order) == 30
    with pytest.raises(NotImplementedError, match="travel"):
        view.travel("car", ())


def test_every_runtime_module_imports():
    names = {module.name for module in pkgutil.iter_modules(planner.kernel.runtime.__path__)}

    assert names >= SEAMS
    for name in sorted(names):
        assert importlib.import_module(f"planner.kernel.runtime.{name}").__doc__
