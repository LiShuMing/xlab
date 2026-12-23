package store

import (
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
)

// newPod builds a minimal Pod in the default namespace for tests.
func newPod(name string) *apis.Pod {
	return &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: name, Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx"},
	}
}

func podKey(name string) string { return apis.Key("pods", "default", name) }

// recv waits for one event on ch or fails the test after a timeout.
func recv(t *testing.T, ch <-chan WatchEvent) WatchEvent {
	t.Helper()
	select {
	case ev, ok := <-ch:
		if !ok {
			t.Fatal("watch channel closed unexpectedly")
		}
		return ev
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for watch event")
	}
	return WatchEvent{}
}

// expectClosed drains the watch channel until it reports closure. A closed
// channel still yields its buffered events first, so draining is required
// before the close can be observed.
func expectClosed(t *testing.T, ch <-chan WatchEvent) {
	t.Helper()
	deadline := time.After(2 * time.Second)
	for {
		select {
		case _, ok := <-ch:
			if !ok {
				return
			}
		case <-deadline:
			t.Fatal("timed out waiting for channel close")
		}
	}
}

// ---------------------------------------------------------------------------
// CRUD
// ---------------------------------------------------------------------------

func TestCreateGetRoundTrip(t *testing.T) {
	s := New()
	key := podKey("web-1")
	created, err := s.Create(key, newPod("web-1"))
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	if got := created.GetObjectMeta().ResourceVersion; got != "2" {
		t.Errorf("ResourceVersion = %q, want %q (revision starts at 1, first write bumps to 2)", got, "2")
	}

	got, err := s.Get(key)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	if got.GetObjectMeta().Name != "web-1" {
		t.Errorf("Name = %q, want web-1", got.GetObjectMeta().Name)
	}
}

func TestCreateDuplicateFails(t *testing.T) {
	s := New()
	key := podKey("web-1")
	if _, err := s.Create(key, newPod("web-1")); err != nil {
		t.Fatalf("first Create: %v", err)
	}
	if _, err := s.Create(key, newPod("web-1")); !errors.Is(err, ErrAlreadyExists) {
		t.Errorf("second Create err = %v, want ErrAlreadyExists", err)
	}
}

func TestCreateEmptyKeyFails(t *testing.T) {
	s := New()
	if _, err := s.Create("", newPod("x")); err == nil {
		t.Error("Create with empty key should fail")
	}
}

func TestGetMissing(t *testing.T) {
	s := New()
	if _, err := s.Get(podKey("nope")); !errors.Is(err, ErrNotFound) {
		t.Errorf("Get missing err = %v, want ErrNotFound", err)
	}
}

func TestUpdateOptimisticConcurrency(t *testing.T) {
	s := New()
	key := podKey("web-1")
	created, err := s.Create(key, newPod("web-1"))
	if err != nil {
		t.Fatalf("Create: %v", err)
	}

	// Stale write: pretend another writer already bumped the revision.
	stale := created.DeepCopyObject().(*apis.Pod)
	_, err = s.Update(key, stale, 999)
	if !errors.Is(err, ErrConflict) {
		t.Errorf("stale Update err = %v, want ErrConflict", err)
	}

	// Correct write with the current resourceVersion succeeds.
	next := created.DeepCopyObject().(*apis.Pod)
	next.Status.Phase = apis.PodRunning
	updated, err := s.Update(key, next, 2)
	if err != nil {
		t.Fatalf("Update: %v", err)
	}
	if rv := updated.GetObjectMeta().ResourceVersion; rv == "2" {
		t.Error("Update must bump resourceVersion")
	}

	// Blind write (expected=0) skips the check, modelling a status subresource.
	blind := updated.DeepCopyObject().(*apis.Pod)
	blind.Status.Phase = apis.PodSucceeded
	if _, err := s.Update(key, blind, 0); err != nil {
		t.Fatalf("blind Update: %v", err)
	}
}

func TestUpdateMissing(t *testing.T) {
	s := New()
	_, err := s.Update(podKey("nope"), newPod("nope"), 0)
	if !errors.Is(err, ErrNotFound) {
		t.Errorf("Update missing err = %v, want ErrNotFound", err)
	}
}

func TestDelete(t *testing.T) {
	s := New()
	key := podKey("web-1")
	if _, err := s.Create(key, newPod("web-1")); err != nil {
		t.Fatalf("Create: %v", err)
	}
	deleted, err := s.Delete(key)
	if err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if deleted.GetObjectMeta().Name != "web-1" {
		t.Errorf("Delete returned %q, want web-1", deleted.GetObjectMeta().Name)
	}
	if _, err := s.Get(key); !errors.Is(err, ErrNotFound) {
		t.Errorf("Get after Delete err = %v, want ErrNotFound", err)
	}
	if _, err := s.Delete(key); !errors.Is(err, ErrNotFound) {
		t.Errorf("double Delete err = %v, want ErrNotFound", err)
	}
}

func TestListPrefixAndOrder(t *testing.T) {
	s := New()
	for _, name := range []string{"c", "a", "b"} {
		if _, err := s.Create(podKey(name), newPod(name)); err != nil {
			t.Fatalf("Create %s: %v", name, err)
		}
	}
	// An object in another resource must not leak into the pods list.
	rs := &apis.ReplicaSet{ObjectMeta: apis.ObjectMeta{Name: "rs-1", Namespace: "default"}}
	if _, err := s.Create(apis.Key("replicasets", "default", "rs-1"), rs); err != nil {
		t.Fatalf("Create rs: %v", err)
	}

	got := s.List("/pods/default/")
	if len(got) != 3 {
		t.Fatalf("List len = %d, want 3", len(got))
	}
	for i, want := range []string{"a", "b", "c"} {
		if name := got[i].GetObjectMeta().Name; name != want {
			t.Errorf("List[%d] = %q, want %q (keys must be sorted)", i, name, want)
		}
	}
	if all := s.List("/"); len(all) != 4 {
		t.Errorf("List(/) len = %d, want 4", len(all))
	}
}

// TestStoreIsolationFromCallerMutation verifies the deep-copy contract: after
// Create, mutating the object the caller passed in must not change what Get
// returns, and mutating what Get returns must not change store state.
func TestStoreIsolationFromCallerMutation(t *testing.T) {
	s := New()
	key := podKey("web-1")
	in := newPod("web-1")
	if _, err := s.Create(key, in); err != nil {
		t.Fatalf("Create: %v", err)
	}
	in.Spec.Image = "mutated-after-create"

	out, err := s.Get(key)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	if img := out.(*apis.Pod).Spec.Image; img != "nginx" {
		t.Errorf("Image = %q, want nginx (store must not alias caller objects)", img)
	}

	out.(*apis.Pod).Spec.Image = "mutated-after-get"
	again, _ := s.Get(key)
	if img := again.(*apis.Pod).Spec.Image; img != "nginx" {
		t.Errorf("Image = %q after mutating Get result, want nginx (Get must return copies)", img)
	}
}

// ---------------------------------------------------------------------------
// Revision / MVCC
// ---------------------------------------------------------------------------

func TestRevisionMonotonic(t *testing.T) {
	s := New()
	if rv := s.Revision(); rv != 1 {
		t.Errorf("initial Revision = %d, want 1", rv)
	}
	key := podKey("web-1")
	if _, err := s.Create(key, newPod("web-1")); err != nil {
		t.Fatalf("Create: %v", err)
	}
	after := s.Revision()
	if after <= 1 {
		t.Errorf("Revision after Create = %d, want > 1", after)
	}
	// A failed write must not consume a revision.
	if _, err := s.Create(key, newPod("web-1")); err == nil {
		t.Fatal("duplicate Create should fail")
	}
	if rv := s.Revision(); rv != after {
		t.Errorf("Revision changed on failed write: %d -> %d", after, rv)
	}
}

// ---------------------------------------------------------------------------
// Watch
// ---------------------------------------------------------------------------

func TestWatchLiveEvents(t *testing.T) {
	s := New()
	defer s.Close()
	ch, stop := s.Watch("/pods/", 0)
	defer stop()

	key := podKey("web-1")
	if _, err := s.Create(key, newPod("web-1")); err != nil {
		t.Fatalf("Create: %v", err)
	}
	ev := recv(t, ch)
	if ev.Type != Added || ev.Key != key {
		t.Errorf("event = {%s %s}, want {ADDED %s}", ev.Type, ev.Key, key)
	}

	pod, _ := s.Get(key)
	pod.(*apis.Pod).Status.Phase = apis.PodRunning
	if _, err := s.Update(key, pod, 0); err != nil {
		t.Fatalf("Update: %v", err)
	}
	if ev := recv(t, ch); ev.Type != Modified {
		t.Errorf("event type = %s, want MODIFIED", ev.Type)
	}

	if _, err := s.Delete(key); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if ev := recv(t, ch); ev.Type != Deleted {
		t.Errorf("event type = %s, want DELETED", ev.Type)
	}
}

func TestWatchPrefixFiltering(t *testing.T) {
	s := New()
	defer s.Close()
	ch, stop := s.Watch("/pods/", 0)
	defer stop()

	rs := &apis.ReplicaSet{ObjectMeta: apis.ObjectMeta{Name: "rs-1", Namespace: "default"}}
	if _, err := s.Create(apis.Key("replicasets", "default", "rs-1"), rs); err != nil {
		t.Fatalf("Create rs: %v", err)
	}
	if _, err := s.Create(podKey("web-1"), newPod("web-1")); err != nil {
		t.Fatalf("Create pod: %v", err)
	}

	// The only event the pods watcher should see is the pod, not the rs.
	ev := recv(t, ch)
	if ev.Key != podKey("web-1") {
		t.Errorf("event key = %s, want the pod key (prefix filter must exclude replicasets)", ev.Key)
	}
	select {
	case extra := <-ch:
		t.Errorf("unexpected extra event: %+v", extra)
	case <-time.After(100 * time.Millisecond):
	}
}

// TestWatchResumeFromResourceVersion is the core informer contract: LIST, note
// the revision, WATCH from it, and miss nothing that happened in between.
func TestWatchResumeFromResourceVersion(t *testing.T) {
	s := New()
	defer s.Close()

	// Seed some history.
	for i := range 3 {
		name := fmt.Sprintf("web-%d", i)
		if _, err := s.Create(podKey(name), newPod(name)); err != nil {
			t.Fatalf("Create %s: %v", name, err)
		}
	}
	seeded := s.Revision()

	// Resume from the seeded revision: the 3 existing pods must NOT replay...
	ch, stop := s.Watch("/pods/", seeded)
	defer stop()
	// ...but a write that happens now MUST arrive.
	if _, err := s.Create(podKey("new"), newPod("new")); err != nil {
		t.Fatalf("Create new: %v", err)
	}
	ev := recv(t, ch)
	if ev.Key != podKey("new") {
		t.Errorf("first resumed event key = %s, want the new pod", ev.Key)
	}
	if ev.ResourceVersion <= seeded {
		t.Errorf("resumed event rv = %d, want > %d", ev.ResourceVersion, seeded)
	}

	// Resuming from revision 1 (before the seeds) replays retained history.
	ch2, stop2 := s.Watch("/pods/", 1)
	defer stop2()
	seen := map[string]bool{}
	for range 4 { // web-0..web-2 + new
		seen[recv(t, ch2).Key] = true
	}
	for _, name := range []string{"web-0", "web-1", "web-2", "new"} {
		if !seen[podKey(name)] {
			t.Errorf("replay missed %s", name)
		}
	}
}

func TestWatchStopClosesChannel(t *testing.T) {
	s := New()
	defer s.Close()
	ch, stop := s.Watch("/pods/", 0)
	stop()
	expectClosed(t, ch)
	// stop is idempotent.
	stop()
}

func TestStoreCloseCancelsWatchers(t *testing.T) {
	s := New()
	ch, _ := s.Watch("/pods/", 0)
	s.Close()
	expectClosed(t, ch)
	// Data survives Close for final reads.
	if _, err := s.Create(podKey("x"), newPod("x")); err != nil {
		t.Fatalf("Create after Close: %v", err)
	}
	if _, err := s.Get(podKey("x")); err != nil {
		t.Fatalf("Get after Close: %v", err)
	}
}

// TestWatchEventLogEviction exercises the bounded replay ring: once more than
// maxEvents accumulate, the oldest events are gone and resuming from before
// the window yields nothing for them (the informer must relist — exactly the
// etcd compaction contract).
func TestWatchEventLogEviction(t *testing.T) {
	s := New()
	s.maxEvents = 8
	defer s.Close()

	for i := range 10 {
		name := fmt.Sprintf("p-%02d", i)
		if _, err := s.Create(podKey(name), newPod(name)); err != nil {
			t.Fatalf("Create %s: %v", name, err)
		}
	}
	// Passing 0 replays all 8 retained events (the ring evicted the oldest 2).
	ch0, stop0 := s.Watch("/pods/", 0)
	defer stop0()
	count := 0
	for range 8 {
		_ = recv(t, ch0)
		count++
	}
	if count != 8 {
		t.Errorf("replayed %d events for sinceRV=0, want 8", count)
	}

	// Non-zero cursor 1 predates oldest retained event (rv=4, gap at rv=2,3):
	// Watch must immediately close so the informer relists rather than silently
	// losing evicted events.
	chGap, stopGap := s.Watch("/pods/", 1)
	defer stopGap()
	expectClosed(t, chGap)

	// Cursor at oldestRetainedRV-1 (rv=3) has no gap and replays all 8 retained
	// events (rv 4..11).
	chExact, stopExact := s.Watch("/pods/", 3)
	defer stopExact()
	for i := range 8 {
		ev := recv(t, chExact)
		wantRV := uint64(4 + i)
		if ev.ResourceVersion != wantRV {
			t.Errorf("event %d rv = %d, want %d", i, ev.ResourceVersion, wantRV)
		}
	}
}

// TestWatchSlowConsumerForceClosed verifies the slow-consumer protection: a
// watcher that never drains accumulates pending past maxPending and is
// force-closed (channel closes), which is what makes an informer relist.
func TestWatchSlowConsumerForceClosed(t *testing.T) {
	s := New()
	defer s.Close()
	ch, _ := s.Watch("/pods/", 0)
	// Never read from ch. Worst-case in-flight capacity before eviction is
	// cap(ch) + maxPending (pump's drained batch) + maxPending (shared pending),
	// so writing 2*maxPending + cap(ch) + 1 guarantees overflow regardless of
	// pump scheduling.
	for i := range 2*maxPending + cap(ch) + 1 {
		name := fmt.Sprintf("p-%05d", i)
		if _, err := s.Create(podKey(name), newPod(name)); err != nil {
			t.Fatalf("Create %s: %v", name, err)
		}
	}
	expectClosed(t, ch)

	// The store must still be fully usable for other watchers afterwards.
	ch2, stop2 := s.Watch("/pods/", s.Revision())
	defer stop2()
	if _, err := s.Create(podKey("after"), newPod("after")); err != nil {
		t.Fatalf("Create after overflow: %v", err)
	}
	if ev := recv(t, ch2); ev.Key != podKey("after") {
		t.Errorf("post-overflow watch got key %s, want the new pod", ev.Key)
	}
}

// TestConcurrentWritesAndWatchers hammers the store from many goroutines with
// the race detector on (go test -race) to shake out lock/ordering bugs.
func TestConcurrentWritesAndWatchers(t *testing.T) {
	s := New()
	defer s.Close()

	const writers = 8
	const perWriter = 50
	const total = writers * perWriter

	// Start a watcher that must see every event in non-decreasing rv order.
	ch, stop := s.Watch("/pods/", 0)
	defer stop()

	allReceived := make(chan struct{})
	done := make(chan struct{})
	var observed int
	go func() {
		defer close(done)
		var last uint64
		for ev := range ch {
			if ev.ResourceVersion < last {
				t.Errorf("watch delivered rv %d after %d (must be ordered)", ev.ResourceVersion, last)
				return
			}
			last = ev.ResourceVersion
			observed++
			if observed == total {
				close(allReceived)
			}
		}
	}()

	var wg sync.WaitGroup
	for w := range writers {
		wg.Go(func() {
			for i := range perWriter {
				name := fmt.Sprintf("w%d-p%d", w, i)
				key := podKey(name)
				if _, err := s.Create(key, newPod(name)); err != nil {
					t.Errorf("Create %s: %v", name, err)
					return
				}
			}
		})
	}

	wg.Wait()
	select {
	case <-allReceived:
	case <-time.After(5 * time.Second):
		t.Fatalf("timed out waiting for all %d watch events", total)
	}
	stop()
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("watcher goroutine did not finish")
	}

	if observed != total {
		t.Errorf("watcher observed %d events, want %d", observed, total)
	}
	if got := len(s.List("/pods/default/")); got != total {
		t.Errorf("store holds %d pods, want %d", got, total)
	}
}

func TestCloseWaitsForPumpsAndRejectsNewWatches(t *testing.T) {
	s := New()
	ch, _ := s.Watch("/pods/", 0)
	s.Close()

	// After Close returns, the pump goroutine has exited and closed ch.
	if _, ok := <-ch; ok {
		t.Fatal("expected watch channel to be closed when Store.Close returns")
	}
	// Subsequent Watch calls on a closed store return an already-closed channel.
	ch2, stop2 := s.Watch("/pods/", 0)
	defer stop2()
	if _, ok := <-ch2; ok {
		t.Fatal("expected Watch on closed store to return a closed channel")
	}
}

func TestWatchFutureSinceRVSkipsOlderEvents(t *testing.T) {
	s := New()
	defer s.Close()

	// Subscribe starting strictly after future revision 3 (store is currently at 1).
	ch, stop := s.Watch("/pods/", 3)
	defer stop()

	// rv 2 and rv 3 must NOT be delivered.
	if _, err := s.Create(podKey("p2"), newPod("p2")); err != nil {
		t.Fatalf("Create p2: %v", err)
	}
	if _, err := s.Create(podKey("p3"), newPod("p3")); err != nil {
		t.Fatalf("Create p3: %v", err)
	}
	// rv 4 is the first event strictly > 3 and must be delivered first.
	if _, err := s.Create(podKey("p4"), newPod("p4")); err != nil {
		t.Fatalf("Create p4: %v", err)
	}

	ev := recv(t, ch)
	if ev.ResourceVersion != 4 || ev.Key != podKey("p4") {
		t.Fatalf("first delivered event = (rv=%d, key=%s), want (rv=4, key=%s)", ev.ResourceVersion, ev.Key, podKey("p4"))
	}
}

func TestWatchEventObjectIsolationAcrossWatchersAndReplay(t *testing.T) {
	s := New()
	defer s.Close()

	ch1, stop1 := s.Watch("/pods/", 0)
	defer stop1()
	ch2, stop2 := s.Watch("/pods/", 0)
	defer stop2()

	p := newPod("web-0")
	p.Labels = map[string]string{"app": "web"}
	if _, err := s.Create(podKey("web-0"), p); err != nil {
		t.Fatalf("Create: %v", err)
	}

	ev1 := recv(t, ch1)
	ev1.Object.(*apis.Pod).Labels["app"] = "corrupted"
	ev1.Object.(*apis.Pod).Spec.Image = "hacked"

	ev2 := recv(t, ch2)
	if got := ev2.Object.(*apis.Pod).Labels["app"]; got != "web" {
		t.Errorf("peer watcher observed mutated label %q, want web", got)
	}
	if got := ev2.Object.(*apis.Pod).Spec.Image; got != "nginx" {
		t.Errorf("peer watcher observed mutated image %q, want nginx", got)
	}

	// Historical replay for a later watcher must also stay clean.
	ch3, stop3 := s.Watch("/pods/", 0)
	defer stop3()
	ev3 := recv(t, ch3)
	if got := ev3.Object.(*apis.Pod).Labels["app"]; got != "web" {
		t.Errorf("replayed event observed mutated label %q, want web", got)
	}
}

func TestUpdateBatchAtomicity(t *testing.T) {
	s := New()
	defer s.Close()

	p1, err := s.Create(podKey("p1"), newPod("p1"))
	if err != nil {
		t.Fatalf("Create p1: %v", err)
	}
	p2, err := s.Create(podKey("p2"), newPod("p2"))
	if err != nil {
		t.Fatalf("Create p2: %v", err)
	}
	var rv1, rv2 uint64
	fmt.Sscanf(p1.GetObjectMeta().ResourceVersion, "%d", &rv1)
	fmt.Sscanf(p2.GetObjectMeta().ResourceVersion, "%d", &rv2)

	// Second item has a stale expected RV -> entire batch must fail with zero writes.
	_, err = s.UpdateBatch([]BatchUpdate{
		{
			Key:                     podKey("p1"),
			ExpectedResourceVersion: rv1,
			Transform: func(cur Object) (Object, error) {
				cp := cur.(*apis.Pod)
				cp.Spec.NodeName = "node-a"
				return cp, nil
			},
		},
		{
			Key:                     podKey("p2"),
			ExpectedResourceVersion: rv2 + 99,
			Transform: func(cur Object) (Object, error) {
				cp := cur.(*apis.Pod)
				cp.Spec.NodeName = "node-a"
				return cp, nil
			},
		},
	})
	if !errors.Is(err, ErrConflict) {
		t.Fatalf("UpdateBatch err = %v, want ErrConflict", err)
	}
	got1, _ := s.Get(podKey("p1"))
	if got1.(*apis.Pod).Spec.NodeName != "" {
		t.Fatalf("p1 was partially modified on failed batch: nodeName=%q", got1.(*apis.Pod).Spec.NodeName)
	}

	// Duplicate key, missing key, transform error, and empty batch error paths.
	if res, err := s.UpdateBatch(nil); err != nil || res != nil {
		t.Fatalf("empty UpdateBatch = (%v, %v), want (nil, nil)", res, err)
	}
	if _, err := s.UpdateBatch([]BatchUpdate{
		{Key: podKey("p1"), Transform: func(c Object) (Object, error) { return c, nil }},
		{Key: podKey("p1"), Transform: func(c Object) (Object, error) { return c, nil }},
	}); err == nil {
		t.Fatal("duplicate key in UpdateBatch should fail")
	}
	if _, err := s.UpdateBatch([]BatchUpdate{
		{Key: podKey("missing"), Transform: func(c Object) (Object, error) { return c, nil }},
	}); !errors.Is(err, ErrNotFound) {
		t.Fatalf("missing key in UpdateBatch = %v, want ErrNotFound", err)
	}
	if _, err := s.UpdateBatch([]BatchUpdate{
		{Key: podKey("p1"), Transform: func(Object) (Object, error) { return nil, errors.New("boom") }},
	}); err == nil {
		t.Fatal("transform error in UpdateBatch should fail")
	}

	// Valid batch commits both items atomically.
	committed, err := s.UpdateBatch([]BatchUpdate{
		{
			Key:                     podKey("p1"),
			ExpectedResourceVersion: rv1,
			Transform: func(cur Object) (Object, error) {
				cp := cur.(*apis.Pod)
				cp.Spec.NodeName = "node-a"
				return cp, nil
			},
		},
		{
			Key:                     podKey("p2"),
			ExpectedResourceVersion: rv2,
			Transform: func(cur Object) (Object, error) {
				cp := cur.(*apis.Pod)
				cp.Spec.NodeName = "node-a"
				return cp, nil
			},
		},
	})
	if err != nil || len(committed) != 2 {
		t.Fatalf("valid UpdateBatch = (len=%d, err=%v), want (2, nil)", len(committed), err)
	}

	// Exercise UpdateAtomic error paths and ListMultiWithRevision + Closed.
	if _, err := s.UpdateAtomic(podKey("missing"), 0, func(c Object) (Object, error) { return c, nil }); !errors.Is(err, ErrNotFound) {
		t.Fatalf("UpdateAtomic missing = %v, want ErrNotFound", err)
	}
	if _, err := s.UpdateAtomic(podKey("p1"), 1, func(c Object) (Object, error) { return c, nil }); !errors.Is(err, ErrConflict) {
		t.Fatalf("UpdateAtomic stale RV = %v, want ErrConflict", err)
	}
	if _, err := s.UpdateAtomic(podKey("p1"), 0, func(Object) (Object, error) { return nil, errors.New("reject") }); err == nil {
		t.Fatal("UpdateAtomic transform error should propagate")
	}
	slices, rev := s.ListMultiWithRevision("/pods/default/", "/nodes/default/")
	if len(slices) != 2 || len(slices[0]) != 2 || len(slices[1]) != 0 || rev != s.Revision() {
		t.Fatalf("ListMultiWithRevision = (pods=%d, nodes=%d, rev=%d), want (2, 0, %d)", len(slices[0]), len(slices[1]), rev, s.Revision())
	}
	if s.Closed() {
		t.Fatal("open store reported Closed() == true")
	}
	s.Close()
	if !s.Closed() {
		t.Fatal("closed store reported Closed() == false")
	}
}
