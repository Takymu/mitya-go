import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from planner.api.app import app

from tests.kernel.runtime.test_deployed_demo import finished


@pytest.fixture(scope="module")
def demo_tags():
    client = TestClient(app, headers={"X-Session": "tags-demo"})
    imported = client.post("/api/imports/data-beeline.scenario-json", files=[("files", ("demo", b""))])
    operation = finished(client, imported.json())
    assert operation["state"] == "done", operation
    day_id = json.loads(operation["result"])["day_id"]
    plan = client.post("/api/queries/kernel.plan", json={"day_id": day_id})
    assert plan.status_code == 200, plan.text
    return client, day_id, plan.json()["orders"][0]["id"], plan.json()["engineers"][0]["id"]


def command(client, name, day_id, **args):
    body = {"name": name, "args": args, "day_id": day_id, "request_id": uuid4().hex}
    return client.post("/api/commands", json=body)


def test_tags_are_added_through_the_commands_api_and_listed_for_the_demo_day(demo_tags):
    client, day_id, order_id, engineer_id = demo_tags

    order = command(client, "tags.add", day_id, target_kind="order", target_id=order_id, tag="VIP")
    engineer = command(client, "tags.add", day_id, target_kind="engineer", target_id=engineer_id, tag="новичок")
    listed = client.post("/api/queries/tags.list", json={"day_id": day_id})

    assert order.status_code == 200, order.text
    assert engineer.status_code == 200, engineer.text
    assert listed.status_code == 200, listed.text
    tags = {item["tag"]: item for item in listed.json()}
    assert (tags["VIP"]["count"], tags["VIP"]["orders"], tags["VIP"]["engineers"]) == (1, 1, 0)
    assert tags["VIP"]["targets"] == [{"target_kind": "order", "target_id": order_id}]
    assert (tags["новичок"]["count"], tags["новичок"]["orders"], tags["новичок"]["engineers"]) == (1, 0, 1)
    assert tags["новичок"]["targets"] == [{"target_kind": "engineer", "target_id": engineer_id}]
