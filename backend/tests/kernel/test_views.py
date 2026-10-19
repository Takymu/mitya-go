import importlib.util
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from planner.kernel.changes import Actor
from planner.kernel.runtime.read import QUERIES, answer

ROOT = Path(__file__).parents[3]
FIXTURES = ROOT / "frontend" / "src" / "kernel" / "fixtures"
GENERATOR = ROOT / "tools" / "gen_kernel_types.py"
DISPATCHER = Actor(kind="session", id="s1")


def fixture_name(model):
    return re.sub(r"(?<!^)(?=[A-Z])", "-", model.__name__).lower()


VIEWS = {fixture_name(query.result): query.result for query in QUERIES.values()}


def test_every_view_has_exactly_one_fixture():
    assert {path.stem for path in FIXTURES.glob("*.json")} == set(VIEWS)


@pytest.mark.parametrize("name", sorted(VIEWS))
def test_fixture_reads_back_as_its_view(name):
    raw = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    assert VIEWS[name].model_validate(raw).model_dump(mode="json") == raw


def test_generated_types_are_current():
    spec = importlib.util.spec_from_file_location("gen_kernel_types", GENERATOR)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)

    assert generator.TARGET.read_text(encoding="utf-8") == generator.render(), "uv run python tools/gen_kernel_types.py"


def test_read_queries_live_in_the_kernel_namespace():
    assert QUERIES and all(re.fullmatch(r"kernel\.[a-z]+", name) for name in QUERIES)


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("kernel.day", {"day_id": "demo", "at_s": 86400}),
        ("kernel.plan", {"plan_id": "p1"}),
        ("kernel.compare", {"a": "p1", "b": "p2", "shift_min": -1}),
        ("kernel.tree", {"day_id": "demo"}),
    ],
)
def test_answer_checks_arguments_before_the_handler(name, args):
    with pytest.raises(ValidationError):
        answer(None, DISPATCHER, name, args)
