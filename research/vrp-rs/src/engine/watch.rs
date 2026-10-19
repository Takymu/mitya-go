use std::sync::atomic::{AtomicI64, AtomicU64, Ordering};
use std::sync::{Mutex, PoisonError};
use std::time::Instant;

use super::plan::Plan;

/// Best plan seen by any island at some moment of the run.
pub struct Snapshot {
    pub elapsed: f64,
    pub total: i64,
    pub routes: Vec<Vec<usize>>,
}

/// Shared view of a run: notes global improvements, keeps the latest one and detects a stalled search.
pub struct Watch {
    started: Instant,
    best: AtomicI64,
    improved_ms: AtomicU64,
    stall_ms: Option<u64>,
    quiet_until_ms: u64,
    latest: Option<Mutex<Option<Snapshot>>>,
}

fn to_ms(seconds: f64) -> u64 {
    (seconds.max(0.0) * 1000.0) as u64
}

impl Watch {
    /// Watch that neither keeps snapshots nor stops a stalled search.
    #[cfg(test)]
    pub fn silent(started: Instant) -> Self {
        Watch::new(started, None, 0.0, false)
    }

    /// Watch with an optional stall limit counted after a quiet period and optional snapshots.
    pub fn new(started: Instant, stall: Option<f64>, quiet_until: f64, snapshots: bool) -> Self {
        Watch {
            started,
            best: AtomicI64::new(i64::MAX),
            improved_ms: AtomicU64::new(0),
            stall_ms: stall.map(to_ms),
            quiet_until_ms: to_ms(quiet_until),
            latest: snapshots.then(|| Mutex::new(None)),
        }
    }

    /// Notes the best plan of an island and keeps it when it improves the best of the run.
    pub fn report(&self, plan: &Plan) {
        let total = plan.total();
        if self.best.fetch_min(total, Ordering::Relaxed) <= total {
            return;
        }
        let elapsed = self.started.elapsed();
        self.improved_ms
            .fetch_max(elapsed.as_millis() as u64, Ordering::Relaxed);
        let Some(latest) = &self.latest else {
            return;
        };
        let mut slot = latest.lock().unwrap_or_else(PoisonError::into_inner);
        if slot.as_ref().is_none_or(|kept| total < kept.total) {
            *slot = Some(Snapshot {
                elapsed: elapsed.as_secs_f64(),
                total,
                routes: plan.to_routes(),
            });
        }
    }

    /// True when the run has not improved for longer than the stall limit.
    pub fn stalled(&self) -> bool {
        let Some(limit) = self.stall_ms else {
            return false;
        };
        let since = self
            .improved_ms
            .load(Ordering::Relaxed)
            .max(self.quiet_until_ms);
        self.started.elapsed().as_millis() as u64 >= since + limit
    }

    /// Takes the latest snapshot that has not been taken yet.
    pub fn take(&self) -> Option<Snapshot> {
        let latest = self.latest.as_ref()?;
        latest.lock().unwrap_or_else(PoisonError::into_inner).take()
    }
}
