package workqueue

import (
	"testing"
	"time"
)

func TestExponentialFailureRateLimiter(t *testing.T) {
	rl := NewExponentialFailureRateLimiter(10*time.Millisecond, 50*time.Millisecond)

	want := []time.Duration{
		10 * time.Millisecond,
		20 * time.Millisecond,
		40 * time.Millisecond,
		50 * time.Millisecond,
		50 * time.Millisecond,
	}
	for i, w := range want {
		if got := rl.When("default/web"); got != w {
			t.Fatalf("attempt %d: When = %v, want %v", i, got, w)
		}
		if got := rl.NumRequeues("default/web"); got != i+1 {
			t.Fatalf("attempt %d: NumRequeues = %d, want %d", i, got, i+1)
		}
	}

	// Huge failure count must clamp without int64 duration overflow.
	for range 100 {
		if got := rl.When("default/web"); got != 50*time.Millisecond {
			t.Fatalf("overflow clamp broken: got %v, want 50ms", got)
		}
	}

	rl.Forget("default/web")
	if got := rl.NumRequeues("default/web"); got != 0 {
		t.Fatalf("NumRequeues after Forget = %d, want 0", got)
	}
	if got := rl.When("default/web"); got != 10*time.Millisecond {
		t.Fatalf("When after Forget = %v, want 10ms", got)
	}
}

func TestExponentialFailureRateLimiterDefaults(t *testing.T) {
	rl := NewExponentialFailureRateLimiter(0, 0)
	if got := rl.When("k"); got != 5*time.Millisecond {
		t.Fatalf("default baseDelay = %v, want 5ms", got)
	}
	rl2 := NewExponentialFailureRateLimiter(20*time.Millisecond, 5*time.Millisecond)
	if got := rl2.When("k"); got != 20*time.Millisecond {
		t.Fatalf("maxDelay < baseDelay should clamp to baseDelay, got %v", got)
	}
}

func TestRateLimitingQueueAddAfterAndDedup(t *testing.T) {
	q := NewRateLimitingQueue(NewExponentialFailureRateLimiter(5*time.Millisecond, 100*time.Millisecond))
	defer q.ShutDown()

	// Non-positive delay enqueues immediately.
	q.AddAfter("immediate", 0)
	k, sd, ok := getWithTimeout(t, q.Queue, time.Second)
	if !ok || sd || k != "immediate" {
		t.Fatalf("immediate AddAfter = (%q, %v, %v), want (immediate, false, true)", k, sd, ok)
	}
	q.Done(k)

	// Schedule key far in the future, then schedule same key sooner: earlier
	// deadline must win and dedup to a single delivery.
	q.AddAfter("k", 2*time.Second)
	q.AddAfter("k", 15*time.Millisecond)
	q.AddAfter("k", 3*time.Second) // later deadline must be ignored

	k, sd, ok = getWithTimeout(t, q.Queue, 500*time.Millisecond)
	if !ok || sd || k != "k" {
		t.Fatalf("delayed AddAfter = (%q, %v, %v), want (k, false, true)", k, sd, ok)
	}
	q.Done(k)
}

func TestRateLimitingQueueBackoffAndForget(t *testing.T) {
	q := NewRateLimitingQueue(NewExponentialFailureRateLimiter(5*time.Millisecond, 40*time.Millisecond))
	defer q.ShutDown()

	q.AddRateLimited("rs/a")
	if got := q.NumRequeues("rs/a"); got != 1 {
		t.Fatalf("NumRequeues = %d, want 1", got)
	}
	k, sd, ok := getWithTimeout(t, q.Queue, 500*time.Millisecond)
	if !ok || sd || k != "rs/a" {
		t.Fatalf("first AddRateLimited = (%q, %v, %v)", k, sd, ok)
	}
	q.Done(k)

	q.AddRateLimited("rs/a")
	if got := q.NumRequeues("rs/a"); got != 2 {
		t.Fatalf("NumRequeues = %d, want 2", got)
	}
	k, sd, ok = getWithTimeout(t, q.Queue, 500*time.Millisecond)
	if !ok || sd || k != "rs/a" {
		t.Fatalf("second AddRateLimited = (%q, %v, %v)", k, sd, ok)
	}
	q.Forget(k)
	q.Done(k)
	if got := q.NumRequeues("rs/a"); got != 0 {
		t.Fatalf("NumRequeues after Forget = %d, want 0", got)
	}
}

func TestRateLimitingQueueShutDownStopsCleanly(t *testing.T) {
	q := NewRateLimitingQueue(nil) // nil falls back to default limiter
	// Queue items far in the future to confirm ShutDown cancels waitingLoop
	// immediately instead of waiting for timers to fire.
	q.AddAfter("late-1", 10*time.Second)
	q.AddAfter("late-2", 20*time.Second)

	done := make(chan struct{})
	go func() {
		q.ShutDown()
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("ShutDown hung waiting on delayed items")
	}

	// Post-shutdown adds must be silent no-ops and never panic.
	q.AddAfter("after-stop", 5*time.Millisecond)
	q.AddRateLimited("after-stop")
	q.ShutDown() // idempotent

	if _, sd := q.Get(); !sd {
		t.Error("Get after ShutDown should report shutdown=true")
	}
}

func TestExponentialFailureRateLimiterOddCap(t *testing.T) {
	// Odd cap 5ns with base 2ns: 2ns -> 4ns -> 5ns (must not jump 2ns -> 5ns).
	rl := NewExponentialFailureRateLimiter(2*time.Nanosecond, 5*time.Nanosecond)
	want := []time.Duration{
		2 * time.Nanosecond,
		4 * time.Nanosecond,
		5 * time.Nanosecond,
		5 * time.Nanosecond,
	}
	for i, w := range want {
		if got := rl.When("k"); got != w {
			t.Fatalf("attempt %d: When = %v, want %v", i, got, w)
		}
	}

	// Even cap & huge cap must never overflow.
	rlHuge := NewExponentialFailureRateLimiter(time.Second, time.Duration(1<<62))
	for range 80 {
		if got := rlHuge.When("big"); got <= 0 || got > time.Duration(1<<62) {
			t.Fatalf("unexpected overflowed delay: %v", got)
		}
	}
}
