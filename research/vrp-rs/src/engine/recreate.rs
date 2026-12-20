use crate::instance::Problem;
use crate::rng::Rng;

use super::plan::{Plan, Slot};

/// Order in which unassigned orders are offered to the routes.
#[derive(Clone, Copy, Debug)]
pub enum Sort {
    Random,
    Penalty,
    Scarce,
    Early,
    Tight,
    Regret,
}

/// All insertion orders used by the search.
pub const ALL_SORTS: [Sort; 5] = [
    Sort::Random,
    Sort::Penalty,
    Sort::Scarce,
    Sort::Early,
    Sort::Tight,
];

/// Cost limits of a rebuilt plan; the wide one applies only when the plan serves an order the base plan left out.
#[derive(Clone, Copy)]
pub struct Limits {
    pub cold: i64,
    pub wide: i64,
}

impl Limits {
    /// Limits that accept any plan.
    pub const NONE: Limits = Limits {
        cold: i64::MAX,
        wide: i64::MAX,
    };
}

/// How the recreate step treats orders and vehicles.
#[derive(Clone, Copy)]
pub struct Rules {
    pub sort: Sort,
    pub first: Option<usize>,
    pub blink: f64,
    pub limits: Limits,
}

/// Lower bound of the rebuilt plan cost checked against the limit that may still apply.
struct Gauge {
    floor: i64,
    hopefuls: usize,
    newcomers: usize,
    limits: Limits,
}

impl Gauge {
    fn settle(&mut self, change: i64, stale: bool, inserted: bool) -> bool {
        self.floor += change;
        self.hopefuls -= usize::from(stale);
        self.newcomers += usize::from(stale && inserted);
        if self.newcomers > 0 || self.hopefuls > 0 {
            self.floor <= self.limits.wide
        } else {
            self.floor <= self.limits.cold
        }
    }
}

const NO_SLOT: i64 = i64::MAX;
/// Regret of an order with one feasible route, above the gap between any two insertion prices.
const ONLY_SLOT: i128 = 1 << 100;

#[derive(Clone, Copy)]
struct Remembered {
    stamp: u64,
    delta: i64,
    position: u32,
    meal_first: bool,
}

/// Reusable buffers of the recreate step with remembered best positions per order and route.
#[derive(Default)]
pub struct Queue {
    entries: Vec<(i64, u64, u32)>,
    remembered: Vec<Remembered>,
    vehicles: usize,
    skipped: Vec<(usize, usize)>,
    wishes: Vec<Wish>,
}

impl Queue {
    fn prepare(&mut self, problem: &Problem) {
        let size = problem.orders.len() * problem.vehicles.len();
        if self.remembered.len() != size || self.vehicles != problem.vehicles.len() {
            self.vehicles = problem.vehicles.len();
            self.remembered.clear();
            self.remembered.resize(
                size,
                Remembered {
                    stamp: u64::MAX,
                    delta: NO_SLOT,
                    position: 0,
                    meal_first: false,
                },
            );
        }
    }

    #[inline]
    fn best_in_route(
        &mut self,
        problem: &Problem,
        plan: &Plan,
        order: usize,
        vehicle: usize,
    ) -> Option<Slot> {
        let route = &plan.routes[vehicle];
        let entry = &mut self.remembered[order * self.vehicles + vehicle];
        if entry.stamp != route.stamp() {
            let fresh = route.best_position(problem, vehicle, order);
            *entry = Remembered {
                stamp: route.stamp(),
                delta: fresh.map_or(NO_SLOT, |slot| slot.delta),
                position: fresh.map_or(0, |slot| slot.position as u32),
                meal_first: fresh.is_some_and(|slot| slot.meal_first),
            };
        }
        debug_assert_eq!(
            route
                .best_position(problem, vehicle, order)
                .map(|slot| (slot.delta, slot.position as u32)),
            (entry.delta != NO_SLOT).then_some((entry.delta, entry.position))
        );
        (entry.delta != NO_SLOT).then_some(Slot {
            vehicle,
            position: entry.position as usize,
            delta: entry.delta,
            meal_first: entry.meal_first,
        })
    }
}

fn sort_key(problem: &Problem, sort: Sort, order: usize) -> i64 {
    let spot = &problem.spots[order];
    match sort {
        Sort::Random | Sort::Regret => 0,
        Sort::Penalty => -spot.penalty,
        Sort::Scarce => problem.orders[order].reachable.len() as i64,
        Sort::Early => i64::from(spot.tw_start),
        Sort::Tight => i64::from(spot.tw_end - spot.tw_start),
    }
}

fn cheapest_slot(
    problem: &Problem,
    plan: &Plan,
    order: usize,
    only_touched: bool,
    queue: &mut Queue,
) -> Option<Slot> {
    let mut best: Option<Slot> = None;
    for &vehicle in &problem.orders[order].reachable {
        if only_touched && !plan.is_touched(vehicle) {
            continue;
        }
        let slot = if queue.skipped.iter().any(|&(other, _)| other == vehicle) {
            let skipped = &queue.skipped;
            plan.routes[vehicle].best_position_except(problem, vehicle, order, |position| {
                skipped.contains(&(vehicle, position))
            })
        } else {
            queue.best_in_route(problem, plan, order, vehicle)
        };
        let Some(slot) = slot else {
            continue;
        };
        if best.is_none_or(|current| slot.delta < current.delta) {
            best = Some(slot);
        }
    }
    best
}

fn blinking_slot(
    problem: &Problem,
    plan: &Plan,
    order: usize,
    only_touched: bool,
    blink: f64,
    rng: &mut Rng,
    queue: &mut Queue,
) -> Option<Slot> {
    queue.skipped.clear();
    loop {
        let slot = cheapest_slot(problem, plan, order, only_touched, queue)?;
        if blink <= 0.0 || !rng.chance(blink) {
            queue.skipped.clear();
            return Some(slot);
        }
        queue.skipped.push((slot.vehicle, slot.position));
    }
}

fn fits_touched(problem: &Problem, plan: &Plan, order: usize, queue: &mut Queue) -> bool {
    problem.orders[order].reachable.iter().any(|&vehicle| {
        plan.is_touched(vehicle) && queue.best_in_route(problem, plan, order, vehicle).is_some()
    })
}

/// Offers unassigned orders their cheapest slots; returns false once the plan cannot stay within its limit.
pub fn recreate(
    problem: &Problem,
    plan: &mut Plan,
    base: Option<&Plan>,
    rules: Rules,
    rng: &mut Rng,
    queue: &mut Queue,
) -> bool {
    queue.prepare(problem);
    queue.entries.clear();
    let mut floor = plan.total();
    let mut hopefuls = 0;
    for order in 0..problem.orders.len() {
        let penalty = problem.spots[order].penalty;
        if plan.is_assigned(order) || penalty == 0 {
            continue;
        }
        let stale = base.is_some_and(|base| !base.is_assigned(order));
        if stale && !fits_touched(problem, plan, order, queue) {
            continue;
        }
        floor -= penalty;
        hopefuls += usize::from(stale);
        let key = if rules.first == Some(order) {
            i64::MIN
        } else {
            sort_key(problem, rules.sort, order)
        };
        queue.entries.push((key, rng.next_u64(), order as u32));
    }
    queue.entries.sort_unstable();
    let gauge = Gauge {
        floor,
        hopefuls,
        newcomers: 0,
        limits: rules.limits,
    };
    if matches!(rules.sort, Sort::Regret) {
        return recreate_by_regret(problem, plan, base, rules, gauge, rng, queue);
    }
    recreate_in_order(problem, plan, base, rules, gauge, rng, queue)
}

fn recreate_in_order(
    problem: &Problem,
    plan: &mut Plan,
    base: Option<&Plan>,
    rules: Rules,
    mut gauge: Gauge,
    rng: &mut Rng,
    queue: &mut Queue,
) -> bool {
    for index in 0..queue.entries.len() {
        let order = queue.entries[index].2 as usize;
        let penalty = problem.spots[order].penalty;
        let stale = base.is_some_and(|base| !base.is_assigned(order));
        let within = match blinking_slot(problem, plan, order, stale, rules.blink, rng, queue) {
            Some(slot) if slot.delta < penalty => {
                plan.insert(problem, order, slot);
                gauge.settle(slot.delta, stale, true)
            }
            _ => gauge.settle(penalty, stale, false),
        };
        if !within {
            return false;
        }
    }
    true
}

/// Two cheapest routes of a waiting order; the gap between them is its regret.
#[derive(Clone, Copy)]
struct Wish {
    order: u32,
    best: i64,
    best_vehicle: usize,
    second: i64,
    second_vehicle: usize,
}

impl Wish {
    fn of(
        problem: &Problem,
        plan: &Plan,
        order: usize,
        only_touched: bool,
        queue: &mut Queue,
    ) -> Self {
        let mut wish = Wish {
            order: order as u32,
            best: NO_SLOT,
            best_vehicle: usize::MAX,
            second: NO_SLOT,
            second_vehicle: usize::MAX,
        };
        for &vehicle in &problem.orders[order].reachable {
            if only_touched && !plan.is_touched(vehicle) {
                continue;
            }
            if let Some(slot) = queue.best_in_route(problem, plan, order, vehicle) {
                wish.offer(vehicle, slot.delta);
            }
        }
        wish
    }

    fn offer(&mut self, vehicle: usize, delta: i64) {
        if delta < self.best {
            self.second = self.best;
            self.second_vehicle = self.best_vehicle;
            self.best = delta;
            self.best_vehicle = vehicle;
        } else if delta < self.second {
            self.second = delta;
            self.second_vehicle = vehicle;
        }
    }

    fn regret(&self) -> i128 {
        let (best, second) = (i128::from(self.best), i128::from(self.second));
        if self.best == NO_SLOT {
            i128::MAX
        } else if self.second == NO_SLOT {
            ONLY_SLOT - best
        } else {
            second - best
        }
    }

    fn refresh(
        &mut self,
        problem: &Problem,
        plan: &Plan,
        changed: usize,
        only_touched: bool,
        queue: &mut Queue,
    ) {
        let order = self.order as usize;
        if self.best_vehicle == changed || self.second_vehicle == changed {
            *self = Wish::of(problem, plan, order, only_touched, queue);
        } else if problem.orders[order].reachable.contains(&changed) {
            if let Some(slot) = queue.best_in_route(problem, plan, order, changed) {
                self.offer(changed, slot.delta);
            }
        }
    }
}

/// Inserts first the order that loses most if its cheapest route is taken by another order.
fn recreate_by_regret(
    problem: &Problem,
    plan: &mut Plan,
    base: Option<&Plan>,
    rules: Rules,
    mut gauge: Gauge,
    rng: &mut Rng,
    queue: &mut Queue,
) -> bool {
    let stale_of = |order: usize| base.is_some_and(|base| !base.is_assigned(order));
    let mut wishes = std::mem::take(&mut queue.wishes);
    wishes.clear();
    let mut within = true;
    for index in 0..queue.entries.len() {
        let order = queue.entries[index].2 as usize;
        let stale = stale_of(order);
        let wish = Wish::of(problem, plan, order, stale, queue);
        if wish.best < problem.spots[order].penalty {
            wishes.push(wish);
        } else if !gauge.settle(problem.spots[order].penalty, stale, false) {
            within = false;
            wishes.clear();
            break;
        }
    }
    let mut forced = wishes
        .first()
        .is_some_and(|wish| rules.first == Some(wish.order as usize));
    while !wishes.is_empty() {
        let mut chosen = 0;
        if !forced {
            for index in 1..wishes.len() {
                if wishes[index].regret() > wishes[chosen].regret() {
                    chosen = index;
                }
            }
        }
        forced = false;
        let order = wishes.remove(chosen).order as usize;
        let penalty = problem.spots[order].penalty;
        let stale = stale_of(order);
        within = match blinking_slot(problem, plan, order, stale, rules.blink, rng, queue) {
            Some(slot) if slot.delta < penalty => {
                plan.insert(problem, order, slot);
                for wish in wishes.iter_mut() {
                    let waits_stale = stale_of(wish.order as usize);
                    wish.refresh(problem, plan, slot.vehicle, waits_stale, queue);
                }
                gauge.settle(slot.delta, stale, true)
            }
            _ => gauge.settle(penalty, stale, false),
        };
        if !within {
            break;
        }
    }
    queue.wishes = wishes;
    within
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::plan::tests::{assert_consistent, scrambled};
    use crate::engine::ruin::{self, RuinSize};
    use crate::engine::search::construct;
    use crate::instance::Objective;

    fn waiting(problem: &Problem, plan: &Plan) -> Vec<usize> {
        (0..problem.orders.len())
            .filter(|&order| !plan.is_assigned(order) && problem.spots[order].penalty > 0)
            .collect()
    }

    fn recreate_with_fresh_regrets(problem: &Problem, plan: &mut Plan, order_of_offers: &[usize]) {
        let mut queue = Queue::default();
        queue.prepare(problem);
        let mut pending = order_of_offers.to_vec();
        while !pending.is_empty() {
            let mut chosen = 0;
            let mut widest = i128::MIN;
            for (index, &order) in pending.iter().enumerate() {
                let gap = Wish::of(problem, plan, order, false, &mut queue).regret();
                if gap > widest {
                    widest = gap;
                    chosen = index;
                }
            }
            let order = pending.remove(chosen);
            match cheapest_slot(problem, plan, order, false, &mut queue) {
                Some(slot) if slot.delta < problem.spots[order].penalty => {
                    plan.insert(problem, order, slot)
                }
                _ => {}
            }
        }
    }

    #[test]
    fn regret_order_matches_regrets_recomputed_after_every_insertion() {
        let size = RuinSize {
            average: 12.0,
            longest: 10.0,
        };
        for (name, seed) in [
            ("demo", 1),
            ("yugocentr", 2),
            ("vostok", 3),
            ("yugo-vostok", 6),
        ] {
            for objective in [Objective::MinEngineers, Objective::Balanced] {
                let problem = scrambled(name, objective, seed);
                let mut plan = construct(&problem, seed, seed, None);
                let mut rng = Rng::new(seed, 5);
                let mut scratch = Vec::new();
                for round in 0..40 {
                    plan.forget_touched();
                    ruin::strings(&problem, &mut plan, size, &mut rng, &mut scratch);
                    let mut expected = plan.clone();
                    let rules = Rules {
                        sort: Sort::Regret,
                        first: None,
                        blink: 0.0,
                        limits: Limits::NONE,
                    };
                    let mut queue = Queue::default();
                    let mut offers = Rng::new(seed, 100 + round);
                    let mut same_offers = Rng::new(seed, 100 + round);
                    let finished =
                        recreate(&problem, &mut plan, None, rules, &mut offers, &mut queue);
                    assert!(finished);
                    assert_consistent(&problem, &plan);
                    let mut order_of_offers: Vec<(u64, usize)> = waiting(&problem, &expected)
                        .into_iter()
                        .map(|order| (same_offers.next_u64(), order))
                        .collect();
                    order_of_offers.sort_unstable();
                    let order_of_offers: Vec<usize> = order_of_offers
                        .into_iter()
                        .map(|(_, order)| order)
                        .collect();
                    recreate_with_fresh_regrets(&problem, &mut expected, &order_of_offers);
                    assert_eq!(plan.to_routes(), expected.to_routes());
                }
            }
        }
    }

    #[test]
    fn regret_puts_the_order_with_a_single_route_first() {
        let lonely = Wish {
            order: 0,
            best: 500,
            best_vehicle: 1,
            second: NO_SLOT,
            second_vehicle: usize::MAX,
        };
        let flexible = Wish {
            order: 1,
            best: 100,
            best_vehicle: 1,
            second: 90_000,
            second_vehicle: 2,
        };
        let homeless = Wish {
            order: 2,
            best: NO_SLOT,
            best_vehicle: usize::MAX,
            second: NO_SLOT,
            second_vehicle: usize::MAX,
        };
        let costly = Wish {
            best: 1 << 55,
            ..lonely
        };
        assert!(homeless.regret() > lonely.regret());
        assert!(lonely.regret() > flexible.regret());
        assert!(costly.regret() > flexible.regret());
        assert_eq!(flexible.regret(), 89_900);
    }
}
