import pytest

from planner.kernel import CONTRACT_VERSION
from planner.kernel.api import COLLECT, FILE_NAME, FIRST, HOOKS, POINTS, SELECT, SUM, UPLOAD_NAME
from planner.kernel.vocabulary import FEATURES, VOCABULARY_VERSION


def test_contract_1_1_keeps_the_1_0_points():
    rules = {name: (point.rule, point.keyed) for name, point in POINTS.items()}

    assert CONTRACT_VERSION == "1.1"
    assert rules == {
        "start-point": (FIRST, False),
        "travel-time": (FIRST, True),
        "duration": (FIRST, False),
        "initial": (FIRST, False),
        "actor": (FIRST, False),
        "engine": (SELECT, False),
        "strategy": (FIRST, False),
        "objective": (SUM, False),
        "arrival": (SUM, True),
        "constraints": (COLLECT, False),
        "checks": (COLLECT, False),
        "explanations": (COLLECT, False),
        "recommendations": (COLLECT, False),
        "metrics": (COLLECT, False),
        "commands": (COLLECT, True),
        "operations": (COLLECT, True),
        "queries": (COLLECT, True),
        "intake": (COLLECT, True),
        "importers": (COLLECT, True),
        "exporters": (COLLECT, True),
        "field-sources": (COLLECT, True),
        "records": (COLLECT, False),
    }


def test_contract_1_0_hooks_are_frozen():
    steps = ("import", "event", "assemble", "solve", "validate", "commit", "select", "command")

    assert HOOKS == {f"before:{step}" for step in steps} | {"after:import", "after:event", "after:command"}


def test_vocabulary_1_features_are_frozen():
    assert VOCABULARY_VERSION == 1
    assert FEATURES == {
        "order-window", "route-window", "allowed", "extra-service", "forbidden-pairs", "capacity", "range",
        "sync-visit", "drop-price", "pair-price", "leg-price", "leg-price-by-mode", "distance-price", "fixed-price",
        "minute-price", "soft-start-lower", "soft-start-upper", "soft-route-end", "break", "load-spread",
        "zone-return", "first-visit", "initial-solution",
    }


@pytest.mark.parametrize("name", ["../../../etc/passwd", "..", ".", ".env", "dir/orders.xlsx", "a\\b.csv", ""])
def test_upload_name_outside_the_safe_set_is_rejected(name):
    assert FILE_NAME.fullmatch(name) is None


@pytest.mark.parametrize("name", ["orders.xlsx", "dop_dni-2026.10.19.csv", "demo"])
def test_plain_upload_name_is_accepted(name):
    assert FILE_NAME.fullmatch(name)


@pytest.mark.parametrize("name", ["Восток Синтетические данные.csv", "orders (2).xlsx", "dop_dni-2026.10.19.csv"])
def test_organiser_upload_names_are_accepted(name):
    assert UPLOAD_NAME.fullmatch(name)


@pytest.mark.parametrize("name", ["../../../etc/passwd", "..", ".", ".env", "dir/orders.xlsx", "a\\b.csv", "", "_x"])
def test_upload_name_with_a_path_or_hidden_start_is_rejected(name):
    assert UPLOAD_NAME.fullmatch(name) is None
