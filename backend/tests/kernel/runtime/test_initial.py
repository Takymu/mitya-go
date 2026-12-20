from planner.kernel.runtime.assembly import Terms, merge
from planner.kernel.settings import KernelSettings
from planner.kernel.terms import Allowed
from tests.kernel.runtime.test_assembly import two_by_two


def test_the_starting_solution_leaves_out_the_visits_and_routes_that_allowed_terms_forbid():
    fleet = Terms(
        plugin_id="fleet-size", constraints=(Allowed("o1", frozenset({"e2"})), Allowed("o2", frozenset({"e2"})))
    )

    result = merge(two_by_two(), (fleet,), {"e1": ("o1",), "e2": ("o2", "o1")}, KernelSettings())

    assert [spec.allowed for spec in result.instance.orders] == [("e2",), ("e2",)]
    assert result.instance.initial == {"e2": ("o2", "o1")}


def test_the_starting_solution_keeps_the_allowed_visits_of_a_partly_forbidden_route():
    fleet = Terms(plugin_id="fleet-size", constraints=(Allowed("o1", frozenset({"e2"})),))

    result = merge(two_by_two(), (fleet,), {"e1": ("o1", "o2")}, KernelSettings())

    assert result.instance.initial == {"e1": ("o2",)}
