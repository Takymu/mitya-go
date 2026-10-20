import copy
import importlib.util
import json
from pathlib import Path

import pytest

TOOL = Path(__file__).parents[2] / "tools" / "audit_plan.py"
spec = importlib.util.spec_from_file_location("audit_plan", TOOL)
audit_plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit_plan)

CLEAN = {
    "day": {"id": "d1"},
    "plan": {"planned_from": 0},
    "orders": [
        {"id": "o1", "fields": {"skill": "local", "required_mode": "car"}, "window": {"start": 600, "end": 720}},
        {"id": "o2", "fields": {"skill": "local", "required_mode": None}, "window": None},
        {"id": "o3", "fields": {"skill": "emergency"}, "window": None},
    ],
    "engineers": [{"id": "e1", "mode": "car", "fields": {"skills": ["local"]}, "window": {"start": 540, "end": 1020}}],
    "routes": {
        "e1": {
            "break_span": [780, 840],
            "visits": [
                {"order_id": "o1", "depart": 590, "arrive": 600, "start": 600, "finish": 640},
                {"order_id": "o2", "depart": 640, "arrive": 650, "start": 650, "finish": 700},
            ],
        }
    },
    "unassigned": [{"order_id": "o3"}],
}
DAY = {"day_id": "d1", "at_s": 0, "pool": ["o1", "o2", "o3"]}


def broken(change):
    plan = copy.deepcopy(CLEAN)
    change(plan)
    return plan


def first_visit(plan):
    return plan["routes"]["e1"]["visits"][0]


BROKEN = {
    "навык": ("навык", lambda p: p["orders"][0]["fields"].update(skill="connection")),
    "транспорт": ("транспорт", lambda p: p["engineers"][0].update(mode="foot")),
    "окно раньше": ("окно", lambda p: p["orders"][0].update(window={"start": 610, "end": 720})),
    "окно позже": ("окно", lambda p: p["orders"][0].update(window={"start": 540, "end": 590})),
    "смена раньше": ("смена", lambda p: p["engineers"][0].update(window={"start": 620, "end": 1020})),
    "смена позже": ("смена", lambda p: p["engineers"][0].update(window={"start": 540, "end": 690})),
    "порядок в визите": ("порядок времён", lambda p: first_visit(p).update(arrive=595, depart=600)),
    "порядок визитов": ("порядок времён", lambda p: p["routes"]["e1"]["visits"][1].update(depart=630)),
    "обед": ("обед", lambda p: p["routes"]["e1"].update(break_span=[620, 630])),
    "повтор": ("повтор", lambda p: p["unassigned"].append({"order_id": "o1"})),
    "потеряна": ("потеряна", lambda p: p["unassigned"].clear()),
}


def test_a_clean_plan_has_no_findings():
    assert audit_plan.audit(CLEAN, DAY) == []
    assert audit_plan.audit(CLEAN) == []
    assert audit_plan.CLEAN in audit_plan.render([])


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_each_broken_rule_is_reported_once(case):
    rule, change = BROKEN[case]
    findings = audit_plan.audit(broken(change), DAY)

    assert [finding[0] for finding in findings] == [rule]


def replanned(plan):
    plan["plan"]["planned_from"] = 600
    plan["engineers"][0]["window"]["start"] = 590
    plan["orders"].append({"id": "o4", "fields": {"skill": "connection"}, "window": {"start": 540, "end": 545}})
    done = {"order_id": "o4", "depart": 530, "arrive": 551, "start": 551, "finish": 581, "frozen": True}
    plan["routes"]["e1"]["visits"].insert(0, done)


def test_a_done_visit_before_the_replan_minute_is_a_fact_and_is_not_checked():
    assert audit_plan.audit(broken(replanned), {**DAY, "at_s": 600 * 60}) == []


def test_travel_before_the_shift_is_reported_only_for_a_planned_visit():
    plan = broken(lambda p: p["engineers"][0]["window"].update(start=600))

    assert [finding[0] for finding in audit_plan.audit(plan)] == ["смена"]
    first_visit(plan)["frozen"] = True
    assert audit_plan.audit(plan) == []


def test_an_order_without_a_skill_fits_any_engineer():
    assert audit_plan.audit(broken(lambda p: p["orders"][1]["fields"].pop("skill")), DAY) == []


def test_a_visit_of_an_engineer_or_order_missing_from_the_plan_is_a_finding():
    gone = broken(lambda p: p["engineers"].clear())
    unknown = broken(lambda p: p["orders"].pop(1))

    assert audit_plan.audit(gone, DAY) == [
        ("нет в плане", "o1", "e1", "инженера нет среди инженеров плана"),
        ("нет в плане", "o2", "e1", "инженера нет среди инженеров плана"),
    ]
    assert audit_plan.audit(unknown, DAY) == [("нет в плане", "o2", "e1", "заявки нет среди заявок плана")]


def test_only_the_day_pool_says_which_orders_are_lost():
    plan = broken(lambda p: p["unassigned"].clear())

    assert audit_plan.audit(plan) == []
    assert audit_plan.audit(plan, DAY) == [("потеряна", "o3", None, "нет ни в визитах, ни среди непоставленных")]
    assert audit_plan.audit(CLEAN, {**DAY, "pool": ["o1", "o2", "o3", "o9"]})[0][:2] == ("потеряна", "o9")


def test_the_command_line_exits_zero_when_clean_and_one_with_findings(tmp_path, capsys):
    good, bad, day = tmp_path / "good.json", tmp_path / "bad.json", tmp_path / "day.json"
    good.write_text(json.dumps(CLEAN))
    bad.write_text(json.dumps(broken(BROKEN["обед"][1])))
    day.write_text(json.dumps(DAY))

    assert audit_plan.main([str(good), str(day)]) == 0
    assert "нарушений нет" in capsys.readouterr().out
    assert audit_plan.main([str(bad)]) == 1
    assert "обед: заявка o1, инженер e1" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("plan", "day"),
    [
        ({"detail": "plan.missing"}, None),
        (CLEAN, {**DAY, "day_id": "d2"}),
        (CLEAN, {**DAY, "at_s": 18 * 3600}),
    ],
    ids=["error-body", "other-day", "other-minute"],
)
def test_files_not_from_kernel_plan_and_kernel_day_at_the_plan_minute_exit_two(tmp_path, capsys, plan, day):
    paths = [tmp_path / "plan.json", tmp_path / "day.json"][: 2 if day else 1]
    for path, body in zip(paths, [plan, day]):
        path.write_text(json.dumps(body))

    assert audit_plan.main([str(path) for path in paths]) == 2
    assert audit_plan.HEADER not in capsys.readouterr().out
