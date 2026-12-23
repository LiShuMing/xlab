//! Worker thread implementation

use crate::{Message, PoolError};
use crossbeam::channel::Receiver;
use std::panic::{self, AssertUnwindSafe};
use std::thread::{self, JoinHandle};

/// A worker thread that executes tasks from a shared queue
pub struct Worker {
    /// Worker ID
    pub id: usize,
    /// Handle to the worker thread
    pub thread: Option<JoinHandle<()>>,
}

impl Worker {
    /// Spawn a new worker thread
    ///
    /// The worker will wait for tasks on the given receiver and execute them
    pub(crate) fn spawn(
        id: usize,
        receiver: Receiver<Message>,
        name_prefix: &str,
        stack_size: usize,
    ) -> Result<Self, PoolError> {
        if name_prefix.contains('\0') {
            return Err(PoolError::SpawnError(std::io::Error::new(
                std::io::ErrorKind::InvalidInput,
                "name_prefix must not contain interior null bytes",
            )));
        }

        let name = format!("{name_prefix}-{id}");

        let mut builder = thread::Builder::new().name(name);
        if stack_size > 0 {
            builder = builder.stack_size(stack_size);
        }

        let thread = builder
            .spawn(move || {
                Self::run(id, receiver);
            })
            .map_err(PoolError::SpawnError)?;

        Ok(Worker {
            id,
            thread: Some(thread),
        })
    }

    /// Main worker loop
    fn run(id: usize, receiver: Receiver<Message>) {
        while let Ok(message) = receiver.recv() {
            match message {
                Message::Work(task) => {
                    if let Err(err) = panic::catch_unwind(AssertUnwindSafe(task)) {
                        crate::report_worker_task_panic(id, err);
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crossbeam::channel;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;
    use std::time::Duration;

    #[test]
    fn test_worker_spawn() {
        let (sender, receiver) = channel::unbounded();

        let mut worker = Worker::spawn(0, receiver, "test", 0).unwrap();
        assert_eq!(worker.id, 0);

        // Send a task and wait deterministically for completion
        let counter = Arc::new(AtomicUsize::new(0));
        let counter_clone = Arc::clone(&counter);
        let (done_tx, done_rx) = channel::bounded(1);
        sender
            .send(Message::Work(Box::new(move || {
                counter_clone.fetch_add(1, Ordering::SeqCst);
                let _ = done_tx.send(());
            })))
            .unwrap();

        done_rx.recv_timeout(Duration::from_secs(2)).unwrap();
        assert_eq!(counter.load(Ordering::SeqCst), 1);

        // Close channel and join worker cleanly
        drop(sender);
        worker.thread.take().unwrap().join().unwrap();
    }
}
