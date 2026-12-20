from dataclasses import replace
from types import SimpleNamespace

import pytest

from planner.kernel.changes import Actor
from planner.plugins.execution_facts import Feedback, completion, my_reviews, reviews_of


@pytest.mark.parametrize("subject, expected", [("e1", ["o1"]), ("e2", ["o2"]), (None, [])])
def test_device_reviews_are_restricted_to_its_subject_and_day(subject, expected):
    own = Feedback("d1:o1", "e1", "crew:e1", "o1", 5, "Спасибо", "d1", "2026-10-20")
    other = replace(own, id="d1:o2", engineer_id="e2", order_id="o2")
    yesterday = replace(own, id="old:o3", order_id="o3", run="old")
    view = SimpleNamespace(
        actor=Actor("device", "phone", subject=subject),
        day=SimpleNamespace(day_id="d1"),
        all=lambda kind: (own, other, yesterday) if kind is Feedback else (),
        get=lambda kind, key: next((item for item in (own, other, yesterday) if item.id == key), None),
    )

    assert [review.order_id for review in my_reviews({}, view)] == expected
    assert reviews_of({"engineer_id": "foreign"}, view) == []
    foreign = "o2" if subject == "e1" else "o1"
    assert completion({"order_id": foreign}, view)["feedback"] is None
    if subject:
        assert reviews_of({"engineer_id": subject}, view) == my_reviews({}, view)
    view.actor = Actor("session", "dispatcher")
    assert my_reviews({}, view) == []
