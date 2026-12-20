//! Instance of the kernel vocabulary, version 1, read into the solver model.

use std::collections::{BTreeMap, BTreeSet, HashMap};

use anyhow::{bail, Context, Result};
use serde::de::IgnoredAny;
use serde::Deserialize;

use crate::instance::{
    Instance, Lunch, OrderRow, Pair, Problem, SoftEnd, VehicleRow, Weights, MAX_DISTANCE,
    MAX_KINDS, MAX_NODES, MAX_ORDERS, MAX_TOTAL, MAX_VEHICLES,
};

pub const VERSION: u32 = 1;
/// Minutes of the day: a window the kernel leaves open ends here.
const DAY_MIN: i32 = 24 * 60;

/// Price of a term by tier; the kernel folds tiers before an engine sees them, so the values add up.
type Price = BTreeMap<String, i64>;

#[derive(Deserialize)]
struct Window {
    start: i32,
    end: i32,
}

#[derive(Deserialize)]
struct SoftBound {
    at: i32,
    per_min: i64,
}

#[derive(Deserialize)]
struct BreakRule {
    earliest: i32,
    latest: i32,
    minutes: i32,
}

#[derive(Deserialize)]
struct TravelMatrix {
    time_min: Vec<Vec<i32>>,
    distance_m: Vec<Vec<i64>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OrderSpec {
    id: String,
    node: usize,
    service_min: i32,
    #[serde(default)]
    window: Option<Window>,
    #[serde(default)]
    allowed: Option<Vec<String>>,
    #[serde(default)]
    demand: BTreeMap<String, i32>,
    #[serde(default)]
    drop: Price,
    #[serde(default)]
    soft_upper: Option<SoftBound>,
    #[serde(default, rename = "rank")]
    _rank: IgnoredAny,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RouteSpec {
    id: String,
    mode: String,
    start_node: usize,
    #[serde(default)]
    window: Option<Window>,
    #[serde(default)]
    capacity: BTreeMap<String, i32>,
    #[serde(default)]
    break_rule: Option<BreakRule>,
    #[serde(default)]
    fixed: Price,
    #[serde(default)]
    initial_load_min: i32,
    #[serde(default)]
    soft_end: Option<SoftBound>,
    #[serde(default)]
    first_visit: Option<String>,
}

#[derive(Deserialize)]
struct PairSpec {
    route: String,
    order: String,
    price: Price,
}

#[derive(Deserialize)]
struct LegSpec {
    matrix: Vec<Vec<i64>>,
    #[serde(default)]
    mode: Option<String>,
}

#[derive(Deserialize)]
struct ZoneSpec {
    zone_of_node: Vec<i64>,
    price: Price,
}

/// Search budget of one run.
#[derive(Deserialize)]
pub struct Search {
    pub time_limit_s: u32,
    pub no_improve_s: u32,
    pub seed: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Vocabulary {
    version: u32,
    id: String,
    #[serde(default, rename = "tiers")]
    _tiers: IgnoredAny,
    travel: BTreeMap<String, TravelMatrix>,
    orders: Vec<OrderSpec>,
    routes: Vec<RouteSpec>,
    #[serde(default)]
    pairs: Vec<PairSpec>,
    #[serde(default)]
    legs: Vec<LegSpec>,
    #[serde(default)]
    per_m: Price,
    #[serde(default)]
    load_spread: Price,
    #[serde(default)]
    zone_return: Option<ZoneSpec>,
    #[serde(default)]
    initial: HashMap<String, Vec<String>>,
    search: Search,
}

/// Problem of a vocabulary instance with its search budget and starting routes.
pub struct Read {
    pub problem: Problem,
    pub search: Search,
    pub initial: HashMap<String, Vec<String>>,
}

/// Vocabulary features this crate reads; a field of any other feature is rejected.
const FEATURES: [&str; 16] = [
    "allowed",
    "break",
    "capacity",
    "distance-price",
    "drop-price",
    "first-visit",
    "fixed-price",
    "initial-solution",
    "leg-price",
    "load-spread",
    "order-window",
    "pair-price",
    "route-window",
    "soft-route-end",
    "soft-start-upper",
    "zone-return",
];

/// Features and limits in the form of the kernel `Supports`.
pub fn supports() -> serde_json::Value {
    serde_json::json!({
        "features": FEATURES,
        "limits": {
            "routes": MAX_VEHICLES,
            "orders": MAX_ORDERS,
            "nodes": MAX_NODES,
            "kinds": MAX_KINDS,
            "zones": u64::BITS,
            "total": MAX_TOTAL / 2,
        },
    })
}

#[derive(Deserialize)]
struct Versioned {
    version: Option<u32>,
}

/// Vocabulary version of an instance text, None for the legacy format of the Python bridge.
pub fn version_of(text: &str) -> Result<Option<u32>> {
    let versioned: Versioned = serde_json::from_str(text).context("parsing instance")?;
    Ok(versioned.version)
}

/// Reads a vocabulary instance; a field the crate does not support is an error.
pub fn read(text: &str) -> Result<Read> {
    let vocabulary: Vocabulary =
        serde_json::from_str(text).context("parsing vocabulary instance")?;
    if vocabulary.version != VERSION {
        bail!("vocabulary version {} is not supported", vocabulary.version);
    }
    let (instance, search, initial) = translate(vocabulary)?;
    Ok(Read {
        problem: Problem::from_data(instance)?,
        search,
        initial,
    })
}

fn total(price: &Price, what: &str) -> Result<i64> {
    price
        .values()
        .try_fold(0i64, |sum, &value| {
            (value >= 0).then(|| sum.checked_add(value)).flatten()
        })
        .with_context(|| format!("{what} must be a nonnegative price"))
}

fn kinds_of(vocabulary: &Vocabulary) -> Vec<&str> {
    let demanded = vocabulary
        .orders
        .iter()
        .flat_map(|order| order.demand.keys());
    let carried = vocabulary
        .routes
        .iter()
        .flat_map(|route| route.capacity.keys());
    let kinds: BTreeSet<&str> = demanded.chain(carried).map(String::as_str).collect();
    kinds.into_iter().collect()
}

fn by_kind(amounts: &BTreeMap<String, i32>, kinds: &[&str]) -> Vec<i32> {
    kinds
        .iter()
        .map(|kind| amounts.get(*kind).copied().unwrap_or(0))
        .collect()
}

fn square(matrix: &[Vec<i64>], nodes: usize, limit: i64, what: &str) -> Result<()> {
    if matrix.len() != nodes || matrix.iter().any(|row| row.len() != nodes) {
        bail!("{what} must be square with {nodes} nodes");
    }
    if matrix
        .iter()
        .flatten()
        .any(|value| !(0..=limit).contains(value))
    {
        bail!("{what} values must be between 0 and {limit}");
    }
    Ok(())
}

/// Price of every leg for each transport kind: shared leg prices plus the metre price on the distance of that kind.
fn leg_prices(vocabulary: &Vocabulary, nodes: usize) -> Result<HashMap<String, Vec<Vec<i64>>>> {
    let per_m = total(&vocabulary.per_m, "per_m")?;
    let mut shared = vec![vec![0i64; nodes]; nodes];
    for leg in &vocabulary.legs {
        if leg.mode.is_some() {
            bail!("leg prices by transport kind are not supported");
        }
        square(&leg.matrix, nodes, MAX_TOTAL, "leg price matrix")?;
        for (row, add) in shared.iter_mut().zip(&leg.matrix) {
            for (cell, value) in row.iter_mut().zip(add) {
                *cell = cell.checked_add(*value).context("leg prices overflow")?;
            }
        }
    }
    let mut prices = HashMap::new();
    for (mode, travel) in &vocabulary.travel {
        square(&travel.distance_m, nodes, MAX_DISTANCE, "distance matrix")?;
        let matrix = shared
            .iter()
            .zip(&travel.distance_m)
            .map(|(legs, metres)| {
                legs.iter()
                    .zip(metres)
                    .map(|(leg, metre)| {
                        per_m
                            .checked_mul(*metre)
                            .and_then(|price| price.checked_add(*leg))
                    })
                    .collect::<Option<Vec<i64>>>()
            })
            .collect::<Option<Vec<Vec<i64>>>>()
            .context("leg prices overflow")?;
        prices.insert(mode.clone(), matrix);
    }
    Ok(prices)
}

type Index<'a> = HashMap<&'a str, usize>;

fn index_of<'a>(ids: impl Iterator<Item = &'a String>) -> Index<'a> {
    ids.enumerate()
        .map(|(index, id)| (id.as_str(), index))
        .collect()
}

/// Pair prices of known routes and orders; the kernel leaves out the routes of closed engineers.
fn pair_prices(
    vocabulary: &Vocabulary,
    vehicle_index: &Index,
    order_index: &Index,
) -> Result<Vec<Pair>> {
    let mut pairs = Vec::new();
    for pair in &vocabulary.pairs {
        let vehicle = vehicle_index.get(pair.route.as_str());
        let order = order_index.get(pair.order.as_str());
        if let (Some(&vehicle), Some(&order)) = (vehicle, order) {
            pairs.push(Pair {
                vehicle,
                order,
                price: total(&pair.price, "pair price")?,
            });
        }
    }
    Ok(pairs)
}

fn translate(vocabulary: Vocabulary) -> Result<(Instance, Search, HashMap<String, Vec<String>>)> {
    let Some(first) = vocabulary.travel.values().next() else {
        bail!("travel matrices are empty");
    };
    let nodes = first.distance_m.len();
    let kinds = kinds_of(&vocabulary);
    let sizes = [
        nodes,
        vocabulary.orders.len(),
        vocabulary.routes.len(),
        kinds.len(),
    ];
    let limits = [MAX_NODES, MAX_ORDERS, MAX_VEHICLES, MAX_KINDS];
    if sizes.iter().zip(limits).any(|(size, limit)| *size > limit) {
        bail!(
            "nodes, orders, routes and equipment kinds {sizes:?} are above the limits {limits:?}"
        );
    }
    let distance_m = first.distance_m.clone();
    let leg_cost = leg_prices(&vocabulary, nodes)?;
    let vehicle_index = index_of(vocabulary.routes.iter().map(|route| &route.id));
    let order_index = index_of(vocabulary.orders.iter().map(|order| &order.id));
    let mut orders = Vec::new();
    for order in &vocabulary.orders {
        let allowed = match &order.allowed {
            None => (0..vocabulary.routes.len()).collect(),
            Some(ids) => ids
                .iter()
                .filter_map(|id| vehicle_index.get(id.as_str()).copied())
                .collect(),
        };
        let drop_penalty = match &order.allowed {
            Some(ids) if ids.is_empty() => 0,
            _ => total(&order.drop, &order.id)?,
        };
        let window = order
            .window
            .as_ref()
            .map_or((0, DAY_MIN), |window| (window.start, window.end));
        orders.push(OrderRow {
            id: order.id.clone(),
            node: order.node,
            service: order.service_min,
            tw_start: window.0,
            tw_end: window.1,
            urgent: false,
            urgent_bound: None,
            drop_penalty,
            allowed,
            demand: by_kind(&order.demand, &kinds),
            late_bound: order.soft_upper.as_ref().map(|bound| bound.at),
            late_weight: order.soft_upper.as_ref().map(|bound| bound.per_min),
            home: None,
        });
    }
    let mut vehicles = Vec::new();
    for route in &vocabulary.routes {
        let shift = route
            .window
            .as_ref()
            .map_or((0, DAY_MIN), |window| (window.start, window.end));
        let lunch_rule = route
            .break_rule
            .as_ref()
            .filter(|rule| rule.latest >= shift.0)
            .map(|rule| Lunch {
                earliest: rule.earliest,
                latest: rule.latest,
                duration: rule.minutes,
            });
        vehicles.push(VehicleRow {
            id: route.id.clone(),
            start_node: route.start_node,
            shift_start: shift.0,
            shift_end: shift.1,
            transport: route.mode.clone(),
            capacity: by_kind(&route.capacity, &kinds),
            lunch: false,
            lunch_rule,
            fixed_cost: Some(total(&route.fixed, &route.id)?),
            load_done: route.initial_load_min,
            end_node: None,
            soft_end: route.soft_end.as_ref().map(|bound| SoftEnd {
                at: bound.at,
                weight: bound.per_min,
            }),
            first_visit: match &route.first_visit {
                Some(id) => Some(*order_index.get(id.as_str()).with_context(|| {
                    format!("route {} opens with an unknown order {id}", route.id)
                })?),
                None => None,
            },
        });
    }
    let pairs = pair_prices(&vocabulary, &vehicle_index, &order_index)?;
    let zone_return = match &vocabulary.zone_return {
        Some(zones) => total(&zones.price, "zone_return")?,
        None => 0,
    };
    let zone = vocabulary
        .zone_return
        .map_or_else(|| vec![0; nodes], |zones| zones.zone_of_node);
    let instance = Instance {
        id: vocabulary.id,
        weights: Weights {
            engineer_fixed_cost: 0,
            zone_switch: 0,
            urgent_per_min: 0,
            stability: 0,
            span_per_min: total(&vocabulary.load_spread, "load_spread")?,
            zone_return,
        },
        orders,
        vehicles,
        zone,
        distance_m,
        time_min: vocabulary
            .travel
            .into_iter()
            .map(|(mode, travel)| (mode, travel.time_min))
            .collect(),
        lunch: None,
        leg_cost,
        pairs,
    };
    Ok((instance, vocabulary.search, vocabulary.initial))
}

#[cfg(test)]
mod tests {
    use serde_json::{json, Value};

    use super::*;
    use crate::report::evaluate_assignment;
    use crate::route::route_cost;

    fn routes(pairs: &[(&str, &[&str])]) -> HashMap<String, Vec<String>> {
        pairs
            .iter()
            .map(|(route, orders)| {
                (
                    route.to_string(),
                    orders.iter().map(|id| id.to_string()).collect(),
                )
            })
            .collect()
    }

    fn tiny() -> Value {
        json!({
            "version": 1,
            "id": "tiny",
            "travel": {
                "car": {
                    "time_min": [[0, 10, 20], [10, 0, 15], [20, 15, 0]],
                    "distance_m": [[0, 1000, 2000], [1000, 0, 1500], [2000, 1500, 0]]
                },
                "foot": {
                    "time_min": [[0, 30, 60], [30, 0, 45], [60, 45, 0]],
                    "distance_m": [[0, 800, 1600], [800, 0, 1200], [1600, 1200, 0]]
                }
            },
            "orders": [
                {"id": "a", "node": 0, "service_min": 30, "drop": {"main": 1_000_000}},
                {"id": "b", "node": 1, "service_min": 30, "drop": {"main": 1_000_000}}
            ],
            "routes": [
                {"id": "E1", "mode": "car", "start_node": 2, "fixed": {"main": 100_000}},
                {"id": "E2", "mode": "foot", "start_node": 2}
            ],
            "legs": [{"tier": "main", "matrix": [[0, 0, 0], [0, 0, 0], [7, 0, 0]]}],
            "per_m": {"main": 2},
            "search": {"time_limit_s": 3, "no_improve_s": 2, "seed": 5}
        })
    }

    fn read_value(value: Value) -> Result<Read> {
        read(&value.to_string())
    }

    #[test]
    fn a_leg_costs_the_shared_leg_price_and_the_metre_price_on_the_distance_of_its_transport() {
        let read = read_value(tiny()).unwrap();
        let problem = &read.problem;
        assert_eq!(
            route_cost::<usize>(problem, 0, &[0]),
            Some(100_000 + 7 + 2 * 2000)
        );
        assert_eq!(route_cost::<usize>(problem, 1, &[0]), Some(7 + 2 * 1600));
        assert_eq!(
            route_cost::<usize>(problem, 1, &[0, 1]),
            Some(7 + 2 * 1600 + 2 * 800)
        );
        assert_eq!(
            (
                read.search.time_limit_s,
                read.search.no_improve_s,
                read.search.seed
            ),
            (3, 2, 5)
        );
    }

    #[test]
    fn a_pair_price_is_paid_only_by_its_route() {
        let mut value = tiny();
        value["pairs"] = json!([
            {"route": "E2", "order": "a", "price": {"rating": 900, "main": 100}},
            {"route": "E2", "order": "a", "price": {"main": 5}}
        ]);
        let problem = read_value(value.clone()).unwrap().problem;
        assert_eq!(
            route_cost::<usize>(&problem, 0, &[0]),
            Some(100_000 + 7 + 2 * 2000)
        );
        assert_eq!(
            route_cost::<usize>(&problem, 1, &[0]),
            Some(7 + 2 * 1600 + 1005)
        );
        assert_eq!(route_cost::<usize>(&problem, 1, &[1]), Some(2 * 1200));
    }

    #[test]
    fn a_route_pays_each_minute_its_last_visit_ends_after_the_soft_end() {
        let mut value = tiny();
        value["routes"][1]["soft_end"] = json!({"at": 90, "tier": "main", "per_min": 10});
        let problem = read_value(value).unwrap().problem;
        let alone = 7 + 2 * 1600;
        assert_eq!(route_cost::<usize>(&problem, 1, &[0]), Some(alone));
        let both = alone + 2 * 800 + 10 * (60 + 30 + 30 + 30 - 90);
        assert_eq!(route_cost::<usize>(&problem, 1, &[0, 1]), Some(both));
        assert_eq!(route_cost::<usize>(&problem, 1, &[]), Some(0));
    }

    #[test]
    fn a_pinned_first_visit_opens_its_route_and_leaves_the_search() {
        let mut value = tiny();
        value["routes"][0]["first_visit"] = json!("b");
        let problem = read_value(value.clone()).unwrap().problem;
        let pinned = 100_000 + 2 * 1500;
        assert!(problem.orders[1].allowed_vehicles.is_empty());
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), Some(2 * 1000));

        let served = evaluate_assignment(&problem, &routes(&[("E1", &["b", "a"]), ("E2", &[])]));
        assert!(served.feasible, "{:?}", served.violations);
        assert_eq!(served.cost.total, pinned + 2 * 1000);
        assert_eq!((served.assigned, served.vehicles_used), (2, 1));
        let alone = evaluate_assignment(&problem, &routes(&[("E1", &["b"]), ("E2", &[])]));
        assert_eq!(alone.cost.total, pinned + 1_000_000);
        let behind = evaluate_assignment(&problem, &routes(&[("E1", &["a", "b"]), ("E2", &[])]));
        assert!(!behind.feasible);

        value["routes"][1]["first_visit"] = json!("x");
        assert!(read_value(value).is_err());
    }

    type Plan<'a> = &'a [(&'a str, &'a [&'a str])];

    fn sample() -> Value {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/instances/vocabulary-v1.json");
        serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
    }

    fn assert_kernel_costs(value: Value, cases: &[(Plan, i64)]) {
        let problem = read_value(value).unwrap().problem;
        for &(plan, kernel) in cases {
            let evaluation = evaluate_assignment(&problem, &routes(plan));
            assert!(evaluation.feasible, "{plan:?}: {:?}", evaluation.violations);
            assert_eq!(evaluation.cost.total, kernel, "{plan:?}");
        }
    }

    /// Б6 costs of `instances/vocabulary-v1.json` routes printed by `python/vocabulary_sample.py` (stage2/base e45fa6a).
    #[test]
    fn route_costs_of_the_kernel_sample_match_the_kernel_validator() {
        assert_kernel_costs(
            sample(),
            &[
                (&[("E1", &["a", "b", "d"]), ("E2", &["c"])], 229_940),
                (&[("E1", &["b"]), ("E2", &["c", "a", "d"])], 244_050),
                (&[("E1", &["d", "b"]), ("E2", &["c", "a"])], 241_260),
                (&[("E1", &[]), ("E2", &["c"])], 2_607_120),
            ],
        );
    }

    #[test]
    fn ids_of_routes_outside_the_instance_are_ignored_and_their_orders_still_pay_the_drop_price() {
        let mut value = sample();
        value["orders"][0]["allowed"] = json!([]);
        value["orders"][1]["allowed"] = json!(["E1", "E3"]);
        value["orders"][3]["allowed"] = json!(["E3"]);
        let pairs = value["pairs"].as_array_mut().unwrap();
        pairs.push(json!({"route": "E3", "order": "a", "price": {"main": 5}}));
        pairs.push(json!({"route": "E1", "order": "x", "price": {"main": 5}}));
        assert_kernel_costs(
            value,
            &[
                (&[("E1", &["b"]), ("E2", &["c"])], 720_140),
                (&[("E1", &[]), ("E2", &["c"])], 1_607_120),
            ],
        );
    }

    #[test]
    fn a_route_whose_first_visit_cannot_open_it_stays_empty_and_the_order_stays_in_the_search() {
        let without_c: (Plan, i64) = (&[("E1", &["a", "b", "d"])], 2_122_880);
        let c_on_e1: (Plan, i64) = (&[("E1", &["c", "b"])], 1_621_694);
        let reasons = [
            (
                "orders",
                2,
                "window",
                json!({"start": 480, "end": 485}),
                vec![without_c],
            ),
            (
                "orders",
                2,
                "allowed",
                json!(["E1"]),
                vec![without_c, c_on_e1],
            ),
            (
                "routes",
                1,
                "capacity",
                json!({"cable": 1}),
                vec![without_c, c_on_e1],
            ),
            ("routes", 0, "first_visit", json!("c"), vec![c_on_e1]),
        ];
        for (list, index, field, changed, cases) in reasons {
            let mut value = sample();
            value[list][index][field] = changed;
            let problem = read_value(value.clone()).unwrap().problem;
            let opened = evaluate_assignment(&problem, &routes(&[("E1", &["b"]), ("E2", &["a"])]));
            assert!(!opened.feasible, "{field}");
            assert_kernel_costs(value, &cases);
        }
    }

    fn with_break(earliest: i32, latest: i32, minutes: i32) -> Value {
        let mut value = sample();
        value["routes"][1]["break_rule"] =
            json!({"earliest": earliest, "latest": latest, "minutes": minutes});
        value
    }

    #[test]
    fn a_pinned_route_takes_its_break_where_the_kernel_validator_puts_it() {
        let mut wait = with_break(480, 700, 15);
        wait["orders"][2]["window"] = json!({"start": 530, "end": 900});
        assert_kernel_costs(
            wait.clone(),
            &[
                (&[("E1", &["b"]), ("E2", &["c", "a", "d"])], 245_550),
                (&[("E1", &["b"]), ("E2", &["c", "a"])], 735_760),
                (&[("E1", &["b"]), ("E2", &["c", "d", "a"])], 247_468),
                (&[("E1", &["a", "b", "d"]), ("E2", &["c"])], 229_940),
            ],
        );
        let mut tight = wait;
        tight["routes"][1]["break_rule"]["latest"] = json!(600);
        tight["orders"][0]["window"] = json!({"start": 540, "end": 615});
        tight["orders"][0]["allowed"] = json!(["E2"]);
        assert_kernel_costs(
            tight,
            &[
                (&[("E1", &["d", "b"]), ("E2", &["c", "a"])], 242_760),
                (&[("E1", &["d", "b"]), ("E2", &["c"])], 1_227_170),
            ],
        );
        let mut tie = with_break(480, 600, 30);
        tie["orders"][2]["soft_upper"] = json!({"at": 500, "tier": "main", "per_min": 10});
        assert_kernel_costs(
            tie,
            &[
                (&[("E1", &["a", "b", "d"]), ("E2", &["c"])], 230_240),
                (&[("E1", &["b"]), ("E2", &["c", "a", "d"])], 245_850),
                (&[("E1", &["d", "b"]), ("E2", &["c", "a"])], 243_060),
            ],
        );
        let mut switch = with_break(480, 700, 45);
        switch["orders"][0]["window"] = json!({"start": 540, "end": 620});
        assert_kernel_costs(
            switch,
            &[
                (&[("E1", &["b"]), ("E2", &["c"])], 1_720_140),
                (&[("E1", &["b"]), ("E2", &["c", "a"])], 734_260),
                (&[("E1", &["b"]), ("E2", &["c", "a", "d"])], 244_050),
                (&[("E1", &["b"]), ("E2", &["c", "d"])], 1_228_698),
                (&[("E1", &["a", "b"]), ("E2", &["c", "d"])], 231_260),
            ],
        );
        assert_kernel_costs(
            with_break(520, 700, 15),
            &[
                (&[("E1", &["b"]), ("E2", &["c"])], 1_720_140),
                (&[("E1", &["b"]), ("E2", &["c", "a", "d"])], 244_800),
                (&[("E1", &["d", "b"]), ("E2", &["c", "a"])], 242_010),
            ],
        );
    }

    #[test]
    fn a_route_whose_break_fits_neither_before_nor_after_its_first_visit_stays_empty() {
        let evening = with_break(960, 1000, 90);
        let problem = read_value(evening.clone()).unwrap().problem;
        let opened = routes(&[("E1", &["a", "b", "d"]), ("E2", &["c"])]);
        assert!(!evaluate_assignment(&problem, &opened).feasible);
        assert_kernel_costs(
            evening,
            &[
                (&[("E1", &["c", "b"])], 1_621_694),
                (&[("E1", &["a", "b", "d"])], 2_122_880),
            ],
        );
    }

    #[test]
    fn a_pinned_route_pays_the_soft_end_minutes_of_its_first_visit() {
        let mut value = sample();
        value["routes"][1]["soft_end"] = json!({"at": 500, "tier": "main", "per_min": 10});
        assert_kernel_costs(
            value,
            &[
                (&[("E1", &["a", "b", "d"]), ("E2", &["c"])], 230_340),
                (&[("E1", &["b"]), ("E2", &["c", "a", "d"])], 245_600),
                (&[("E1", &["d", "b"]), ("E2", &["c", "a"])], 242_360),
                (&[("E1", &[]), ("E2", &["c"])], 2_607_520),
            ],
        );
    }

    #[test]
    fn an_answer_that_breaks_the_rules_is_evaluated_without_overflow() {
        let mut value = tiny();
        value["orders"][1]["window"] = json!({"start": 0, "end": 700});
        value["orders"][1]["soft_upper"] =
            json!({"at": 700, "tier": "main", "per_min": 1_i64 << 61});
        value["routes"][1]["window"] = json!({"start": 800, "end": 850});
        value["routes"][1]["soft_end"] = json!({"at": 850, "tier": "main", "per_min": 1_i64 << 60});
        value["legs"][0]["matrix"][0][0] = json!(1_i64 << 59);
        let problem = read_value(value).unwrap().problem;
        let repeated = vec!["a"; 20];
        let plans: [Plan; 2] = [&[("E2", &["b", "a"])], &[("E1", &repeated)]];
        for plan in plans {
            let evaluation = evaluate_assignment(&problem, &routes(plan));
            assert!(!evaluation.feasible, "{plan:?}");
        }
    }

    #[test]
    fn sizes_above_the_limits_are_refused_before_tables_are_built() {
        let rows = |count: usize| json!(vec![Vec::<i64>::new(); count]);
        let mut nodes = tiny();
        nodes["travel"]["car"] = json!({"time_min": rows(1001), "distance_m": rows(1001)});
        let mut orders = tiny();
        orders["orders"] = (0..1001)
            .map(|index| json!({"id": format!("o{index}"), "node": 0, "service_min": 1}))
            .collect();
        let mut routes = tiny();
        routes["routes"] = (0..257)
            .map(|index| json!({"id": format!("E{index}"), "mode": "car", "start_node": 0}))
            .collect();
        let mut kinds = tiny();
        kinds["orders"][0]["demand"] = json!({"k0": 0, "k1": 0, "k2": 0, "k3": 0, "k4": 0});
        for value in [nodes, orders, routes, kinds] {
            let error = read_value(value).err().unwrap().to_string();
            assert!(error.contains("above the limits"), "{error}");
        }
    }

    #[test]
    fn prices_of_folded_strict_tiers_fit_while_the_cost_bound_stays_in_range() {
        let mut value = tiny();
        value["orders"][0]["drop"] = json!({"emergency": 170_000_000_000_000_i64});
        value["orders"][1]["drop"] = json!({"coverage": 26_000_000_000_i64});
        value["routes"][0]["fixed"] = json!({"engineers": 2_000_000});
        let read = read_value(value.clone()).unwrap();
        assert_eq!(read.problem.spots[0].penalty, 170_000_000_000_000);

        value["orders"][0]["drop"] = json!({"emergency": 1_i64 << 61, "coverage": 1_i64 << 61});
        assert!(read_value(value.clone()).is_err());
        value["orders"][0]["drop"] = json!({"emergency": i64::MAX, "coverage": 1});
        assert!(read_value(value).is_err());
    }
}
