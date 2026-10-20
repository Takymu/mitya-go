"""Симулятор поля на маленьких маршрутах с заранее известными временами и точками."""

import time

import pytest
from planner.kernel.records import (
    ARRIVED,
    DEPARTED,
    FINISHED,
    INTERRUPTED,
    STARTED,
    PositionFact,
    StatusFact,
    Visit,
)
from planner.plugins.field_sim.simulator import (
    FORGOT_BUTTON,
    FORGOT_VISIT,
    NOT_HOME,
    PARK_KM,
    Crew,
    Leg,
    Settings,
    haversine_km,
    simulate,
    window,
)
from pydantic import ValidationError

DAY = 24 * 3600
BASE_LAT = 55.700
BASE_LON = 37.700
QUIET = {"enabled": True, "forgot_button": 0, "not_home": 0, "forgot_visit": 0}
CALM = Settings(**QUIET, step_s=60, noise_m=0, max_delay_min=0)


def at_km(east_km):
    return BASE_LAT, BASE_LON + east_km / 63.0


def lon_km(east_km):
    return at_km(east_km)[1]


def at(hhmm):
    hours, minutes = hhmm.split(":")
    return 3600 * int(hours) + 60 * int(minutes)


def minute(hhmm):
    return at(hhmm) // 60


def leg(order_id, from_km, to_km, departure, arrival, start, finish, path=None, park=None):
    visit = Visit(order_id, minute(departure), minute(arrival), minute(start), minute(finish))
    return Leg(visit, path or (at_km(from_km), at_km(to_km)), park)


def two_stops(engineer_id="E"):
    return Crew(
        engineer_id,
        (
            leg("A", 0, 1, "09:00", "09:20", "10:00", "10:30"),
            leg("B", 1, 2, "10:30", "10:50", "10:50", "11:20"),
        ),
    )


def fixes(day, carrier="person"):
    return {fact.at_s: fact.point for fact in day.facts if isinstance(fact, PositionFact) and fact.carrier == carrier}


def statuses(day):
    return [(fact.order_id, fact.status, fact.at_s) for fact in day.facts if isinstance(fact, StatusFact)]


def test_foot_engineer_follows_leg_and_reports_planned_statuses():
    day = simulate([Crew("E", (leg("A", 0, 1, "09:00", "09:20", "10:00", "10:30"),)), Crew("F", ())], CALM)

    assert statuses(day) == [
        ("A", DEPARTED, at("09:00")),
        ("A", ARRIVED, at("09:20")),
        ("A", STARTED, at("10:00")),
        ("A", FINISHED, at("10:30")),
    ]
    person = fixes(day)
    assert len(person) == 91
    assert not fixes(day, "car")
    assert {fact.engineer_id for fact in day.facts} == {"E"}
    assert (person[at("09:10")].lat, person[at("09:10")].lon) == pytest.approx((BASE_LAT, lon_km(0.5)), abs=1e-6)
    assert person[at("09:20")].lon == pytest.approx(lon_km(1), abs=1e-6)


def test_facts_carry_the_simulator_source_and_come_in_time_order():
    day = simulate([two_stops()], CALM)

    assert {fact.source for fact in day.facts} == {"field-sim.simulator"}
    assert [fact.at_s for fact in day.facts] == sorted(fact.at_s for fact in day.facts)


def test_break_inside_leg_freezes_position():
    crew = Crew(
        "E", (leg("A", 0, 1, "12:00", "13:00", "13:00", "13:30"),), break_span=(minute("12:10"), minute("12:40"))
    )

    person = fixes(simulate([crew], CALM))

    assert person[at("12:00")].lon == pytest.approx(lon_km(0), abs=1e-6)
    assert person[at("12:10")].lon == pytest.approx(lon_km(1 / 3), abs=1e-6)
    assert person[at("12:25")].lon == pytest.approx(lon_km(1 / 3), abs=1e-6)
    assert person[at("12:50")].lon == pytest.approx(lon_km(2 / 3), abs=1e-6)


def test_car_crew_parks_and_engineer_walks_to_entrance_and_back():
    crew = Crew(
        "E",
        (
            leg("A", 0, 1, "09:00", "09:20", "09:20", "10:30", park=at_km(0.9)),
            leg("B", 1, 2, "10:30", "10:50", "10:50", "11:20", park=at_km(1.9)),
        ),
        car=True,
    )
    day = simulate([crew], Settings(**CALM.model_dump() | {"walk_min": 2}))
    person, car = fixes(day), fixes(day, "car")
    expected = {
        "09:09": (0.45, 0.45),
        "09:19": (0.95, 0.9),
        "10:00": (1.0, 0.9),
        "10:31": (0.95, 0.9),
        "10:40": (1.4, 1.4),
        "10:49": (1.95, 1.9),
        "11:20": (2.0, 1.9),
    }

    for hhmm, (person_km, car_km) in expected.items():
        assert person[at(hhmm)].lon == pytest.approx(lon_km(person_km), abs=1e-6), hhmm
        assert car[at(hhmm)].lon == pytest.approx(lon_km(car_km), abs=1e-6), hhmm
    arrivals = [(order_id, at_s) for order_id, status, at_s in statuses(day) if status == ARRIVED]
    assert arrivals == [("A", at("09:20")), ("B", at("10:50"))]


def test_car_drives_to_parking_without_passing_the_address():
    road = (at_km(0), at_km(0), at_km(1), at_km(1))
    crew = Crew("E", (leg("A", 0, 1, "09:00", "09:20", "09:20", "09:50", path=road, park=at_km(0.9)),), car=True)

    car = fixes(simulate([crew], CALM), "car")

    assert max(point.lon for point in car.values()) == pytest.approx(lon_km(0.9), abs=1e-6)


def test_default_parking_is_on_the_road_before_the_address():
    crew = Crew("E", (leg("A", 0, 1, "09:00", "09:20", "09:20", "09:50"),), car=True)

    car = fixes(simulate([crew], CALM), "car")[at("09:50")]

    assert haversine_km(car.lat, car.lon, *at_km(1)) == pytest.approx(PARK_KM, abs=1e-3)


def test_a_car_next_to_the_address_stays_where_it_is():
    crew = Crew("E", (leg("A", 0, 0.03, "09:00", "09:20", "09:20", "09:50"),), car=True)

    car = fixes(simulate([crew], CALM), "car")

    assert {(point.lat, point.lon) for point in car.values()} == {at_km(0)}


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_seeded_delays_stay_bounded_and_push_later_steps(seed):
    day = simulate([two_stops()], Settings(**QUIET, seed=seed, step_s=60, noise_m=0, max_delay_min=10))
    times = {(order_id, status): at_s for order_id, status, at_s in statuses(day)}

    for order_id, start in (("A", "10:00"), ("B", "10:50")):
        travel = times[(order_id, ARRIVED)] - times[(order_id, DEPARTED)]
        assert 20 * 60 <= travel <= 30 * 60
        assert travel % 60 == 0
        assert times[(order_id, STARTED)] == max(times[(order_id, ARRIVED)], at(start))
        assert times[(order_id, FINISHED)] - times[(order_id, STARTED)] == 30 * 60
    assert times[("B", DEPARTED)] == max(times[("A", FINISHED)], at("10:30"))


def test_same_seed_repeats_the_day_and_engineers_are_independent():
    settings = Settings(enabled=True, seed=7, noise_m=10.0, max_delay_min=10)
    other = Crew("F", (leg("C", 0, 3, "09:00", "09:40", "10:00", "10:30"),))

    first = simulate([two_stops()], settings).facts

    assert simulate([two_stops()], settings).facts == first
    assert [fact for fact in simulate([two_stops(), other], settings).facts if fact.engineer_id == "E"] == list(first)


def test_gps_noise_is_seeded_and_bounded():
    clean = [fact for fact in simulate([two_stops()], CALM).facts if isinstance(fact, PositionFact)]
    noisy_day = simulate([two_stops()], Settings(**QUIET, seed=3, step_s=60, noise_m=10.0, max_delay_min=0))
    noisy = [fact for fact in noisy_day.facts if isinstance(fact, PositionFact)]

    assert len(noisy) == len(clean) == 141
    for exact, noised in zip(clean, noisy):
        assert noised.at_s == exact.at_s
        assert haversine_km(exact.point.lat, exact.point.lon, noised.point.lat, noised.point.lon) < 0.06
    assert any(exact.point.lat != noised.point.lat for exact, noised in zip(clean, noisy))


def test_window_is_half_open():
    facts = simulate([two_stops()], CALM).facts

    assert {fact.at_s for fact in window(facts, at("09:00"), at("09:02"))} == {at("09:00"), at("09:01")}


def test_rejects_non_positive_step():
    with pytest.raises(ValidationError):
        Settings(step_s=0)


def test_rejects_acceptance_chances_above_one_in_total():
    with pytest.raises(ValidationError):
        Settings(forgot_button=0.5, not_home=0.4, forgot_visit=0.2)


def test_customer_accepts_at_a_random_moment_before_the_planned_arrival():
    settings = Settings(**QUIET, seed=11)

    day = simulate([two_stops()], settings)

    accepted = {visit.order_id: visit.accepted_at_s for visit in day.visits}
    assert at("09:00") <= accepted["A"] <= at("09:20")
    assert at("09:00") <= accepted["B"] <= at("10:50")
    assert simulate([two_stops()], settings).visits == day.visits


def test_nobody_at_home_interrupts_the_visit_after_the_wait_and_the_next_one_goes_on():
    settings = Settings(**CALM.model_dump() | {"not_home": 1.0, "wait_min": 15})

    day = simulate([two_stops()], settings)

    assert statuses(day) == [
        ("A", DEPARTED, at("09:00")),
        ("A", ARRIVED, at("09:20")),
        ("A", INTERRUPTED, at("09:35")),
        ("B", DEPARTED, at("10:30")),
        ("B", ARRIVED, at("10:50")),
        ("B", INTERRUPTED, at("11:05")),
    ]
    assert [visit.outcome for visit in day.visits] == [NOT_HOME, NOT_HOME]
    assert fixes(day)[at("10:00")].lon == pytest.approx(lon_km(1), abs=1e-6)


def test_a_customer_who_forgot_the_visit_lets_the_work_start_late():
    settings = Settings(**CALM.model_dump() | {"forgot_visit": 1.0, "wait_min": 15})

    day = simulate([two_stops()], settings)
    times = {(order_id, status): at_s for order_id, status, at_s in statuses(day)}

    assert [visit.outcome for visit in day.visits] == [FORGOT_VISIT, FORGOT_VISIT]
    late = times[("B", STARTED)] - times[("B", ARRIVED)]
    assert 60 <= late <= 15 * 60
    assert day.visits[1].late_s == late
    assert times[("B", FINISHED)] - times[("B", STARTED)] == 30 * 60


def test_a_customer_who_forgot_the_visit_keeps_an_early_engineer_waiting_past_the_planned_start():
    settings = Settings(**CALM.model_dump() | {"forgot_visit": 1.0, "wait_min": 15})

    day = simulate([two_stops()], settings)
    started = next(at_s for order_id, status, at_s in statuses(day) if (order_id, status) == ("A", STARTED))

    assert day.visits[0].late_s >= 60
    assert started == at("10:00") + day.visits[0].late_s


def test_a_customer_who_forgot_the_button_still_gets_the_work_done():
    settings = Settings(**CALM.model_dump() | {"forgot_button": 1.0})

    day = simulate([two_stops()], settings)

    assert [status for _, status, _ in statuses(day)] == [DEPARTED, ARRIVED, STARTED, FINISHED] * 2
    assert [(visit.outcome, visit.accepted_at_s) for visit in day.visits] == [(FORGOT_BUTTON, None)] * 2


def test_acceptance_outcomes_follow_the_chances():
    crew = Crew("E", tuple(leg(f"o{n}", 0, 1, "09:00", "09:20", "09:20", "09:30") for n in range(400)))
    settings = Settings(**CALM.model_dump() | {"forgot_button": 0.25, "not_home": 0.25, "forgot_visit": 0.25})

    outcomes = [visit.outcome for visit in simulate([crew], settings).visits]

    assert all(70 <= outcomes.count(outcome) <= 130 for outcome in (FORGOT_BUTTON, NOT_HOME, FORGOT_VISIT, "accepted"))


def road(from_km, to_km, points=600):
    step = (to_km - from_km) / (points - 1)
    return tuple((BASE_LAT + 0.001 * (n % 7), lon_km(from_km + step * n)) for n in range(points))


def test_a_day_of_twenty_car_crews_on_long_road_lines_is_simulated_within_two_seconds():
    legs = tuple(leg(f"o{n}", n, n + 1, "09:00", "09:20", "09:20", "09:50", road(n, n + 1)) for n in range(8))
    crews = [Crew(f"E{k}", legs, car=True) for k in range(20)]
    started = time.perf_counter()

    simulate(crews, Settings(enabled=True))

    assert time.perf_counter() - started < 2


def test_a_public_transport_engineer_stands_at_the_stop_while_waiting_and_rides_the_line():
    stop, change = at_km(1), at_km(4)
    phases = (
        (5, (at_km(0), stop)),
        (10, (stop,)),
        (10, (stop, change)),
        (5, (change, at_km(5))),
    )
    visit = Visit("A", minute("09:00"), minute("09:30"), minute("09:30"), minute("10:00"))
    crew = Crew("E", (Leg(visit, (at_km(0), at_km(5)), phases=phases),))

    found = fixes(simulate([crew], Settings(**QUIET, step_s=60, noise_m=3, max_delay_min=0)))

    waiting = [found[at(f"09:{minute:02d}")] for minute in range(6, 15)]
    assert all(haversine_km(point.lat, point.lon, *stop) < 0.05 for point in waiting)
    riding = [found[at(f"09:{minute:02d}")].lon for minute in (16, 20, 24)]
    assert lon_km(1) < riding[0] < riding[1] < riding[2] < lon_km(4)
    assert haversine_km(*at_km(5), found[at("09:30")].lat, found[at("09:30")].lon) < 0.05
