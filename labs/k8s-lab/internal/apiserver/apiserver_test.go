package apiserver

import (
	"errors"
	"strconv"
	"testing"
	"time"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/store"
)

// newTestServer returns a Server with a frozen clock so creationTimestamp is
// deterministic.
func newTestServer() *Server {
	s := New(store.New())
	fixed := time.Date(2026, 9, 19, 12, 0, 0, 0, time.UTC)
	s.now = func() time.Time { return fixed }
	return s
}

func newPod(name string) *apis.Pod {
	return &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: name},
		Spec:       apis.PodSpec{Image: "nginx"},
	}
}

func newRS(name string, replicas int32, match map[string]string) *apis.ReplicaSet {
	return &apis.ReplicaSet{
		ObjectMeta: apis.ObjectMeta{Name: name},
		Spec: apis.ReplicaSetSpec{
			Replicas: replicas,
			Selector: apis.LabelSelector{MatchLabels: match},
			Template: apis.PodTemplateSpec{
				ObjectMeta: apis.ObjectMeta{Labels: match},
				Spec:       apis.PodSpec{Image: "nginx"},
			},
		},
	}
}

// ---------------------------------------------------------------------------
// Defaulting
// ---------------------------------------------------------------------------

func TestCreateDefaults(t *testing.T) {
	a := newTestServer()
	got, err := a.Create("pods", newPod("web-1"))
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	meta := got.GetObjectMeta()
	tm := got.GetTypeMeta()

	if meta.Namespace != "default" {
		t.Errorf("Namespace = %q, want defaulted to \"default\"", meta.Namespace)
	}
	if meta.UID == "" {
		t.Error("UID should be defaulted")
	}
	if meta.CreationTimestamp.IsZero() {
		t.Error("CreationTimestamp should be defaulted")
	}
	if tm.Kind != "Pod" || tm.APIVersion != "v1" {
		t.Errorf("TypeMeta = {%s %s}, want {Pod v1}", tm.Kind, tm.APIVersion)
	}
	if meta.ResourceVersion == "" || meta.ResourceVersion == "0" {
		t.Errorf("ResourceVersion = %q, want a stamped value", meta.ResourceVersion)
	}
}

func TestCreateDefaultsDoNotMutateInput(t *testing.T) {
	a := newTestServer()
	in := newPod("web-1")
	if _, err := a.Create("pods", in); err != nil {
		t.Fatalf("Create: %v", err)
	}
	if in.Namespace != "" || in.UID != "" || !in.CreationTimestamp.IsZero() {
		t.Error("Create must not mutate the caller's object (defaulting happens on a copy)")
	}
}

func TestCreateTwoPodsGetDistinctUIDs(t *testing.T) {
	a := newTestServer()
	g1, err := a.Create("pods", newPod("web-1"))
	if err != nil {
		t.Fatalf("Create 1: %v", err)
	}
	g2, err := a.Create("pods", newPod("web-2"))
	if err != nil {
		t.Fatalf("Create 2: %v", err)
	}
	if g1.GetObjectMeta().UID == g2.GetObjectMeta().UID {
		t.Error("two objects must not share a UID")
	}
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

func TestCreateUnknownResource(t *testing.T) {
	a := newTestServer()
	if _, err := a.Create("deployments", newPod("x")); err == nil {
		t.Error("unknown resource should be rejected")
	}
	if _, err := a.Get("deployments", "default", "x"); err == nil {
		t.Error("Get on unknown resource should be rejected")
	}
	if _, err := a.List("deployments", "default"); err == nil {
		t.Error("List on unknown resource should be rejected")
	}
	if _, _, err := a.Watch("deployments", 0); err == nil {
		t.Error("Watch on unknown resource should be rejected")
	}
	if _, err := a.Delete("deployments", "default", "x"); err == nil {
		t.Error("Delete on unknown resource should be rejected")
	}
}

func TestCreateInvalidNames(t *testing.T) {
	a := newTestServer()
	bad := []string{
		"",      // empty
		"-web",  // starts with '-'
		"web-",  // ends with '-'
		"Web",   // uppercase
		"web_1", // underscore
		"web 1", // space
	}
	for _, name := range bad {
		if _, err := a.Create("pods", newPod(name)); err == nil {
			t.Errorf("Create with name %q should be rejected", name)
		}
	}
	// A valid DNS-ish name passes.
	if _, err := a.Create("pods", newPod("web-1.a")); err != nil {
		t.Errorf("valid name rejected: %v", err)
	}
}

func TestCreateReplicaSetValidation(t *testing.T) {
	a := newTestServer()
	// Negative replicas rejected.
	if _, err := a.Create("replicasets", newRS("bad", -1, map[string]string{"app": "web"})); err == nil {
		t.Error("negative replicas should be rejected")
	}
	// Empty selector rejected: it would adopt every pod in the namespace.
	if _, err := a.Create("replicasets", newRS("bad2", 1, nil)); err == nil {
		t.Error("empty selector should be rejected")
	}
	// Valid RS accepted.
	if _, err := a.Create("replicasets", newRS("web", 3, map[string]string{"app": "web"})); err != nil {
		t.Errorf("valid RS rejected: %v", err)
	}
}

// ---------------------------------------------------------------------------
// Update / identity protection / status subresource
// ---------------------------------------------------------------------------

func TestUpdatePreservesServerOwnedIdentity(t *testing.T) {
	a := newTestServer()
	created, err := a.Create("pods", newPod("web-1"))
	if err != nil {
		t.Fatalf("Create: %v", err)
	}

	// A hostile client tries to swap UID and creationTimestamp.
	tampered := created.DeepCopyObject().(*apis.Pod)
	tampered.UID = "forged"
	tampered.CreationTimestamp = time.Unix(0, 0)
	tampered.Spec.Image = "redis"

	rv := mustParseRV(t, created)
	updated, err := a.Update("pods", tampered, rv)
	if err != nil {
		t.Fatalf("Update: %v", err)
	}
	if updated.GetObjectMeta().UID != created.GetObjectMeta().UID {
		t.Error("Update must keep the server-assigned UID")
	}
	if !updated.GetObjectMeta().CreationTimestamp.Equal(created.GetObjectMeta().CreationTimestamp) {
		t.Error("Update must keep the server-assigned creationTimestamp")
	}
	if updated.(*apis.Pod).Spec.Image != "redis" {
		t.Error("Update must apply the client's spec change")
	}
}

func TestUpdateMissing(t *testing.T) {
	a := newTestServer()
	if _, err := a.Update("pods", newPod("nope"), 0); !errors.Is(err, store.ErrNotFound) {
		t.Errorf("Update missing err = %v, want ErrNotFound", err)
	}
}

func TestUpdateStatusOnlyTouchesStatus(t *testing.T) {
	a := newTestServer()
	rs, err := a.Create("replicasets", newRS("web", 3, map[string]string{"app": "web"}))
	if err != nil {
		t.Fatalf("Create: %v", err)
	}

	// The controller writes status; a concurrent user write changes spec.
	// UpdateStatus must pick up the fresh spec and apply only our status.
	clientCopy := rs.DeepCopyObject().(*apis.ReplicaSet)
	clientCopy.Status.Replicas = 3
	clientCopy.Status.ReadyReplicas = 2
	// Even if the client copy carries a mutated spec, UpdateStatus ignores it.
	clientCopy.Spec.Replicas = 999

	rv := mustParseRV(t, rs)
	updated, err := a.UpdateStatus("replicasets", clientCopy, rv)
	if err != nil {
		t.Fatalf("UpdateStatus: %v", err)
	}
	got := updated.(*apis.ReplicaSet)
	if got.Spec.Replicas != 3 {
		t.Errorf("Spec.Replicas = %d, want 3 (UpdateStatus must not apply client spec changes)", got.Spec.Replicas)
	}
	if got.Status.ReadyReplicas != 2 {
		t.Errorf("Status.ReadyReplicas = %d, want 2", got.Status.ReadyReplicas)
	}
}

func TestUpdateStatusWrongType(t *testing.T) {
	a := newTestServer()
	if _, err := a.Create("pods", newPod("web-1")); err != nil {
		t.Fatalf("Create: %v", err)
	}
	// Passing a ReplicaSet where a Pod lives must fail, not corrupt state.
	rs := newRS("web-1", 1, map[string]string{"app": "web"})
	if _, err := a.UpdateStatus("pods", rs, 0); err == nil {
		t.Error("UpdateStatus with wrong type should fail")
	}
}

func TestUpdateStatusMissing(t *testing.T) {
	a := newTestServer()
	if _, err := a.UpdateStatus("pods", newPod("nope"), 0); !errors.Is(err, store.ErrNotFound) {
		t.Errorf("UpdateStatus missing err = %v, want ErrNotFound", err)
	}
}

func TestUpdateStatusUnknownResource(t *testing.T) {
	a := newTestServer()
	if _, err := a.UpdateStatus("deployments", newPod("web-1"), 0); err == nil {
		t.Error("UpdateStatus on unknown resource should fail")
	}
}

// ---------------------------------------------------------------------------
// Read paths and watch passthrough
// ---------------------------------------------------------------------------

func TestListAndGet(t *testing.T) {
	a := newTestServer()
	for _, name := range []string{"b", "a"} {
		if _, err := a.Create("pods", newPod(name)); err != nil {
			t.Fatalf("Create %s: %v", name, err)
		}
	}
	list, err := a.List("pods", "")
	if err != nil {
		t.Fatalf("List: %v", err)
	}
	if len(list) != 2 {
		t.Fatalf("List len = %d, want 2", len(list))
	}
	if list[0].GetObjectMeta().Name != "a" {
		t.Errorf("List[0] = %q, want \"a\" (sorted)", list[0].GetObjectMeta().Name)
	}
	if _, err := a.Get("pods", "default", "a"); err != nil {
		t.Errorf("Get: %v", err)
	}
	if _, err := a.Get("pods", "default", "zzz"); !errors.Is(err, store.ErrNotFound) {
		t.Errorf("Get missing err = %v, want ErrNotFound", err)
	}
}

func TestDeleteThroughServer(t *testing.T) {
	a := newTestServer()
	if _, err := a.Create("pods", newPod("web-1")); err != nil {
		t.Fatalf("Create: %v", err)
	}
	if _, err := a.Delete("pods", "default", "web-1"); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if _, err := a.Get("pods", "default", "web-1"); !errors.Is(err, store.ErrNotFound) {
		t.Errorf("Get after Delete err = %v, want ErrNotFound", err)
	}
}

func TestWatchPassthrough(t *testing.T) {
	a := newTestServer()
	ch, stop, err := a.Watch("pods", 0)
	if err != nil {
		t.Fatalf("Watch: %v", err)
	}
	defer stop()

	if _, err := a.Create("pods", newPod("web-1")); err != nil {
		t.Fatalf("Create: %v", err)
	}
	select {
	case ev, ok := <-ch:
		if !ok {
			t.Fatal("watch channel closed")
		}
		if ev.Type != store.Added || ev.Key != "/pods/default/web-1" {
			t.Errorf("event = {%s %s}, want {ADDED /pods/default/web-1}", ev.Type, ev.Key)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for watch event")
	}
}

func TestValidateNameTooLong(t *testing.T) {
	long := make([]byte, 254)
	for i := range long {
		long[i] = 'a'
	}
	if err := validateName(string(long)); err == nil {
		t.Error("254-char name should be rejected")
	}
}

func TestCreateDiscardsClientForgedUIDAndCreationTimestamp(t *testing.T) {
	a := newTestServer()
	forgedTime := time.Date(1999, 1, 1, 0, 0, 0, 0, time.UTC)

	p1 := newPod("p1")
	p1.UID = "forged-uid"
	p1.CreationTimestamp = forgedTime
	g1, err := a.Create("pods", p1)
	if err != nil {
		t.Fatalf("Create p1: %v", err)
	}

	p2 := newPod("p2")
	p2.UID = "forged-uid"
	p2.CreationTimestamp = forgedTime
	g2, err := a.Create("pods", p2)
	if err != nil {
		t.Fatalf("Create p2: %v", err)
	}

	if g1.GetObjectMeta().UID == "forged-uid" || g2.GetObjectMeta().UID == "forged-uid" {
		t.Errorf("Create must discard client-supplied UID: g1=%q g2=%q", g1.GetObjectMeta().UID, g2.GetObjectMeta().UID)
	}
	if g1.GetObjectMeta().UID == g2.GetObjectMeta().UID {
		t.Errorf("two Pods must not share a UID: %q", g1.GetObjectMeta().UID)
	}
	if g1.GetObjectMeta().CreationTimestamp.Equal(forgedTime) {
		t.Errorf("Create must discard client-supplied CreationTimestamp: got %v", g1.GetObjectMeta().CreationTimestamp)
	}
}

func TestReplicaSetTemplateNegativeFieldsRejected(t *testing.T) {
	a := newTestServer()
	badCases := []struct {
		name string
		spec apis.PodSpec
	}{
		{"neg-gpu", apis.PodSpec{Image: "img", GPURequest: -1}},
		{"neg-mem", apis.PodSpec{Image: "img", GPUMemoryMiB: -1}},
		{"neg-min", apis.PodSpec{Image: "img", MinAvailable: -1}},
	}
	for _, tc := range badCases {
		rs := newRS(tc.name, 1, map[string]string{"app": "web"})
		rs.Spec.Template.Spec = tc.spec
		if _, err := a.Create("replicasets", rs); !errors.Is(err, ErrInvalid) {
			t.Errorf("Create %s: err = %v, want ErrInvalid", tc.name, err)
		}
	}

	// Valid RS with zero GPU fields succeeds, and invalid Update must fail while
	// leaving the stored RS intact.
	validRS := newRS("good", 1, map[string]string{"app": "web"})
	created, err := a.Create("replicasets", validRS)
	if err != nil {
		t.Fatalf("Create valid RS: %v", err)
	}
	badUpdate := created.DeepCopyObject().(*apis.ReplicaSet)
	badUpdate.Spec.Template.Spec.GPURequest = -2
	if _, err := a.Update("replicasets", badUpdate, mustParseRV(t, created)); !errors.Is(err, ErrInvalid) {
		t.Fatalf("Update with negative template GPURequest: err = %v, want ErrInvalid", err)
	}
	after, _ := a.Get("replicasets", "default", "good")
	if after.(*apis.ReplicaSet).Spec.Template.Spec.GPURequest != 0 {
		t.Errorf("failed Update mutated stored RS")
	}
}

func TestUpdateZeroRVAtomicIdentityProtection(t *testing.T) {
	a := newTestServer()
	t1 := time.Date(2026, 9, 19, 12, 0, 0, 0, time.UTC)
	t2 := t1.Add(10 * time.Second)
	a.now = func() time.Time { return t1 }

	orig, err := a.Create("pods", newPod("web-0"))
	if err != nil {
		t.Fatalf("Create orig: %v", err)
	}
	if _, err := a.Delete("pods", "default", "web-0"); err != nil {
		t.Fatalf("Delete orig: %v", err)
	}

	a.now = func() time.Time { return t2 }
	recreated, err := a.Create("pods", newPod("web-0"))
	if err != nil {
		t.Fatalf("Create recreated: %v", err)
	}

	// Stale copy carrying old UID/CreationTimestamp issues zero-RV Update:
	// server must keep the recreated object's UID & CreationTimestamp.
	stale := orig.DeepCopyObject().(*apis.Pod)
	stale.Spec.Image = "redis"
	updated, err := a.Update("pods", stale, 0)
	if err != nil {
		t.Fatalf("Update rv=0: %v", err)
	}
	if updated.GetObjectMeta().UID != recreated.GetObjectMeta().UID {
		t.Errorf("UID = %q, want recreated UID %q", updated.GetObjectMeta().UID, recreated.GetObjectMeta().UID)
	}
	if !updated.GetObjectMeta().CreationTimestamp.Equal(t2) {
		t.Errorf("CreationTimestamp = %v, want %v", updated.GetObjectMeta().CreationTimestamp, t2)
	}
}

func TestUpdateBatchListSnapshotAndKnownResource(t *testing.T) {
	a := newTestServer()
	if !a.IsKnownResource("pods") || a.IsKnownResource("deployments") {
		t.Fatal("IsKnownResource returned unexpected result")
	}
	if _, err := a.UpdateBatch("deployments", nil); err == nil {
		t.Fatal("UpdateBatch on unknown resource should fail")
	}
	if res, err := a.UpdateBatch("pods", nil); err != nil || res != nil {
		t.Fatalf("empty UpdateBatch = (%v, %v), want (nil, nil)", res, err)
	}

	p1, err := a.Create("pods", newPod("p1"))
	if err != nil {
		t.Fatal(err)
	}
	p2, err := a.Create("pods", newPod("p2"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := a.Create("nodes", &apis.Node{
		ObjectMeta: apis.ObjectMeta{Name: "n1"},
		Status:     apis.NodeStatus{Ready: true},
	}); err != nil {
		t.Fatal(err)
	}

	// Failing Check aborts batch with zero mutations.
	u1 := p1.DeepCopyObject().(*apis.Pod)
	u1.Spec.NodeName = "n1"
	u2 := p2.DeepCopyObject().(*apis.Pod)
	u2.Spec.NodeName = "n1"
	if _, err := a.UpdateBatch("pods", []BatchUpdateItem{
		{Obj: u1, ExpectedResourceVersion: mustParseRV(t, p1)},
		{Obj: u2, ExpectedResourceVersion: mustParseRV(t, p2), Check: func(apis.Object) error { return ErrConflict }},
	}); !errors.Is(err, ErrConflict) {
		t.Fatalf("UpdateBatch check failure = %v, want ErrConflict", err)
	}
	got1, _ := a.Get("pods", "default", "p1")
	if got1.(*apis.Pod).Spec.NodeName != "" {
		t.Fatal("p1 mutated despite failed batch check")
	}

	// Failing validation aborts batch.
	bad := p2.DeepCopyObject().(*apis.Pod)
	bad.Spec.GPURequest = -1
	if _, err := a.UpdateBatch("pods", []BatchUpdateItem{
		{Obj: u1, ExpectedResourceVersion: mustParseRV(t, p1)},
		{Obj: bad, ExpectedResourceVersion: mustParseRV(t, p2)},
	}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("UpdateBatch invalid = %v, want ErrInvalid", err)
	}

	// Valid batch commits both pods.
	committed, err := a.UpdateBatch("pods", []BatchUpdateItem{
		{Obj: u1, ExpectedResourceVersion: mustParseRV(t, p1)},
		{Obj: u2, ExpectedResourceVersion: mustParseRV(t, p2)},
	})
	if err != nil || len(committed) != 2 {
		t.Fatalf("valid UpdateBatch = (%d, %v), want (2, nil)", len(committed), err)
	}

	// ListSnapshot returns consistent multi-resource view and rejects unknown resources.
	snap, rv, err := a.ListSnapshot("", "nodes", "pods")
	if err != nil || rv == 0 || len(snap["nodes"]) != 1 || len(snap["pods"]) != 2 {
		t.Fatalf("ListSnapshot = (nodes=%d, pods=%d, rv=%d, err=%v)", len(snap["nodes"]), len(snap["pods"]), rv, err)
	}
	if _, _, err := a.ListSnapshot("default", "pods", "deployments"); err == nil {
		t.Fatal("ListSnapshot with unknown resource should fail")
	}
}

// mustParseRV converts an object's resourceVersion string to uint64.
func mustParseRV(t *testing.T, obj apis.Object) uint64 {
	t.Helper()
	rv, err := strconv.ParseUint(obj.GetObjectMeta().ResourceVersion, 10, 64)
	if err != nil {
		t.Fatalf("bad resourceVersion %q: %v", obj.GetObjectMeta().ResourceVersion, err)
	}
	return rv
}
