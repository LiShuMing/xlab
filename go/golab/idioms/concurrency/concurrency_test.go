package concurrency

import (
	"context"
	"errors"
	"slices"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"
)

func TestMapBoundedSuccessAndOrdering(t *testing.T) {
	items := []int{1, 2, 3, 4, 5, 6}
	got, err := MapBounded(t.Context(), items, 3, func(_ context.Context, v int) (int, error) {
		return v * v, nil
	})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	want := []int{1, 4, 9, 16, 25, 36}
	if !slices.Equal(got, want) {
		t.Fatalf("got %v, want %v", got, want)
	}
}

func TestMapBoundedCancelsSiblingsOnError(t *testing.T) {
	sentinel := errors.New("bad item")
	started := make(chan struct{})
	var canceled atomic.Bool

	items := []int{1, 2}
	_, err := MapBounded(t.Context(), items, 2, func(ctx context.Context, v int) (int, error) {
		if v == 1 {
			close(started)
			<-ctx.Done()
			canceled.Store(errors.Is(context.Cause(ctx), sentinel))
			return 0, ctx.Err()
		}
		<-started
		return 0, sentinel
	})
	if !errors.Is(err, sentinel) {
		t.Fatalf("got err=%v, want sentinel", err)
	}
	if !canceled.Load() {
		t.Fatal("sibling worker did not observe sentinel cancel cause")
	}
}

func TestRunWithCleanupDetachesCancellation(t *testing.T) {
	type key struct{}
	base := context.WithValue(t.Context(), key{}, "trace-42")
	ctx, cancel := context.WithCancel(base)
	cancel()

	var observedTrace string
	var cleanupCtxErr error
	err := RunWithCleanup(
		ctx,
		func(c context.Context) error { return c.Err() },
		func(c context.Context) {
			cleanupCtxErr = c.Err()
			observedTrace, _ = c.Value(key{}).(string)
		},
	)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("got err=%v, want context.Canceled", err)
	}
	if cleanupCtxErr != nil {
		t.Fatalf("cleanup context should stay uncanceled, got %v", cleanupCtxErr)
	}
	if observedTrace != "trace-42" {
		t.Fatalf("cleanup context lost value: got %q", observedTrace)
	}
}

func TestRetryAfterDeterministicFakeClock(t *testing.T) {
	// Go's testing/synctest advances simulated time instantly when all goroutines
	// in the bubble are durably blocked, eliminating slow/flaky wall-clock sleeps.
	synctest.Test(t, func(t *testing.T) {
		attempts := 0
		transient := errors.New("try again")
		start := time.Now()

		err := RetryAfter(t.Context(), 3, 10*time.Second, func(_ context.Context) error {
			attempts++
			if attempts < 3 {
				return transient
			}
			return nil
		})
		if err != nil {
			t.Fatalf("expected eventual success, got %v", err)
		}
		if attempts != 3 {
			t.Fatalf("attempts = %d, want 3", attempts)
		}
		if elapsed := time.Since(start); elapsed != 20*time.Second {
			t.Fatalf("simulated elapsed = %v, want 20s", elapsed)
		}
	})
}

func TestRetryAfterHonorsTimeoutCause(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		timeoutErr := errors.New("deadline hit")
		ctx, cancel := context.WithTimeoutCause(t.Context(), 15*time.Second, timeoutErr)
		defer cancel()

		err := RetryAfter(ctx, 5, 10*time.Second, func(_ context.Context) error {
			return errors.New("still failing")
		})
		if !errors.Is(err, timeoutErr) {
			t.Fatalf("got err=%v, want timeoutErr", err)
		}
	})
}
