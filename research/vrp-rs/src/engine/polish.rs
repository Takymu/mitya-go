use crate::instance::Problem;
use crate::route::route_cost;
use crate::stop::StopControl;

use super::plan::Plan;

const LONGEST_SEGMENT: usize = 3;

/// Reusable buffers of the local search.
#[derive(Default)]
pub struct Bench {
    first: Vec<u32>,
    second: Vec<u32>,
}

fn cost_of(problem: &Problem, vehicle: usize, orders: &[u32]) -> Option<i64> {
    route_cost(problem, vehicle, orders)
}

fn apply_pair(problem: &Problem, plan: &mut Plan, first: usize, second: usize, bench: &Bench) {
    plan.set_route(problem, first, &[]);
    plan.set_route(problem, second, &bench.second);
    plan.set_route(problem, first, &bench.first);
}

fn pair_gain(problem: &Problem, plan: &Plan, first: usize, second: usize, bench: &Bench) -> bool {
    let Some(first_cost) = cost_of(problem, first, &bench.first) else {
        return false;
    };
    let Some(second_cost) = cost_of(problem, second, &bench.second) else {
        return false;
    };
    first_cost + second_cost < plan.routes[first].cost + plan.routes[second].cost
}

fn move_segments(
    problem: &Problem,
    plan: &mut Plan,
    bench: &mut Bench,
    stop: &StopControl,
) -> bool {
    let mut improved = false;
    let vehicles = plan.routes.len();
    for source in 0..vehicles {
        for length in 1..=LONGEST_SEGMENT {
            let mut start = 0;
            while start + length <= plan.routes[source].orders.len() {
                if stop.should_stop() {
                    return improved;
                }
                if move_one_segment(problem, plan, source, start, length, bench) {
                    improved = true;
                } else {
                    start += 1;
                }
            }
        }
    }
    improved
}

fn move_one_segment(
    problem: &Problem,
    plan: &mut Plan,
    source: usize,
    start: usize,
    length: usize,
    bench: &mut Bench,
) -> bool {
    let route = plan.routes[source].orders.clone();
    let segment = &route[start..start + length];
    bench.first.clear();
    bench.first.extend_from_slice(&route[..start]);
    bench.first.extend_from_slice(&route[start + length..]);
    let Some(rest_cost) = cost_of(problem, source, &bench.first) else {
        return false;
    };
    let saving = plan.routes[source].cost - rest_cost;
    for target in 0..plan.routes.len() {
        if target == source {
            continue;
        }
        let base = &plan.routes[target].orders;
        let old = plan.routes[target].cost;
        for position in 0..=base.len() {
            for reversed in [false, true] {
                if reversed && length == 1 {
                    continue;
                }
                bench.second.clear();
                bench.second.extend_from_slice(&base[..position]);
                if reversed {
                    bench.second.extend(segment.iter().rev());
                } else {
                    bench.second.extend_from_slice(segment);
                }
                bench.second.extend_from_slice(&base[position..]);
                let Some(cost) = cost_of(problem, target, &bench.second) else {
                    continue;
                };
                if cost - old < saving {
                    apply_pair(problem, plan, source, target, bench);
                    return true;
                }
            }
        }
    }
    false
}

fn swap_orders(problem: &Problem, plan: &mut Plan, bench: &mut Bench, stop: &StopControl) -> bool {
    let mut improved = false;
    let vehicles = plan.routes.len();
    for first in 0..vehicles {
        for second in first + 1..vehicles {
            if stop.should_stop() {
                return improved;
            }
            let mut i = 0;
            while i < plan.routes[first].orders.len() {
                let mut j = 0;
                while j < plan.routes[second].orders.len() {
                    bench.first.clone_from(&plan.routes[first].orders);
                    bench.second.clone_from(&plan.routes[second].orders);
                    std::mem::swap(&mut bench.first[i], &mut bench.second[j]);
                    if pair_gain(problem, plan, first, second, bench) {
                        apply_pair(problem, plan, first, second, bench);
                        improved = true;
                    }
                    j += 1;
                }
                i += 1;
            }
        }
    }
    improved
}

fn swap_tails(problem: &Problem, plan: &mut Plan, bench: &mut Bench, stop: &StopControl) -> bool {
    let mut improved = false;
    let vehicles = plan.routes.len();
    for first in 0..vehicles {
        for second in first + 1..vehicles {
            if stop.should_stop() {
                return improved;
            }
            improved |= swap_tails_between(problem, plan, first, second, bench);
        }
    }
    improved
}

fn swap_tails_between(
    problem: &Problem,
    plan: &mut Plan,
    first: usize,
    second: usize,
    bench: &mut Bench,
) -> bool {
    let first_route = plan.routes[first].orders.clone();
    let second_route = plan.routes[second].orders.clone();
    for cut_first in 0..=first_route.len() {
        for cut_second in 0..=second_route.len() {
            if cut_first == first_route.len() && cut_second == second_route.len() {
                continue;
            }
            bench.first.clear();
            bench.first.extend_from_slice(&first_route[..cut_first]);
            bench.first.extend_from_slice(&second_route[cut_second..]);
            bench.second.clear();
            bench.second.extend_from_slice(&second_route[..cut_second]);
            bench.second.extend_from_slice(&first_route[cut_first..]);
            if pair_gain(problem, plan, first, second, bench) {
                apply_pair(problem, plan, first, second, bench);
                return true;
            }
        }
    }
    false
}

fn reorder_inside(
    problem: &Problem,
    plan: &mut Plan,
    bench: &mut Bench,
    stop: &StopControl,
) -> bool {
    let mut improved = false;
    for vehicle in 0..plan.routes.len() {
        if stop.should_stop() {
            return improved;
        }
        let length = plan.routes[vehicle].orders.len();
        for from in 0..length {
            for to in 0..length {
                if from == to {
                    continue;
                }
                bench.first.clone_from(&plan.routes[vehicle].orders);
                let order = bench.first.remove(from);
                bench.first.insert(to, order);
                improved |= replace_if_cheaper(problem, plan, vehicle, bench);
                if from < to {
                    bench.first.clone_from(&plan.routes[vehicle].orders);
                    bench.first[from..=to].reverse();
                    improved |= replace_if_cheaper(problem, plan, vehicle, bench);
                }
            }
        }
    }
    improved
}

fn replace_if_cheaper(problem: &Problem, plan: &mut Plan, vehicle: usize, bench: &Bench) -> bool {
    match cost_of(problem, vehicle, &bench.first) {
        Some(cost) if cost < plan.routes[vehicle].cost => {
            plan.set_route(problem, vehicle, &bench.first);
            true
        }
        _ => false,
    }
}

fn insert_absent(problem: &Problem, plan: &mut Plan) -> bool {
    let mut improved = false;
    for order in 0..problem.orders.len() {
        if plan.is_assigned(order) || problem.spots[order].penalty == 0 {
            continue;
        }
        let vehicles = problem.orders[order].reachable.iter().copied();
        if let Some(slot) = plan.best_slot(problem, order, vehicles) {
            if slot.delta < problem.spots[order].penalty {
                plan.insert(problem, order, slot);
                improved = true;
            }
        }
    }
    improved
}

fn replace_with_absent(
    problem: &Problem,
    plan: &mut Plan,
    bench: &mut Bench,
    stop: &StopControl,
) -> bool {
    let mut improved = false;
    for newcomer in 0..problem.orders.len() {
        if plan.is_assigned(newcomer) || problem.spots[newcomer].penalty == 0 {
            continue;
        }
        if stop.should_stop() {
            return improved;
        }
        improved |= replace_one(problem, plan, newcomer, bench);
    }
    improved
}

fn replace_one(problem: &Problem, plan: &mut Plan, newcomer: usize, bench: &mut Bench) -> bool {
    let gain = problem.spots[newcomer].penalty;
    for &vehicle in &problem.orders[newcomer].reachable {
        let route = plan.routes[vehicle].orders.clone();
        for ejected_position in 0..route.len() {
            let ejected = route[ejected_position] as usize;
            let loss = problem.spots[ejected].penalty;
            for position in 0..route.len() {
                bench.first.clone_from(&route);
                bench.first.remove(ejected_position);
                bench.first.insert(position, newcomer as u32);
                let Some(cost) = cost_of(problem, vehicle, &bench.first) else {
                    continue;
                };
                if cost - plan.routes[vehicle].cost + loss - gain < 0 {
                    plan.set_route(problem, vehicle, &bench.first);
                    return true;
                }
            }
        }
    }
    false
}

/// Applies improving local moves until none is left or the run must stop.
pub fn polish(problem: &Problem, plan: &mut Plan, bench: &mut Bench, stop: &StopControl) {
    loop {
        let mut improved = insert_absent(problem, plan);
        improved |= replace_with_absent(problem, plan, bench, stop);
        improved |= move_segments(problem, plan, bench, stop);
        improved |= swap_orders(problem, plan, bench, stop);
        improved |= swap_tails(problem, plan, bench, stop);
        improved |= reorder_inside(problem, plan, bench, stop);
        if !improved || stop.should_stop() {
            return;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::plan::tests::{assert_consistent, scrambled};
    use crate::engine::search::construct;
    use crate::instance::Objective;

    #[test]
    fn polish_never_worsens_and_keeps_plans_consistent() {
        let stop = StopControl::without_signals(None);
        let mut gained = 0;
        for name in ["demo", "vostok", "yugocentr"] {
            for objective in [Objective::MinEngineers, Objective::MinDistance] {
                for seed in 1..5 {
                    let problem = scrambled(name, objective, seed);
                    let mut plan = construct(&problem, seed, seed, None);
                    let before = plan.total();
                    polish(&problem, &mut plan, &mut Bench::default(), &stop);
                    assert_consistent(&problem, &plan);
                    assert!(plan.total() <= before);
                    gained += usize::from(plan.total() < before);
                }
            }
        }
        assert!(gained > 10);
    }
}
