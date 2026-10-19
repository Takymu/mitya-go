use std::collections::{HashMap, HashSet};
use std::fmt;

use anyhow::{bail, Context, Result};
use clap::ValueEnum;
use serde::Deserialize;

use crate::meter::{Table, COST, DISTANCE, TIME};
use crate::route::{begin_after_lunch, lunch_after_last};

pub const MAX_KINDS: usize = 4;
pub const MAX_NODES: usize = 1_000;
pub const MAX_ORDERS: usize = 1_000;
pub const MAX_VEHICLES: usize = 256;
pub const MAX_TIME: i32 = 1_000_000;
const MAX_EQUIPMENT: i32 = 1_000_000;
pub const MAX_DISTANCE: i64 = 1_000_000_000;
/// Ceiling of the cost bound of an instance, so that totals, their changes and slack stay inside i64.
pub const MAX_TOTAL: i64 = 1 << 62;

/// Objective of the search.
#[derive(Clone, Copy, Debug, PartialEq, Eq, ValueEnum)]
#[value(rename_all = "snake_case")]
pub enum Objective {
    MinEngineers,
    MinDistance,
    Balanced,
}

impl fmt::Display for Objective {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Objective::MinEngineers => write!(formatter, "min_engineers"),
            Objective::MinDistance => write!(formatter, "min_distance"),
            Objective::Balanced => write!(formatter, "balanced"),
        }
    }
}

#[derive(Deserialize, Clone)]
pub struct Weights {
    pub engineer_fixed_cost: i64,
    pub zone_switch: i64,
    pub urgent_per_min: i64,
    #[serde(default)]
    pub stability: i64,
    #[serde(default)]
    pub span_per_min: i64,
    #[serde(default)]
    pub zone_return: i64,
}

/// Lunch break rule: a break of fixed length that must start inside a window.
#[derive(Deserialize, Clone, Copy)]
pub struct Lunch {
    pub earliest: i32,
    pub latest: i32,
    pub duration: i32,
}

#[derive(Deserialize)]
pub struct OrderRow {
    pub id: String,
    pub node: usize,
    pub service: i32,
    pub tw_start: i32,
    pub tw_end: i32,
    pub urgent: bool,
    pub urgent_bound: Option<i32>,
    pub drop_penalty: i64,
    pub allowed: Vec<usize>,
    pub demand: Vec<i32>,
    #[serde(default)]
    pub late_bound: Option<i32>,
    #[serde(default)]
    pub late_weight: Option<i64>,
    #[serde(default)]
    pub home: Option<i64>,
}

#[derive(Deserialize)]
pub struct VehicleRow {
    pub id: String,
    pub start_node: usize,
    pub shift_start: i32,
    pub shift_end: i32,
    pub transport: String,
    pub capacity: Vec<i32>,
    #[serde(default)]
    pub lunch: bool,
    /// Lunch rule of this vehicle; it replaces the instance rule and the flag.
    #[serde(default)]
    pub lunch_rule: Option<Lunch>,
    /// Cost of using this vehicle; it replaces the instance weight.
    #[serde(default)]
    pub fixed_cost: Option<i64>,
    /// Minutes of travel and service the vehicle has already done today.
    #[serde(default)]
    pub load_done: i32,
    /// Node where the route must end before the shift ends; the route is open when absent.
    #[serde(default)]
    pub end_node: Option<usize>,
    /// Price of each minute the last visit ends after a minute of the day.
    #[serde(skip)]
    pub soft_end: Option<SoftEnd>,
    /// Order the route must open with.
    #[serde(skip)]
    pub first_visit: Option<usize>,
}

/// Soft end of a route: weight per minute the last visit ends after the minute `at`.
#[derive(Clone, Copy)]
pub struct SoftEnd {
    pub at: i32,
    pub weight: i64,
}

/// Instance exactly as exported by the Python bridge.
#[derive(Deserialize)]
pub struct Instance {
    pub id: String,
    pub weights: Weights,
    pub orders: Vec<OrderRow>,
    pub vehicles: Vec<VehicleRow>,
    pub zone: Vec<i64>,
    pub distance_m: Vec<Vec<i64>>,
    pub time_min: HashMap<String, Vec<Vec<i32>>>,
    #[serde(default)]
    pub lunch: Option<Lunch>,
    /// Price of every leg by transport kind; when empty a leg costs its distance plus the zone switch.
    #[serde(skip)]
    pub leg_cost: HashMap<String, Vec<Vec<i64>>>,
    /// Prices of giving an order to a vehicle, added up when a pair repeats.
    #[serde(skip)]
    pub pairs: Vec<Pair>,
}

/// Price of serving an order by a vehicle.
pub struct Pair {
    pub vehicle: usize,
    pub order: usize,
    pub price: i64,
}

/// Order data prepared for the search.
#[derive(Clone)]
pub struct Order {
    pub id: String,
    pub node: usize,
    pub service: i32,
    pub tw_start: i32,
    pub tw_end: i32,
    pub late_weight: i64,
    pub late_bound: i32,
    pub penalty: i64,
    pub demand: [i32; MAX_KINDS],
    pub allowed: Vec<bool>,
    pub allowed_vehicles: Vec<usize>,
    pub reachable: Vec<usize>,
}

/// Compact order data for the hot loops.
#[derive(Clone, Copy)]
pub struct Spot {
    pub node: usize,
    pub service: i32,
    pub tw_start: i32,
    pub tw_end: i32,
    pub late_bound: i32,
    pub late_weight: i64,
    pub penalty: i64,
}

impl Spot {
    /// Lateness cost of starting the order at the given minute.
    #[inline(always)]
    pub fn late_cost(&self, begin: i32) -> i64 {
        self.late_weight * i64::from((begin - self.late_bound).max(0))
    }
}

/// Vehicle data prepared for the search.
#[derive(Clone)]
pub struct Vehicle {
    pub id: String,
    pub start_node: usize,
    pub shift_start: i32,
    pub shift_end: i32,
    pub transport: usize,
    pub leg: usize,
    pub capacity: [i32; MAX_KINDS],
    pub lunch: Option<Lunch>,
    /// Price of using the route; a pinned route pays here how its orders change the pinned price.
    pub fixed_cost: i64,
    pub load_done: i32,
    pub end_node: Option<usize>,
    pub soft_end: Option<SoftEnd>,
    /// Pinned order served before the route the search builds; start and shift begin after it.
    pub first: Option<usize>,
    /// Minutes of travel and service of the pinned order.
    pub pinned_load: i32,
    /// Start node before the pinned order, whose zone the route has already been in.
    pub came_from: Option<usize>,
    /// Start of a route that took its break on the way to the pinned order and may also take it later.
    pub early: Option<Early>,
    way_home: Vec<(i32, i64)>,
}

/// Minute a pinned order ends when the break comes before it, and the lateness it adds to the order.
#[derive(Clone, Copy)]
pub struct Early {
    pub clock: i32,
    pub cost: i64,
}

impl Vehicle {
    /// Price of a route whose last visit ends at the given minute.
    #[inline(always)]
    pub fn end_cost(&self, finish: i32) -> i64 {
        self.soft_end.map_or(0, |soft| {
            soft.weight
                .saturating_mul(i64::from((finish - soft.at).max(0)))
        })
    }

    /// Minutes from a node to the end of a closed route; zero for an open route.
    #[inline(always)]
    pub fn home_time(&self, node: usize) -> i32 {
        self.way_home.get(node).map_or(0, |way| way.0)
    }

    /// Cost of the leg from a node to the end of a closed route; zero for an open route.
    #[inline(always)]
    pub fn home_cost(&self, node: usize) -> i64 {
        self.way_home.get(node).map_or(0, |way| way.1)
    }
}

/// Instance plus objective and derived tables.
#[derive(Clone)]
pub struct Problem {
    pub region: String,
    pub orders: Vec<Order>,
    pub spots: Vec<Spot>,
    pub vehicles: Vec<Vehicle>,
    pub weights: Weights,
    pub distance: Table<i64, DISTANCE>,
    pub zone: Vec<i64>,
    pub leg_cost: Vec<Table<i64, COST>>,
    pub travel_time: Vec<Table<i32, TIME>>,
    pub node_count: usize,
    pub neighbors: Vec<Vec<usize>>,
    /// Price of each order and vehicle pair, order by order; empty when no pair has a price.
    pub pair: Vec<i64>,
    pub span_weight: i64,
    pub zone_return: i64,
    pub zone_bit: Vec<u64>,
    pub zoned: bool,
    /// Price of the pinned first visits, the same in every plan.
    pub pinned_cost: i64,
}

/// Dense pair prices: the legacy surcharge away from the previous engineer plus the given pair prices.
fn pair_table(instance: &Instance) -> Vec<i64> {
    let fleet = instance.vehicles.len();
    let stability = instance.weights.stability;
    let homed = stability > 0 && instance.orders.iter().any(|order| order.home.is_some());
    if !homed && instance.pairs.is_empty() {
        return Vec::new();
    }
    let mut table = vec![0; instance.orders.len() * fleet];
    for (order, row) in instance.orders.iter().enumerate() {
        let Some(home) = row.home.filter(|_| stability > 0) else {
            continue;
        };
        for vehicle in (0..fleet).filter(|&vehicle| vehicle as i64 != home) {
            table[order * fleet + vehicle] = stability;
        }
    }
    for pair in &instance.pairs {
        table[pair.order * fleet + pair.vehicle] += pair.price;
    }
    table
}

fn zone_bits(zone: &[i64], zone_return: i64) -> Result<Vec<u64>> {
    if zone_return == 0 {
        return Ok(Vec::new());
    }
    let mut known: Vec<i64> = zone.to_vec();
    known.sort_unstable();
    known.dedup();
    if known.len() > u64::BITS as usize {
        bail!("zone_return supports at most {} zones", u64::BITS);
    }
    Ok(zone
        .iter()
        .map(|value| 1u64 << known.binary_search(value).unwrap_or(0))
        .collect())
}

fn pack_kinds(values: &[i32], what: &str) -> Result<[i32; MAX_KINDS]> {
    if values.len() > MAX_KINDS {
        bail!("{what} has more than {MAX_KINDS} equipment kinds");
    }
    if values
        .iter()
        .any(|&value| !(0..=MAX_EQUIPMENT).contains(&value))
    {
        bail!("{what} equipment values must be between 0 and {MAX_EQUIPMENT}");
    }
    let mut packed = [0; MAX_KINDS];
    packed[..values.len()].copy_from_slice(values);
    Ok(packed)
}

impl Objective {
    /// Instance with only the cost terms of this objective: engineers for min_engineers, load span for balanced.
    fn applied(self, mut instance: Instance) -> Instance {
        for order in &mut instance.orders {
            if order.allowed.is_empty() {
                order.drop_penalty = 0;
            }
        }
        if self != Objective::MinEngineers {
            instance.weights.engineer_fixed_cost = 0;
            for vehicle in &mut instance.vehicles {
                vehicle.fixed_cost = None;
            }
        }
        if self != Objective::Balanced {
            instance.weights.span_per_min = 0;
        }
        instance
    }
}

fn leg_tables(
    instance: &Instance,
    transports: &[String],
    distance: &Table<i64, DISTANCE>,
) -> Vec<Table<i64, COST>> {
    if !instance.leg_cost.is_empty() {
        return transports
            .iter()
            .map(|name| instance.leg_cost[name].iter().flatten().copied().collect())
            .collect();
    }
    let node_count = instance.distance_m.len();
    let table = (0..node_count * node_count)
        .map(|cell| {
            let (from, to) = (cell / node_count, cell % node_count);
            let switch = instance.zone[from] != instance.zone[to];
            distance[cell]
                + if switch {
                    instance.weights.zone_switch
                } else {
                    0
                }
        })
        .collect();
    vec![table]
}

impl Problem {
    /// Builds a problem from a legacy instance priced by an objective.
    pub fn new(instance: Instance, objective: Objective) -> Result<Self> {
        validate_instance(&instance)?;
        Self::from_data(objective.applied(instance))
    }

    /// Builds a problem whose cost terms all come from the instance data.
    pub fn from_data(instance: Instance) -> Result<Self> {
        validate_instance(&instance)?;
        let node_count = instance.distance_m.len();
        let vehicle_count = instance.vehicles.len();
        let mut transports: Vec<String> = instance.time_min.keys().cloned().collect();
        transports.sort();
        let travel_time: Vec<Table<i32, TIME>> = transports
            .iter()
            .map(|name| instance.time_min[name].iter().flatten().copied().collect())
            .collect();
        let distance: Table<i64, DISTANCE> =
            instance.distance_m.iter().flatten().copied().collect();
        let leg_cost = leg_tables(&instance, &transports, &distance);

        let mut orders = Vec::new();
        for row in &instance.orders {
            let mut allowed = vec![false; vehicle_count];
            for &vehicle in &row.allowed {
                allowed[vehicle] = true;
            }
            let urgent_weight = if row.urgent {
                instance.weights.urgent_per_min
            } else {
                0
            };
            orders.push(Order {
                id: row.id.clone(),
                node: row.node,
                service: row.service,
                tw_start: row.tw_start,
                tw_end: row.tw_end,
                late_weight: row.late_weight.unwrap_or(urgent_weight),
                late_bound: row.late_bound.or(row.urgent_bound).unwrap_or(0),
                penalty: row.drop_penalty,
                demand: pack_kinds(&row.demand, &row.id)?,
                allowed,
                allowed_vehicles: row.allowed.clone(),
                reachable: Vec::new(),
            });
        }
        let mut vehicles = Vec::new();
        for row in &instance.vehicles {
            let transport = transports
                .iter()
                .position(|name| *name == row.transport)
                .with_context(|| format!("unknown transport {}", row.transport))?;
            let leg = if leg_cost.len() == 1 { 0 } else { transport };
            vehicles.push(Vehicle {
                id: row.id.clone(),
                start_node: row.start_node,
                shift_start: row.shift_start,
                shift_end: row.shift_end,
                transport,
                leg,
                capacity: pack_kinds(&row.capacity, &row.id)?,
                lunch: row.lunch_rule.or(instance.lunch.filter(|_| row.lunch)),
                fixed_cost: row
                    .fixed_cost
                    .unwrap_or(instance.weights.engineer_fixed_cost),
                load_done: row.load_done,
                end_node: row.end_node,
                soft_end: row.soft_end,
                first: None,
                pinned_load: 0,
                came_from: None,
                early: None,
                way_home: row.end_node.map_or_else(Vec::new, |end| {
                    (0..node_count)
                        .map(|node| node * node_count + end)
                        .map(|cell| (travel_time[transport][cell], leg_cost[leg][cell]))
                        .collect()
                }),
            });
        }
        let span_weight = instance.weights.span_per_min;
        let pair = pair_table(&instance);
        let zone_return = instance.weights.zone_return;
        let zone_bit = zone_bits(&instance.zone, zone_return)?;
        let zoned = orders
            .iter()
            .any(|order| instance.zone[order.node] != instance.zone[orders[0].node]);
        let pins: Vec<(usize, usize)> = instance
            .vehicles
            .iter()
            .enumerate()
            .filter_map(|(vehicle, row)| row.first_visit.map(|order| (vehicle, order)))
            .collect();
        let mut problem = Problem {
            region: instance.id,
            orders,
            spots: Vec::new(),
            vehicles,
            weights: instance.weights,
            distance,
            zone: instance.zone,
            leg_cost,
            travel_time,
            node_count,
            neighbors: Vec::new(),
            pair,
            span_weight,
            zone_return,
            zone_bit,
            zoned,
            pinned_cost: 0,
        };
        for (vehicle, order) in pins {
            problem.pin_first_visit(vehicle, order);
        }
        problem.spots = problem
            .orders
            .iter()
            .map(|order| Spot {
                node: order.node,
                service: order.service,
                tw_start: order.tw_start,
                tw_end: order.tw_end,
                late_bound: order.late_bound,
                late_weight: order.late_weight,
                penalty: order.penalty,
            })
            .collect();
        problem.build_neighborhoods();
        problem.mark_reachable();
        Ok(problem)
    }

    /// Serves a pinned first visit before the search, with the break where the kernel validator puts it.
    fn pin_first_visit(&mut self, vehicle: usize, order: usize) {
        let fleet = self.vehicles.len();
        let data = &self.vehicles[vehicle];
        let row = &self.orders[order];
        let cell = data.start_node * self.node_count + row.node;
        let travel = self.travel_time[data.transport][cell];
        let in_time = |begin: &i32| *begin <= row.tw_end && begin + row.service <= data.shift_end;
        let later = Some((data.shift_start + travel).max(row.tw_start))
            .filter(in_time)
            .and_then(|begin| {
                let finish = begin + row.service;
                let end = match &data.lunch {
                    Some(rule) => lunch_after_last(finish, rule)?,
                    None => finish,
                };
                (end <= data.shift_end).then_some((begin, end))
            });
        let early = data
            .lunch
            .and_then(|rule| begin_after_lunch(data.shift_start, travel, row.tw_start, &rule))
            .filter(in_time)
            .map(|begin| (begin, begin + row.service));
        let alone = match (early, later) {
            (Some(early), Some(later)) if later.1 < early.1 => Some(later),
            (early, later) => early.or(later),
        };
        let fits = row.allowed[vehicle]
            && data.end_node.is_none()
            && (0..MAX_KINDS).all(|kind| row.demand[kind] <= data.capacity[kind]);
        let Some((alone, _)) = alone.filter(|_| fits) else {
            self.close_route(vehicle);
            return;
        };
        let late = |begin: i32| row.late_weight * i64::from((begin - row.late_bound).max(0));
        let alone_cost = late(alone) + data.end_cost(alone + row.service);
        self.pinned_cost += self.leg_cost[data.leg][cell]
            + self.surcharge(order, vehicle)
            + data.fixed_cost
            + alone_cost;
        let (begin, lunch) = later.map_or((alone, None), |(begin, _)| (begin, data.lunch));
        let offset = late(begin) - alone_cost;
        let early = early
            .filter(|_| later.is_some())
            .map(|(early, finish)| Early {
                clock: finish,
                cost: late(early) - late(begin),
            });
        let (demand, node, service) = (row.demand, row.node, row.service);
        let data = &mut self.vehicles[vehicle];
        for (capacity, need) in data.capacity.iter_mut().zip(demand) {
            *capacity -= need;
        }
        data.fixed_cost = offset;
        data.pinned_load = travel + service;
        data.came_from = Some(data.start_node);
        data.start_node = node;
        data.shift_start = begin + service;
        data.lunch = lunch;
        data.early = early;
        data.first = Some(order);
        let row = &mut self.orders[order];
        row.allowed = vec![false; fleet];
        row.allowed_vehicles.clear();
        row.penalty = 0;
    }

    /// Keeps a route empty: the kernel lets a route stay empty instead of opening with its first visit.
    fn close_route(&mut self, vehicle: usize) {
        for order in &mut self.orders {
            order.allowed[vehicle] = false;
            order.allowed_vehicles.retain(|&other| other != vehicle);
        }
    }

    /// Price of giving an order to a vehicle.
    #[inline(always)]
    pub fn surcharge(&self, order: usize, vehicle: usize) -> i64 {
        if self.pair.is_empty() {
            0
        } else {
            self.pair[order * self.vehicles.len() + vehicle]
        }
    }

    /// Distance in meters between two nodes.
    pub fn distance_between(&self, from: usize, to: usize) -> i64 {
        self.distance[from * self.node_count + to]
    }

    fn mark_reachable(&mut self) {
        let count = self.node_count;
        for index in 0..self.orders.len() {
            let spot = self.spots[index];
            let reachable = self.orders[index]
                .allowed_vehicles
                .iter()
                .copied()
                .filter(|&vehicle| {
                    let data = &self.vehicles[vehicle];
                    let travel = &self.travel_time[data.transport];
                    let nearest = (0..count)
                        .map(|from| travel[from * count + spot.node])
                        .min()
                        .unwrap_or(0);
                    let begin = (data.shift_start + nearest).max(spot.tw_start);
                    begin <= spot.tw_end && begin + spot.service <= data.shift_end
                })
                .collect();
            self.orders[index].reachable = reachable;
        }
    }

    /// Copy of the problem with another price of a return to a zone already left.
    pub fn with_zone_return(&self, zone_return: i64) -> Problem {
        let mut copy = self.clone();
        copy.zone_return = zone_return;
        copy
    }

    fn build_neighborhoods(&mut self) {
        let count = self.orders.len();
        let mut neighbors = Vec::with_capacity(count);
        for from in 0..count {
            let mut others: Vec<usize> = (0..count).filter(|&to| to != from).collect();
            others.sort_by_key(|&to| {
                (
                    self.distance_between(self.orders[from].node, self.orders[to].node),
                    to,
                )
            });
            neighbors.push(others);
        }
        self.neighbors = neighbors;
    }
}

fn valid_time(value: i32) -> bool {
    (0..=MAX_TIME).contains(&value)
}

fn valid_lunch(lunch: &Lunch) -> bool {
    valid_time(lunch.earliest)
        && valid_time(lunch.latest)
        && lunch.earliest <= lunch.latest
        && (1..=MAX_TIME).contains(&lunch.duration)
}

fn validate_instance(instance: &Instance) -> Result<()> {
    let nodes = instance.distance_m.len();
    if instance.id.trim().is_empty() {
        bail!("instance id is empty");
    }
    if !(1..=MAX_NODES).contains(&nodes) {
        bail!("distance matrix must have 1 to {MAX_NODES} nodes");
    }
    if !(1..=MAX_ORDERS).contains(&instance.orders.len()) {
        bail!("orders must contain 1 to {MAX_ORDERS} entries");
    }
    if !(1..=MAX_VEHICLES).contains(&instance.vehicles.len()) {
        bail!("vehicles must contain 1 to {MAX_VEHICLES} entries");
    }
    if instance.zone.len() != nodes || instance.distance_m.iter().any(|row| row.len() != nodes) {
        bail!("zone and distance matrix dimensions must match node count {nodes}");
    }
    if instance
        .distance_m
        .iter()
        .flatten()
        .any(|&value| !(0..=MAX_DISTANCE).contains(&value))
    {
        bail!("distance values must be between 0 and {MAX_DISTANCE}");
    }
    if instance.time_min.is_empty() {
        bail!("time matrices are empty");
    }
    for (transport, matrix) in &instance.time_min {
        if transport.trim().is_empty()
            || matrix.len() != nodes
            || matrix.iter().any(|row| row.len() != nodes)
        {
            bail!("time matrix {transport:?} must be square with {nodes} nodes");
        }
        if matrix.iter().flatten().any(|&value| !valid_time(value)) {
            bail!("time matrix {transport:?} values must be between 0 and {MAX_TIME}");
        }
    }
    for (name, value) in [
        ("engineer_fixed_cost", instance.weights.engineer_fixed_cost),
        ("zone_switch", instance.weights.zone_switch),
        ("urgent_per_min", instance.weights.urgent_per_min),
        ("stability", instance.weights.stability),
        ("span_per_min", instance.weights.span_per_min),
        ("zone_return", instance.weights.zone_return),
    ] {
        if value < 0 {
            bail!("weight {name} must not be negative");
        }
    }
    if instance.lunch.is_some_and(|lunch| !valid_lunch(&lunch)) {
        bail!("lunch must have a valid start window and a positive duration");
    }
    let mut vehicle_ids = HashSet::new();
    for vehicle in &instance.vehicles {
        if vehicle.id.trim().is_empty() || !vehicle_ids.insert(vehicle.id.as_str()) {
            bail!("vehicle ids must be nonempty and unique: {:?}", vehicle.id);
        }
        if vehicle.start_node >= nodes {
            bail!("vehicle {} start_node is outside the matrices", vehicle.id);
        }
        if vehicle.end_node.is_some_and(|node| node >= nodes) {
            bail!("vehicle {} end_node is outside the matrices", vehicle.id);
        }
        if !valid_time(vehicle.shift_start)
            || !valid_time(vehicle.shift_end)
            || vehicle.shift_start > vehicle.shift_end
        {
            bail!("vehicle {} has an invalid shift", vehicle.id);
        }
        if vehicle
            .soft_end
            .is_some_and(|soft| !valid_time(soft.at) || soft.weight < 0)
        {
            bail!("vehicle {} has an invalid soft end", vehicle.id);
        }
        if vehicle
            .first_visit
            .is_some_and(|order| order >= instance.orders.len())
        {
            bail!("vehicle {} has an unknown first visit", vehicle.id);
        }
        if vehicle.fixed_cost.is_some_and(|cost| cost < 0) {
            bail!("vehicle {} fixed_cost must not be negative", vehicle.id);
        }
        if !valid_time(vehicle.load_done) {
            bail!(
                "vehicle {} load_done must be between 0 and {MAX_TIME}",
                vehicle.id
            );
        }
        if !instance.time_min.contains_key(&vehicle.transport) {
            bail!(
                "vehicle {} uses unknown transport {:?}",
                vehicle.id,
                vehicle.transport
            );
        }
        if vehicle.lunch && instance.lunch.is_none() && vehicle.lunch_rule.is_none() {
            bail!(
                "vehicle {} needs lunch but the instance has no lunch rule",
                vehicle.id
            );
        }
        if vehicle.lunch_rule.is_some_and(|lunch| !valid_lunch(&lunch)) {
            bail!(
                "vehicle {} lunch must have a valid start window and a positive duration",
                vehicle.id
            );
        }
        pack_kinds(&vehicle.capacity, &vehicle.id)?;
    }
    let mut order_ids = HashSet::new();
    for order in &instance.orders {
        if order.id.trim().is_empty() || !order_ids.insert(order.id.as_str()) {
            bail!("order ids must be nonempty and unique: {:?}", order.id);
        }
        if order.node >= nodes {
            bail!("order {} node is outside the matrices", order.id);
        }
        if !valid_time(order.service)
            || !valid_time(order.tw_start)
            || !valid_time(order.tw_end)
            || order.tw_start > order.tw_end
        {
            bail!("order {} has an invalid service time or window", order.id);
        }
        if order.urgent_bound.is_some_and(|bound| !valid_time(bound)) {
            bail!("order {} has an invalid urgent bound", order.id);
        }
        if order.late_bound.is_some_and(|bound| !valid_time(bound)) {
            bail!("order {} has an invalid late bound", order.id);
        }
        if order.late_weight.is_some_and(|weight| weight < 0) {
            bail!("order {} late_weight must not be negative", order.id);
        }
        if order
            .home
            .is_some_and(|home| home >= instance.vehicles.len() as i64)
        {
            bail!("order {} has a home vehicle outside the fleet", order.id);
        }
        if order.drop_penalty < 0 {
            bail!("order {} drop_penalty must not be negative", order.id);
        }
        let mut allowed = HashSet::new();
        for &vehicle in &order.allowed {
            if vehicle >= instance.vehicles.len() || !allowed.insert(vehicle) {
                bail!(
                    "order {} has an invalid or duplicate allowed vehicle index",
                    order.id
                );
            }
        }
        pack_kinds(&order.demand, &order.id)?;
    }
    if instance
        .leg_cost
        .values()
        .flatten()
        .flatten()
        .any(|&cost| cost < 0)
    {
        bail!("leg prices must not be negative");
    }
    for pair in &instance.pairs {
        if pair.vehicle >= instance.vehicles.len()
            || pair.order >= instance.orders.len()
            || pair.price < 0
        {
            bail!("pair prices need a known vehicle and order and a nonnegative price");
        }
    }
    let bound = cost_bound(instance);
    if bound > i128::from(MAX_TOTAL) {
        bail!("a plan could cost up to {bound}, above the limit {MAX_TOTAL}");
    }
    Ok(())
}

/// Upper bound of the cost of any feasible plan as the search adds it up; every visit starts by its window end.
fn cost_bound(instance: &Instance) -> i128 {
    let weights = &instance.weights;
    let longest_leg = match instance.leg_cost.values().flatten().flatten().max() {
        Some(&leg) => i128::from(leg),
        None => {
            let distance = instance
                .distance_m
                .iter()
                .flatten()
                .max()
                .copied()
                .unwrap_or(0);
            i128::from(distance) + i128::from(weights.zone_switch)
        }
    };
    let homes = instance
        .vehicles
        .iter()
        .filter(|vehicle| vehicle.end_node.is_some())
        .count();
    let visits = i128::try_from(instance.orders.len() + homes).unwrap_or(i128::MAX);
    let orders = i128::try_from(instance.orders.len()).unwrap_or(i128::MAX);
    let paired: i128 = instance
        .pairs
        .iter()
        .map(|pair| i128::from(pair.price))
        .sum();
    let mut bound = longest_leg * visits
        + i128::from(weights.stability) * orders
        + paired
        + i128::from(weights.zone_return) * visits;
    for order in &instance.orders {
        let urgent = if order.urgent {
            weights.urgent_per_min
        } else {
            0
        };
        let late_from = order.late_bound.or(order.urgent_bound).unwrap_or(0);
        let late = i128::from(order.late_weight.unwrap_or(urgent));
        bound +=
            i128::from(order.drop_penalty) + late * i128::from((order.tw_end - late_from).max(0));
    }
    let mut longest_shift = 0;
    let mut heaviest_start = 0;
    for vehicle in &instance.vehicles {
        bound += i128::from(vehicle.fixed_cost.unwrap_or(weights.engineer_fixed_cost));
        if let Some(soft) = vehicle.soft_end {
            bound += i128::from(soft.weight) * i128::from((vehicle.shift_end - soft.at).max(0));
        }
        longest_shift = longest_shift.max(vehicle.shift_end - vehicle.shift_start);
        heaviest_start = heaviest_start.max(vehicle.load_done);
    }
    bound + i128::from(weights.span_per_min) * i128::from(longest_shift + heaviest_start)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_any_transport_kind_with_a_matching_matrix() {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/instances/demo.json");
        let mut value: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
        let matrix = value["time_min"]["car"].clone();
        value["time_min"]["scooter"] = matrix;
        value["vehicles"][0]["transport"] = "scooter".into();
        let instance: Instance = serde_json::from_value(value.clone()).unwrap();
        assert!(Problem::new(instance, Objective::MinDistance).is_ok());

        value["vehicles"][0]["transport"] = "spaceship".into();
        let instance: Instance = serde_json::from_value(value).unwrap();
        assert!(Problem::new(instance, Objective::MinDistance).is_err());
    }
}
