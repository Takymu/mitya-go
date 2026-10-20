use crate::instance::{Early, Lunch, Problem, MAX_KINDS};

/// Earliest begin of a visit when lunch is taken on the way to it or on site before it.
pub fn begin_after_lunch(clock: i32, travel: i32, tw_start: i32, lunch: &Lunch) -> Option<i32> {
    let arrival = clock + travel;
    let on_the_way = clock.max(lunch.earliest);
    let on_site = arrival.max(lunch.earliest);
    let mut begin: Option<i32> = None;
    if on_the_way <= lunch.latest && on_the_way < arrival {
        begin = Some((arrival + lunch.duration).max(tw_start));
    }
    if on_site <= lunch.latest {
        let candidate = arrival.max(tw_start).max(on_site + lunch.duration);
        begin = Some(begin.map_or(candidate, |other| other.min(candidate)));
    }
    begin
}

/// Minute at which a lunch taken after the last visit ends.
pub fn lunch_after_last(clock: i32, lunch: &Lunch) -> Option<i32> {
    let start = clock.max(lunch.earliest);
    (start <= lunch.latest).then_some(start + lunch.duration)
}

/// Cost parts, end time and violations of a route, evaluated without stopping at the first violation.
#[derive(Default)]
pub struct RouteAudit {
    pub distance: i64,
    pub zone: i64,
    pub urgent: i64,
    pub stability: i64,
    pub returns: i64,
    pub end: i32,
    pub violations: Vec<String>,
}

/// Audits a route the way the Python model computes its cost; lunch is taken before the given visit.
pub fn audit_route(
    problem: &Problem,
    vehicle_index: usize,
    orders: &[usize],
    lunch_at: Option<usize>,
) -> RouteAudit {
    let vehicle = &problem.vehicles[vehicle_index];
    let travel = &problem.travel_time[vehicle.transport];
    let mut audit = RouteAudit::default();
    let early = vehicle.early.filter(|_| lunch_at.is_none());
    let mut clock = early.map_or(vehicle.shift_start, |early| early.clock);
    let mut node = vehicle.start_node;
    let mut load = [0; MAX_KINDS];
    let misplaced = lunch_at.is_some_and(|position| position > orders.len());
    let taken = lunch_at.is_some() || early.is_some();
    if (vehicle.lunch.is_some() != taken || misplaced) && !orders.is_empty() {
        audit.violations.push(format!(
            "{}: lunch position does not match the vehicle",
            vehicle.id
        ));
    }
    for (position, &order_index) in orders.iter().enumerate() {
        let order = &problem.orders[order_index];
        let label = format!("{} on {}", order.id, vehicle.id);
        if !order.allowed[vehicle_index] {
            audit
                .violations
                .push(format!("{label}: vehicle not allowed"));
        }
        for (kind, used) in load.iter_mut().enumerate() {
            *used += order.demand[kind];
            if *used > vehicle.capacity[kind] && order.demand[kind] > 0 {
                audit
                    .violations
                    .push(format!("{label}: capacity of kind {kind} exceeded"));
            }
        }
        let cell = node * problem.node_count + order.node;
        let switch = zone_switch(problem, node, order.node);
        audit.zone += switch;
        audit.distance += problem.leg_cost[vehicle.leg][cell] - switch;
        audit.stability += problem.surcharge(order_index, vehicle_index);
        let plain = (clock + travel[cell]).max(order.tw_start);
        let begin = match vehicle
            .lunch
            .as_ref()
            .filter(|_| lunch_at == Some(position))
        {
            None => plain,
            Some(lunch) => begin_after_lunch(clock, travel[cell], order.tw_start, lunch)
                .unwrap_or_else(|| {
                    audit
                        .violations
                        .push(format!("{label}: lunch cannot start in its window"));
                    plain
                }),
        };
        if begin > order.tw_end {
            audit.violations.push(format!(
                "{label}: starts at {begin}, window ends {}",
                order.tw_end
            ));
        }
        let late = order
            .late_weight
            .saturating_mul(i64::from((begin - order.late_bound).max(0)));
        audit.urgent = audit.urgent.saturating_add(late);
        clock = begin + order.service;
        if clock > vehicle.shift_end {
            audit.violations.push(format!(
                "{label}: finishes at {clock}, shift ends {}",
                vehicle.shift_end
            ));
        }
        node = order.node;
    }
    audit.end = clock;
    if !orders.is_empty() {
        let ending = vehicle.end_cost(clock) + early.map_or(0, |early| early.cost);
        audit.urgent = audit.urgent.saturating_add(ending);
    }
    audit.returns = problem.zone_return * zone_returns(problem, vehicle_index, orders);
    if let Some(lunch) = vehicle
        .lunch
        .as_ref()
        .filter(|_| lunch_at == Some(orders.len()) && !orders.is_empty())
    {
        match lunch_after_last(clock, lunch).filter(|&end| end <= vehicle.shift_end) {
            Some(end) => audit.end = end,
            None => audit.violations.push(format!(
                "{}: lunch after the last visit does not fit",
                vehicle.id
            )),
        }
    }
    if let Some(home) = vehicle.end_node.filter(|_| !orders.is_empty()) {
        let cell = node * problem.node_count + home;
        let switch = zone_switch(problem, node, home);
        audit.zone += switch;
        audit.distance += problem.leg_cost[vehicle.leg][cell] - switch;
        audit.end += travel[cell];
        if audit.end > vehicle.shift_end {
            audit.violations.push(format!(
                "{}: returns at {}, shift ends {}",
                vehicle.id, audit.end, vehicle.shift_end
            ));
        }
    }
    audit
}

/// Part of a leg price that the legacy zone switch weight adds; zero for vocabulary instances.
fn zone_switch(problem: &Problem, from: usize, to: usize) -> i64 {
    if problem.zone[from] != problem.zone[to] {
        problem.weights.zone_switch
    } else {
        0
    }
}

/// How many times a route enters a zone it has already left.
fn zone_returns<T: OrderIndex>(problem: &Problem, vehicle: usize, orders: &[T]) -> i64 {
    let data = &problem.vehicles[vehicle];
    let mut visited: Vec<i64> = data
        .came_from
        .iter()
        .map(|&node| problem.zone[node])
        .collect();
    let visits = orders
        .iter()
        .map(|order| problem.orders[order.index()].node);
    for node in std::iter::once(data.start_node).chain(visits) {
        let zone = problem.zone[node];
        if visited.last() != Some(&zone) {
            visited.push(zone);
        }
    }
    let runs = visited.len();
    visited.sort_unstable();
    visited.dedup();
    (runs - visited.len()) as i64
}

fn returns_cost<T: OrderIndex>(problem: &Problem, vehicle: usize, orders: &[T]) -> i64 {
    if problem.zone_return == 0 {
        0
    } else {
        problem.zone_return * zone_returns(problem, vehicle, orders)
    }
}

/// Order index stored either as usize or as u32.
pub trait OrderIndex: Copy {
    fn index(self) -> usize;
}

impl OrderIndex for usize {
    fn index(self) -> usize {
        self
    }
}

impl OrderIndex for u32 {
    fn index(self) -> usize {
        self as usize
    }
}

/// State of a route walk before the next leg.
#[derive(Clone, Copy)]
struct Walk {
    clock: i32,
    node: usize,
    cost: i64,
    load: [i32; MAX_KINDS],
}

#[inline(always)]
fn step(
    problem: &Problem,
    vehicle_index: usize,
    walk: &mut Walk,
    order_index: usize,
    lunch: Option<&Lunch>,
) -> bool {
    let vehicle = &problem.vehicles[vehicle_index];
    let order = &problem.orders[order_index];
    if !order.allowed[vehicle_index] {
        return false;
    }
    for (kind, used) in walk.load.iter_mut().enumerate() {
        *used += order.demand[kind];
        if *used > vehicle.capacity[kind] {
            return false;
        }
    }
    let cell = walk.node * problem.node_count + order.node;
    let travel = problem.travel_time[vehicle.transport][cell];
    let begin = match lunch {
        None => Some((walk.clock + travel).max(order.tw_start)),
        Some(lunch) => begin_after_lunch(walk.clock, travel, order.tw_start, lunch),
    };
    let Some(begin) = begin.filter(|&begin| begin <= order.tw_end) else {
        return false;
    };
    let finish = begin + order.service;
    if finish > vehicle.shift_end {
        return false;
    }
    walk.cost += problem.leg_cost[vehicle.leg][cell]
        + order.late_weight * i64::from((begin - order.late_bound).max(0))
        + problem.surcharge(order_index, vehicle_index);
    walk.clock = finish;
    walk.node = order.node;
    true
}

fn finish_walk<T: OrderIndex>(
    problem: &Problem,
    vehicle_index: usize,
    mut walk: Walk,
    rest: &[T],
    lunch: Option<&Lunch>,
) -> Option<(i64, i32)> {
    let vehicle = &problem.vehicles[vehicle_index];
    for (offset, order) in rest.iter().enumerate() {
        let meal = lunch.filter(|_| offset == 0);
        if !step(problem, vehicle_index, &mut walk, order.index(), meal) {
            return None;
        }
    }
    let latest = vehicle.shift_end - vehicle.home_time(walk.node);
    let end = match lunch.filter(|_| rest.is_empty()) {
        Some(lunch) => lunch_after_last(walk.clock, lunch)?,
        None => walk.clock,
    };
    if end > latest {
        return None;
    }
    let cost = walk.cost
        + vehicle.fixed_cost
        + vehicle.home_cost(walk.node)
        + vehicle.end_cost(walk.clock);
    Some((cost, end))
}

fn start_walk(problem: &Problem, vehicle_index: usize) -> Walk {
    let vehicle = &problem.vehicles[vehicle_index];
    Walk {
        clock: vehicle.shift_start,
        node: vehicle.start_node,
        cost: 0,
        load: [0; MAX_KINDS],
    }
}

/// Walk of a route whose break came before its pinned order.
fn early_walk(problem: &Problem, vehicle_index: usize, early: Early) -> Walk {
    Walk {
        clock: early.clock,
        cost: early.cost,
        ..start_walk(problem, vehicle_index)
    }
}

/// Cost of a route with lunch before the given visit, or None when it is infeasible.
#[cfg(test)]
pub fn route_cost_at<T: OrderIndex>(
    problem: &Problem,
    vehicle: usize,
    orders: &[T],
    lunch_at: Option<usize>,
) -> Option<i64> {
    if orders.is_empty() {
        return Some(0);
    }
    let data = &problem.vehicles[vehicle];
    let early = data.early.filter(|_| lunch_at.is_none());
    if data.lunch.is_some() != (lunch_at.is_some() || early.is_some()) {
        return None;
    }
    let split = lunch_at.unwrap_or(orders.len());
    let mut walk = match early {
        Some(early) => early_walk(problem, vehicle, early),
        None => start_walk(problem, vehicle),
    };
    for order in orders.get(..split)? {
        if !step(problem, vehicle, &mut walk, order.index(), None) {
            return None;
        }
    }
    let lunch = data.lunch.as_ref().filter(|_| lunch_at.is_some());
    finish_walk(problem, vehicle, walk, &orders[split..], lunch)
        .map(|(cost, _)| cost + returns_cost(problem, vehicle, orders))
}

/// Route cost and the break place the validator picks (earliest end, then earliest break); None is before the pinned order.
pub fn best_lunch<T: OrderIndex>(
    problem: &Problem,
    vehicle: usize,
    orders: &[T],
) -> Option<(i64, Option<usize>)> {
    let data = &problem.vehicles[vehicle];
    if orders.is_empty() && data.early.is_none() {
        return Some((0, data.lunch.map(|_| 0)));
    }
    let extra = returns_cost(problem, vehicle, orders);
    let Some(lunch) = data.lunch.as_ref() else {
        let mut walk = start_walk(problem, vehicle);
        for order in orders {
            if !step(problem, vehicle, &mut walk, order.index(), None) {
                return None;
            }
        }
        if walk.clock + data.home_time(walk.node) > data.shift_end {
            return None;
        }
        let cost = walk.cost
            + data.fixed_cost
            + data.home_cost(walk.node)
            + data.end_cost(walk.clock)
            + extra;
        return Some((cost, None));
    };
    let mut best: Option<(i32, i64, Option<usize>)> = data.early.and_then(|early| {
        let walk = early_walk(problem, vehicle, early);
        let (cost, end) = finish_walk(problem, vehicle, walk, orders, None)?;
        Some((end, cost + extra, None))
    });
    let mut walk = start_walk(problem, vehicle);
    for position in 0..=orders.len() {
        if walk.clock <= lunch.latest {
            let rest = &orders[position..];
            if let Some((cost, end)) = finish_walk(problem, vehicle, walk, rest, Some(lunch))
                .filter(|&(_, end)| best.is_none_or(|(known, _, _)| end < known))
            {
                best = Some((end, cost + extra, Some(position)));
            }
        }
        let Some(order) = orders.get(position) else {
            break;
        };
        if !step(problem, vehicle, &mut walk, order.index(), None) {
            break;
        }
    }
    best.map(|(_, cost, position)| (if orders.is_empty() { 0 } else { cost }, position))
}

/// Cost of a route with the lunch position the validator picks, or None when it is infeasible.
pub fn route_cost<T: OrderIndex>(problem: &Problem, vehicle: usize, orders: &[T]) -> Option<i64> {
    best_lunch(problem, vehicle, orders).map(|(cost, _)| cost)
}

/// Load done before the plan and load at the end of the route, None for an engineer without visits.
pub fn route_span<T: OrderIndex>(
    problem: &Problem,
    vehicle: usize,
    orders: &[T],
) -> Option<(i32, i32)> {
    let data = &problem.vehicles[vehicle];
    (data.first.is_some() || !orders.is_empty()).then(|| {
        let load = data.pinned_load + route_load(problem, vehicle, orders);
        (data.load_done, data.load_done + load)
    })
}

/// Minutes of travel and service on a route, the load the balanced objective evens out.
pub fn route_load<T: OrderIndex>(problem: &Problem, vehicle: usize, orders: &[T]) -> i32 {
    let data = &problem.vehicles[vehicle];
    let travel = &problem.travel_time[data.transport];
    let mut node = data.start_node;
    let mut load = 0;
    for order in orders {
        let spot = &problem.spots[order.index()];
        load += travel[node * problem.node_count + spot.node] + spot.service;
        node = spot.node;
    }
    load
}

/// Minutes between the heaviest load of the day and the lightest load done before the plan,
/// over the engineers that get orders: an engineer left without orders does not widen it.
pub fn load_span(loads: impl Iterator<Item = (i32, i32)>) -> i64 {
    loads
        .reduce(|(least, most), (done, total)| (least.min(done), most.max(total)))
        .map_or(0, |(least, most)| i64::from(most - least))
}

#[cfg(test)]
mod tests {
    use std::collections::HashMap;

    use super::*;
    use crate::instance::{Instance, Lunch, Objective, OrderRow, VehicleRow, Weights};

    fn order(id: &str, node: usize, tw: (i32, i32)) -> OrderRow {
        OrderRow {
            id: id.into(),
            node,
            service: 30,
            tw_start: tw.0,
            tw_end: tw.1,
            urgent: false,
            urgent_bound: None,
            drop_penalty: 1_000_000,
            allowed: vec![0],
            demand: vec![1],
            late_bound: None,
            late_weight: None,
            home: None,
        }
    }

    fn problem_with(
        orders: Vec<OrderRow>,
        zone: Vec<i64>,
        shift_end: i32,
        capacity: i32,
        objective: Objective,
    ) -> Problem {
        Problem::new(instance_with(orders, zone, shift_end, capacity), objective).unwrap()
    }

    fn lunch_problem(orders: Vec<OrderRow>, shift_start: i32) -> Problem {
        let mut instance = instance_with(orders, vec![0, 0, 0], 1080, 5);
        instance.lunch = Some(Lunch {
            earliest: 780,
            latest: 855,
            duration: 45,
        });
        instance.vehicles[0].lunch = true;
        instance.vehicles[0].shift_start = shift_start;
        Problem::new(instance, Objective::MinDistance).unwrap()
    }

    fn timed(id: &str, node: usize, tw: (i32, i32)) -> OrderRow {
        let mut row = order(id, node, tw);
        row.late_bound = Some(0);
        row.late_weight = Some(1);
        row
    }

    fn instance_with(
        orders: Vec<OrderRow>,
        zone: Vec<i64>,
        shift_end: i32,
        capacity: i32,
    ) -> Instance {
        let distance_m = vec![
            vec![0, 1000, 2000],
            vec![1000, 0, 1500],
            vec![2000, 1500, 0],
        ];
        let time = vec![vec![0, 10, 20], vec![10, 0, 15], vec![20, 15, 0]];
        Instance {
            id: "tiny".into(),
            weights: Weights {
                engineer_fixed_cost: 100_000,
                zone_switch: 30_000,
                urgent_per_min: 50,
                stability: 0,
                span_per_min: 0,
                zone_return: 0,
            },
            orders,
            vehicles: vec![VehicleRow {
                id: "E1".into(),
                start_node: 2,
                shift_start: 540,
                shift_end,
                transport: "car".into(),
                capacity: vec![capacity],
                lunch: false,
                lunch_rule: None,
                fixed_cost: None,
                load_done: 0,
                end_node: None,
                soft_end: None,
                first_visit: None,
            }],
            zone,
            distance_m,
            time_min: HashMap::from([("car".to_string(), time)]),
            lunch: None,
            leg_cost: HashMap::new(),
            pairs: Vec::new(),
        }
    }

    fn plain(orders: Vec<OrderRow>) -> Problem {
        problem_with(orders, vec![0, 0, 0], 1080, 5, Objective::MinDistance)
    }

    #[test]
    fn feasible_route_costs_distance_only() {
        let problem = plain(vec![order("a", 0, (0, 1440)), order("b", 1, (0, 1440))]);
        assert_eq!(route_cost::<usize>(&problem, 0, &[0, 1]), Some(2000 + 1000));
    }

    #[test]
    fn window_violation_is_infeasible() {
        let problem = plain(vec![order("a", 0, (0, 555))]);
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), None);
        assert!(!audit_route(&problem, 0, &[0], None).violations.is_empty());
    }

    #[test]
    fn waiting_for_window_start_is_allowed() {
        let problem = plain(vec![order("a", 0, (700, 720)), order("b", 1, (0, 735))]);
        assert_eq!(route_cost::<usize>(&problem, 0, &[1, 0]), Some(1500 + 1000));
        assert_eq!(route_cost::<usize>(&problem, 0, &[0, 1]), None);
    }

    #[test]
    fn shift_end_violation_is_infeasible() {
        let problem = problem_with(
            vec![order("a", 0, (0, 1440))],
            vec![0, 0, 0],
            575,
            5,
            Objective::MinDistance,
        );
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), None);
    }

    #[test]
    fn a_closed_route_pays_for_the_way_back_and_returns_before_the_shift_ends() {
        let orders = vec![order("a", 0, (0, 1440)), order("b", 1, (0, 1440))];
        let mut instance = instance_with(orders, vec![0, 0, 0], 1080, 5);
        instance.vehicles[0].end_node = Some(2);
        let closed = Problem::new(instance, Objective::MinDistance).unwrap();
        assert_eq!(
            route_cost::<usize>(&closed, 0, &[0, 1]),
            Some(2000 + 1000 + 1500)
        );
        let audit = audit_route(&closed, 0, &[0, 1], None);
        assert_eq!(audit.distance, 4500);
        assert_eq!(audit.end, 540 + 20 + 30 + 10 + 30 + 15);
        assert!(audit.violations.is_empty());
        let mut instance = instance_with(vec![order("a", 0, (0, 1440))], vec![0, 0, 0], 600, 5);
        instance.vehicles[0].end_node = Some(2);
        let tight = Problem::new(instance, Objective::MinDistance).unwrap();
        assert_eq!(route_cost::<usize>(&tight, 0, &[0]), None);
        assert_eq!(audit_route(&tight, 0, &[0], None).violations.len(), 1);
    }

    #[test]
    fn capacity_violation_is_infeasible() {
        let orders = vec![order("a", 0, (0, 1440)), order("b", 1, (0, 1440))];
        let problem = problem_with(orders, vec![0, 0, 0], 1080, 1, Objective::MinDistance);
        assert!(route_cost::<usize>(&problem, 0, &[0]).is_some());
        assert_eq!(route_cost::<usize>(&problem, 0, &[0, 1]), None);
    }

    #[test]
    fn urgent_lateness_is_charged_per_minute() {
        let mut urgent = order("a", 0, (0, 1440));
        urgent.urgent = true;
        urgent.urgent_bound = Some(550);
        let problem = plain(vec![urgent]);
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), Some(2000 + 50 * 10));
        assert_eq!(audit_route(&problem, 0, &[0], None).urgent, 500);
    }

    #[test]
    fn load_span_runs_from_the_lightest_start_to_the_heaviest_load() {
        assert_eq!(load_span([].into_iter()), 0);
        assert_eq!(load_span([(0, 160)].into_iter()), 160);
        assert_eq!(load_span([(60, 100), (0, 0), (20, 380)].into_iter()), 380);
        assert_eq!(load_span([(60, 100), (40, 40)].into_iter()), 60);
    }

    #[test]
    fn an_engineer_without_orders_does_not_widen_the_load_span() {
        let mut instance = instance_with(vec![order("a", 0, (0, 1440))], vec![0, 0, 0], 1080, 5);
        instance.weights.span_per_min = 10;
        instance.vehicles[0].load_done = 60;
        instance.vehicles.push(VehicleRow {
            id: "E2".into(),
            start_node: 2,
            shift_start: 540,
            shift_end: 1080,
            transport: "car".into(),
            capacity: vec![5],
            lunch: false,
            lunch_rule: None,
            fixed_cost: None,
            load_done: 0,
            end_node: None,
            soft_end: None,
            first_visit: None,
        });
        let problem = Problem::new(instance, Objective::Balanced).unwrap();
        let busy =
            crate::report::evaluate_routes(&problem, &[vec![0], vec![]], &[None, None], vec![]);
        assert_eq!(busy.cost.span, 10 * (20 + 30));
        let nobody =
            crate::report::evaluate_routes(&problem, &[vec![], vec![]], &[None, None], vec![]);
        assert_eq!(nobody.cost.span, 0);
    }

    #[test]
    fn route_load_adds_travel_and_service() {
        let problem = plain(vec![order("a", 0, (0, 1440)), order("b", 1, (0, 1440))]);
        assert_eq!(route_load::<usize>(&problem, 0, &[]), 0);
        assert_eq!(route_load::<usize>(&problem, 0, &[0, 1]), 20 + 30 + 10 + 30);
    }

    #[test]
    fn zone_switch_is_charged_between_zones() {
        let problem = problem_with(
            vec![order("a", 0, (0, 1440)), order("b", 1, (0, 1440))],
            vec![1, 0, 0],
            1080,
            5,
            Objective::MinDistance,
        );
        assert_eq!(
            route_cost::<usize>(&problem, 0, &[0, 1]),
            Some(2000 + 30_000 + 1000 + 30_000)
        );
        assert_eq!(audit_route(&problem, 0, &[0, 1], None).zone, 60_000);
    }

    #[test]
    fn fixed_cost_applies_only_to_used_vehicles_when_minimising_engineers() {
        let problem = problem_with(
            vec![order("a", 0, (0, 1440))],
            vec![0, 0, 0],
            1080,
            5,
            Objective::MinEngineers,
        );
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), Some(2000 + 100_000));
        assert_eq!(route_cost::<usize>(&problem, 0, &[]), Some(0));
    }

    #[test]
    fn vehicle_fixed_cost_replaces_the_shared_weight() {
        let mut instance = instance_with(vec![order("a", 0, (0, 1440))], vec![0, 0, 0], 1080, 5);
        instance.vehicles[0].fixed_cost = Some(0);
        let problem = Problem::new(instance, Objective::MinEngineers).unwrap();
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), Some(2000));
    }

    #[test]
    fn lunch_on_site_delays_an_early_arrival_until_the_break_ends() {
        let problem = lunch_problem(vec![timed("a", 0, (700, 900))], 540);
        assert_eq!(
            route_cost_at::<usize>(&problem, 0, &[0], Some(0)),
            Some(2000 + 825)
        );
        assert_eq!(
            route_cost_at::<usize>(&problem, 0, &[0], Some(1)),
            Some(2000 + 700)
        );
        assert_eq!(
            best_lunch::<usize>(&problem, 0, &[0]),
            Some((2700, Some(1)))
        );
    }

    #[test]
    fn lunch_on_the_way_adds_its_length_to_the_leg() {
        let orders = vec![timed("a", 0, (770, 900)), timed("b", 1, (0, 1440))];
        let problem = lunch_problem(orders, 540);
        let with_break = 2000 + 770 + 1000 + (800 + 10 + 45);
        assert_eq!(
            route_cost_at::<usize>(&problem, 0, &[0, 1], Some(1)),
            Some(with_break)
        );
        let after_all = 2000 + 770 + 1000 + 810;
        assert_eq!(
            route_cost_at::<usize>(&problem, 0, &[0, 1], Some(2)),
            Some(after_all)
        );
    }

    #[test]
    fn lunch_must_start_inside_its_window() {
        let late_start = lunch_problem(vec![order("a", 0, (0, 1440))], 860);
        assert_eq!(route_cost::<usize>(&late_start, 0, &[0]), None);
        let tight = lunch_problem(vec![order("a", 0, (700, 800))], 540);
        assert_eq!(route_cost_at::<usize>(&tight, 0, &[0], Some(0)), None);
        assert_eq!(route_cost_at::<usize>(&tight, 0, &[0], Some(1)), Some(2000));
        assert_eq!(route_cost_at::<usize>(&tight, 0, &[0], None), None);
        assert!(!audit_route(&tight, 0, &[0], None).violations.is_empty());
    }

    #[test]
    fn lunch_after_the_last_visit_must_end_before_the_shift_does() {
        let mut instance = instance_with(vec![order("a", 0, (0, 1440))], vec![0, 0, 0], 820, 5);
        instance.lunch = Some(Lunch {
            earliest: 780,
            latest: 855,
            duration: 45,
        });
        instance.vehicles[0].lunch = true;
        let problem = Problem::new(instance, Objective::MinDistance).unwrap();
        assert_eq!(route_cost_at::<usize>(&problem, 0, &[0], Some(1)), None);
        assert_eq!(route_cost_at::<usize>(&problem, 0, &[0], Some(0)), None);
        assert_eq!(route_cost::<usize>(&problem, 0, &[]), Some(0));
    }

    fn evening_lunch() -> Lunch {
        Lunch {
            earliest: 1050,
            latest: 1125,
            duration: 45,
        }
    }

    #[test]
    fn vehicle_lunch_rule_replaces_the_instance_rule() {
        let mut instance = instance_with(vec![order("a", 0, (0, 1440))], vec![0, 0, 0], 1380, 5);
        instance.lunch = Some(Lunch {
            earliest: 780,
            latest: 855,
            duration: 45,
        });
        instance.vehicles[0].lunch = true;
        instance.vehicles[0].lunch_rule = Some(evening_lunch());
        let problem = Problem::new(instance, Objective::MinDistance).unwrap();
        let own = problem.vehicles[0].lunch.unwrap();
        assert_eq!((own.earliest, own.latest), (1050, 1125));
    }

    #[test]
    fn vehicle_lunch_rule_works_without_an_instance_rule() {
        let mut instance = instance_with(vec![order("a", 0, (0, 1440))], vec![0, 0, 0], 1380, 5);
        instance.vehicles[0].lunch_rule = Some(evening_lunch());
        let problem = Problem::new(instance, Objective::MinDistance).unwrap();
        assert!(route_cost_at::<usize>(&problem, 0, &[0], None).is_none());
        assert!(route_cost::<usize>(&problem, 0, &[0]).is_some());
    }

    #[test]
    fn invalid_vehicle_lunch_rule_is_rejected() {
        let mut instance = instance_with(vec![order("a", 0, (0, 1440))], vec![0, 0, 0], 1380, 5);
        instance.vehicles[0].lunch_rule = Some(Lunch {
            earliest: 900,
            latest: 800,
            duration: 45,
        });
        assert!(Problem::new(instance, Objective::MinDistance).is_err());
    }

    #[test]
    fn reassignment_surcharge_is_paid_away_from_home() {
        let mut home = order("a", 0, (0, 1440));
        home.home = Some(0);
        let mut lost = order("b", 1, (0, 1440));
        lost.home = Some(-1);
        let mut instance = instance_with(vec![home, lost], vec![0, 0, 0], 1080, 5);
        instance.weights.stability = 3000;
        let problem = Problem::new(instance, Objective::MinDistance).unwrap();
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), Some(2000));
        assert_eq!(route_cost::<usize>(&problem, 0, &[1]), Some(1500 + 3000));
        assert_eq!(audit_route(&problem, 0, &[0, 1], None).stability, 3000);
    }

    #[test]
    fn returning_to_a_zone_already_left_is_charged() {
        let orders = vec![order("a", 0, (0, 1440)), order("b", 1, (0, 1440))];
        let mut instance = instance_with(orders, vec![1, 0, 0], 1080, 5);
        instance.weights.zone_return = 500_000;
        let problem = Problem::new(instance, Objective::MinDistance).unwrap();
        let there = 2000 + 30_000;
        assert_eq!(route_cost::<usize>(&problem, 0, &[0]), Some(there));
        assert_eq!(
            route_cost::<usize>(&problem, 0, &[0, 1]),
            Some(there + 1000 + 30_000 + 500_000)
        );
        assert_eq!(
            route_cost::<usize>(&problem, 0, &[1, 0]),
            Some(1500 + 1000 + 30_000)
        );
        assert_eq!(audit_route(&problem, 0, &[0, 1], None).returns, 500_000);
    }
}
