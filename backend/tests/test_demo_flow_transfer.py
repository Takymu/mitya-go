import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest


TOOL = Path(__file__).parents[2] / "tools" / "demo_flow.py"
spec = importlib.util.spec_from_file_location("demo_flow", TOOL)
demo_flow = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"browser": SimpleNamespace(Browser=object)}):
    spec.loader.exec_module(demo_flow)


class ReachedSchedule(Exception):
    pass


class Browser:
    def __init__(self):
        self.transfer_open = False
        self.candidate_waits = 0

    def click(self, selector):
        assert ".job-transfer-trigger" in selector
        self.transfer_open = True
        return True

    def wait_for(self, expression, timeout_s):
        if ".cand-list" in expression:
            self.candidate_waits += 1
            return self.transfer_open
        return True

    def eval(self, expression):
        if "slice(-12)" in expression or "getAttribute('aria-label').slice(15)" in expression:
            return ["o1"]
        if ".cand.ok .cand-name" in expression:
            return "Инженер" if self.transfer_open else None
        if "Object.fromEntries" in expression:
            return {}
        return False


class Flow(demo_flow.DemoFlow):
    def open_order(self, order_id=None):
        self.browser.transfer_open = False
        self.order = order_id or "o1"

    def tab(self, name):
        pass

    def workspace(self, name):
        pass

    def disclosures(self):
        pass

    def wait(self, expression, message, timeout=30):
        if ".cand-list" in expression:
            self.browser.candidate_waits += 1
            assert self.browser.transfer_open, message

    def has(self, selector):
        return selector == ".checks"

    def schedule(self):
        raise ReachedSchedule


@pytest.mark.parametrize("frame", ["explanation", "manual", "controlled_rating"])
def test_candidate_frames_open_transfer_before_waiting(frame):
    browser = Browser()
    flow = Flow(browser)

    if frame == "manual":
        with pytest.raises(ReachedSchedule):
            flow.manual()
    elif frame == "controlled_rating":
        with pytest.raises(demo_flow.Skipped):
            flow.controlled_rating()
    else:
        flow.explanation()

    assert browser.transfer_open
    assert browser.candidate_waits == 1
