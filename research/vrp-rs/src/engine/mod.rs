pub mod plan;
pub mod polish;
pub mod recreate;
pub mod ruin;
pub mod search;
pub mod watch;

use std::time::Instant;

use crate::instance::Problem;
use crate::meter::Meter;
use crate::stop::StopControl;

use plan::Plan;
use search::{construct, Budget, Epoch, Island, Settings};
use watch::Watch;

const ITERATION_EPOCHS: u64 = 8;
const RESTART_AFTER_STALE_EPOCHS: u32 = 2;

/// Parameters of a parallel search run.
pub struct RunParams {
    pub budget: Budget,
    pub threads: usize,
    pub seed: u64,
    pub initial: Option<Plan>,
    pub settings: Settings,
}

/// Best plan found together with run statistics.
pub struct RunResult {
    pub best: Plan,
    pub history: Vec<(f64, i64)>,
    pub iterations: u64,
    pub elapsed: f64,
    pub failed_islands: usize,
    pub meters: Vec<Meter>,
}

fn epoch_plan(budget: Budget) -> (u64, f64) {
    match budget {
        Budget::Seconds(total) => {
            let length = (total / 6.0).clamp(0.5, 5.0);
            ((total / length).ceil() as u64, length)
        }
        Budget::Iterations(_) => (ITERATION_EPOCHS, 0.0),
    }
}

fn best_island(islands: &[Island]) -> &Island {
    let mut best = &islands[0];
    for island in &islands[1..] {
        if !island.scouting && island.best.total() < best.best.total() {
            best = island;
        }
    }
    best
}

fn scouting_pays(problem: &Problem, params: &RunParams) -> bool {
    problem.zoned && problem.zone_return > 0 && params.settings.scout_share > 0.0
}

/// How many islands search with a cheaper return to a zone: none when the task does not price such returns.
fn scout_count(problem: &Problem, params: &RunParams) -> usize {
    let threads = params.threads.max(1);
    if !scouting_pays(problem, params) {
        return 0;
    }
    ((threads as f64 * params.settings.scout_share) as usize).min(threads - 1)
}

/// How many first epochs a lone island spends scouting, since it has no island to scout for it.
fn lone_scout_epochs(problem: &Problem, params: &RunParams, epochs: u64) -> u64 {
    if params.threads.max(1) > 1 || !scouting_pays(problem, params) {
        return 0;
    }
    (epochs as f64 * params.settings.lone_scout_share) as u64
}

fn relaxed_problem(problem: &Problem, params: &RunParams) -> Option<Problem> {
    if !scouting_pays(problem, params) {
        return None;
    }
    let price = (problem.zone_return as f64 * params.settings.scout_return) as i64;
    Some(problem.with_zone_return(price.max(1)))
}

fn side<'a>(problem: &'a Problem, relaxed: Option<&'a Problem>, scouting: bool) -> &'a Problem {
    relaxed.filter(|_| scouting).unwrap_or(problem)
}

/// Best plan of the scouting islands that leaves the least unassigned, priced by the task itself.
fn scouted(problem: &Problem, islands: &[Island]) -> Option<Plan> {
    let mut found: Option<Plan> = None;
    for island in islands
        .iter()
        .filter(|island| island.scouting && !island.failed)
    {
        let plan = Plan::from_routes(problem, &island.best.to_routes());
        let better = found
            .as_ref()
            .is_none_or(|kept| (plan.drop_cost(), plan.total()) < (kept.drop_cost(), kept.total()));
        if better {
            found = Some(plan);
        }
    }
    found
}

/// Turns scouting islands into ordinary ones that start from their best plan in the prices of the task.
fn settle_scouts(problem: &Problem, islands: &mut [Island]) {
    for island in islands.iter_mut().filter(|island| island.scouting) {
        let plan = Plan::from_routes(problem, &island.best.to_routes());
        island.settle(&plan);
    }
}

fn merged_history(initial: &[(f64, i64)], islands: &[Island]) -> Vec<(f64, i64)> {
    let mut events: Vec<(f64, i64)> = initial.to_vec();
    for island in islands {
        events.extend(island.history.iter().copied());
    }
    events.sort_by(|left, right| left.0.total_cmp(&right.0));
    let mut merged: Vec<(f64, i64)> = Vec::new();
    for (time, total) in events {
        if merged.last().is_none_or(|&(_, best)| total < best) {
            merged.push((time, total));
        }
    }
    merged
}

fn protected<T>(work: impl FnOnce() -> T) -> Option<T> {
    std::panic::catch_unwind(std::panic::AssertUnwindSafe(work)).ok()
}

/// Settings of one island: the hot phase share changes evenly from the first island to the last.
fn island_settings(params: &RunParams, index: u64) -> Settings {
    let mut settings = params.settings;
    let last = params.threads.max(1) as u64 - 1;
    if last > 0 {
        let step = (settings.cover_spread - settings.cover_share) / last as f64;
        settings.cover_share += step * index as f64;
    }
    settings
}

/// Longest hot phase share among the islands of a run.
pub fn longest_cover_share(settings: &Settings, threads: usize) -> f64 {
    if threads > 1 {
        settings.cover_share.max(settings.cover_spread)
    } else {
        settings.cover_share
    }
}

fn start_island(problem: &Problem, index: u64, params: &RunParams) -> Island {
    start_island_from(problem, index, params, params.initial.as_ref())
}

fn start_island_from(
    problem: &Problem,
    index: u64,
    params: &RunParams,
    initial: Option<&Plan>,
) -> Island {
    let constructed = protected(|| construct(problem, index, params.seed, initial));
    let failed = constructed.is_none();
    let start =
        constructed.unwrap_or_else(|| initial.cloned().unwrap_or_else(|| Plan::empty(problem)));
    let settings = island_settings(params, index);
    let mut island = Island::new(problem, index, params.seed, start, settings);
    island.failed = failed;
    island
}

fn run_islands(
    problem: &Problem,
    relaxed: Option<&Problem>,
    islands: &mut [Island],
    epoch: &Epoch,
) {
    std::thread::scope(|scope| {
        let mut handles = Vec::new();
        for island in islands.iter_mut() {
            if island.failed {
                continue;
            }
            let problem = side(problem, relaxed, island.scouting);
            handles.push(scope.spawn(move || {
                if protected(|| island.run_epoch(problem, epoch)).is_none() {
                    island.failed = true;
                }
            }));
        }
        for handle in handles {
            handle
                .join()
                .expect("island worker panicked outside protection");
        }
    });
}

/// Runs the island search and returns the best plan.
pub fn run(
    problem: &Problem,
    params: RunParams,
    stop: &StopControl,
    watch: &Watch,
    started: Instant,
) -> RunResult {
    let threads = params.threads.max(1);
    let relaxed = relaxed_problem(problem, &params);
    let relaxed = relaxed.as_ref();
    let (epoch_count, epoch_seconds) = epoch_plan(params.budget);
    let lone_epochs = lone_scout_epochs(problem, &params, epoch_count);
    let first_scout = if lone_epochs > 0 {
        0
    } else {
        threads - scout_count(problem, &params)
    };
    let relaxed_initial = relaxed.and_then(|relaxed| {
        let initial = params.initial.as_ref()?;
        Some(Plan::from_routes(relaxed, &initial.to_routes()))
    });
    let mut islands: Vec<Island> = (0..threads)
        .map(|index| {
            if index < first_scout {
                return start_island(problem, index as u64, &params);
            }
            let relaxed = side(problem, relaxed, true);
            let mut island =
                start_island_from(relaxed, index as u64, &params, relaxed_initial.as_ref());
            island.scouting = true;
            island
        })
        .collect();
    let mut global_best = scouted(problem, &islands)
        .filter(|_| first_scout == 0)
        .unwrap_or_else(|| best_island(&islands).best.clone());
    let mut events = vec![(started.elapsed().as_secs_f64(), global_best.total())];
    watch.report(&global_best);
    for index in 1..=epoch_count {
        if stop.should_stop() || watch.stalled() {
            break;
        }
        let iteration_end = match params.budget {
            Budget::Iterations(total) => {
                ((u128::from(total) * u128::from(index)) / u128::from(epoch_count)) as u64
            }
            Budget::Seconds(_) => 0,
        };
        let epoch = Epoch {
            run_started: started,
            budget: params.budget,
            time_end: epoch_seconds * index as f64,
            iteration_end,
            stop: stop.clone(),
            watch,
        };
        run_islands(problem, relaxed, &mut islands, &epoch);
        let leader = best_island(&islands);
        if !leader.scouting && leader.best.total() < global_best.total() {
            global_best.copy_from(&leader.best);
        }
        let scout = scouted(problem, &islands);
        if let Some(plan) = scout
            .as_ref()
            .filter(|plan| plan.total() < global_best.total())
        {
            global_best.copy_from(plan);
            events.push((started.elapsed().as_secs_f64(), global_best.total()));
            watch.report(&global_best);
        }
        for island in islands.iter_mut() {
            if island.failed || island.scouting {
                continue;
            }
            let lagging = island.best.total() > global_best.total();
            if let Some(plan) = scout.as_ref().filter(|plan| island.takes(plan)) {
                island.restart_from(plan);
                island.seeded = plan.total();
            } else if lagging && island.stale_epochs >= RESTART_AFTER_STALE_EPOCHS {
                island.restart_from(&global_best);
            }
        }
        if index == lone_epochs {
            settle_scouts(problem, &mut islands);
        }
    }
    let mut history = merged_history(&events, &islands);
    let elapsed = started.elapsed().as_secs_f64();
    if history
        .last()
        .is_none_or(|&(_, best)| global_best.total() < best)
    {
        history.push((elapsed, global_best.total()));
    }
    RunResult {
        best: global_best,
        history,
        iterations: islands.iter().map(|island| island.iterations).sum(),
        elapsed,
        failed_islands: islands.iter().filter(|island| island.failed).count(),
        meters: islands.iter().map(|island| island.meter.clone()).collect(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::plan::tests::{assert_consistent, load, scrambled};
    use crate::instance::Objective;

    fn params(iterations: u64, threads: usize, seed: u64) -> RunParams {
        RunParams {
            budget: Budget::Iterations(iterations),
            threads,
            seed,
            initial: None,
            settings: Settings::default(),
        }
    }

    #[test]
    fn hot_phase_share_grows_from_the_first_island_to_the_last() {
        let four = params(1000, 4, 1);
        let shares: Vec<f64> = (0..4)
            .map(|index| island_settings(&four, index).cover_share)
            .collect();
        assert_eq!(shares[0], four.settings.cover_share);
        assert_eq!(shares[3], four.settings.cover_spread);
        assert!(shares.windows(2).all(|pair| pair[0] < pair[1]));
        assert_eq!(
            longest_cover_share(&four.settings, 4),
            four.settings.cover_spread
        );
        let one = params(1000, 1, 1);
        assert_eq!(
            island_settings(&one, 0).cover_share,
            one.settings.cover_share
        );
        assert_eq!(
            longest_cover_share(&one.settings, 1),
            one.settings.cover_share
        );
    }

    fn scouting(iterations: u64, threads: usize, seed: u64) -> RunParams {
        let mut run_params = params(iterations, threads, seed);
        run_params.settings.scout_share = 0.5;
        run_params.settings.lone_scout_share = 0.75;
        run_params
    }

    fn alone(iterations: u64, threads: usize, seed: u64) -> RunParams {
        let mut run_params = params(iterations, threads, seed);
        run_params.settings.scout_share = 0.0;
        run_params
    }

    #[test]
    fn scouts_take_half_of_the_islands_only_when_returns_are_priced() {
        let priced = scrambled("yugo-vostok", Objective::MinEngineers, 2);
        assert!(priced.zoned && priced.zone_return > 0);
        assert_eq!(scout_count(&priced, &scouting(1000, 4, 1)), 2);
        assert_eq!(scout_count(&priced, &scouting(1000, 3, 1)), 1);
        assert_eq!(scout_count(&priced, &scouting(1000, 2, 1)), 1);
        assert_eq!(scout_count(&priced, &scouting(1000, 1, 1)), 0);
        assert_eq!(lone_scout_epochs(&priced, &scouting(1000, 1, 1), 6), 4);
        assert_eq!(lone_scout_epochs(&priced, &scouting(1000, 1, 1), 8), 6);
        assert_eq!(lone_scout_epochs(&priced, &scouting(1000, 2, 1), 6), 0);
        assert_eq!(lone_scout_epochs(&priced, &alone(1000, 1, 1), 6), 0);
        assert_eq!(scout_count(&priced, &alone(1000, 4, 1)), 0);
        let free = load("yugo-vostok", Objective::MinEngineers);
        assert_eq!(free.zone_return, 0);
        assert_eq!(scout_count(&free, &scouting(1000, 4, 1)), 0);
        assert_eq!(lone_scout_epochs(&free, &scouting(1000, 1, 1), 6), 0);
        let relaxed = relaxed_problem(&priced, &scouting(1000, 4, 1)).unwrap();
        assert_eq!(relaxed.zone_return, priced.zone_return / 10);
    }

    #[test]
    fn a_run_with_scouts_answers_in_the_prices_of_the_task() {
        for (seed, threads) in [(2, 4), (3, 4), (4, 2), (7, 1), (8, 1)] {
            let problem = scrambled("yugo-vostok", Objective::MinEngineers, seed);
            let stop = StopControl::without_signals(None);
            let run_once = || {
                run(
                    &problem,
                    scouting(6000, threads, seed),
                    &stop,
                    &Watch::silent(Instant::now()),
                    Instant::now(),
                )
            };
            let first = run_once();
            assert_consistent(&problem, &first.best);
            assert_eq!(first.iterations, 6000 * threads as u64);
            assert_eq!(first.history.last().unwrap().1, first.best.total());
            assert!(first.history.windows(2).all(|pair| pair[0].1 > pair[1].1));
            assert_eq!(first.best.to_routes(), run_once().best.to_routes());
        }
    }

    #[test]
    fn same_seed_gives_the_same_plan() {
        let problem = load("yugocentr", Objective::MinEngineers);
        let stop = StopControl::without_signals(None);
        let first = run(
            &problem,
            params(6000, 3, 7),
            &stop,
            &Watch::silent(Instant::now()),
            Instant::now(),
        );
        let second = run(
            &problem,
            params(6000, 3, 7),
            &stop,
            &Watch::silent(Instant::now()),
            Instant::now(),
        );
        let other = run(
            &problem,
            params(6000, 3, 8),
            &stop,
            &Watch::silent(Instant::now()),
            Instant::now(),
        );
        assert_consistent(&problem, &first.best);
        assert_eq!(first.best.to_routes(), second.best.to_routes());
        assert_eq!(first.iterations, 18000);
        assert_ne!(first.best.to_routes(), other.best.to_routes());
    }

    #[test]
    fn panic_of_one_island_leaves_the_others_running() {
        let problem = load("vostok", Objective::MinDistance);
        let run_params = params(2000, 3, 5);
        let mut islands: Vec<Island> = (0..3)
            .map(|index| start_island(&problem, index, &run_params))
            .collect();
        let before = best_island(&islands).best.total();
        islands[1].trap = 100;
        let watch = Watch::silent(Instant::now());
        let epoch = Epoch {
            run_started: Instant::now(),
            budget: run_params.budget,
            time_end: 0.0,
            iteration_end: 2000,
            stop: StopControl::without_signals(None),
            watch: &watch,
        };
        run_islands(&problem, None, &mut islands, &epoch);
        assert!(islands[1].failed);
        assert_eq!(islands[1].iterations, 100);
        assert!(!islands[0].failed && !islands[2].failed);
        assert_eq!(islands[0].iterations, 2000);
        let leader = best_island(&islands);
        assert_consistent(&problem, &leader.best);
        assert!(leader.best.total() < before);
        run_islands(&problem, None, &mut islands, &epoch);
        assert_eq!(islands[1].iterations, 100);
    }

    #[test]
    fn early_stop_returns_a_consistent_plan() {
        for checks in [1, 2, 50, 3000] {
            let problem = scrambled("vostok", Objective::MinDistance, 4);
            let stop = StopControl::stop_after_checks(checks);
            let result = run(
                &problem,
                params(200_000, 2, 1),
                &stop,
                &Watch::silent(Instant::now()),
                Instant::now(),
            );
            assert!(stop.was_stopped());
            assert_consistent(&problem, &result.best);
            assert!(result.iterations < 400_000);
            assert!(!result.history.is_empty());
        }
    }

    #[test]
    fn initial_plan_is_never_made_worse() {
        let problem = load("demo", Objective::MinEngineers);
        let stop = StopControl::without_signals(None);
        let first = run(
            &problem,
            params(20_000, 1, 3),
            &stop,
            &Watch::silent(Instant::now()),
            Instant::now(),
        );
        let mut again = params(50, 1, 5);
        again.initial = Some(first.best.clone());
        let second = run(
            &problem,
            again,
            &stop,
            &Watch::silent(Instant::now()),
            Instant::now(),
        );
        assert_consistent(&problem, &second.best);
        assert!(second.best.total() <= first.best.total());
    }

    #[test]
    fn search_handles_lunch_reassignment_cost_and_span_together() {
        let mut middle = 0;
        for seed in [3, 7, 11] {
            let problem = scrambled("demo", Objective::Balanced, seed);
            let stop = StopControl::without_signals(None);
            let result = run(
                &problem,
                params(15_000, 2, seed),
                &stop,
                &Watch::silent(Instant::now()),
                Instant::now(),
            );
            assert_consistent(&problem, &result.best);
            for (route, lunch) in result.best.routes.iter().zip(result.best.lunches()) {
                let inside = lunch.is_some_and(|at| at > 0 && at < route.orders.len());
                middle += usize::from(inside);
            }
        }
        assert!(middle > 3, "only {middle} routes take lunch between visits");
    }

    #[test]
    fn stalled_search_stops_early_and_snapshots_only_improve() {
        let problem = load("demo", Objective::MinDistance);
        let stop = StopControl::without_signals(None);
        let started = Instant::now();
        let watch = Watch::new(started, Some(0.05), 0.0, true);
        let mut slow = params(1, 2, 1);
        slow.budget = Budget::Seconds(30.0);
        let result = run(&problem, slow, &stop, &watch, started);
        assert!(started.elapsed().as_secs_f64() < 20.0);
        assert_consistent(&problem, &result.best);
        let snapshot = watch.take().expect("the best plan is kept");
        assert_eq!(snapshot.total, result.best.total());
        assert_eq!(snapshot.routes, result.best.to_routes());
        assert!(watch.take().is_none());
    }
}
