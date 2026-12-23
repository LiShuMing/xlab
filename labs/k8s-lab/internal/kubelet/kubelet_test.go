package kubelet

import (
	"context"
	"log"
	"sync"
	"testing"
	"time"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apiserver"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/controller"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/informer"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/store"
)

// waitFor polls cond until true or timeout.
func waitFor(t *testing.T, desc string, cond func() bool) {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		if cond() {
			return
		}
		time.Sleep(2 * time.Millisecond)
	}
	t.Fatalf("timed out waiting for %s", desc)
}

// fullStack builds apiserver + informers + RS controller + kubelet, the whole
// mini control plane, wired like cmd/demo.
func fullStack(t *testing.T, startup time.Duration) (*apiserver.Server, *Kubelet, context.CancelFunc) {
	t.Helper()
	st := store.New()
	api := apiserver.New(st)

	rsInf := informer.New(informer.NewServerListWatch(api, "replicasets"))
	podInf := informer.New(informer.NewServerListWatch(api, "pods"))

	ctrl := controller.NewReplicaSetController(api, rsInf, podInf, nil)
	k := New(api, podInf, "node-1", WithStartupDelay(startup), WithLogger(log.New(testWriter{t}, "", 0)))

	ctx, cancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	wg.Go(func() { rsInf.Run(ctx) })
	wg.Go(func() { podInf.Run(ctx) })
	wg.Go(func() { ctrl.Run(ctx, 1) })
	wg.Go(func() { k.Run(ctx) })
	rsInf.WaitForSync(ctx)
	podInf.WaitForSync(ctx)

	t.Cleanup(func() {
		cancel()
		wg.Wait()
		st.Close()
	})
	return api, k, cancel
}

type testWriter struct{ t *testing.T }

func (w testWriter) Write(p []byte) (int, error) {
	w.t.Log(string(p))
	return len(p), nil
}

func makeRS(name string, replicas int32) *apis.ReplicaSet {
	labels := map[string]string{"app": name}
	return &apis.ReplicaSet{
		ObjectMeta: apis.ObjectMeta{Name: name, Namespace: "default"},
		Spec: apis.ReplicaSetSpec{
			Replicas: replicas,
			Selector: apis.LabelSelector{MatchLabels: labels},
			Template: apis.PodTemplateSpec{
				ObjectMeta: apis.ObjectMeta{Labels: labels},
				Spec:       apis.PodSpec{Image: "nginx"},
			},
		},
	}
}

// TestPendingToRunning is the kubelet's core job: a Pod born Pending ends up
// Running, and only the kubelet wrote that transition.
func TestPendingToRunning(t *testing.T) {
	api, k, _ := fullStack(t, 0)

	pod := &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "solo", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx"},
	}
	if _, err := api.Create("pods", pod); err != nil {
		t.Fatalf("Create pod: %v", err)
	}

	waitFor(t, "kubelet to start the pod", func() bool { return k.Started() == 1 })

	got, err := api.Get("pods", "default", "solo")
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	gotPod := got.(*apis.Pod)
	if gotPod.Status.Phase != apis.PodRunning {
		t.Errorf("Phase = %q, want Running", gotPod.Status.Phase)
	}
	if gotPod.Spec.NodeName != "node-1" {
		t.Errorf("NodeName = %q, want node-1 (kubelet simulates the bind)", gotPod.Spec.NodeName)
	}
}

// TestStartupDelayKeepsPodPending: with a nonzero delay the Pod must still be
// Pending before the kubelet finishes "pulling the image".
func TestStartupDelayKeepsPodPending(t *testing.T) {
	api, _, _ := fullStack(t, 300*time.Millisecond)

	pod := &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "slow", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "big-image"},
	}
	if _, err := api.Create("pods", pod); err != nil {
		t.Fatalf("Create pod: %v", err)
	}

	// Give the informer time to observe it but not the full startup delay.
	time.Sleep(100 * time.Millisecond)
	got, _ := api.Get("pods", "default", "slow")
	if phase := got.(*apis.Pod).Status.Phase; phase == apis.PodRunning {
		t.Error("pod is Running before the startup delay elapsed")
	}

	waitFor(t, "pod Running after delay", func() bool {
		g, err := api.Get("pods", "default", "slow")
		return err == nil && g.(*apis.Pod).Status.Phase == apis.PodRunning
	})
}

// TestFullClosedLoop is the end-to-end story the lab exists to tell:
// declare desired state -> controller creates pods -> kubelet runs them ->
// controller status reflects readyReplicas. Expected drives actual through
// the whole chain, with no component touching another's fields.
func TestFullClosedLoop(t *testing.T) {
	api, _, _ := fullStack(t, 0)

	if _, err := api.Create("replicasets", makeRS("web", 3)); err != nil {
		t.Fatalf("Create RS: %v", err)
	}

	// Eventually: 3 pods, all Running, RS status says replicas=3, ready=3.
	waitFor(t, "full convergence: 3 running replicas", func() bool {
		list, err := api.List("pods", "default")
		if err != nil || len(list) != 3 {
			return false
		}
		for _, obj := range list {
			p := obj.(*apis.Pod)
			if p.Status.Phase != apis.PodRunning {
				return false
			}
			if p.Spec.NodeName != "node-1" {
				return false
			}
		}
		rs, err := api.Get("replicasets", "default", "web")
		if err != nil {
			return false
		}
		st := rs.(*apis.ReplicaSet).Status
		return st.Replicas == 3 && st.ReadyReplicas == 3
	})
}

// TestFullClosedLoopSelfHeal: kill a running pod; the whole loop must restore
// it — controller recreates, kubelet runs it, status re-converges.
func TestFullClosedLoopSelfHeal(t *testing.T) {
	api, _, _ := fullStack(t, 0)

	if _, err := api.Create("replicasets", makeRS("web", 2)); err != nil {
		t.Fatalf("Create RS: %v", err)
	}
	waitFor(t, "initial convergence", func() bool {
		rs, err := api.Get("replicasets", "default", "web")
		return err == nil && rs.(*apis.ReplicaSet).Status.ReadyReplicas == 2
	})

	// Delete a pod, like a container crash the kubelet cannot restart.
	list, _ := api.List("pods", "default")
	victim := list[0].GetObjectMeta().Name
	if _, err := api.Delete("pods", "default", victim); err != nil {
		t.Fatalf("Delete pod: %v", err)
	}

	waitFor(t, "self-heal back to 2 ready", func() bool {
		rs, err := api.Get("replicasets", "default", "web")
		if err != nil {
			return false
		}
		st := rs.(*apis.ReplicaSet).Status
		if st.Replicas != 2 || st.ReadyReplicas != 2 {
			return false
		}
		pods, _ := api.List("pods", "default")
		return len(pods) == 2
	})
}

// TestKubeletIgnoresRunningPods: syncPod on an already-Running pod is a no-op
// and must not bump Started().
func TestKubeletIgnoresRunningPods(t *testing.T) {
	api, k, _ := fullStack(t, 0)

	pod := &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "done", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx"},
	}
	if _, err := api.Create("pods", pod); err != nil {
		t.Fatalf("Create: %v", err)
	}
	waitFor(t, "pod started once", func() bool { return k.Started() == 1 })

	// Touch the pod (a status no-op update) to generate more events.
	got, _ := api.Get("pods", "default", "done")
	if _, err := api.UpdateStatus("pods", got, 0); err != nil {
		t.Fatalf("UpdateStatus: %v", err)
	}
	time.Sleep(100 * time.Millisecond)
	if s := k.Started(); s != 1 {
		t.Errorf("Started = %d, want 1 (already-Running pods must be no-ops)", s)
	}
}

// TestSyncPodDeletedFromCache: syncPod on a key whose pod vanished from the
// cache must return nil, not an error (avoiding a requeue storm on deletes).
func TestSyncPodDeletedFromCache(t *testing.T) {
	api, k, cancel := fullStack(t, 0)
	defer cancel()
	_ = api
	// Nothing in the cache under this key.
	if err := k.syncPod(context.Background(), "default/ghost"); err != nil {
		t.Errorf("syncPod on missing key = %v, want nil", err)
	}
}

func TestKubeletDoesNotAdoptGPUPodsOrStartWithoutAssignedGPUs(t *testing.T) {
	api, k, _ := fullStack(t, 0)

	// Unscheduled GPU Pod must wait for scheduler (kubelet must never adopt it
	// or mark it Running without AssignedGPUs).
	gpuPod := &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "gpu-wait", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "vllm", GPURequest: 1, GPUMemoryMiB: 16384},
	}
	if _, err := api.Create("pods", gpuPod); err != nil {
		t.Fatalf("Create gpu pod: %v", err)
	}
	time.Sleep(80 * time.Millisecond)

	got, _ := api.Get("pods", "default", "gpu-wait")
	p := got.(*apis.Pod)
	if p.Spec.NodeName != "" || p.Status.Phase == apis.PodRunning {
		t.Fatalf("kubelet wrongly adopted/started GPU pod without scheduler: node=%q phase=%q", p.Spec.NodeName, p.Status.Phase)
	}

	// Even if NodeName is set without AssignedGPUs, kubelet must NOT mark Running.
	halfBound := p.DeepCopyObject().(*apis.Pod)
	halfBound.Spec.NodeName = "node-1"
	if _, err := api.Update("pods", halfBound, 0); err != nil {
		t.Fatalf("Update half-bound: %v", err)
	}
	time.Sleep(80 * time.Millisecond)
	got2, _ := api.Get("pods", "default", "gpu-wait")
	if got2.(*apis.Pod).Status.Phase == apis.PodRunning {
		t.Fatal("kubelet marked GPU pod Running with empty AssignedGPUs")
	}

	// Once AssignedGPUs matches GPURequest on node-1, kubelet starts it.
	fullBound := got2.DeepCopyObject().(*apis.Pod)
	fullBound.Spec.AssignedGPUs = []int{0}
	if _, err := api.Update("pods", fullBound, 0); err != nil {
		t.Fatalf("Update full-bound: %v", err)
	}
	waitFor(t, "bound GPU pod starts", func() bool {
		g, err := api.Get("pods", "default", "gpu-wait")
		return err == nil && g.(*apis.Pod).Status.Phase == apis.PodRunning && k.Started() == 1
	})
}

func TestTwoKubeletsNeverDoubleStartSamePod(t *testing.T) {
	st := store.New()
	defer st.Close()
	api := apiserver.New(st)
	podInf := informer.New(informer.NewServerListWatch(api, "pods"))

	k1 := New(api, podInf, "node-1", WithAdoptUnscheduled(false))
	k2 := New(api, podInf, "node-2", WithAdoptUnscheduled(false))

	ctx, cancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	wg.Go(func() { podInf.Run(ctx) })
	wg.Go(func() { k1.Run(ctx) })
	wg.Go(func() { k2.Run(ctx) })
	podInf.WaitForSync(ctx)
	t.Cleanup(func() { cancel(); wg.Wait() })

	// Create 10 Pods bound to node-1; node-2 must ignore all of them and each
	// Pod must be started exactly once.
	for i := range 10 {
		pod := &apis.Pod{
			ObjectMeta: apis.ObjectMeta{Name: "p-" + string(rune('a'+i)), Namespace: "default"},
			Spec:       apis.PodSpec{Image: "nginx", NodeName: "node-1"},
		}
		if _, err := api.Create("pods", pod); err != nil {
			t.Fatalf("Create pod %d: %v", i, err)
		}
	}

	waitFor(t, "all 10 pods started on node-1", func() bool { return k1.Started() == 10 })
	time.Sleep(50 * time.Millisecond)
	if k2.Started() != 0 {
		t.Errorf("node-2 kubelet started %d foreign pods, want 0", k2.Started())
	}
	if k1.Started() != 10 {
		t.Errorf("node-1 kubelet started %d pods, want 10", k1.Started())
	}
}

func TestKubeletNeverRevivesTerminalGPUPod(t *testing.T) {
	api, k, _ := fullStack(t, 0)

	for _, tc := range []struct {
		name  string
		phase apis.Phase
	}{
		{"done-ok", apis.PodSucceeded},
		{"done-fail", apis.PodFailed},
	} {
		pod := &apis.Pod{
			ObjectMeta: apis.ObjectMeta{Name: tc.name, Namespace: "default"},
			Spec:       apis.PodSpec{Image: "train", NodeName: "node-1", GPURequest: 1, AssignedGPUs: []int{0}},
		}
		created, err := api.Create("pods", pod)
		if err != nil {
			t.Fatalf("Create %s: %v", tc.name, err)
		}
		waitFor(t, tc.name+" Running", func() bool {
			g, err := api.Get("pods", "default", tc.name)
			return err == nil && g.(*apis.Pod).Status.Phase == apis.PodRunning
		})

		// Transition Pod to terminal phase (releasing GPU 0).
		cur, _ := api.Get("pods", "default", tc.name)
		term := cur.DeepCopyObject().(*apis.Pod)
		term.Status.Phase = tc.phase
		if _, err := api.UpdateStatus("pods", term, 0); err != nil {
			t.Fatalf("UpdateStatus %s -> %s: %v", tc.name, tc.phase, err)
		}
		_ = created
	}

	// Give kubelet ample time to observe the terminal Pod updates; neither may
	// be flipped back to Running.
	time.Sleep(100 * time.Millisecond)
	for _, tc := range []struct {
		name  string
		phase apis.Phase
	}{
		{"done-ok", apis.PodSucceeded},
		{"done-fail", apis.PodFailed},
	} {
		g, _ := api.Get("pods", "default", tc.name)
		if got := g.(*apis.Pod).Status.Phase; got != tc.phase {
			t.Errorf("terminal pod %s revived to %q, want %q", tc.name, got, tc.phase)
		}
	}
	if k.Started() != 2 {
		t.Errorf("Started = %d, want 2 (terminal pods must not be restarted)", k.Started())
	}
}

func TestKubeletAdoptDisabledIgnoresUnscheduledCPUPod(t *testing.T) {
	st := store.New()
	defer st.Close()
	api := apiserver.New(st)
	podInf := informer.New(informer.NewServerListWatch(api, "pods"))
	k := New(api, podInf, "node-1", WithAdoptUnscheduled(false))

	ctx, cancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	wg.Go(func() { podInf.Run(ctx) })
	wg.Go(func() { k.Run(ctx) })
	podInf.WaitForSync(ctx)
	t.Cleanup(func() { cancel(); wg.Wait() })

	if _, err := api.Create("pods", &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "unbound-cpu", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx"},
	}); err != nil {
		t.Fatal(err)
	}
	time.Sleep(80 * time.Millisecond)

	got, _ := api.Get("pods", "default", "unbound-cpu")
	p := got.(*apis.Pod)
	if p.Spec.NodeName != "" || p.Status.Phase == apis.PodRunning || k.Started() != 0 {
		t.Fatalf("kubelet with adopt=false wrongly started unbound pod: node=%q phase=%q started=%d",
			p.Spec.NodeName, p.Status.Phase, k.Started())
	}

	// Cancelled ctx path returns context.Canceled cleanly.
	cCtx, cCancel := context.WithCancel(context.Background())
	cCancel()
	if err := k.syncPod(cCtx, "default/unbound-cpu"); err == nil {
		t.Error("syncPod with cancelled context should return error")
	}

	// Deleted pod between cache and apiserver Get returns nil (not an error).
	st2 := store.New()
	defer st2.Close()
	api2 := apiserver.New(st2)
	podInf2 := informer.New(informer.NewServerListWatch(api2, "pods"))
	k2 := New(api2, podInf2, "node-1")
	pCtx, pCancel := context.WithCancel(context.Background())
	var wg2 sync.WaitGroup
	wg2.Go(func() { podInf2.Run(pCtx) })
	podInf2.WaitForSync(pCtx)
	if _, err := api2.Create("pods", &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "vanish", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx"},
	}); err != nil {
		t.Fatal(err)
	}
	waitFor(t, "vanish in cache", func() bool { return podInf2.Store().Get("default/vanish") != nil })
	// Stop informer so cache keeps "vanish", then delete it from apiserver.
	pCancel()
	wg2.Wait()
	if _, err := api2.Delete("pods", "default", "vanish"); err != nil {
		t.Fatal(err)
	}
	if err := k2.syncPod(context.Background(), "default/vanish"); err != nil {
		t.Errorf("syncPod on deleted pod = %v, want nil", err)
	}

	// Recreated pod with different UID between cache and Get is skipped safely.
	if _, err := api2.Create("pods", &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "vanish", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx"},
	}); err != nil {
		t.Fatal(err)
	}
	if err := k2.syncPod(context.Background(), "default/vanish"); err != nil {
		t.Errorf("syncPod on UID-changed pod = %v, want nil", err)
	}
	if k2.Started() != 0 {
		t.Errorf("Started = %d, want 0 after UID mismatch", k2.Started())
	}
}
