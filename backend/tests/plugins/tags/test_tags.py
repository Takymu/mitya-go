from functools import cache
from uuid import uuid4

import pytest
from planner.kernel.changes import UNDO, Actor, CommandCall, Committed, Put
from planner.kernel.records import Day, Engineer, Order, Point
from planner.kernel.runtime import commands, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.plugins.tags import EngineerTag, OrderTag

CLOCK = "2026-10-19T08:00:00+03:00"
DISPATCHER = Actor(kind="session", id="s1")
COLLEAGUE = Actor(kind="session", id="s2")
DAY = Day(id="d1", date="2026-10-19")
NEXT = Day(id="d2", date="2026-10-20")
OTHER = Day(id="d3", date="2026-10-21")
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"workforce_id": "vostok"}),
    Engineer(id="e2", name="Петров", mode="car", fields={"workforce_id": "vostok"}),
)
ORDERS = (
    Order(id="o1", point=Point(55.76, 37.60)),
    Order(id="o2", point=Point(55.77, 37.60)),
)


@pytest.fixture
def runtime(tmp_path):
    deployer = Layer(name="deployer", plugins=("tags",))
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(("tags",)).record_types())
    opened = Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)
    seed(opened, DAY, ENGINEERS, ORDERS)
    return opened


def seed(runtime, day, engineers, orders):
    changes = [Put(day), *map(Put, engineers), *map(Put, orders)]
    runtime.store.apply(day.id, DISPATCHER, "kernel.import", changes, CLOCK)


def run(runtime, name, args, day_id=DAY.id, actor=DISPATCHER):
    call = CommandCall(name=f"tags.{name}", args=args, day_id=day_id, request_id=uuid4().hex)
    return commands.execute(runtime, call, actor)


def undo(runtime, day_id=DAY.id, actor=DISPATCHER):
    call = CommandCall(name=UNDO, day_id=day_id, request_id=uuid4().hex)
    return commands.execute(runtime, call, actor)


def ask(runtime, day_id=DAY.id):
    return commands.ask(runtime, "tags.list", {"day_id": day_id}, DISPATCHER)


def order_args(target_id="o1", tag="VIP"):
    return {"target_kind": "order", "target_id": target_id, "tag": tag}


def engineer_args(target_id="e1", tag="новичок"):
    return {"target_kind": "engineer", "target_id": target_id, "tag": tag}


def records(runtime, kind, day_id=DAY.id):
    return runtime.store.records(day_id).all(kind)


def keys(answer):
    return [reason.key for reason in answer.reasons]


def test_a_tag_is_added_to_an_order_of_the_day(runtime):
    committed = run(runtime, "add", order_args())

    assert isinstance(committed, Committed)
    [tag] = records(runtime, OrderTag)
    assert (tag.target_kind, tag.target_id, tag.tag) == ("order", "o1", "VIP")


def test_a_tag_is_removed_from_an_order(runtime):
    run(runtime, "add", order_args())

    committed = run(runtime, "remove", order_args())

    assert isinstance(committed, Committed) and records(runtime, OrderTag) == ()


def test_a_duplicate_tag_keeps_the_first_spelling_and_changes_nothing(runtime):
    run(runtime, "add", order_args(tag="VIP"))
    entries = len(runtime.store.journal(DAY.id))

    committed = run(runtime, "add", order_args(tag="vip"))

    assert isinstance(committed, Committed)
    assert len(runtime.store.journal(DAY.id)) == entries
    assert [tag.tag for tag in records(runtime, OrderTag)] == ["VIP"]


def test_a_removal_ignores_the_case_of_the_tag(runtime):
    run(runtime, "add", order_args(tag="VIP"))

    run(runtime, "remove", order_args(tag="vip"))

    assert records(runtime, OrderTag) == ()


def test_a_missing_tag_is_not_an_error_to_remove(runtime):
    committed = run(runtime, "remove", order_args(tag="VIP"))

    assert isinstance(committed, Committed) and records(runtime, OrderTag) == ()


def test_a_target_holds_at_most_twenty_tags(runtime):
    for index in range(20):
        assert isinstance(run(runtime, "add", order_args(tag=f"метка {index}")), Committed)

    refused = run(runtime, "add", order_args(tag="двадцать первая"))

    assert keys(refused) == ["tags.limit"]
    assert len(records(runtime, OrderTag)) == 20


@pytest.mark.parametrize(
    ("args", "key"),
    [
        (order_args(tag="   "), "tags.tag.empty"),
        (order_args(tag="x" * 41), "tags.tag.long"),
        (order_args(tag="a\tb"), "tags.tag.control"),
        (order_args(tag="a\u200bb"), "tags.tag.control"),
        (order_args(tag="a\u202eb"), "tags.tag.control"),
        (order_args(tag="a\ufeffb"), "tags.tag.control"),
        (order_args(tag="a\u00adb"), "tags.tag.control"),
        (order_args(tag="a\u2028b"), "tags.tag.control"),
        (order_args(tag="a\u2029b"), "tags.tag.control"),
        (order_args(tag="a\U000e0041b"), "tags.tag.control"),
        (order_args(tag="a\ud800b"), "tags.tag.control"),
        (order_args(tag="a\ue000b"), "tags.tag.control"),
        (order_args(tag="a\u0378b"), "tags.tag.control"),
        (order_args(target_id="o404"), "tags.order.unknown"),
        (engineer_args(target_id="e404"), "tags.engineer.unknown"),
        ({"target_kind": "vehicle", "target_id": "v1", "tag": "VIP"}, "tags.args"),
        ({"target_kind": "order", "target_id": "o1", "tag": 7}, "tags.args"),
        ({"target_kind": "order", "target_id": "o1"}, "tags.args"),
    ],
)
def test_bad_input_is_refused_with_a_plugin_reason(runtime, args, key):
    assert keys(run(runtime, "add", args)) == [key]


def test_ctrl_z_reverts_an_added_tag(runtime):
    run(runtime, "add", order_args())
    assert records(runtime, OrderTag)

    committed = undo(runtime)

    assert isinstance(committed, Committed) and records(runtime, OrderTag) == ()


def test_ctrl_z_reverts_a_removed_tag(runtime):
    run(runtime, "add", order_args())
    run(runtime, "remove", order_args())

    undo(runtime)

    assert [tag.tag for tag in records(runtime, OrderTag)] == ["VIP"]


def test_engineer_tags_survive_into_another_day_of_the_same_workforce(runtime):
    run(runtime, "add", engineer_args())
    seed(runtime, NEXT, ENGINEERS, ORDERS)

    listed = ask(runtime, NEXT.id)

    assert [(item["tag"], item["targets"]) for item in listed] == [
        ("новичок", [{"target_kind": "engineer", "target_id": "e1"}])
    ]


def test_engineer_tags_do_not_follow_a_short_code_into_another_workforce(runtime):
    run(runtime, "add", engineer_args())
    other = (Engineer(id="e1", name="Иванов", mode="car", fields={"workforce_id": "yugocentr"}),)
    seed(runtime, OTHER, other, ORDERS)

    assert ask(runtime, OTHER.id) == []


def test_order_tags_stay_in_the_day_where_they_were_added(runtime):
    run(runtime, "add", order_args())
    seed(runtime, NEXT, ENGINEERS, ORDERS)

    assert ask(runtime, NEXT.id) == []
    assert ask(runtime, DAY.id)[0]["targets"] == [{"target_kind": "order", "target_id": "o1"}]


def test_the_query_counts_targets_of_every_tag_of_the_day(runtime):
    run(runtime, "add", order_args(target_id="o1", tag="VIP"))
    run(runtime, "add", order_args(target_id="o2", tag="vip"))
    run(runtime, "add", engineer_args(target_id="e1", tag="VIP"))
    run(runtime, "add", engineer_args(target_id="e2", tag="новичок"))

    listed = ask(runtime)

    assert [(item["tag"], item["count"], item["orders"], item["engineers"]) for item in listed] == [
        ("VIP", 3, 2, 1),
        ("новичок", 1, 0, 1),
    ]
    assert listed[0]["targets"] == [
        {"target_kind": "order", "target_id": "o1"},
        {"target_kind": "order", "target_id": "o2"},
        {"target_kind": "engineer", "target_id": "e1"},
    ]


def test_two_encodings_of_one_letter_are_one_tag(runtime):
    run(runtime, "add", order_args(tag="caf\u00e9"))

    run(runtime, "add", order_args(tag="cafe\u0301"))

    assert [tag.tag for tag in records(runtime, OrderTag)] == ["caf\u00e9"]


def test_ctrl_z_does_not_restore_a_tag_next_to_its_case_variant(runtime):
    run(runtime, "add", order_args(tag="VIP"))
    run(runtime, "remove", order_args(tag="VIP"))
    run(runtime, "add", order_args(tag="vip"), actor=COLLEAGUE)

    refused = undo(runtime)

    assert keys(refused) == ["kernel.undo.changed"]
    assert [tag.tag for tag in records(runtime, OrderTag)] == ["vip"]


def test_a_tag_is_removed_from_an_engineer(runtime):
    run(runtime, "add", engineer_args())

    committed = run(runtime, "remove", engineer_args(tag="НОВИЧОК"))

    assert isinstance(committed, Committed) and records(runtime, EngineerTag) == ()


def test_ctrl_z_reverts_an_engineer_tag(runtime):
    run(runtime, "add", engineer_args())

    committed = undo(runtime)

    assert isinstance(committed, Committed) and records(runtime, EngineerTag) == ()


def test_ctrl_z_is_refused_after_another_day_changed_the_engineer_tag(runtime):
    run(runtime, "add", engineer_args())
    seed(runtime, NEXT, ENGINEERS, ORDERS)
    run(runtime, "remove", engineer_args(), day_id=NEXT.id, actor=COLLEAGUE)

    refused = undo(runtime)

    assert keys(refused) == ["kernel.undo.changed"]
    assert records(runtime, EngineerTag) == ()
