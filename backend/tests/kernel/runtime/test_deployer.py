import json

from planner.kernel import KERNEL
from planner.kernel.messages import message
from planner.kernel.runtime.loader import deployer_layer, load
from planner.kernel.settings import merge_layers
from planner.paths import DATA_DIR
from planner.plugins.engine_external.engine import found, solver_command

TRACKED = {
    "plugins": ["engine-ortools", "engineer-link"],
    "required": ["engineer-link"],
    "settings": {"kernel": {"tiers": ["emergency", "km"]}, "engineer-link": {"ttl_min": 30, "secret": ""}},
}


def test_the_local_file_overrides_the_deployer_file_key_by_key(tmp_path):
    tracked = tmp_path / "deployer.json"
    tracked.write_text(json.dumps(TRACKED), encoding="utf-8")
    local = {"settings": {"engineer-link": {"secret": "s3cret"}}, "plugins": ["engineer-link"]}
    (tmp_path / "deployer.local.json").write_text(json.dumps(local), encoding="utf-8")

    layer = deployer_layer(tracked)

    assert layer.plugins == ("engineer-link",)
    assert layer.required == ("engineer-link",)
    assert layer.settings == {
        "kernel": {"tiers": ["emergency", "km"]},
        "engineer-link": {"ttl_min": 30, "secret": "s3cret"},
    }


def test_without_a_local_file_the_deployer_file_is_the_layer(tmp_path):
    tracked = tmp_path / "deployer.json"
    tracked.write_text(json.dumps(TRACKED), encoding="utf-8")

    layer = deployer_layer(tracked)

    assert layer.plugins == ("engine-ortools", "engineer-link")
    assert layer.settings["engineer-link"] == {"ttl_min": 30, "secret": ""}


def test_every_plugin_of_the_deployer_file_loads_together_with_the_guards(tmp_path):
    deployer = deployer_layer()

    registry = load(merge_layers((deployer,)).plugins, deployer, DATA_DIR, tmp_path)

    solver = solver_command(deployer.settings.get("engine-external", {}).get("command", "vrp"))
    missing = {"engine-external": (message(KERNEL, "plugin.missing", plugin="engine-external"),)}
    assert {"engine-ortools", "data-beeline", "engineer-link", "field-http", "customer-confirmation"} <= set(registry.plugins)
    assert {"engineer-link", "field-http"} <= set(deployer.required)
    assert deployer.plugins.index("engine-external") == deployer.plugins.index("engine-ortools") + 1
    assert {plugin_id: status.reasons for plugin_id, status in registry.statuses.items() if not status.enabled} == ({} if found(solver) else missing)
