#![forbid(unsafe_code)]

mod engine;
mod instance;
mod meter;
mod report;
mod rng;
mod route;
mod stop;
mod vocabulary;

use std::collections::HashMap;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use anyhow::{bail, Context, Result};
use clap::{Parser, Subcommand};
use serde::Deserialize;
use serde_json::json;

use engine::plan::Plan;
use engine::ruin::RuinSize;
use engine::search::{Budget, Settings};
use engine::watch::Watch;
use instance::{Instance, Objective, Problem};
use stop::StopControl;
use vocabulary::Search;

const MAX_TIME_SECONDS: f64 = 86_400.0;
const MAX_RUIN: f64 = 1000.0;
const MAX_SCALE: f64 = 1e6;
const MAX_BLINK: f64 = 0.5;
const PROGRESS_PERIOD: Duration = Duration::from_millis(50);
const DEFAULT_TIME_SECONDS: f64 = 10.0;
const DEFAULT_SEED: u64 = 1;

#[derive(Parser)]
#[command(
    name = "vrp",
    about = "Ruin and recreate solver for the field engineer routing model"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Evaluate an assignment with the cost model.
    Eval {
        #[arg(long)]
        instance: PathBuf,
        #[arg(long)]
        solution: PathBuf,
        /// Objective of a legacy instance; a vocabulary instance prices its own terms.
        #[arg(long, value_enum)]
        objective: Option<Objective>,
    },
    /// Search for a good assignment.
    Solve {
        #[arg(long)]
        instance: PathBuf,
        /// Objective of a legacy instance; a vocabulary instance prices its own terms.
        #[arg(long, value_enum)]
        objective: Option<Objective>,
        /// Seconds of search; a vocabulary instance brings its own budget, 10 for a legacy one.
        #[arg(long)]
        time: Option<f64>,
        #[arg(long, default_value_t = 4)]
        threads: usize,
        #[arg(long)]
        seed: Option<u64>,
        #[arg(long)]
        out: PathBuf,
        #[arg(long)]
        iters: Option<u64>,
        #[arg(long)]
        init: Option<PathBuf>,
        #[arg(long)]
        no_improve: Option<f64>,
        #[arg(long)]
        progress: bool,
        #[command(flatten)]
        search: Box<SearchFlags>,
    },
    /// Print the vocabulary features and limits this solver supports.
    Supports,
}

/// Search settings that override the defaults in experiments.
#[derive(clap::Args)]
struct SearchFlags {
    #[arg(long)]
    ruin_average: Option<f64>,
    #[arg(long)]
    ruin_longest: Option<f64>,
    #[arg(long)]
    heat: Option<f64>,
    #[arg(long)]
    cover: Option<f64>,
    #[arg(long)]
    cover_share: Option<f64>,
    #[arg(long)]
    quench_share: Option<f64>,
    #[arg(long)]
    chill: Option<f64>,
    #[arg(long)]
    absent_share: Option<f64>,
    #[arg(long)]
    slot_share: Option<f64>,
    #[arg(long)]
    route_share: Option<f64>,
    #[arg(long)]
    blink: Option<f64>,
    #[arg(long)]
    polish_period: Option<u64>,
    #[arg(long)]
    regret_share: Option<f64>,
    #[arg(long)]
    blink_small: Option<f64>,
    #[arg(long)]
    swap_heat: Option<f64>,
    #[arg(long)]
    cover_spread: Option<f64>,
    #[arg(long)]
    zone_share: Option<f64>,
    #[arg(long)]
    trade_share: Option<f64>,
    #[arg(long)]
    trade_heat: Option<f64>,
    #[arg(long)]
    return_share: Option<f64>,
    #[arg(long)]
    scout_share: Option<f64>,
    #[arg(long)]
    lone_scout_share: Option<f64>,
    #[arg(long)]
    scout_return: Option<f64>,
}

impl SearchFlags {
    fn settings(&self) -> Settings {
        let base = Settings::default();
        Settings {
            ruin: RuinSize {
                average: self.ruin_average.unwrap_or(base.ruin.average),
                longest: self.ruin_longest.unwrap_or(base.ruin.longest),
            },
            heat: self.heat.unwrap_or(base.heat),
            chill: self.chill.unwrap_or(base.chill),
            cover: self.cover.unwrap_or(base.cover),
            cover_share: self.cover_share.unwrap_or(base.cover_share),
            quench_share: self.quench_share.unwrap_or(base.quench_share),
            absent_share: self.absent_share.unwrap_or(base.absent_share),
            slot_share: self.slot_share.unwrap_or(base.slot_share),
            route_share: self.route_share.unwrap_or(base.route_share),
            blink: self.blink.unwrap_or(base.blink),
            polish_period: self.polish_period.unwrap_or(base.polish_period),
            regret_share: self.regret_share.unwrap_or(base.regret_share),
            blink_small: self.blink_small.unwrap_or(base.blink_small),
            swap_heat: self.swap_heat.unwrap_or(base.swap_heat),
            cover_spread: self.cover_spread.unwrap_or(base.cover_spread),
            zone_share: self.zone_share.unwrap_or(base.zone_share),
            trade_share: self.trade_share.unwrap_or(base.trade_share),
            trade_heat: self.trade_heat.unwrap_or(base.trade_heat),
            return_share: self.return_share.unwrap_or(base.return_share),
            scout_share: self.scout_share.unwrap_or(base.scout_share),
            lone_scout_share: self.lone_scout_share.unwrap_or(base.lone_scout_share),
            scout_return: self.scout_return.unwrap_or(base.scout_return),
        }
    }
}

fn checked(settings: Settings) -> Result<Settings> {
    let sizes = [settings.ruin.average, settings.ruin.longest];
    if sizes.iter().any(|size| !(1.0..=MAX_RUIN).contains(size)) {
        bail!("ruin sizes must be between 1 and {MAX_RUIN}");
    }
    let scales = [settings.heat, settings.chill];
    if scales
        .iter()
        .any(|&scale| !(scale > 0.0 && scale <= MAX_SCALE))
    {
        bail!("heat and chill must be positive and at most {MAX_SCALE}");
    }
    if !(0.0..=MAX_SCALE).contains(&settings.cover) {
        bail!("cover must be between 0 and {MAX_SCALE}");
    }
    let phases = settings.cover_share + settings.quench_share;
    if !(settings.cover_share >= 0.0 && settings.quench_share >= 0.0 && phases < 1.0) {
        bail!("cover-share and quench-share must be nonnegative and sum to less than 1");
    }
    if !(settings.cover_spread >= 0.0 && settings.cover_spread + settings.quench_share < 1.0) {
        bail!("cover-spread must be nonnegative and sum with quench-share to less than 1");
    }
    let shares = [
        settings.absent_share,
        settings.slot_share,
        settings.route_share,
        settings.zone_share,
        settings.return_share,
    ];
    let total: f64 = shares.iter().sum();
    if !(shares.iter().all(|&share| share >= 0.0) && total <= 1.0) {
        bail!("ruin shares must be nonnegative and sum to at most 1");
    }
    if !(0.0..=MAX_BLINK).contains(&settings.blink) {
        bail!("blink must be between 0 and {MAX_BLINK}");
    }
    if !(0.0..=1.0).contains(&settings.regret_share) {
        bail!("regret-share must be between 0 and 1");
    }
    if !(0.0..=MAX_SCALE).contains(&settings.swap_heat) {
        bail!("swap-heat must be between 0 and {MAX_SCALE}");
    }
    if !(0.0..=1.0).contains(&settings.trade_share) {
        bail!("trade-share must be between 0 and 1");
    }
    if !(0.0..=MAX_SCALE).contains(&settings.trade_heat) {
        bail!("trade-heat must be between 0 and {MAX_SCALE}");
    }
    let scouting = [
        settings.scout_share,
        settings.lone_scout_share,
        settings.scout_return,
    ];
    if scouting.iter().any(|share| !(0.0..=1.0).contains(share)) {
        bail!("scout-share, lone-scout-share and scout-return must be between 0 and 1");
    }
    if !(0.0..=MAX_RUIN).contains(&settings.blink_small) {
        bail!("blink-small must be between 0 and {MAX_RUIN}");
    }
    Ok(settings)
}

#[derive(Deserialize)]
struct AssignmentFile {
    assignment: HashMap<String, Vec<String>>,
}

/// Problem of an instance file; a vocabulary instance also brings its search budget and starting routes.
fn load_problem(
    path: &Path,
    objective: Option<Objective>,
) -> Result<(Problem, Option<Search>, Assignment)> {
    let text =
        std::fs::read_to_string(path).with_context(|| format!("reading {}", path.display()))?;
    if vocabulary::version_of(&text)?.is_some() {
        if objective.is_some() {
            bail!("a vocabulary instance prices its own terms, drop --objective");
        }
        let read = vocabulary::read(&text)?;
        return Ok((read.problem, Some(read.search), read.initial));
    }
    let objective = objective.context("a legacy instance needs --objective")?;
    let instance: Instance = serde_json::from_str(&text).context("parsing instance")?;
    Ok((Problem::new(instance, objective)?, None, Assignment::new()))
}

type Assignment = HashMap<String, Vec<String>>;

fn load_assignment(path: &Path) -> Result<Assignment> {
    let text =
        std::fs::read_to_string(path).with_context(|| format!("reading {}", path.display()))?;
    let file: AssignmentFile = serde_json::from_str(&text).context("parsing solution")?;
    Ok(file.assignment)
}

fn run_eval(instance: &Path, solution: &Path, objective: Option<Objective>) -> Result<()> {
    let (problem, _, _) = load_problem(instance, objective)?;
    let assignment = load_assignment(solution)?;
    let evaluation = report::evaluate_assignment(&problem, &assignment);
    println!("{}", serde_json::to_string_pretty(&evaluation)?);
    Ok(())
}

struct SolveArgs {
    instance: PathBuf,
    objective: Option<Objective>,
    time: Option<f64>,
    threads: usize,
    seed: Option<u64>,
    out: PathBuf,
    iters: Option<u64>,
    init: Option<PathBuf>,
    no_improve: Option<f64>,
    progress: bool,
    settings: Settings,
}

fn initial_plan(problem: &Problem, assignment: &Assignment) -> Plan {
    let order_index: HashMap<&str, usize> = problem
        .orders
        .iter()
        .enumerate()
        .map(|(index, order)| (order.id.as_str(), index))
        .collect();
    let routes: Vec<Vec<usize>> = problem
        .vehicles
        .iter()
        .map(|vehicle| {
            let ids = assignment.get(&vehicle.id).map_or(&[][..], Vec::as_slice);
            ids.iter()
                .filter_map(|id| order_index.get(id.as_str()).copied())
                .collect()
        })
        .collect();
    Plan::from_routes(problem, &routes)
}

fn assignment_of(problem: &Problem, routes: &[Vec<usize>]) -> serde_json::Value {
    let assignment: serde_json::Map<String, serde_json::Value> = routes
        .iter()
        .enumerate()
        .map(|(vehicle, route)| {
            let pinned = problem.vehicles[vehicle].first;
            let ids: Vec<&str> = pinned
                .iter()
                .chain(route)
                .map(|&order| problem.orders[order].id.as_str())
                .collect();
            (problem.vehicles[vehicle].id.clone(), json!(ids))
        })
        .collect();
    serde_json::Value::Object(assignment)
}

fn print_progress(problem: &Problem, watch: &Watch, finished: &AtomicBool, vocabulary: bool) {
    loop {
        let last_round = finished.load(Ordering::Relaxed);
        if let Some(snapshot) = watch.take() {
            let line = if vocabulary {
                let stats = json!({"elapsed_s": snapshot.elapsed});
                solution_of(problem, &snapshot.routes, snapshot.total, stats)
            } else {
                json!({
                    "event": "improved",
                    "elapsed_s": snapshot.elapsed,
                    "total": snapshot.total,
                    "assignment": assignment_of(problem, &snapshot.routes),
                })
            };
            let mut out = std::io::stdout().lock();
            let _ = writeln!(out, "{line}");
            let _ = out.flush();
        }
        if last_round {
            return;
        }
        std::thread::sleep(PROGRESS_PERIOD);
    }
}

/// Answer in the form of the kernel `Solution`: routes by id, cost and flat scalar stats.
fn solution_of(
    problem: &Problem,
    routes: &[Vec<usize>],
    cost: i64,
    stats: serde_json::Value,
) -> serde_json::Value {
    json!({
        "version": vocabulary::VERSION,
        "instance_id": problem.region,
        "routes": assignment_of(problem, routes),
        "cost": cost,
        "stats": stats,
    })
}

fn run_solve(args: SolveArgs) -> Result<()> {
    let started = Instant::now();
    let stop = StopControl::new()?;
    let (problem, search, starting) = load_problem(&args.instance, args.objective)?;
    let vocabulary = search.is_some();
    let time = args
        .time
        .or(search.as_ref().map(|search| f64::from(search.time_limit_s)))
        .unwrap_or(DEFAULT_TIME_SECONDS);
    let seed = args
        .seed
        .or(search.as_ref().map(|search| search.seed))
        .unwrap_or(DEFAULT_SEED);
    let no_improve = args
        .no_improve
        .or(search.as_ref().map(|search| f64::from(search.no_improve_s)));
    if !time.is_finite() || time <= 0.0 || time > MAX_TIME_SECONDS {
        bail!("time must be finite and in (0, {MAX_TIME_SECONDS}]");
    }
    if args.iters == Some(0) {
        bail!("iters must be positive");
    }
    if no_improve.is_some_and(|limit| !limit.is_finite() || limit <= 0.0) {
        bail!("no-improve must be finite and positive");
    }
    let cores = std::thread::available_parallelism()?.get();
    if args.threads == 0 || args.threads > cores {
        bail!("threads must be between 1 and {cores}");
    }
    let deadline = match args.iters {
        Some(_) => None,
        None => Some(started + Duration::from_secs_f64(time)),
    };
    let stop = stop.until(deadline);
    let initial = match &args.init {
        Some(path) => Some(initial_plan(&problem, &load_assignment(path)?)),
        None if !starting.is_empty() => Some(initial_plan(&problem, &starting)),
        None => None,
    };
    let budget = match args.iters {
        Some(iterations) => Budget::Iterations(iterations),
        None => Budget::Seconds(time),
    };
    let params = engine::RunParams {
        budget,
        threads: args.threads,
        seed,
        initial,
        settings: args.settings,
    };
    let quiet_until = match budget {
        Budget::Seconds(total) => total * engine::longest_cover_share(&args.settings, args.threads),
        Budget::Iterations(_) => 0.0,
    };
    let stall = no_improve.filter(|_| args.iters.is_none());
    let watch = Watch::new(started, stall, quiet_until, args.progress);
    let finished = AtomicBool::new(false);
    let result = std::thread::scope(|scope| {
        if args.progress {
            scope.spawn(|| print_progress(&problem, &watch, &finished, vocabulary));
        }
        let result = engine::run(&problem, params, &stop, &watch, started);
        finished.store(true, Ordering::Relaxed);
        result
    });
    let routes = result.best.to_routes();
    let lunches = result.best.lunches();
    let evaluation = report::evaluate_routes(&problem, &routes, &lunches, Vec::new());
    if !evaluation.feasible || evaluation.cost.total != result.best.total() {
        bail!(
            "internal plan mismatch: {} against {}, violations {:?}",
            evaluation.cost.total,
            result.best.total(),
            evaluation.violations
        );
    }

    let objective = args
        .objective
        .map_or_else(|| "data".to_string(), |objective| objective.to_string());
    let mut output = if vocabulary {
        let cost = evaluation.cost;
        let stats = json!({
            "solver": "vrp-rs",
            "threads": args.threads,
            "seed": seed,
            "time_s": time,
            "iterations": result.iterations,
            "failed_islands": result.failed_islands,
            "elapsed_s": result.elapsed,
            "assigned": evaluation.assigned,
            "routes_used": evaluation.vehicles_used,
            "cost_drop": cost.drop,
            "cost_fixed": cost.fixed,
            "cost_leg": cost.distance + cost.zone,
            "cost_late": cost.urgent,
            "cost_pair": cost.stability,
            "cost_returns": cost.returns,
            "cost_span": cost.span,
            "cost_first_visit": cost.first_visit,
        });
        solution_of(&problem, &routes, cost.total, stats)
    } else {
        legacy_output(&problem, &args, &result, &evaluation, (time, seed))
    };
    if let Some(timing) = meter::timing(&result.meters) {
        output["timing"] = timing;
    }
    if let Some(lookups) = meter::lookups() {
        output["lookups"] = lookups;
    }
    write_atomic(&args.out, serde_json::to_string_pretty(&output)?.as_bytes())?;
    println!(
        "{} {} assigned={}/{} vehicles={} distance={} total={} iterations={} elapsed={:.1}s",
        problem.region,
        objective,
        evaluation.assigned,
        problem.orders.len(),
        evaluation.vehicles_used,
        evaluation.cost.distance,
        evaluation.cost.total,
        result.iterations,
        result.elapsed,
    );
    Ok(())
}

fn legacy_output(
    problem: &Problem,
    args: &SolveArgs,
    result: &engine::RunResult,
    evaluation: &report::Evaluation,
    (time, seed): (f64, u64),
) -> serde_json::Value {
    let assignment = assignment_of(problem, &result.best.to_routes());
    json!({
        "region": problem.region,
        "objective": args.objective.map(|objective| objective.to_string()),
        "solver": "vrp-rs",
        "params": {
            "time": time,
            "threads": args.threads,
            "seed": seed,
            "iters": args.iters,
            "init": args.init.as_ref().map(|path| path.display().to_string()),
            "iterations_total": result.iterations,
            "failed_islands": result.failed_islands,
        },
        "elapsed_s": result.elapsed,
        "assignment": assignment,
        "cost": evaluation.cost,
        "assigned": evaluation.assigned,
        "vehicles_used": evaluation.vehicles_used,
        "history": result.history,
    })
}

fn write_atomic(path: &Path, contents: &[u8]) -> Result<()> {
    let name = path
        .file_name()
        .context("output path needs a file name")?
        .to_string_lossy();
    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    let mut temporary = None;
    for attempt in 0..100u32 {
        let candidate = parent.join(format!(".{name}.{}.{}.tmp", std::process::id(), attempt));
        match std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&candidate)
        {
            Ok(file) => {
                temporary = Some((candidate, file));
                break;
            }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(error) => {
                return Err(error)
                    .with_context(|| format!("creating output in {}", parent.display()))
            }
        }
    }
    let (temporary_path, mut file) = temporary.context("could not create a unique output file")?;
    let written = file.write_all(contents);
    drop(file);
    if let Err(error) = written {
        let _ = std::fs::remove_file(&temporary_path);
        return Err(error).context("writing output");
    }
    if let Err(error) = std::fs::rename(&temporary_path, path) {
        let _ = std::fs::remove_file(&temporary_path);
        return Err(error).with_context(|| format!("renaming output to {}", path.display()));
    }
    Ok(())
}

fn run() -> Result<()> {
    match Cli::parse().command {
        Command::Eval {
            instance,
            solution,
            objective,
        } => run_eval(&instance, &solution, objective),
        Command::Solve {
            instance,
            objective,
            time,
            threads,
            seed,
            out,
            iters,
            init,
            no_improve,
            progress,
            search,
        } => {
            let settings = checked(search.settings())?;
            run_solve(SolveArgs {
                instance,
                objective,
                time,
                threads,
                seed,
                out,
                iters,
                init,
                no_improve,
                progress,
                settings,
            })
        }
        Command::Supports => {
            println!("{}", vocabulary::supports());
            Ok(())
        }
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("error: {error:#}");
            ExitCode::FAILURE
        }
    }
}
