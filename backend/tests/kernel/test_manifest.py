import pytest
from pydantic import BaseModel

from planner.kernel import FROZEN
from planner.kernel.manifest import Manifest, validate_manifest
from planner.kernel.vocabulary import Limits, Supports


class HomeSettings(BaseModel):
    model_config = FROZEN

    radius_km: float = 15.0
    synthetic: bool = True


GOOD = Manifest(
    id="start-home",
    version="1.0.0",
    contract="1.0",
    provides=("start-point",),
    requires=("travel-time:car",),
    uses=(),
    settings=HomeSettings.model_json_schema(),
    fields={"engineer": {"home": {"type": "object"}}, "day": {"office": {"type": "object"}}},
    frontend=True,
)


def test_valid_manifest_has_no_problems():
    assert validate_manifest(GOOD) == ()


def test_manifest_without_settings_has_a_closed_empty_schema():
    assert validate_manifest(Manifest(id="kpi-industry", version="1.0.0", contract="1.0")) == ()


def test_engine_manifest_with_supports_has_no_problems():
    engine = Manifest(
        id="engine-external",
        version="0.1.0",
        contract="1.0",
        provides=("engine",),
        requires=("instance",),
        supports=Supports(features=frozenset({"order-window", "drop-price"}), limits=Limits(routes=256)),
    )

    assert validate_manifest(engine) == ()


@pytest.mark.parametrize(
    ("change", "key"),
    [
        ({"id": "Start_Home"}, "kernel.manifest.id"),
        ({"version": "1.0"}, "kernel.manifest.version"),
        ({"contract": "2.0"}, "kernel.manifest.contract"),
        ({"contract": "1.1"}, "kernel.manifest.contract"),
        ({"i18n": "kernel"}, "kernel.manifest.namespace"),
        ({"i18n": "parking"}, "kernel.manifest.namespace"),
        ({"id": "kernel"}, "kernel.manifest.id"),
        ({"requires": ("Travel Time",)}, "kernel.manifest.capability"),
        ({"requires": ("start-point",)}, "kernel.manifest.self-requirement"),
        ({"optional": ("travel-time:car",)}, "kernel.manifest.required-and-optional"),
        ({"uses": ("teleport",)}, "kernel.manifest.feature"),
        ({"provides": ("start-point", "engine")}, "kernel.manifest.supports"),
        ({"settings": {"type": "array"}}, "kernel.manifest.settings"),
        ({"settings": {"type": "object", "properties": {}}}, "kernel.manifest.settings-open"),
        (
            {
                "settings": {
                    "type": "object", "properties": {"radius_km": {"type": "number"}}, "additionalProperties": False,
                },
            },
            "kernel.manifest.setting-default",
        ),
        ({"fields": {"brigade": {}}}, "kernel.manifest.fields"),
    ],
)
def test_manifest_problem_is_reported(change, key):
    manifest = Manifest.model_validate({**GOOD.model_dump(), **change})

    assert [problem.key for problem in validate_manifest(manifest)] == [key]


def test_manifest_may_name_its_own_namespace():
    assert validate_manifest(GOOD.model_copy(update={"i18n": "start-home"})) == ()
