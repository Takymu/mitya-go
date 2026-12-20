import json
import threading

from planner.kernel.api import Outcome
from planner.kernel.runtime import commands

from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_compute_operation import serve
from tests.kernel.runtime.test_compute_variants import plans_of, started, states

runtime = end_to_end.runtime


def test_variant_cancel_between_calculation_and_completion_cannot_commit(runtime, monkeypatch):
    before_done, finish_done = threading.Event(), threading.Event()
    observe = commands._ComputeProgress.observe
    finished_rows = []

    def paused(progress, request, outcome):
        if isinstance(outcome, Outcome) and request.params.settings["kernel"]["seed"] == 1:
            before_done.set()
            assert finish_done.wait(5)
        accepted = observe(progress, request, outcome)
        if outcome is not None:
            finished_rows.append(progress.variants[progress.index - 1]["state"])
        return accepted

    monkeypatch.setattr(commands._ComputeProgress, "observe", paused)
    client = serve(runtime)
    operation = started(client, {"variants": [
        {"name": "Первый", "settings": {"kernel": {"seed": 1}}},
        {"name": "Второй", "settings": {"kernel": {"seed": 2}}},
    ]})
    try:
        assert before_done.wait(5)
        cancelled = client.post(f"/api/operations/{operation['id']}/cancel?variant_index=1").json()
        assert json.loads(cancelled["result"])["variants"][0]["state"] == "cancelled"
    finally:
        finish_done.set()
    final = states(client, operation)[-1]
    _, plans = plans_of(runtime, final)
    assert final["state"] == "done"
    assert [(plan.name, plan.seed) for plan in plans] == [("Второй", 2)]
    assert finished_rows == ["cancelled", "done"]
