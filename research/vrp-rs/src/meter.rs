//! Stopwatches of the search parts and counters of matrix reads; without the `timing` and `lookups` features they compile to nothing.

use std::ops::Index;

#[cfg(feature = "lookups")]
use std::sync::atomic::{AtomicU64, Ordering};
#[cfg(feature = "timing")]
use std::time::Instant;

use serde_json::{json, Value};

pub const TIME: usize = 0;
pub const COST: usize = 1;
pub const DISTANCE: usize = 2;

#[cfg(feature = "lookups")]
static READS: [AtomicU64; 3] = [AtomicU64::new(0), AtomicU64::new(0), AtomicU64::new(0)];

/// Flat square matrix of one kind; its reads are counted with the `lookups` feature.
#[derive(Clone)]
pub struct Table<T, const KIND: usize>(Vec<T>);

impl<T, const KIND: usize> FromIterator<T> for Table<T, KIND> {
    fn from_iter<I: IntoIterator<Item = T>>(cells: I) -> Self {
        Table(cells.into_iter().collect())
    }
}

impl<T, const KIND: usize> Index<usize> for Table<T, KIND> {
    type Output = T;

    #[inline(always)]
    fn index(&self, cell: usize) -> &T {
        #[cfg(feature = "lookups")]
        READS[KIND].fetch_add(1, Ordering::Relaxed);
        &self.0[cell]
    }
}

/// Part of an iteration that island time is charged to.
#[derive(Clone, Copy)]
pub enum Part {
    Ruin,
    Recreate,
    Accept,
    Polish,
}

/// Stopwatch of one island.
#[derive(Clone, Default)]
pub struct Meter {
    #[cfg(feature = "timing")]
    nanos: [u64; 4],
    #[cfg(feature = "timing")]
    epoch_nanos: u64,
    #[cfg(feature = "timing")]
    lap: Option<Instant>,
    #[cfg(feature = "timing")]
    epoch: Option<Instant>,
}

impl Meter {
    /// Starts charging time to the parts of an iteration.
    #[inline(always)]
    pub fn begin(&mut self) {
        #[cfg(feature = "timing")]
        {
            self.lap = Some(Instant::now());
        }
    }

    /// Charges the time since the previous mark to a part.
    #[inline(always)]
    pub fn charge(&mut self, part: Part) {
        #[cfg(feature = "timing")]
        if let Some(since) = self.lap {
            let now = Instant::now();
            self.nanos[part as usize] += (now - since).as_nanos() as u64;
            self.lap = Some(now);
        }
        #[cfg(not(feature = "timing"))]
        let _ = part;
    }

    /// Marks the start of an epoch of the island.
    #[inline(always)]
    pub fn begin_epoch(&mut self) {
        #[cfg(feature = "timing")]
        {
            self.epoch = Some(Instant::now());
        }
    }

    /// Charges the whole epoch, iterations and the loop around them.
    #[inline(always)]
    pub fn end_epoch(&mut self) {
        #[cfg(feature = "timing")]
        if let Some(since) = self.epoch.take() {
            self.epoch_nanos += since.elapsed().as_nanos() as u64;
        }
    }
}

/// Seconds by part summed over the islands, or nothing without the `timing` feature.
pub fn timing(meters: &[Meter]) -> Option<Value> {
    #[cfg(feature = "timing")]
    {
        let seconds = |part: Part| {
            let nanos: u64 = meters.iter().map(|meter| meter.nanos[part as usize]).sum();
            nanos as f64 / 1e9
        };
        let epochs: u64 = meters.iter().map(|meter| meter.epoch_nanos).sum();
        Some(json!({
            "ruin_s": seconds(Part::Ruin),
            "recreate_s": seconds(Part::Recreate),
            "accept_s": seconds(Part::Accept),
            "polish_s": seconds(Part::Polish),
            "epochs_s": epochs as f64 / 1e9,
        }))
    }
    #[cfg(not(feature = "timing"))]
    {
        let _ = (meters, json!(null));
        None
    }
}

/// Matrix reads since the start of the process, or nothing without the `lookups` feature.
pub fn lookups() -> Option<Value> {
    #[cfg(feature = "lookups")]
    {
        let read = |kind: usize| READS[kind].load(Ordering::Relaxed);
        Some(json!({"time": read(TIME), "cost": read(COST), "distance": read(DISTANCE)}))
    }
    #[cfg(not(feature = "lookups"))]
    None
}
