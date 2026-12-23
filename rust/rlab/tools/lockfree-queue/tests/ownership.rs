use lockfree_queue::{
    mpmc::MpmcQueue,
    mpsc::{BoundedMpscQueue, MpscQueue},
    PushError, QueueError,
};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Barrier, Mutex};
use std::thread;

struct Tracked {
    id: usize,
    drops: Arc<AtomicUsize>,
}

impl Drop for Tracked {
    fn drop(&mut self) {
        self.drops.fetch_add(1, Ordering::SeqCst);
    }
}

#[test]
fn values_are_destroyed_once_when_popped_or_left_queued() {
    let drops = Arc::new(AtomicUsize::new(0));
    {
        let queue = MpscQueue::new();
        for id in 0..100 {
            queue
                .push(Tracked {
                    id,
                    drops: drops.clone(),
                })
                .unwrap();
        }
        for id in 0..50 {
            let item = queue.pop().unwrap();
            assert_eq!(item.id, id);
        }
        assert_eq!(drops.load(Ordering::SeqCst), 50);
    }
    assert_eq!(drops.load(Ordering::SeqCst), 100);
}

#[test]
fn concurrent_consumers_receive_every_owned_value_once() {
    let drops = Arc::new(AtomicUsize::new(0));
    let queue = Arc::new(MpmcQueue::new());
    let consumed = Arc::new(Mutex::new(Vec::new()));
    for id in 0..4000 {
        queue
            .push(Tracked {
                id,
                drops: drops.clone(),
            })
            .unwrap();
    }
    let workers: Vec<_> = (0..4)
        .map(|_| {
            let queue = queue.clone();
            let consumed = consumed.clone();
            thread::spawn(move || {
                while let Ok(item) = queue.pop() {
                    consumed.lock().unwrap().push(item.id);
                }
            })
        })
        .collect();
    for worker in workers {
        worker.join().unwrap();
    }
    let mut ids = consumed.lock().unwrap();
    ids.sort_unstable();
    assert_eq!(*ids, (0..4000).collect::<Vec<_>>());
    assert_eq!(drops.load(Ordering::SeqCst), 4000);
    assert!(queue.is_empty());
}

#[test]
fn bounded_mpsc_push_returns_owned_value_when_full() {
    let drops = Arc::new(AtomicUsize::new(0));
    let queue = BoundedMpscQueue::<Tracked>::with_capacity(1);
    assert_eq!(queue.capacity(), 1);
    assert!(queue.is_empty());
    assert!(!queue.is_full());

    assert!(queue
        .push(Tracked {
            id: 1,
            drops: Arc::clone(&drops),
        })
        .is_ok());
    assert_eq!(queue.len(), 1);
    assert!(queue.is_full());
    assert_eq!(drops.load(Ordering::SeqCst), 0);

    // Queue is full: push must return ownership of Tracked(2) without dropping it.
    let returned = match queue.push(Tracked {
        id: 2,
        drops: Arc::clone(&drops),
    }) {
        Err(PushError::Full(item)) => item,
        Ok(()) => panic!("expected full queue error"),
    };
    assert_eq!(
        drops.load(Ordering::SeqCst),
        0,
        "rejected item must not be dropped inside push"
    );
    assert_eq!(returned.id, 2);

    // Pop first item, then retry pushing the returned item.
    let first = queue.pop().unwrap();
    assert_eq!(first.id, 1);
    drop(first);
    assert_eq!(drops.load(Ordering::SeqCst), 1);

    assert!(queue.push(returned).is_ok());
    let second = queue.pop().unwrap();
    assert_eq!(second.id, 2);
    drop(second);
    assert_eq!(drops.load(Ordering::SeqCst), 2);
    assert_eq!(queue.pop().err(), Some(QueueError::Empty));
}

#[test]
fn bounded_mpsc_zero_capacity_returns_owned_value() {
    let drops = Arc::new(AtomicUsize::new(0));
    let queue = BoundedMpscQueue::<Tracked>::with_capacity(0);
    assert_eq!(queue.capacity(), 0);
    assert_eq!(queue.len(), 0);
    assert!(queue.is_empty());
    assert!(queue.is_full());

    let returned = match queue.push(Tracked {
        id: 7,
        drops: Arc::clone(&drops),
    }) {
        Err(PushError::Full(item)) => item,
        Ok(()) => panic!("zero-capacity queue must reject pushes"),
    };
    assert_eq!(
        drops.load(Ordering::SeqCst),
        0,
        "zero-capacity push must return item without dropping it"
    );
    assert_eq!(returned.id, 7);
    assert_eq!(queue.pop().err(), Some(QueueError::Empty));

    drop(returned);
    assert_eq!(drops.load(Ordering::SeqCst), 1);
}

#[test]
fn bounded_mpsc_concurrent_producers_achieve_lossless_delivery_with_retry() {
    let drops = Arc::new(AtomicUsize::new(0));
    let queue = Arc::new(BoundedMpscQueue::<Tracked>::with_capacity(4));
    let producers_done = Arc::new(AtomicBool::new(false));
    let num_producers = 4usize;
    let items_per_producer = 200usize;
    let total_items = num_producers * items_per_producer;
    let start_barrier = Arc::new(Barrier::new(num_producers + 1));

    let mut producer_handles = Vec::with_capacity(num_producers);
    for p in 0..num_producers {
        let q = Arc::clone(&queue);
        let drops = Arc::clone(&drops);
        let barrier = Arc::clone(&start_barrier);
        producer_handles.push(thread::spawn(move || {
            barrier.wait();
            for j in 0..items_per_producer {
                let mut item = Tracked {
                    id: p * items_per_producer + j,
                    drops: Arc::clone(&drops),
                };
                while let Err(PushError::Full(returned)) = q.push(item) {
                    item = returned;
                    thread::yield_now();
                }
            }
        }));
    }

    let cq = Arc::clone(&queue);
    let done = Arc::clone(&producers_done);
    let c_barrier = Arc::clone(&start_barrier);
    let consumer = thread::spawn(move || {
        c_barrier.wait();
        let mut received = Vec::with_capacity(total_items);
        loop {
            match cq.pop() {
                Ok(item) => received.push(item.id),
                Err(QueueError::Empty) => {
                    if done.load(Ordering::Acquire) {
                        while let Ok(item) = cq.pop() {
                            received.push(item.id);
                        }
                        break;
                    }
                    thread::yield_now();
                }
                Err(_) => break,
            }
        }
        received
    });

    for h in producer_handles {
        h.join().unwrap();
    }
    producers_done.store(true, Ordering::Release);

    let mut received = consumer.join().unwrap();
    received.sort_unstable();
    assert_eq!(received, (0..total_items).collect::<Vec<_>>());
    assert_eq!(drops.load(Ordering::SeqCst), total_items);
    assert!(queue.is_empty());
}
