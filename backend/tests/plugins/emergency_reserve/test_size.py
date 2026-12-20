import pytest
from planner.plugins.emergency_reserve.reserve import blocking, covered, whole

S_YUGOCENTR = 102
LOAD_FOUR_PER_DAY = 4 * S_YUGOCENTR / 600


@pytest.mark.parametrize(
    ("servers", "expected"), [(0, 1.0), (1, 0.405), (2, 0.121), (3, 0.027), (4, 0.005)]
)
def test_erlang_b_matches_the_research_table_for_four_emergencies_a_day(servers, expected):
    assert blocking(servers, LOAD_FOUR_PER_DAY) == pytest.approx(expected, abs=0.001)


def test_the_share_within_the_target_grows_with_whole_reserves_as_in_the_yugocentr_example():
    shares = [covered(0.93, servers, LOAD_FOUR_PER_DAY) for servers in (1, 2, 3)]

    assert shares == pytest.approx([0.55, 0.82, 0.905], abs=0.005)


def test_thirty_minutes_at_four_emergencies_a_day_needs_three_cars_in_yugocentr():
    assert whole([0.93] * 5, LOAD_FOUR_PER_DAY, 0.9) == 3


def test_without_enough_candidates_the_rule_holds_all_of_them():
    assert whole([1.0, 1.0], LOAD_FOUR_PER_DAY, 0.9) == 2


def test_nobody_is_held_without_candidates():
    assert whole([], LOAD_FOUR_PER_DAY, 0.9) == 0
