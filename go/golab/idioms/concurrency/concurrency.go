// Package concurrency demonstrates structured Go concurrency patterns:
// bounded parallelism, explicit cancellation causes, `context.WithoutCancel`
// cleanup hooks, and deterministic timer testing with `testing/synctest`.
package concurrency

import (
	"context"
	"errors"
	"sync"
	"time"
)

// MapBounded applies fn to every item with at most maxWorkers concurrent goroutines.
// On the first error it cancels sibling work via context.WithCancelCause, waits for
// every worker to exit (preventing goroutine leaks), and returns that first error.
func MapBounded[T, U any](
	ctx context.Context,
	items []T,
	maxWorkers int,
	fn func(context.Context, T) (U, error),
) ([]U, error) {
	if maxWorkers <= 0 {
		return nil, errors.New("maxWorkers must be > 0")
	}
	if len(items) == 0 {
		return nil, nil
	}
	if maxWorkers > len(items) {
		maxWorkers = len(items)
	}

	workCtx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)

	type job struct {
		idx int
		val T
	}
	jobs := make(chan job)
	results := make([]U, len(items))

	var firstErrOnce sync.Once
	var firstErr error
	recordErr := func(err error) {
		firstErrOnce.Do(func() {
			firstErr = err
			cancel(err)
		})
	}

	var wg sync.WaitGroup
	for range maxWorkers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := range jobs {
				if workCtx.Err() != nil {
					continue
				}
				res, err := fn(workCtx, j.val)
				if err != nil {
					recordErr(err)
					continue
				}
				results[j.idx] = res
			}
		}()
	}

	for i, item := range items {
		select {
		case <-workCtx.Done():
			break
		case jobs <- job{idx: i, val: item}:
		}
		if workCtx.Err() != nil {
			break
		}
	}
	close(jobs)
	wg.Wait()

	if firstErr != nil {
		return nil, firstErr
	}
	if err := context.Cause(workCtx); err != nil {
		return nil, err
	}
	return results, nil
}

// RunWithCleanup runs op under ctx, then always runs cleanup with a detached
// context (`context.WithoutCancel`) so audit/flush logic still sees context values
// even when ctx was canceled.
func RunWithCleanup(
	ctx context.Context,
	op func(context.Context) error,
	cleanup func(context.Context),
) error {
	defer func() {
		if cleanup != nil {
			cleanup(context.WithoutCancel(ctx))
		}
	}()
	return op(ctx)
}

// RetryAfter attempts fn up to maxAttempts times, waiting delay between failed
// attempts unless ctx is canceled first.
func RetryAfter(
	ctx context.Context,
	maxAttempts int,
	delay time.Duration,
	fn func(context.Context) error,
) error {
	if maxAttempts <= 0 {
		return errors.New("maxAttempts must be > 0")
	}
	var lastErr error
	for attempt := 0; attempt < maxAttempts; attempt++ {
		if err := ctx.Err(); err != nil {
			return context.Cause(ctx)
		}
		if err := fn(ctx); err == nil {
			return nil
		} else {
			lastErr = err
		}
		if attempt+1 == maxAttempts {
			break
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return context.Cause(ctx)
		case <-timer.C:
		}
	}
	return lastErr
}
