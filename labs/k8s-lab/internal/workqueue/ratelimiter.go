package workqueue

import (
	"container/heap"
	"sync"
	"time"
)

// RateLimiter computes how long a failing key should wait before being
// requeued, mirroring k8s.io/client-go/util/workqueue.RateLimiter.
//
// Why controllers need it:
//
// Without per-key backoff, a permanently broken object (e.g. an invalid spec
// or persistent conflict) would be requeued immediately and saturate the worker
// pool — starving healthy objects. Exponential backoff isolates bad keys while
// keeping healthy keys fast, and Forget() resets the backoff the instant a
// reconcile succeeds.
type RateLimiter interface {
	When(key string) time.Duration
	Forget(key string)
	NumRequeues(key string) int
}

// ExponentialFailureRateLimiter doubles the retry delay on consecutive
// failures for a key, clamped at maxDelay. Safe for concurrent use.
type ExponentialFailureRateLimiter struct {
	baseDelay time.Duration
	maxDelay  time.Duration

	// mu guards failures.
	mu       sync.Mutex
	failures map[string]int
}

// NewExponentialFailureRateLimiter returns a per-key exponential backoff
// limiter. Non-positive baseDelay or maxDelay fall back to sensible defaults
// (5ms and 1s, or maxDelay = baseDelay if maxDelay < baseDelay).
func NewExponentialFailureRateLimiter(baseDelay, maxDelay time.Duration) *ExponentialFailureRateLimiter {
	if baseDelay <= 0 {
		baseDelay = 5 * time.Millisecond
	}
	if maxDelay <= 0 {
		maxDelay = time.Second
	}
	if maxDelay < baseDelay {
		maxDelay = baseDelay
	}
	return &ExponentialFailureRateLimiter{
		baseDelay: baseDelay,
		maxDelay:  maxDelay,
		failures:  make(map[string]int),
	}
}

// When returns the delay before retrying key and increments its failure count.
func (r *ExponentialFailureRateLimiter) When(key string) time.Duration {
	r.mu.Lock()
	defer r.mu.Unlock()

	exp := r.failures[key]
	r.failures[key] = exp + 1

	delay := r.baseDelay
	for range exp {
		if delay >= r.maxDelay/2 {
			return r.maxDelay
		}
		delay *= 2
	}
	if delay > r.maxDelay {
		return r.maxDelay
	}
	return delay
}

// Forget clears the failure history for key (call after a successful reconcile).
func (r *ExponentialFailureRateLimiter) Forget(key string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	delete(r.failures, key)
}

// NumRequeues returns how many consecutive failures key has accumulated.
func (r *ExponentialFailureRateLimiter) NumRequeues(key string) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.failures[key]
}

// ---------------------------------------------------------------------------
// RateLimitingQueue: deduplicating Queue + delayed min-heap + RateLimiter
// ---------------------------------------------------------------------------

// waitEntry is a single scheduled key in the delaying min-heap.
type waitEntry struct {
	key     string
	readyAt time.Time
	index   int // position in waitHeap for O(log n) Fix
}

type waitHeap []*waitEntry

func (h waitHeap) Len() int           { return len(h) }
func (h waitHeap) Less(i, j int) bool { return h[i].readyAt.Before(h[j].readyAt) }
func (h waitHeap) Swap(i, j int) {
	h[i], h[j] = h[j], h[i]
	h[i].index = i
	h[j].index = j
}
func (h *waitHeap) Push(x any) {
	entry := x.(*waitEntry)
	entry.index = len(*h)
	*h = append(*h, entry)
}
func (h *waitHeap) Pop() any {
	old := *h
	n := len(old)
	entry := old[n-1]
	old[n-1] = nil
	entry.index = -1
	*h = old[:n-1]
	return entry
}

// RateLimitingQueue extends Queue with AddAfter and AddRateLimited, mirroring
// client-go's delayingType + rateLimitingType layered over a base Queue.
//
// A single background waitingLoop goroutine manages all delayed keys using a
// min-heap (never spawning one goroutine per delayed item) and exits cleanly on
// ShutDown().
type RateLimitingQueue struct {
	*Queue
	limiter RateLimiter
	now     func() time.Time

	// waitMu guards waiting, waitingByKey, loopStarted, and stopped. Never held
	// across timer waits or Queue.Add calls.
	waitMu       sync.Mutex
	waiting      waitHeap
	waitingByKey map[string]*waitEntry
	loopStarted  bool
	stopped      bool

	notifyCh chan struct{} // buffered size 1; wakes waitingLoop on earlier item
	stopCh   chan struct{} // closed once by stopOnce in ShutDown
	stopOnce sync.Once
	wg       sync.WaitGroup
}

// NewRateLimitingQueue wraps a fresh Queue with limiter. The background
// delaying loop starts lazily on the first positive-delay AddAfter call and
// exits cleanly on ShutDown().
func NewRateLimitingQueue(limiter RateLimiter) *RateLimitingQueue {
	return newRateLimitingQueue(limiter, time.Now)
}

func newRateLimitingQueue(limiter RateLimiter, now func() time.Time) *RateLimitingQueue {
	if limiter == nil {
		limiter = NewExponentialFailureRateLimiter(5*time.Millisecond, time.Second)
	}
	if now == nil {
		now = time.Now
	}
	return &RateLimitingQueue{
		Queue:        New(),
		limiter:      limiter,
		now:          now,
		waitingByKey: make(map[string]*waitEntry),
		notifyCh:     make(chan struct{}, 1),
		stopCh:       make(chan struct{}),
	}
}

// AddAfter schedules key to be added to the underlying Queue after duration.
// Non-positive durations add immediately. Duplicate pending keys keep the
// earlier deadline so a quick follow-up event is never delayed by an older
// backoff.
func (q *RateLimitingQueue) AddAfter(key string, duration time.Duration) {
	if q.ShuttingDown() {
		return
	}
	if duration <= 0 {
		q.Add(key)
		return
	}
	readyAt := q.now().Add(duration)

	q.waitMu.Lock()
	if q.stopped {
		q.waitMu.Unlock()
		return
	}
	if !q.loopStarted {
		q.loopStarted = true
		q.wg.Go(q.waitingLoop)
	}
	if existing, ok := q.waitingByKey[key]; ok {
		if readyAt.Before(existing.readyAt) {
			existing.readyAt = readyAt
			heap.Fix(&q.waiting, existing.index)
			q.signalLoop()
		}
		q.waitMu.Unlock()
		return
	}
	entry := &waitEntry{key: key, readyAt: readyAt}
	heap.Push(&q.waiting, entry)
	q.waitingByKey[key] = entry
	q.signalLoop()
	q.waitMu.Unlock()
}

// AddRateLimited requeues key after the RateLimiter's next backoff duration.
func (q *RateLimitingQueue) AddRateLimited(key string) {
	if q.ShuttingDown() {
		return
	}
	q.AddAfter(key, q.limiter.When(key))
}

// Forget resets key's backoff counter in the RateLimiter.
func (q *RateLimitingQueue) Forget(key string) {
	q.limiter.Forget(key)
}

// NumRequeues returns how many times key has been requeued since the last Forget.
func (q *RateLimitingQueue) NumRequeues(key string) int {
	return q.limiter.NumRequeues(key)
}

// ShutDown stops the delaying loop (discarding not-yet-due delayed items) and
// shuts down the underlying Queue. Safe to call multiple times.
func (q *RateLimitingQueue) ShutDown() {
	q.stopOnce.Do(func() {
		q.waitMu.Lock()
		q.stopped = true
		q.waiting = nil
		clear(q.waitingByKey)
		q.waitMu.Unlock()
		close(q.stopCh)
	})
	q.Queue.ShutDown()
	q.wg.Wait()
}

func (q *RateLimitingQueue) signalLoop() {
	select {
	case q.notifyCh <- struct{}{}:
	default:
	}
}

func (q *RateLimitingQueue) waitingLoop() {
	var timer *time.Timer
	defer func() {
		if timer != nil {
			timer.Stop()
		}
	}()

	for {
		var ready []string
		var hasNext bool
		var nextWait time.Duration

		now := q.now()
		q.waitMu.Lock()
		if q.stopped {
			q.waitMu.Unlock()
			return
		}
		for len(q.waiting) > 0 && !q.waiting[0].readyAt.After(now) {
			entry := heap.Pop(&q.waiting).(*waitEntry)
			delete(q.waitingByKey, entry.key)
			ready = append(ready, entry.key)
		}
		if len(q.waiting) > 0 {
			hasNext = true
			nextWait = q.waiting[0].readyAt.Sub(now)
		}
		q.waitMu.Unlock()

		for _, key := range ready {
			q.Add(key)
		}

		if !hasNext {
			select {
			case <-q.stopCh:
				return
			case <-q.notifyCh:
			}
			continue
		}

		if timer == nil {
			timer = time.NewTimer(nextWait)
		} else {
			if !timer.Stop() {
				select {
				case <-timer.C:
				default:
				}
			}
			timer.Reset(nextWait)
		}

		select {
		case <-q.stopCh:
			return
		case <-q.notifyCh:
		case <-timer.C:
		}
	}
}
