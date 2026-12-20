from types import SimpleNamespace

import pytest
from planner.core import personnel
from planner.kernel.changes import UNDO, Actor, Put
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Event, StatusFact
from planner.kernel.runtime import day
from planner.kernel.runtime import commands
from planner.kernel.runtime.store import actual_routes
from planner.kernel.runtime.view import open_view
from planner.plugins.execution_facts import Feedback

from tests.plugins.recommendations.day import CLOCK, DAY, DISPATCHER, ENGINEERS, ask, make_runtime, run


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch)


def complete(runtime, order_id, at):
    return run(runtime, "execution-facts.complete", {"order_id": order_id}, at=at, with_plan=False)


def facts(runtime):
    return sorted(runtime.store.records(DAY.id).all(StatusFact), key=lambda fact: (fact.at_s, fact.status))


def test_a_finished_visit_is_confirmed_with_the_status_facts_of_its_schedule(runtime):
    committed = complete(runtime, "o1", 600)

    assert committed.version is None
    assert facts(runtime) == [
        StatusFact("e1", "o1", "departed", 540 * 60, "execution-facts"),
        StatusFact("e1", "o1", "arrived", 543 * 60, "execution-facts"),
        StatusFact("e1", "o1", "started", 543 * 60, "execution-facts"),
        StatusFact("e1", "o1", "finished", 573 * 60, "execution-facts"),
    ]


def test_a_second_confirmation_changes_nothing(runtime):
    complete(runtime, "o1", 600)
    entries = len(runtime.store.journal(DAY.id))

    complete(runtime, "o1", 610)

    assert len(runtime.store.journal(DAY.id)) == entries and len(facts(runtime)) == 4


def test_facts_from_the_field_are_kept_and_only_the_missing_stages_are_added(runtime):
    field = [
        Put(StatusFact("e1", "o1", "departed", 540 * 60, "field")),
        Put(StatusFact("e1", "o1", "arrived", 545 * 60, "field")),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", field, CLOCK)

    complete(runtime, "o1", 600)

    assert facts(runtime)[2:] == [
        StatusFact("e1", "o1", "started", 545 * 60, "execution-facts"),
        StatusFact("e1", "o1", "finished", 575 * 60, "execution-facts"),
    ]


def test_added_stages_never_come_before_a_fact_from_the_field(runtime):
    field = [
        Put(StatusFact("e1", "o1", "departed", 540 * 60, "field")),
        Put(StatusFact("e1", "o1", "arrived", 545 * 60 + 30, "field")),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", field, CLOCK)

    complete(runtime, "o1", 600)

    assert {fact.status: fact.at_s for fact in facts(runtime)} == {
        "departed": 540 * 60,
        "arrived": 545 * 60 + 30,
        "started": 545 * 60 + 30,
        "finished": 575 * 60,
    }


def test_a_late_departure_is_confirmed_with_the_planned_travel_and_work(runtime):
    departed = StatusFact("e1", "o1", "departed", 543 * 60 + 30, "field")
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", [Put(departed)], CLOCK)

    complete(runtime, "o1", 600)

    assert {fact.status: fact.at_s for fact in facts(runtime)} == {
        "departed": 543 * 60 + 30,
        "arrived": 546 * 60,
        "started": 546 * 60,
        "finished": 576 * 60,
    }


def test_a_late_engineer_is_confirmed_only_after_the_work_time_counted_from_the_arrival(runtime):
    field = [
        Put(StatusFact("e1", "o1", "departed", 560 * 60 + 10, "field")),
        Put(StatusFact("e1", "o1", "arrived", 580 * 60 + 30, "field")),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", field, CLOCK)

    early = complete(runtime, "o1", 581)
    complete(runtime, "o1", 611)
    visits = actual_routes(runtime.store.records(DAY.id), 24 * 3600)["e1"].visits

    assert early.reasons == (message("execution-facts", "not-finished", finish=610),)
    assert [(visit.order_id, visit.arrive, visit.start, visit.finish) for visit in visits] == [("o1", 580, 580, 610)]


def test_a_second_attempt_after_an_interruption_gets_all_its_own_stages(runtime):
    first = [("departed", 540), ("arrived", 543), ("interrupted", 545), ("departed", 550)]
    field = [Put(StatusFact("e1", "o1", status, minute * 60, "field")) for status, minute in first]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", field, CLOCK)

    complete(runtime, "o1", 600)

    assert [(fact.status, fact.at_s // 60) for fact in facts(runtime) if fact.source == "execution-facts"] == [
        ("arrived", 553),
        ("started", 553),
        ("finished", 583),
    ]


@pytest.mark.parametrize(
    ("order_id", "at", "reason"),
    [
        ("o1", 560, message("execution-facts", "not-finished", finish=573)),
        ("o2", 560, message("execution-facts", "not-started")),
        ("o4", 700, message("execution-facts", "not-assigned")),
        ("o44", 700, message("execution-facts", "not-assigned")),
    ],
)
def test_work_that_has_not_finished_by_the_minute_or_is_not_assigned_cannot_be_confirmed(runtime, order_id, at, reason):
    assert complete(runtime, order_id, at).reasons == (reason,)
    assert facts(runtime) == []


def test_a_cancelled_order_cannot_be_confirmed(runtime):
    cancel = Event("cancel-o1", 550, "order-cancelled", {"order_id": "o1"})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.event", [Put(cancel)], CLOCK)

    assert complete(runtime, "o1", 600).reasons == (message("execution-facts", "cancelled"),)


def feedback(runtime, stars=4, comment="Всё быстро", order_id="o1"):
    args = {"order_id": order_id, "stars": stars, "comment": comment}
    return run(runtime, "execution-facts.feedback", args, at=600, with_plan=False)


def test_a_review_is_kept_for_the_engineer_who_did_the_work_with_the_day_run(runtime):
    complete(runtime, "o1", 600)
    feedback(runtime, stars=3)

    feedback(runtime, stars=5)

    assert runtime.store.records(DAY.id).all(Feedback) == (
        Feedback("d1:o1", "e1", "vostok:e1", "o1", 5, "Всё быстро", "d1", "2026-10-19T10:00:00+03:00"),
    )
    assert ask(runtime, "execution-facts.completion", {"order_id": "o1", "at": 600}) == {
        "completion": {
            "engineer_id": "e1",
            "order_id": "o1",
            "status": "finished",
            "at_s": 573 * 60,
            "source": "execution-facts",
        },
        "feedback": {
            "id": "d1:o1",
            "engineer_id": "e1",
            "person": "vostok:e1",
            "order_id": "o1",
            "stars": 5,
            "comment": "Всё быстро",
            "run": "d1",
            "at": "2026-10-19T10:00:00+03:00",
        },
    }


def test_a_review_can_be_withdrawn_without_removing_completion(runtime):
    complete(runtime, "o1", 600)
    feedback(runtime, stars=2)

    run(runtime, "execution-facts.withdraw", {"order_id": "o1"}, at=600, with_plan=False)

    result = ask(runtime, "execution-facts.completion", {"order_id": "o1", "at": 600})
    assert result["completion"] is not None
    assert result["feedback"] is None
    assert all(review["order_id"] != "o1" for review in reviews(runtime, "e1"))


@pytest.mark.parametrize(
    ("stars", "comment", "reason"),
    [
        (0, "", message("execution-facts", "stars")),
        (6, "", message("execution-facts", "stars")),
        ("5", "", message("execution-facts", "stars")),
        (True, "", message("execution-facts", "stars")),
        (5, "я" * 1001, message("execution-facts", "comment", max=1000)),
    ],
)
def test_a_review_needs_stars_from_one_to_five_and_a_short_comment(runtime, stars, comment, reason):
    complete(runtime, "o1", 600)

    assert feedback(runtime, stars, comment).reasons == (reason,)


@pytest.mark.parametrize("comment", [5, ["Всё быстро"], False, 0])
def test_a_review_comment_must_be_text(runtime, comment):
    complete(runtime, "o1", 600)

    assert feedback(runtime, comment=comment).reasons == (message("execution-facts", "comment-text"),)


def test_a_review_without_a_comment_is_kept_with_an_empty_one(runtime):
    complete(runtime, "o1", 600)

    feedback(runtime, comment=None)

    assert [review.comment for review in runtime.store.records(DAY.id).all(Feedback)] == [""]


def test_only_confirmed_work_can_be_reviewed(runtime):
    assert feedback(runtime).reasons == (message("execution-facts", "not-completed"),)
    assert ask(runtime, "execution-facts.completion", {"order_id": "o1"}) == {"completion": None, "feedback": None}


def test_a_future_finish_is_visible_only_when_the_day_clock_reaches_it(runtime):
    finish = StatusFact("e1", "o1", "finished", 1080 * 60 + 1, "field")
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", [Put(finish)], CLOCK)

    before = ask(runtime, "execution-facts.completion", {"order_id": "o1", "at": 1080})
    after = ask(runtime, "execution-facts.completion", {"order_id": "o1", "at": 1081})

    assert before == {"completion": None, "feedback": None}
    assert after["completion"]["at_s"] == finish.at_s


@pytest.mark.parametrize("action", ["complete", "feedback"])
def test_a_future_finish_does_not_confirm_work_or_allow_a_review(runtime, action):
    finish = StatusFact("e1", "o1", "finished", 1080 * 60, "field")
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", [Put(finish)], CLOCK)

    if action == "complete":
        assert complete(runtime, "o1", 560).reasons == (message("execution-facts", "not-finished", finish=573),)
    else:
        assert feedback(runtime).reasons == (message("execution-facts", "not-completed"),)
    assert runtime.store.records(DAY.id).all(Feedback) == ()


@pytest.mark.parametrize("status", ["departed", "arrived", "started", "interrupted"])
def test_confirmation_ignores_future_stages_of_the_attempt(runtime, status):
    field = [
        Put(StatusFact("e1", "o1", "departed", 540 * 60, "field")),
        Put(StatusFact("e1", "o1", "arrived", 545 * 60, "field")),
        Put(StatusFact("e1", "o1", status, 1080 * 60, "field")),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", field, CLOCK)

    complete(runtime, "o1", 600)

    assert [(fact.status, fact.at_s) for fact in facts(runtime) if fact.source == "execution-facts"] == [
        ("started", 545 * 60),
        ("finished", 575 * 60),
    ]


def test_a_confirmation_someone_else_has_reviewed_is_not_undone(runtime):
    complete(runtime, "o1", 600)
    args = {"order_id": "o1", "stars": 1, "comment": "Опоздал"}
    run(runtime, "execution-facts.feedback", args, at=600, with_plan=False, actor=Actor(kind="session", id="s2"))

    undone = run(runtime, UNDO, {}, with_plan=False)

    assert undone.reasons == (message("kernel", "undo.changed"),)
    assert ask(runtime, "execution-facts.completion", {"order_id": "o1", "at": 600})["completion"] is not None


def reviews(runtime, engineer_id, day_id=DAY.id):
    chosen = day.params_for(runtime, ())
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, day_id, 0), chosen)
    return view.query("reviews", "of", {"engineer_id": engineer_id})


@pytest.mark.parametrize("subject, expected", [("e1", ["o1"]), ("e2", ["o3"]), (None, [])])
def test_device_reads_only_its_own_reviews_in_the_requested_day(runtime, subject, expected):
    complete(runtime, "o1", 600)
    feedback(runtime, stars=5)
    complete(runtime, "o3", 600)
    feedback(runtime, stars=2, order_id="o3")
    previous = Feedback("old:o2", "e1", "vostok:e1", "o2", 1, "Вчера", "old", CLOCK)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(previous)], CLOCK)
    actor = Actor(kind="device", id="phone", subject=subject)

    result = commands.ask(runtime, "execution-facts.mine", {"day_id": DAY.id}, actor)

    assert [review["order_id"] for review in result] == expected
    assert commands.ask(runtime, "execution-facts.of", {"day_id": DAY.id, "engineer_id": "other"}, actor) == []
    foreign = "o3" if subject == "e1" else "o1"
    assert commands.ask(runtime, "execution-facts.completion", {"day_id": DAY.id, "order_id": foreign}, actor)["feedback"] is None
    assert ask(runtime, "execution-facts.mine", {}) == []


@pytest.mark.parametrize("engineer_id", ["E01", "E07", "A-X1", "R-E01-X001", "R-E01-G002", "R-E01-L004"])
@pytest.mark.parametrize("workforce", ["vostok", "yugocentr", "toy", None])
def test_the_synthetic_history_is_the_one_of_the_first_stage(runtime, engineer_id, workforce):
    fields = {"workforce_id": workforce} if workforce else {}
    engineer = Engineer(id=engineer_id, name="Инженер", mode="car", fields=fields)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(engineer)], CLOCK)
    stage1 = SimpleNamespace(id=engineer_id, workforce_id=workforce or "", reserve=engineer_id.startswith("R-"))

    assert [review["stars"] for review in reviews(runtime, engineer_id)] == personnel.seed_reviews(stage1)


def test_reviews_of_a_person_come_after_the_history_in_every_run_of_any_day(runtime):
    complete(runtime, "o1", 600)
    feedback(runtime, stars=2, comment="Опоздал")
    later = Day(id="d2", date="2026-10-20")
    runtime.store.apply(later.id, DISPATCHER, "kernel.import", [Put(later), Put(ENGINEERS[0])], CLOCK)
    review = {"stars": 2, "comment": "Опоздал", "order_id": "o1", "run": "d1", "at": "2026-10-19T10:00:00+03:00", "past": None}

    today, tomorrow = reviews(runtime, "e1"), reviews(runtime, "e1", later.id)

    assert today[-1] == review and tomorrow[-1] == review
    assert [item["stars"] for item in tomorrow] == [item["stars"] for item in today]
    assert len(today) == len(personnel.seed_reviews(SimpleNamespace(id="e1", workforce_id="vostok", reserve=False))) + 1
    assert reviews(runtime, "e2")[-1]["order_id"] is None


def test_feedback_uses_the_day_date_and_clock_instead_of_the_wall_clock(runtime):
    today = Day(id=DAY.id, date="2026-08-17", fields={"clock_s": 14 * 3600 + 35 * 60 + 27})
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(today)], CLOCK)
    complete(runtime, "o1", 600)

    feedback(runtime)

    review = runtime.store.records(DAY.id).all(Feedback)[0]
    assert review.at == "2026-08-17T14:35:27+03:00"
    assert runtime.clock() == CLOCK
