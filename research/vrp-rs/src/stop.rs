#[cfg(test)]
use std::sync::atomic::AtomicUsize;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Instant;

use anyhow::{Context, Result};

#[derive(Clone)]
pub struct StopControl {
    terminated: Arc<AtomicBool>,
    deadline: Option<Instant>,
    #[cfg(test)]
    checks_until_stop: Option<Arc<AtomicUsize>>,
}

impl StopControl {
    #[cfg(test)]
    pub fn without_signals(deadline: Option<Instant>) -> Self {
        Self {
            terminated: Arc::new(AtomicBool::new(false)),
            deadline,
            checks_until_stop: None,
        }
    }

    #[cfg(test)]
    pub fn stop_after_checks(checks: usize) -> Self {
        Self {
            terminated: Arc::new(AtomicBool::new(false)),
            deadline: None,
            checks_until_stop: Some(Arc::new(AtomicUsize::new(checks))),
        }
    }

    #[cfg(test)]
    pub fn was_stopped(&self) -> bool {
        self.terminated.load(Ordering::Relaxed)
    }

    /// Stop control that a termination signal stops, without a deadline yet.
    pub fn new() -> Result<Self> {
        let terminated = Arc::new(AtomicBool::new(false));
        let signal_flag = Arc::clone(&terminated);
        ctrlc::set_handler(move || {
            signal_flag.store(true, Ordering::Relaxed);
        })
        .context("registering termination handler")?;

        Ok(Self {
            terminated,
            deadline: None,
            #[cfg(test)]
            checks_until_stop: None,
        })
    }

    /// The same control with a deadline.
    pub fn until(self, deadline: Option<Instant>) -> Self {
        Self { deadline, ..self }
    }

    pub fn signalled(&self) -> bool {
        self.terminated.load(Ordering::Relaxed)
    }

    pub fn should_stop(&self) -> bool {
        #[cfg(test)]
        if let Some(remaining) = &self.checks_until_stop {
            if remaining.fetch_update(Ordering::Relaxed, Ordering::Relaxed, |count| {
                count.checked_sub(1)
            }) == Ok(1)
            {
                self.terminated.store(true, Ordering::Relaxed);
            }
        }
        self.terminated.load(Ordering::Relaxed)
            || self
                .deadline
                .is_some_and(|deadline| Instant::now() >= deadline)
    }
}
