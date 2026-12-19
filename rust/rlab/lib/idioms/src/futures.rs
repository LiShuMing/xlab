//! Minimal hand-rolled `Future`, safe `std::task::Wake`, and deterministic `block_on`.
//!
//! Avoids any `unsafe` `RawWaker` boilerplate by using `std::task::Wake` + `Arc`.

use std::future::Future;
use std::pin::pin;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::task::{Context, Poll, Wake, Waker};

/// A deterministic [`Future`] that yields `Poll::Pending` `remaining` times (waking itself
/// on each pending poll) before resolving with `output`.
pub struct YieldThenReady<T> {
    remaining: usize,
    output: Option<T>,
}

impl<T> YieldThenReady<T> {
    /// Creates a future that returns `Pending` `pending_polls` times before yielding `output`.
    pub fn new(pending_polls: usize, output: T) -> Self {
        Self {
            remaining: pending_polls,
            output: Some(output),
        }
    }
}

impl<T: Unpin> Future for YieldThenReady<T> {
    type Output = T;

    fn poll(mut self: std::pin::Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Self::Output> {
        if self.remaining > 0 {
            self.remaining -= 1;
            cx.waker().wake_by_ref();
            return Poll::Pending;
        }
        match self.output.take() {
            Some(val) => Poll::Ready(val),
            None => panic!("YieldThenReady polled after completion"),
        }
    }
}

struct CountingWaker {
    wakes: AtomicUsize,
}

impl Wake for CountingWaker {
    fn wake(self: Arc<Self>) {
        self.wakes.fetch_add(1, Ordering::Relaxed);
    }

    fn wake_by_ref(self: &Arc<Self>) {
        self.wakes.fetch_add(1, Ordering::Relaxed);
    }
}

/// Polls a self-waking future to completion on the current thread and returns
/// `(output, total_polls, total_wakes)`.
///
/// # Panics
/// Panics if the future returns `Poll::Pending` without scheduling a wake (preventing an
/// infinite spin loop in deterministic tests).
pub fn block_on_counted<F: Future>(future: F) -> (F::Output, usize, usize) {
    let waker_state = Arc::new(CountingWaker {
        wakes: AtomicUsize::new(0),
    });
    let waker = Waker::from(Arc::clone(&waker_state));
    let mut cx = Context::from_waker(&waker);
    let mut future = pin!(future);

    let mut polls = 0usize;
    loop {
        let wakes_before = waker_state.wakes.load(Ordering::Relaxed);
        polls += 1;
        match future.as_mut().poll(&mut cx) {
            Poll::Ready(out) => {
                return (out, polls, waker_state.wakes.load(Ordering::Relaxed));
            }
            Poll::Pending => {
                let wakes_after = waker_state.wakes.load(Ordering::Relaxed);
                assert!(
                    wakes_after > wakes_before,
                    "future returned Pending without waking its waker"
                );
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn block_on_drives_hand_rolled_and_async_futures() {
        let (val, polls, wakes) = block_on_counted(YieldThenReady::new(3, 42));
        assert_eq!((val, polls, wakes), (42, 4, 3));

        let composed = async {
            let a = YieldThenReady::new(1, 20).await;
            let b = YieldThenReady::new(2, 22).await;
            a + b
        };
        let (sum, total_polls, total_wakes) = block_on_counted(composed);
        assert_eq!((sum, total_polls, total_wakes), (42, 4, 3));
    }
}
