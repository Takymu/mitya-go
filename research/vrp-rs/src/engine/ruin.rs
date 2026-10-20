use crate::instance::Problem;
use crate::rng::Rng;

use super::plan::{Plan, NO_VEHICLE};

const SPLIT_SHARE: f64 = 0.5;
const SPLIT_STOP: f64 = 0.01;
const WHOLE_ZONE_SHARE: f64 = 0.5;
const TRADE_GIVERS: usize = 3;
const TRIANGLE_SHARE: f64 = 0.5;
const NEAR_TRADE_SHARE: f64 = 0.5;

/// Sizes of the string removal.
#[derive(Clone, Copy)]
pub struct RuinSize {
    pub average: f64,
    pub longest: f64,
}

fn random_assigned(plan: &Plan, rng: &mut Rng) -> Option<usize> {
    let count = plan.vehicle_of.len();
    if plan.assigned() == 0 {
        return None;
    }
    let start = rng.below(count);
    (0..count)
        .map(|offset| (start + offset) % count)
        .find(|&order| plan.is_assigned(order))
}

fn string_budget(plan: &Plan, size: RuinSize, rng: &mut Rng) -> (f64, usize) {
    let mean = plan.assigned() as f64 / plan.used_routes().max(1) as f64;
    let longest = size.longest.min(mean).max(1.0);
    let most = (4.0 * size.average / (1.0 + longest) - 1.0).max(1.0);
    (longest, rng.between(1.0, most + 1.0) as usize)
}

fn remove_string(
    problem: &Problem,
    plan: &mut Plan,
    vehicle: usize,
    anchor: usize,
    longest: f64,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    let route = &plan.routes[vehicle].orders;
    let length = route.len();
    let cap = (length as f64).min(longest);
    let removed = (rng.between(1.0, cap + 1.0) as usize).clamp(1, length);
    let mut kept = 0;
    if removed < length && rng.chance(SPLIT_SHARE) {
        kept = 1;
        while removed + kept < length && !rng.chance(SPLIT_STOP) {
            kept += 1;
        }
    }
    let span = removed + kept;
    let anchor_position = route
        .iter()
        .position(|&order| order as usize == anchor)
        .expect("anchor is on its route");
    let first = (anchor_position + 1).saturating_sub(span);
    let last = anchor_position.min(length - span);
    let start = first + rng.below(last - first + 1);
    let kept_start = start + if kept > 0 { rng.below(removed + 1) } else { 0 };
    plan.remove_where(problem, vehicle, scratch, |position, _| {
        let inside = position >= start && position < start + span;
        let spared = position >= kept_start && position < kept_start + kept;
        inside && !spared
    });
}

fn ruin_around(
    problem: &Problem,
    plan: &mut Plan,
    center: usize,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    let (longest, strings) = string_budget(plan, size, rng);
    let mut ruined = 0;
    let around = std::iter::once(center).chain(problem.neighbors[center].iter().copied());
    for candidate in around {
        if ruined >= strings {
            break;
        }
        let vehicle = plan.vehicle_of[candidate];
        if vehicle == NO_VEHICLE || plan.is_touched(vehicle as usize) {
            continue;
        }
        remove_string(
            problem,
            plan,
            vehicle as usize,
            candidate,
            longest,
            rng,
            scratch,
        );
        ruined += 1;
    }
}

/// Removes strings of adjacent orders from routes near a random assigned order.
pub fn strings(
    problem: &Problem,
    plan: &mut Plan,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    if let Some(seed) = random_assigned(plan, rng) {
        ruin_around(problem, plan, seed, size, rng, scratch);
    }
}

fn random_absent(problem: &Problem, plan: &Plan, rng: &mut Rng) -> Option<usize> {
    let count = plan.vehicle_of.len();
    let start = rng.below(count);
    (0..count)
        .map(|offset| (start + offset) % count)
        .find(|&order| !plan.is_assigned(order) && problem.spots[order].penalty > 0)
}

fn open_slot(
    problem: &Problem,
    plan: &mut Plan,
    vehicle: usize,
    order: usize,
    longest: f64,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    let route = &plan.routes[vehicle];
    let length = route.orders.len();
    if length == 0 {
        return;
    }
    let wanted = problem.spots[order].tw_start;
    let entry = (0..length)
        .find(|&position| route.begin_at(problem, position) >= wanted)
        .unwrap_or(length);
    let removed = (rng.between(1.0, longest.min(length as f64) + 1.0) as usize).clamp(1, length);
    let first = entry.saturating_sub(removed);
    let last = entry.min(length - removed);
    let start = first + rng.below(last - first + 1);
    plan.remove_where(problem, vehicle, scratch, |position, _| {
        position >= start && position < start + removed
    });
}

/// Removes strings at the time slot of a random unassigned order in routes that may serve it.
pub fn slot_for_absent(
    problem: &Problem,
    plan: &mut Plan,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) -> Option<usize> {
    let order = random_absent(problem, plan, rng)?;
    open_slots(problem, plan, order, size, rng, scratch);
    Some(order)
}

fn open_slots(
    problem: &Problem,
    plan: &mut Plan,
    order: usize,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    let allowed = &problem.orders[order].reachable;
    if allowed.is_empty() {
        return;
    }
    let (longest, strings) = string_budget(plan, size, rng);
    let start = rng.below(allowed.len());
    for offset in 0..strings.min(allowed.len()) {
        let vehicle = allowed[(start + offset) % allowed.len()];
        open_slot(problem, plan, vehicle, order, longest, rng, scratch);
    }
}

/// Collects both sides of every return to a zone: the trip away and the visit after coming back.
fn returning_visits(problem: &Problem, plan: &Plan, found: &mut Vec<(usize, usize, usize)>) {
    let mut runs: Vec<(i64, usize, usize)> = Vec::new();
    for (vehicle, route) in plan.routes.iter().enumerate() {
        let orders = &route.orders;
        runs.clear();
        runs.push((problem.zone[problem.vehicles[vehicle].start_node], 0, 0));
        for (position, &order) in orders.iter().enumerate() {
            let zone = order_zone(problem, order);
            match runs.last_mut() {
                Some(last) if last.0 == zone => last.2 = position + 1,
                _ => runs.push((zone, position, position + 1)),
            }
        }
        for index in 2..runs.len() {
            let back = runs[index];
            if !runs[..index - 1].iter().any(|run| run.0 == back.0) {
                continue;
            }
            let away = runs[index - 1];
            found.push((vehicle, away.1, away.2));
            found.push((vehicle, back.1, back.2));
        }
    }
}

/// Takes one side of a return to a zone out of its route and opens slots for one of its orders in other routes.
pub fn undo_return(
    problem: &Problem,
    plan: &mut Plan,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) -> Option<usize> {
    let mut visits = Vec::new();
    returning_visits(problem, plan, &mut visits);
    if visits.is_empty() {
        return None;
    }
    let (vehicle, start, end) = visits[rng.below(visits.len())];
    let order = plan.routes[vehicle].orders[start + rng.below(end - start)] as usize;
    plan.remove_where(problem, vehicle, scratch, |position, _| {
        position >= start && position < end
    });
    open_slots(problem, plan, order, size, rng, scratch);
    Some(order)
}

/// Removes strings from routes near a random unassigned order to make room for it.
pub fn around_absent(
    problem: &Problem,
    plan: &mut Plan,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    match random_absent(problem, plan, rng) {
        Some(order) => ruin_around(problem, plan, order, size, rng, scratch),
        None => strings(problem, plan, size, rng, scratch),
    }
}

fn order_zone(problem: &Problem, order: u32) -> i64 {
    problem.zone[problem.spots[order as usize].node]
}

/// Calls the visitor with every run of orders a route serves outside the home zone of its vehicle.
fn each_zone_visit(problem: &Problem, plan: &Plan, mut visitor: impl FnMut(usize, usize, usize)) {
    for (vehicle, route) in plan.routes.iter().enumerate() {
        let home = problem.zone[problem.vehicles[vehicle].start_node];
        let orders = &route.orders;
        let mut start = 0;
        while start < orders.len() {
            let zone = order_zone(problem, orders[start]);
            let mut end = start + 1;
            while end < orders.len() && order_zone(problem, orders[end]) == zone {
                end += 1;
            }
            if zone != home {
                visitor(vehicle, start, end);
            }
            start = end;
        }
    }
}

/// Takes a visit to a foreign zone out of its route and ruins strings around it.
pub fn zone_visit(
    problem: &Problem,
    plan: &mut Plan,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    let mut visits = 0;
    each_zone_visit(problem, plan, |_, _, _| visits += 1);
    if visits == 0 {
        return strings(problem, plan, size, rng, scratch);
    }
    let wanted = rng.below(visits);
    let mut seen = 0;
    let mut chosen = (0, 0, 0);
    each_zone_visit(problem, plan, |vehicle, start, end| {
        if seen == wanted {
            chosen = (vehicle, start, end);
        }
        seen += 1;
    });
    let (vehicle, start, end) = chosen;
    let center = plan.routes[vehicle].orders[start + rng.below(end - start)] as usize;
    if rng.chance(WHOLE_ZONE_SHARE) {
        return clear_zone(problem, plan, order_zone(problem, center as u32), scratch);
    }
    plan.remove_where(problem, vehicle, scratch, |position, _| {
        position >= start && position < end
    });
    ruin_around(problem, plan, center, size, rng, scratch);
}

/// Takes every order of one zone out of all routes, so the zone is planned anew.
fn clear_zone(problem: &Problem, plan: &mut Plan, zone: i64, scratch: &mut Vec<u32>) {
    for vehicle in 0..plan.routes.len() {
        let serves = plan.routes[vehicle]
            .orders
            .iter()
            .any(|&order| order_zone(problem, order) == zone);
        if serves {
            plan.remove_where(problem, vehicle, scratch, |_, order| {
                order_zone(problem, order) == zone
            });
        }
    }
}

/// Empties one route, preferring short ones, and ruins strings around it.
pub fn whole_route(
    problem: &Problem,
    plan: &mut Plan,
    size: RuinSize,
    rng: &mut Rng,
    scratch: &mut Vec<u32>,
) {
    let mut used: Vec<usize> = (0..plan.routes.len())
        .filter(|&vehicle| !plan.routes[vehicle].orders.is_empty())
        .collect();
    if used.is_empty() {
        return;
    }
    if rng.chance(0.5) {
        used.sort_by_key(|&vehicle| (plan.routes[vehicle].orders.len(), vehicle));
        used.truncate(3);
    }
    let vehicle = used[rng.below(used.len())];
    let center = plan.routes[vehicle].orders[0] as usize;
    plan.set_route(problem, vehicle, &[]);
    ruin_around(problem, plan, center, size, rng, scratch);
}

fn vehicles_near(problem: &Problem, plan: &Plan, order: usize, except: usize) -> Vec<usize> {
    let mut found = Vec::with_capacity(TRADE_GIVERS);
    for &neighbor in &problem.neighbors[order] {
        let vehicle = plan.vehicle_of[neighbor];
        if vehicle == NO_VEHICLE || vehicle as usize == except {
            continue;
        }
        if !found.contains(&(vehicle as usize)) {
            found.push(vehicle as usize);
        }
        if found.len() == TRADE_GIVERS {
            break;
        }
    }
    found
}

fn hand_over(problem: &Problem, plan: &mut Plan, vehicle: usize, orders: &[u32]) {
    for &order in orders {
        let slot = plan.routes[vehicle].best_position(problem, vehicle, order as usize);
        let Some(slot) = slot else {
            continue;
        };
        if problem.zone_return > 0 && slot.delta >= problem.zone_return {
            continue;
        }
        plan.insert(problem, order as usize, slot);
    }
}

fn pair_near(problem: &Problem, plan: &Plan, order: usize, rng: &mut Rng) -> Option<Vec<usize>> {
    let allowed = &problem.orders[order].reachable;
    if allowed.is_empty() {
        return None;
    }
    let taker = allowed[rng.below(allowed.len())];
    let givers = vehicles_near(problem, plan, order, taker);
    if givers.is_empty() {
        return None;
    }
    Some(vec![taker, givers[rng.below(givers.len())]])
}

fn random_pair(plan: &Plan, rng: &mut Rng) -> Option<Vec<usize>> {
    let count = plan.routes.len();
    if count < 2 {
        return None;
    }
    let first = rng.below(count);
    let second = (first + 1 + rng.below(count - 1)) % count;
    let busy = [first, second]
        .iter()
        .any(|&vehicle| !plan.routes[vehicle].orders.is_empty());
    busy.then(|| vec![first, second])
}

/// Hands whole routes over in a ring of two or three vehicles while an order is unassigned; half of the rings bring a vehicle able to serve it to a route near it.
pub fn trade_routes(problem: &Problem, plan: &mut Plan, rng: &mut Rng) -> Option<usize> {
    let order = random_absent(problem, plan, rng)?;
    let mut ring = if rng.chance(NEAR_TRADE_SHARE) {
        pair_near(problem, plan, order, rng)?
    } else {
        random_pair(plan, rng)?
    };
    if rng.chance(TRIANGLE_SHARE) {
        let third = rng.below(plan.routes.len());
        if !ring.contains(&third) {
            ring.push(third);
        }
    }
    let loads: Vec<Vec<u32>> = ring
        .iter()
        .map(|&vehicle| plan.routes[vehicle].orders.clone())
        .collect();
    for &vehicle in &ring {
        plan.set_route(problem, vehicle, &[]);
    }
    for (place, &vehicle) in ring.iter().enumerate() {
        hand_over(problem, plan, vehicle, &loads[(place + 1) % ring.len()]);
    }
    Some(order)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::plan::tests::{assert_consistent, load, scrambled};
    use crate::engine::search::construct;
    use crate::instance::Objective;

    const SIZE: RuinSize = RuinSize {
        average: 10.0,
        longest: 10.0,
    };

    fn return_sides(problem: &Problem, plan: &Plan) -> usize {
        let mut visits = Vec::new();
        returning_visits(problem, plan, &mut visits);
        let unpinned = |vehicle: usize| problem.vehicles[vehicle].first.is_none();
        visits.iter().filter(|visit| unpinned(visit.0)).count()
    }

    #[test]
    fn every_return_of_an_unpinned_route_is_found_with_both_sides() {
        let mut counted = 0;
        for seed in [2, 3, 4, 7, 8, 9] {
            let problem = scrambled("yugo-vostok", Objective::MinEngineers, seed);
            let plan = construct(&problem, seed, seed, None);
            let unpinned = plan
                .routes
                .iter()
                .enumerate()
                .filter(|(vehicle, _)| problem.vehicles[*vehicle].first.is_none());
            let priced: i64 = unpinned.map(|(_, route)| route.returns()).sum();
            assert_eq!(return_sides(&problem, &plan) as i64, 2 * priced);
            counted += priced;
        }
        assert!(counted > 0);
    }

    #[test]
    fn undo_return_takes_one_side_of_a_return_out() {
        let mut scratch = Vec::new();
        let mut undone = 0;
        for seed in [2, 3, 4, 7, 8, 9] {
            let problem = scrambled("yugo-vostok", Objective::MinEngineers, seed);
            let mut plan = construct(&problem, seed, seed, None);
            let mut rng = Rng::new(seed, 9);
            let before = plan.assigned();
            let had = return_sides(&problem, &plan);
            let first = undo_return(&problem, &mut plan, SIZE, &mut rng, &mut scratch);
            assert_consistent(&problem, &plan);
            assert_eq!(first.is_some(), had > 0);
            if let Some(order) = first {
                assert!(!plan.is_assigned(order));
                assert!(plan.assigned() < before);
                undone += 1;
            }
        }
        assert!(undone > 0);
    }

    #[test]
    fn trade_hands_whole_routes_over_for_an_unassigned_order() {
        let mut scratch = Vec::new();
        let mut traded = 0;
        for seed in 1..=20 {
            let problem = scrambled("yugo-vostok", Objective::MinEngineers, seed);
            let mut plan = construct(&problem, seed, seed, None);
            let busy = (0..plan.routes.len())
                .find(|&vehicle| !plan.routes[vehicle].orders.is_empty())
                .unwrap();
            plan.remove_where(&problem, busy, &mut scratch, |position, _| position == 0);
            plan.forget_touched();
            let before = plan.to_routes();
            let mut rng = Rng::new(seed, 9);
            let first = trade_routes(&problem, &mut plan, &mut rng);
            assert_consistent(&problem, &plan);
            match first {
                Some(order) => {
                    assert!(!plan.is_assigned(order));
                    assert!((2..=3).contains(&plan.touched().len()));
                    traded += 1;
                }
                None => assert_eq!(plan.to_routes(), before),
            }
        }
        assert!(traded > 0);
    }

    #[test]
    fn trade_leaves_a_plan_without_unassigned_orders_alone() {
        let problem = load("yugocentr", Objective::MinEngineers);
        let mut plan = Plan::empty(&problem);
        let mut rng = Rng::new(1, 9);
        for order in 0..problem.orders.len() {
            if let Some(slot) = plan.best_slot(&problem, order, 0..problem.vehicles.len()) {
                plan.insert(&problem, order, slot);
            }
        }
        plan.forget_touched();
        if plan.assigned() == problem.orders.len() {
            assert!(trade_routes(&problem, &mut plan, &mut rng).is_none());
            assert!(plan.touched().is_empty());
        }
    }

    fn zone_visits(problem: &Problem, plan: &Plan) -> usize {
        let mut visits = 0;
        each_zone_visit(problem, plan, |_, _, _| visits += 1);
        visits
    }

    #[test]
    fn zone_visit_takes_foreign_orders_out_and_keeps_the_plan_consistent() {
        let problem = load("yugo-vostok", Objective::MinDistance);
        assert!(problem.zoned);
        let size = SIZE;
        let mut scratch = Vec::new();
        let mut ruined = 0;
        for seed in 1..=30 {
            let mut plan = construct(&problem, seed, seed, None);
            let mut rng = Rng::new(seed, 9);
            let before = plan.assigned();
            let visits = zone_visits(&problem, &plan);
            zone_visit(&problem, &mut plan, size, &mut rng, &mut scratch);
            assert_consistent(&problem, &plan);
            assert!(plan.assigned() < before);
            if visits > 0 {
                assert!(zone_visits(&problem, &plan) < visits);
                ruined += 1;
            }
        }
        assert!(ruined > 0);
    }

    #[test]
    fn zone_visit_is_not_chosen_on_a_single_zone_task() {
        assert!(!load("vostok", Objective::MinDistance).zoned);
        assert!(!load("yugocentr", Objective::MinDistance).zoned);
    }
}
