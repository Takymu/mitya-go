import pytest
from pydantic import ValidationError

from planner.kernel.settings import KernelSettings, Layer, deployer_keys, merge_layers, schema_defaults


def test_later_layer_overrides_a_key_and_keeps_the_rest():
    params = merge_layers([
        Layer(name="plan", settings={"zones": {"switch_m": 10_000}}),
        Layer(
            name="default",
            plugins=("time-windows", "zones"),
            settings={"zones": {"switch_m": 30_000, "return_m": 500_000}, "kernel": {"seed": 42}},
        ),
        Layer(name="deployer", settings={"zones": {"switch_m": 20_000}}),
    ])

    assert params.plugins == ("time-windows", "zones")
    assert params.settings == {"zones": {"switch_m": 10_000, "return_m": 500_000}, "kernel": {"seed": 42}}


def test_plugin_list_comes_whole_from_the_highest_layer_that_sets_it():
    params = merge_layers([
        Layer(name="personal", plugins=("time-windows",)),
        Layer(name="deployer", plugins=("time-windows", "zones", "stability")),
        Layer(name="folder", settings={"zones": {"switch_m": 1}}),
    ])

    assert params.plugins == ("time-windows",)


def test_merge_leaves_the_layers_unchanged():
    default = Layer(name="default", settings={"zones": {"switch_m": 1}})

    merge_layers([default, Layer(name="plan", settings={"zones": {"switch_m": 2}})])

    assert default.settings == {"zones": {"switch_m": 1}}


def test_kernel_settings_schema_gives_the_default_layer():
    defaults = schema_defaults(KernelSettings.model_json_schema())

    assert defaults == {
        "engine": None, "tiers": ["main"], "tier_merges": {}, "from_scratch": False, "time_limit_s": 20,
        "no_improve_s": 6, "seed": 42, "drift_min": 15, "drift_cooldown_min": 10,
    }
    assert KernelSettings.model_validate(defaults) == KernelSettings()


def test_deployer_only_keys_stay_out_of_the_variant():
    locked = {"kernel": deployer_keys(KernelSettings.model_json_schema())}

    params = merge_layers(
        [
            Layer(name="deployer", settings={"kernel": {"tiers": ["emergency", "main"], "seed": 7}}),
            Layer(name="plan", settings={"kernel": {"tiers": ["main", "emergency"], "time_limit_s": 5}}),
        ],
        locked,
    )

    assert locked == {"kernel": frozenset({"tiers", "tier_merges", "drift_min", "drift_cooldown_min"})}
    assert params.settings == {"kernel": {"seed": 7, "time_limit_s": 5}}


@pytest.mark.parametrize("seed", [-1, 2**70])
def test_kernel_seed_outside_the_engine_range_is_rejected(seed):
    with pytest.raises(ValidationError):
        KernelSettings(seed=seed)


def test_later_layer_cannot_drop_a_plugin_the_deployer_requires():
    params = merge_layers([
        Layer(name="deployer", plugins=("time-windows", "engineer-link"), required=("engineer-link",)),
        Layer(name="personal", plugins=("time-windows",)),
    ])

    assert params.plugins == ("time-windows", "engineer-link")


def test_only_default_and_deployer_require_plugins():
    params = merge_layers([
        Layer(name="plan", plugins=("zones",), required=("zones",)),
        Layer(name="personal", plugins=("time-windows",)),
    ])

    assert params.plugins == ("time-windows",)


def test_merged_settings_do_not_share_nested_values_with_the_layers():
    deployer = Layer(name="deployer", settings={"zones": {"xs": [1]}})

    merge_layers([deployer]).settings["zones"]["xs"].append(2)

    assert deployer.settings == {"zones": {"xs": [1]}}
