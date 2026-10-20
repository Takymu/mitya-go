use std::time::Instant;

use crate::instance::Problem;
use crate::meter::{Meter, Part};
use crate::rng::Rng;
use crate::stop::StopControl;

use super::plan::Plan;
use super::polish::{polish, Bench};
use super::recreate::{recreate, Limits, Queue, Rules, Sort, ALL_SORTS};
use super::ruin::{self, RuinSize};
use super::watch::Watch;

const CLOCK_PERIOD: u64 = 16;
const COVER_COOLING: f64 = 8.0;
const FREEZE: f64 = 0.02;
const MAX_SLACK: f64 = 1e15;
const MOST_BLINK: f64 = 0.1;

/// Total budget of a run.
#[derive(Clone, Copy)]
pub enum Budget {
    Seconds(f64),
    Iterations(u64),
}

/// Search settings that are varied in experiments.
#[derive(Clone, Copy)]
pub struct Settings {
    pub ruin: RuinSize,
    pub heat: f64,
    pub chill: f64,
    pub cover: f64,
    pub cover_share: f64,
    pub quench_share: f64,
    pub absent_share: f64,
    pub slot_share: f64,
    pub route_share: f64,
    pub blink: f64,
    pub polish_period: u64,
    pub regret_share: f64,
    pub blink_small: f64,
    pub swap_heat: f64,
    pub cover_spread: f64,
    pub zone_share: f64,
    pub trade_share: f64,
    pub trade_heat: f64,
    pub return_share: f64,
    pub scout_share: f64,
    pub lone_scout_share: f64,
    pub scout_return: f64,
}

impl Default for Settings {
    fn default() -> Self {
        Settings {
            ruin: RuinSize {
                average: 10.0,
                longest: 10.0,
            },
            heat: 2.0,
            chill: 0.3,
            cover: 0.25,
            cover_share: 0.1,
            quench_share: 0.1,
            absent_share: 0.1,
            slot_share: 0.2,
            route_share: 0.05,
            blink: 0.01,
            polish_period: 5000,
            regret_share: 0.3,
            blink_small: 5.0,
            swap_heat: 0.3,
            cover_spread: 0.4,
            zone_share: 0.0,
            trade_share: 0.2,
            trade_heat: 0.1,
            return_share: 0.05,
            scout_share: 0.5,
            lone_scout_share: 0.75,
            scout_return: 0.1,
        }
    }
}

/// Slice of a run executed by an island between synchronisations.
pub struct Epoch<'a> {
    pub run_started: Instant,
    pub budget: Budget,
    pub time_end: f64,
    pub iteration_end: u64,
    pub stop: StopControl,
    pub watch: &'a Watch,
}

/// One independent ruin and recreate search with its own random stream.
pub struct Island {
    rng: Rng,
    current: Plan,
    work: Plan,
    pub best: Plan,
    settings: Settings,
    unit: f64,
    cover_temperature: f64,
    swap_temperature: f64,
    trade_temperature: f64,
    traded: bool,
    quenching: bool,
    temperature: f64,
    pub iterations: u64,
    pub stale_epochs: u32,
    pub history: Vec<(f64, i64)>,
    pub failed: bool,
    pub scouting: bool,
    pub seeded: i64,
    pub meter: Meter,
    #[cfg(test)]
    pub trap: u64,
    queue: Queue,
    bench: Bench,
    scratch: Vec<u32>,
    touched: Vec<u16>,
}

/// Builds a starting plan by greedy insertion in an order that depends on the island.
pub fn construct(problem: &Problem, index: u64, seed: u64, initial: Option<&Plan>) -> Plan {
    let mut rng = Rng::new(seed, 1000 + index);
    let mut plan = initial.cloned().unwrap_or_else(|| Plan::empty(problem));
    let sort = ALL_SORTS[(index as usize + 1) % ALL_SORTS.len()];
    let rules = Rules {
        sort,
        first: None,
        blink: 0.0,
        limits: Limits::NONE,
    };
    recreate(
        problem,
        &mut plan,
        None,
        rules,
        &mut rng,
        &mut Queue::default(),
    );
    plan.forget_touched();
    plan
}

/// Blink rate of a task: raised on small tasks, where cheapest insertion alone cannot reach some plans.
fn blink_for(orders: usize, settings: &Settings) -> f64 {
    let small = settings.blink_small / orders.max(1) as f64;
    settings.blink.max((small * small).min(MOST_BLINK))
}

fn distance_unit(problem: &Problem, plan: &Plan) -> f64 {
    let mut meters = 0;
    for (vehicle, route) in plan.routes.iter().enumerate() {
        let mut node = problem.vehicles[vehicle].start_node;
        for &order in &route.orders {
            let next = problem.spots[order as usize].node;
            meters += problem.distance[node * problem.node_count + next];
            node = next;
        }
    }
    (meters as f64 / plan.assigned().max(1) as f64).max(1.0)
}

impl Island {
    /// Creates an island that starts from a given plan.
    pub fn new(problem: &Problem, index: u64, seed: u64, start: Plan, settings: Settings) -> Self {
        let unit = distance_unit(problem, &start);
        let mut settings = settings;
        settings.blink = blink_for(problem.orders.len(), &settings);
        let cheapest_drop = problem
            .spots
            .iter()
            .map(|spot| spot.penalty)
            .filter(|&penalty| penalty > 0)
            .min()
            .unwrap_or(0);
        Island {
            rng: Rng::new(seed, index + 1),
            work: start.clone(),
            best: start.clone(),
            current: start,
            settings,
            unit,
            cover_temperature: settings.cover * cheapest_drop as f64,
            swap_temperature: settings.swap_heat * cheapest_drop as f64,
            trade_temperature: settings.trade_heat * cheapest_drop as f64,
            traded: false,
            quenching: false,
            temperature: settings.heat * unit,
            iterations: 0,
            stale_epochs: 0,
            history: Vec::new(),
            failed: false,
            scouting: false,
            seeded: i64::MIN,
            meter: Meter::default(),
            #[cfg(test)]
            trap: 0,
            queue: Queue::default(),
            bench: Bench::default(),
            scratch: Vec::new(),
            touched: Vec::new(),
        }
    }

    /// True when a stale island should move to a plan that leaves less unassigned and that it has not tried yet.
    pub fn takes(&self, plan: &Plan) -> bool {
        self.stale_epochs > 0
            && plan.drop_cost() < self.best.drop_cost()
            && plan.total() != self.seeded
    }

    /// Ends scouting: the island goes on from a plan in the prices of the task and forgets positions remembered in other prices.
    pub fn settle(&mut self, plan: &Plan) {
        self.restart_from(plan);
        self.scouting = false;
        self.queue = Queue::default();
    }

    /// Restarts this island from another plan, typically the global best.
    pub fn restart_from(&mut self, plan: &Plan) {
        self.current.copy_from(plan);
        self.work.copy_from(plan);
        self.best.copy_from(plan);
        self.stale_epochs = 0;
        self.quenching = false;
    }

    fn cool(&mut self, progress: f64) {
        let progress = progress.clamp(0.0, 1.0);
        let start = self.settings.heat * self.unit;
        let end = self.settings.chill * self.unit;
        let covering = self.cover_temperature > start;
        let cover_end = if covering {
            self.settings.cover_share
        } else {
            0.0
        };
        let quench_start = 1.0 - self.settings.quench_share;
        if progress < cover_end {
            let ratio: f64 = 1.0 / COVER_COOLING;
            self.temperature = self.cover_temperature * ratio.powf(progress / cover_end);
        } else if progress < quench_start {
            let phase = (progress - cover_end) / (quench_start - cover_end);
            self.temperature = start * (end / start).powf(phase);
        } else {
            self.enter_quench();
            let ratio = (FREEZE * self.unit / end).min(1.0);
            let phase = (progress - quench_start) / self.settings.quench_share;
            self.temperature = end * ratio.powf(phase);
        }
    }

    fn enter_quench(&mut self) {
        if self.quenching {
            return;
        }
        self.quenching = true;
        self.current.copy_from(&self.best);
        self.work.copy_from(&self.best);
    }

    fn epoch_finished(&mut self, epoch: &Epoch) -> bool {
        if epoch.stop.signalled() {
            return true;
        }
        match epoch.budget {
            Budget::Seconds(total) => {
                if !self.iterations.is_multiple_of(CLOCK_PERIOD) {
                    return false;
                }
                let elapsed = epoch.run_started.elapsed().as_secs_f64();
                self.cool(elapsed / total);
                elapsed >= epoch.time_end || epoch.stop.should_stop() || epoch.watch.stalled()
            }
            Budget::Iterations(total) => {
                if self.iterations.is_multiple_of(CLOCK_PERIOD) {
                    self.cool(self.iterations as f64 / total as f64);
                }
                self.iterations >= epoch.iteration_end
            }
        }
    }

    /// Runs iterations until the epoch ends.
    pub fn run_epoch(&mut self, problem: &Problem, epoch: &Epoch) {
        let best_at_start = self.best.total();
        self.meter.begin_epoch();
        while !self.epoch_finished(epoch) {
            self.iterate(problem, epoch);
        }
        self.meter.end_epoch();
        if self.best.total() < best_at_start {
            self.stale_epochs = 0;
        } else {
            self.stale_epochs += 1;
        }
    }

    fn trade(&mut self, problem: &Problem) -> Option<usize> {
        let share = self.settings.trade_share;
        if share > 0.0 && self.rng.chance(share) {
            ruin::trade_routes(problem, &mut self.work, &mut self.rng)
        } else {
            None
        }
    }

    fn ruin(&mut self, problem: &Problem) -> Option<usize> {
        let traded = self.trade(problem);
        self.traded = traded.is_some();
        self.ruin_strings(problem).or(traded)
    }

    fn ruin_strings(&mut self, problem: &Problem) -> Option<usize> {
        let size = self.settings.ruin;
        let shares = &self.settings;
        let pick = self.rng.unit();
        let (plan, rng, scratch) = (&mut self.work, &mut self.rng, &mut self.scratch);
        if pick < shares.slot_share {
            return ruin::slot_for_absent(problem, plan, size, rng, scratch);
        }
        let returning = problem.zoned && problem.zone_return > 0;
        let zone_start = 1.0 - shares.zone_share;
        if returning && pick >= zone_start - shares.return_share && pick < zone_start {
            let first = ruin::undo_return(problem, plan, size, rng, scratch);
            if first.is_none() {
                ruin::strings(problem, plan, size, rng, scratch);
            }
            return first;
        }
        if pick < shares.slot_share + shares.absent_share {
            ruin::around_absent(problem, plan, size, rng, scratch);
        } else if pick < shares.slot_share + shares.absent_share + shares.route_share {
            ruin::whole_route(problem, plan, size, rng, scratch);
        } else if problem.zoned && pick >= 1.0 - shares.zone_share {
            ruin::zone_visit(problem, plan, size, rng, scratch);
        } else {
            ruin::strings(problem, plan, size, rng, scratch);
        }
        None
    }

    fn iterate(&mut self, problem: &Problem, epoch: &Epoch) {
        self.iterations += 1;
        #[cfg(test)]
        assert_ne!(self.iterations, self.trap, "trap set by a test");
        self.meter.begin();
        self.work.forget_touched();
        let cold = self.acceptance_limit();
        let mut limits = Limits {
            cold,
            wide: self.swap_limit().max(cold),
        };
        let first = self.ruin(problem);
        if self.traded {
            limits.cold = self.trade_limit().max(limits.cold);
            limits.wide = limits.wide.max(limits.cold);
        }
        self.meter.charge(Part::Ruin);
        let finished = self.rebuild_work(problem, first, limits);
        self.meter.charge(Part::Recreate);
        if finished && self.work.total() < self.best.total() {
            self.current.sync_from(&self.work, &self.touched);
            self.record_current(problem, epoch);
        } else if finished {
            self.current.sync_from(&self.work, &self.touched);
        } else {
            self.work.sync_from(&self.current, &self.touched);
        }
        self.meter.charge(Part::Accept);
        let period = self.settings.polish_period;
        if period > 0 && self.iterations.is_multiple_of(period) {
            self.polish_current(problem, epoch);
            self.meter.charge(Part::Polish);
        }
    }

    fn acceptance_limit(&mut self) -> i64 {
        let chance = self.rng.unit().max(f64::MIN_POSITIVE);
        let slack = (-self.temperature * chance.ln()).min(MAX_SLACK);
        self.current.total() + slack as i64
    }

    fn swap_limit(&mut self) -> i64 {
        if self.settings.swap_heat <= 0.0 || self.quenching {
            return i64::MIN;
        }
        let chance = self.rng.unit().max(f64::MIN_POSITIVE);
        let slack = (-self.swap_temperature * chance.ln()).min(MAX_SLACK);
        self.current.total() + slack as i64
    }

    fn trade_limit(&mut self) -> i64 {
        if self.trade_temperature <= 0.0 || self.quenching {
            return i64::MIN;
        }
        let chance = self.rng.unit().max(f64::MIN_POSITIVE);
        let slack = (-self.trade_temperature * chance.ln()).min(MAX_SLACK);
        self.current.total() + slack as i64
    }

    fn rebuild_work(&mut self, problem: &Problem, first: Option<usize>, limits: Limits) -> bool {
        let mut sort = ALL_SORTS[self.rng.below(ALL_SORTS.len())];
        if self.settings.regret_share > 0.0 && self.rng.chance(self.settings.regret_share) {
            sort = Sort::Regret;
        }
        let rules = Rules {
            sort,
            first,
            blink: self.settings.blink,
            limits,
        };
        let finished = recreate(
            problem,
            &mut self.work,
            Some(&self.current),
            rules,
            &mut self.rng,
            &mut self.queue,
        );
        self.touched.clear();
        self.touched.extend_from_slice(self.work.touched());
        finished
    }

    fn record_current(&mut self, problem: &Problem, epoch: &Epoch) {
        if self.current.total() < self.best.total() {
            self.best.copy_from(&self.current);
            self.unit = distance_unit(problem, &self.best);
            if self.scouting {
                return;
            }
            let elapsed = epoch.run_started.elapsed().as_secs_f64();
            self.history.push((elapsed, self.best.total()));
            epoch.watch.report(&self.best);
        }
    }

    fn polish_current(&mut self, problem: &Problem, epoch: &Epoch) {
        let before = self.current.total();
        polish(problem, &mut self.current, &mut self.bench, &epoch.stop);
        self.current.forget_touched();
        if self.current.total() > before {
            self.current.copy_from(&self.work);
            return;
        }
        self.work.copy_from(&self.current);
        self.record_current(problem, epoch);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::plan::tests::{assert_consistent, load, scrambled};
    use crate::instance::Objective;

    fn epoch(iterations: u64, watch: &Watch) -> Epoch<'_> {
        Epoch {
            run_started: Instant::now(),
            budget: Budget::Iterations(iterations),
            time_end: 0.0,
            iteration_end: iterations,
            stop: StopControl::without_signals(None),
            watch,
        }
    }

    #[test]
    fn every_iteration_keeps_all_plans_consistent() {
        for (name, seed) in [("demo", 1), ("yugocentr", 2), ("vostok", 3)] {
            for objective in [
                Objective::MinEngineers,
                Objective::MinDistance,
                Objective::Balanced,
            ] {
                let problem = scrambled(name, objective, seed);
                let start = construct(&problem, seed, seed, None);
                assert_consistent(&problem, &start);
                let mut island = Island::new(&problem, 0, seed, start, Settings::default());
                let watch = Watch::silent(Instant::now());
                let epoch = epoch(400, &watch);
                for _ in 0..400 {
                    island.iterate(&problem, &epoch);
                    assert_consistent(&problem, &island.work);
                    assert_consistent(&problem, &island.current);
                    assert_consistent(&problem, &island.best);
                    assert_eq!(island.work.total(), island.current.total());
                    assert_eq!(island.work.to_routes(), island.current.to_routes());
                    assert!(island.best.total() <= island.current.total());
                }
            }
        }
    }

    #[test]
    fn small_tasks_blink_more_and_large_ones_keep_the_base_rate() {
        let settings = Settings::default();
        assert_eq!(blink_for(0, &settings), MOST_BLINK);
        assert_eq!(blink_for(8, &settings), MOST_BLINK);
        assert!((blink_for(25, &settings) - 0.04).abs() < 1e-12);
        assert_eq!(blink_for(60, &settings), settings.blink);
        assert_eq!(blink_for(500, &settings), settings.blink);
        let plain = Settings {
            blink_small: 0.0,
            ..settings
        };
        assert_eq!(blink_for(3, &plain), plain.blink);
    }

    #[test]
    fn wide_acceptance_is_off_in_the_final_cooling_and_never_below_the_current_plan() {
        let problem = load("yugo-vostok", Objective::MinDistance);
        let start = construct(&problem, 0, 4, None);
        let mut island = Island::new(&problem, 0, 4, start, Settings::default());
        for _ in 0..200 {
            assert!(island.swap_limit() >= island.current.total());
        }
        island.enter_quench();
        assert_eq!(island.swap_limit(), i64::MIN);
        let narrow = Settings {
            swap_heat: 0.0,
            ..Settings::default()
        };
        let start = construct(&problem, 0, 4, None);
        let mut island = Island::new(&problem, 0, 4, start, narrow);
        assert_eq!(island.swap_limit(), i64::MIN);
    }

    #[test]
    fn a_worse_plan_is_kept_at_zero_temperature_only_with_a_new_order_or_after_a_trade() {
        let problem = load("yugo-vostok", Objective::MinDistance);
        let start = construct(&problem, 0, 9, None);
        let mut island = Island::new(&problem, 0, 9, start, Settings::default());
        let watch = Watch::silent(Instant::now());
        let epoch = epoch(3000, &watch);
        island.temperature = 0.0;
        let mut widened = 0;
        for _ in 0..3000 {
            let before = island.current.clone();
            island.iterate(&problem, &epoch);
            if island.current.total() > before.total() {
                let served_new = (0..problem.orders.len())
                    .any(|order| !before.is_assigned(order) && island.current.is_assigned(order));
                assert!(served_new || island.traded);
                widened += usize::from(served_new);
            }
        }
        assert!(widened > 0, "no plan needed the wide acceptance");
    }

    #[test]
    fn search_improves_the_constructed_plan() {
        let problem = load("vostok", Objective::MinDistance);
        let start = construct(&problem, 0, 1, None);
        let before = start.total();
        let mut island = Island::new(&problem, 0, 1, start, Settings::default());
        let watch = Watch::silent(Instant::now());
        island.run_epoch(&problem, &epoch(3000, &watch));
        assert!(island.best.total() < before);
        assert_eq!(island.iterations, 3000);
    }
}
