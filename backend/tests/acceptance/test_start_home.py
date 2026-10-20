"""Приёмка H1, H3 и H4: старт из дома, справочник и готовность выехать."""

import pytest

from tests.acceptance.conftest import BASE, HOME_START, SETTINGS

pytestmark = pytest.mark.slow
HOME = {**SETTINGS, "start-home": {"engineers": ["HM-N"]}}


def selected(client, day_id, plugins, settings):
    computed = client.compute(day_id, plugins=plugins, settings=settings)
    client.select(day_id, computed["plan_id"], computed["version"])
    return client.plan(day_id, computed["plan_id"])


def engineer(plan, engineer_id):
    return next(item for item in plan["engineers"] if item["id"] == engineer_id)


def test_switching_one_engineer_to_home_changes_start_first_leg_and_matrix(client):
    day_id = client.load("toy-home")
    office = selected(client, day_id, BASE, SETTINGS)
    home = selected(client, day_id, HOME_START, HOME)
    paths_office = client.paths(day_id, office["plan"]["id"])
    paths_home = client.paths(day_id, home["plan"]["id"])
    card = client.card(day_id, home["plan"]["id"], engineer_id="HM-N")

    office_start = engineer(office, "HM-N")["start"]
    home_start = engineer(home, "HM-N")["start"]
    assert office_start != home_start
    assert [home_start["lat"], home_start["lon"]] == list(paths_home["legs"]["HM-N"][0][0])
    assert paths_office["legs"]["HM-N"][0][0] != paths_home["legs"]["HM-N"][0][0]
    assert office["instance_hash"] != home["instance_hash"]
    assert "start-home.from-home-synthetic" in [line["message"]["key"] for line in card["explanations"]]

    again = client.compute(day_id, plugins=HOME_START, settings=HOME)
    repeat = client.plan(day_id, again["plan_id"])
    assert engineer(repeat, "HM-N")["start"] == engineer(home, "HM-N")["start"]

    first_office = office["routes"]["HM-N"]["visits"][0]
    first_home = home["routes"]["HM-N"]["visits"][0]
    assert (first_office["travel_m"], first_office["depart"]) != (first_home["travel_m"], first_home["depart"])


def test_directory_keeps_home_and_chosen_start_is_fixed_in_plan_params(client):
    day_id = client.load("toy-home")
    settings = {**HOME, "start-home": {"engineers": ["HM-N"], "ready_at": 600}}
    plan = selected(client, day_id, HOME_START, settings)
    shown = engineer(plan, "HM-N")
    not_selected = engineer(plan, "HM-F")
    card = client.card(day_id, plan["plan"]["id"], engineer_id="HM-N")

    assert shown["fields"]["home"] is not None
    assert shown["fields"]["start"] != shown["fields"]["home"]
    assert shown["start"] == shown["fields"]["home"]
    assert shown["ready_at"] == 600
    assert not_selected["fields"]["home"] is not None
    assert not_selected["start"] == not_selected["fields"]["start"]
    assert plan["plan"]["params"]["settings"]["start-home"]["engineers"] == ["HM-N"]
    assert card["explanations"]


def test_home_start_readiness_and_equipment_assumption(client):
    day_id = client.load("toy-home")
    settings = {**SETTINGS, "start-home": {"engineers": ["HM-N", "HM-F"], "ready_at": 600}}
    plan = selected(client, day_id, HOME_START, settings)
    visit = plan["routes"]["HM-N"]["visits"][0]

    assert visit["depart"] >= 600
    office = plan["day"]["fields"]["office"]
    points = {row["id"]: row["point"] for row in plan["orders"]}
    assert not [item for item in plan["violations"] if item["message"]["key"] == "kernel.violation.capacity"]
    placed = [visit["order_id"] for visit in plan["routes"]["HM-N"]["visits"]]
    assert not [order_id for order_id in placed if points.get(order_id) == office]
    assert plan["violations"] == []
