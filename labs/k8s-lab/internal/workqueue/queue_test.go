package workqueue

import (
	"fmt"
	"sync"
	"testing"
	"time"
)

// getWithTimeout calls Get in a goroutine so the test cannot hang forever.
func getWithTimeout(t *testing.T, q *Queue, d time.Duration) (string, bool, bool) {
	t.Helper()
	type result struct {
		key      string
		shutdown bool
	}
	res := make(chan result, 1)
	go func() {
		k, sd := q.Get()
		res <- result{k, sd}
	}()
	select {
	case r := <-res:
		return r.key, r.shutdown, true
	case <-time.After(d):
		return "", false, false
	}
}

func TestAddGetDone(t *testing.T) {
	q := New()
	q.Add("a")
	q.Add("b")

	if q.Len() != 2 {
		t.Fatalf("Len = %d, want 2", q.Len())
	}
	k, sd := q.Get()
	if sd || k != "a" {
		t.Errorf("Get = (%q, %v), want (a, false)", k, sd)
	}
	if q.Len() != 1 {
		t.Errorf("Len after Get = %d, want 1 (processing key leaves the queue)", q.Len())
	}
	q.Done("a")
	k, _ = q.Get()
	if k != "b" {
		t.Errorf("Get = %q, want b", k)
	}
	q.Done("b")
	if q.Len() != 0 {
		t.Errorf("Len = %d, want 0", q.Len())
	}
}

// TestDedup: adding the same key twice before processing queues it once.
func TestDedup(t *testing.T) {
	q := New()
	q.Add("a")
	q.Add("a")
	q.Add("a")
	if q.Len() != 1 {
		t.Fatalf("Len = %d, want 1 (duplicate adds collapse)", q.Len())
	}
}

// TestAddWhileProcessingRequeuesOnce is the central client-go invariant: a key
// checked out by a worker is not handed to another worker; if it is re-added
// during processing, Done() requeues it exactly once.
func TestAddWhileProcessingRequeuesOnce(t *testing.T) {
	q := New()
	q.Add("a")

	k, _ := q.Get() // "a" now processing
	if k != "a" {
		t.Fatalf("Get = %q, want a", k)
	}
	// Re-add while processing: must NOT be immediately available.
	q.Add("a")
	q.Add("a") // dedup again
	if q.Len() != 0 {
		t.Fatalf("Len = %d, want 0 while a is processing", q.Len())
	}
	// A concurrent Get() must block while "a" is being processed, then receive
	// "a" exactly once as soon as Done("a") requeues it.
	type getRes struct {
		key      string
		shutdown bool
	}
	waiter := make(chan getRes, 1)
	go func() {
		key, sd := q.Get()
		waiter <- getRes{key, sd}
	}()
	select {
	case r := <-waiter:
		t.Fatalf("Get returned (%q, %v) while key is processing; it must block", r.key, r.shutdown)
	case <-time.After(30 * time.Millisecond):
	}
	// Done() requeues "a" once, waking the blocked waiter.
	q.Done("a")
	select {
	case r := <-waiter:
		if r.shutdown || r.key != "a" {
			t.Errorf("second Get = (%q, %v), want (a, false)", r.key, r.shutdown)
		}
	case <-time.After(time.Second):
		t.Fatal("blocked Get did not receive requeued key after Done")
	}
	q.Done("a")
	if q.Len() != 0 {
		t.Fatalf("Len after second Done = %d, want 0 (requeued only once)", q.Len())
	}
}

// TestDoneWithoutReaddDoesNotRequeue: Done on a key that was not re-added
// during processing must not resurrect it.
func TestDoneWithoutReaddDoesNotRequeue(t *testing.T) {
	q := New()
	q.Add("a")
	q.Get()
	q.Done("a")
	if q.Len() != 0 {
		t.Errorf("Len = %d, want 0", q.Len())
	}
}

func TestShutDownUnblocksGet(t *testing.T) {
	q := New()
	type res struct {
		key      string
		shutdown bool
	}
	gotCh := make(chan res, 1)
	go func() {
		k, sd := q.Get()
		gotCh <- res{k, sd}
	}()
	q.ShutDown()

	select {
	case r := <-gotCh:
		if !r.shutdown || r.key != "" {
			t.Errorf("Get after ShutDown = (%q, %v), want (\"\", true)", r.key, r.shutdown)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("Get did not unblock after ShutDown")
	}
	if !q.ShuttingDown() {
		t.Error("ShuttingDown should be true")
	}
	// Add after shutdown is a no-op.
	q.Add("ignored")
	if q.Len() != 0 {
		t.Errorf("Len = %d, want 0 after shutdown Add", q.Len())
	}
}

func TestRingBufferZeroesAndReclaims(t *testing.T) {
	q := New()
	const n = 200
	for i := range n {
		q.Add(keyName(i))
	}
	for i := range n {
		k, sd := q.Get()
		if sd || k != keyName(i) {
			t.Fatalf("Get[%d] = (%q, %v), want (%q, false)", i, k, sd, keyName(i))
		}
		q.Done(k)
	}
	if q.Len() != 0 {
		t.Fatalf("Len = %d, want 0", q.Len())
	}
	q.mu.Lock()
	bufLen := len(q.queue)
	q.mu.Unlock()
	if bufLen != 0 {
		t.Errorf("oversized ring buffer not released on drain: len=%d", bufLen)
	}
}

// TestShutDownDrainsBacklog: Get keeps serving queued keys after ShutDown
// until they run out, then reports shutdown.
func TestShutDownDrainsBacklog(t *testing.T) {
	q := New()
	q.Add("a")
	q.Add("b")
	q.ShutDown()

	k, sd := q.Get()
	if sd || k != "a" {
		t.Errorf("Get = (%q, %v), want (a, false) — backlog must drain first", k, sd)
	}
	q.Done("a")
	k, sd = q.Get()
	if sd || k != "b" {
		t.Errorf("Get = (%q, %v), want (b, false)", k, sd)
	}
	q.Done("b")
	if _, sd = q.Get(); !sd {
		t.Error("Get on drained, shut-down queue should report shutdown")
	}
}

// TestConcurrentWorkersNeverShareKey exercises the processing-set invariant
// under parallelism: many workers pull keys, and no key is ever seen by two
// workers simultaneously.
func TestConcurrentWorkersNeverShareKey(t *testing.T) {
	q := New()
	const keys = 200
	for i := range keys {
		q.Add(keyName(i))
	}

	var mu sync.Mutex
	processingNow := map[string]bool{}
	processed := map[string]int{}

	var wg sync.WaitGroup
	for range 4 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				k, sd := q.Get()
				if sd {
					return
				}
				mu.Lock()
				if processingNow[k] {
					mu.Unlock()
					t.Errorf("key %q processed by two workers at once", k)
					q.ShutDown()
					return
				}
				processingNow[k] = true
				mu.Unlock()

				// Simulate work; re-add once to force a requeue.
				time.Sleep(time.Millisecond)

				mu.Lock()
				delete(processingNow, k)
				processed[k]++
				first := processed[k] == 1
				mu.Unlock()
				if first {
					q.Add(k) // each key reprocessed once more
				}
				q.Done(k)
			}
		}()
	}

	// Stop after every key has been processed twice.
	go func() {
		for {
			mu.Lock()
			done := true
			for i := range keys {
				if processed[keyName(i)] < 2 {
					done = false
					break
				}
			}
			mu.Unlock()
			if done {
				q.ShutDown()
				return
			}
			time.Sleep(5 * time.Millisecond)
		}
	}()

	waitGroupWithTimeout(t, &wg, 10*time.Second)
}

func waitGroupWithTimeout(t *testing.T, wg *sync.WaitGroup, d time.Duration) {
	t.Helper()
	done := make(chan struct{})
	go func() { wg.Wait(); close(done) }()
	select {
	case <-done:
	case <-time.After(d):
		t.Fatal("workers did not finish in time")
	}
}

func keyName(i int) string {
	return fmt.Sprintf("key-%03d", i)
}
