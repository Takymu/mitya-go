import os

import pytest

from planner.kernel.vocabulary import Supports
from planner.plugins.engine_external import ProcessEngine
from planner.plugins.engine_external import MANIFEST
from tests.plugins.engine_external import fake_vrp
from tests.plugins.engine_external.test_engine import load, toy, view

BINARY = os.environ.get("PLANNER_VRP_BIN", "")


@pytest.mark.slow
@pytest.mark.skipif(not os.path.isfile(BINARY), reason="решатель vrp не собран: путь к нему в PLANNER_VRP_BIN")
def test_the_real_solver_places_every_order_of_a_small_instance():
    solution = ProcessEngine().solve(toy(orders=6), lambda _: None, view(BINARY, threads=2, time_cap_s=2))

    assert sorted(order for orders in solution.routes.values() for order in orders) == [f"o{n}" for n in range(1, 7)]


@pytest.mark.slow
@pytest.mark.skipif(not os.path.isfile(BINARY), reason="решатель vrp не собран: путь к нему в PLANNER_VRP_BIN")
def test_the_kernel_takes_the_features_and_limits_the_real_solver_reports(tmp_path):
    supports = load(tmp_path, command=BINARY).supports["engine-external"]

    assert supports.features == MANIFEST.supports.features
    assert supports == Supports.model_validate(fake_vrp.SUPPORTS)
