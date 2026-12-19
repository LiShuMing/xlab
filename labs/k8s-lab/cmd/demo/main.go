// Command demo wires the mini control plane end to end and narrates what is
// happening at each step, so the closed loop is visible when you run it:
//
//	apiserver (typed facade)
//	   └── store (etcd-like MVCC + watch)
//	informers (LIST+WATCH -> local cache)  ← ReplicaSet controller, kubelet
//	workqueue (dedup + rate-limited keys)  ← controller / kubelet workers
//	metrics   (Prometheus /metrics + pprof)
//
// Run it with:
//
//	go run ./cmd/demo                      # interactive demo narrative
//	go run ./cmd/demo --bench-json auto    # emit bench-report-v1.1 under .local/runs/
package main

import (
	"context"
	"flag"
	"fmt"
	"math"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/apiserver"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/controller"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/informer"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/kubelet"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/metrics"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/routing"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/store"
	"github.com/LiShuMing/xlab/labs/k8s-lab/internal/workqueue"
)

const demoRSName = "web"

func main() {
	benchJSON := flag.String("bench-json", "", "Run control-plane + routing benchmark suite and write bench-report-v1.1 JSON ('auto' writes under .local/runs/<ts>/bench-report.json)")
	metricsAddr := flag.String("metrics-addr", "", "Optional loopback listen address (e.g. 127.0.0.1:0) exposing Prometheus /metrics and /debug/pprof/ during the demo")
	flag.Parse()

	var err error
	if *benchJSON != "" {
		err = runBench(context.Background(), *benchJSON)
	} else {
		err = run(context.Background(), *metricsAddr)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func run(parent context.Context, metricsAddr string) error {
	// Root context cancelled on Ctrl-C so everything shuts down cleanly.
	ctx, stop := signal.NotifyContext(parent, os.Interrupt)
	defer stop()
	fmt.Println("=== k8s-lab: mini control plane demo ===")
	fmt.Println("Building apiserver over an etcd-like MVCC store...")

	// 1. Storage + API layer — the source of truth and its front door.
	st := store.New()
	defer st.Close()
	api := apiserver.New(st)

	// 2. Informers — one per resource. Each LISTs then WATCHes into a cache.
	fmt.Println("Starting informers (LIST + WATCH) for replicasets and pods...")
	rsInf := informer.New(informer.NewServerListWatch(api, "replicasets"))
	podInf := informer.New(informer.NewServerListWatch(api, "pods"))

	// 3. Controllers / node agent — reconcile loops over the informers.
	fmt.Println("Starting ReplicaSet controller and a simulated kubelet (node-1)...")
	cpMetrics := metrics.NewControlPlaneMetrics()
	rsCtrl := controller.NewReplicaSetController(api, rsInf, podInf, nil)
	rsCtrl.SetMetrics(cpMetrics)
	klet := kubelet.New(api, podInf, "node-1", kubelet.WithStartupDelay(150*time.Millisecond))

	if metricsAddr != "" {
		ln, err := net.Listen("tcp", metricsAddr)
		if err != nil {
			return fmt.Errorf("listen metrics %s: %w", metricsAddr, err)
		}
		srv := &http.Server{Handler: cpMetrics.Handler(), ReadHeaderTimeout: 5 * time.Second}
		go func() { _ = srv.Serve(ln) }()
		defer func() {
			shutCtx, cancel := context.WithTimeout(context.Background(), time.Second)
			defer cancel()
			_ = srv.Shutdown(shutCtx)
		}()
		fmt.Printf("Observability endpoint listening on http://%s/metrics\n", ln.Addr().String())
	}

	// Run every long-lived component in its own goroutine and wait for all four
	// to exit gracefully before closing the backing store.
	runCtx, cancelRun := context.WithCancel(ctx)
	var wg sync.WaitGroup
	wg.Go(func() { rsInf.Run(runCtx) })
	wg.Go(func() { podInf.Run(runCtx) })
	wg.Go(func() { rsCtrl.Run(runCtx, 1) })
	wg.Go(func() { klet.Run(runCtx) })
	defer func() {
		cancelRun()
		wg.Wait()
	}()

	// Do not act until the caches are primed, exactly like a real controller
	// manager waits for cache sync before starting workers.
	syncCtx, cancelSync := context.WithTimeout(runCtx, 5*time.Second)
	synced := rsInf.WaitForSync(syncCtx) && podInf.WaitForSync(syncCtx)
	cancelSync()
	if !synced {
		return fmt.Errorf("informer caches failed to sync")
	}
	fmt.Println("Caches synced.")
	fmt.Println()

	// 4. Declare desired state: a 3-replica ReplicaSet. This is the ONLY
	//    thing the "user" does — everything else is the system converging.
	fmt.Println(">>> kubectl apply: ReplicaSet web (replicas=3, image=nginx:1.25)")
	rs := &apis.ReplicaSet{
		ObjectMeta: apis.ObjectMeta{Name: demoRSName, Namespace: "default"},
		Spec: apis.ReplicaSetSpec{
			Replicas: 3,
			Selector: apis.LabelSelector{MatchLabels: map[string]string{"app": demoRSName}},
			Template: apis.PodTemplateSpec{
				ObjectMeta: apis.ObjectMeta{Labels: map[string]string{"app": demoRSName}},
				Spec:       apis.PodSpec{Image: "nginx:1.25"},
			},
		},
	}
	if _, err := api.Create("replicasets", rs); err != nil {
		return fmt.Errorf("apply failed: %w", err)
	}

	waitConverged(runCtx, api, demoRSName, 3, 3, 100*time.Millisecond)
	printState(api, "after initial apply")

	// 5. Self-healing: delete a Pod and watch the loop restore it.
	fmt.Println("\n>>> kill -9 on pod web-0 (simulating a node/container failure)")
	if _, err := api.Delete("pods", "default", "web-0"); err != nil {
		fmt.Fprintf(os.Stderr, "delete failed: %v\n", err)
	}
	waitConverged(runCtx, api, demoRSName, 3, 3, 100*time.Millisecond)
	printState(api, "after self-heal")

	// 6. Scale down to 1.
	fmt.Println("\n>>> kubectl scale --replicas=1")
	scale(api, demoRSName, 1)
	waitConverged(runCtx, api, demoRSName, 1, 1, 100*time.Millisecond)
	printState(api, "after scale down to 1")

	// 7. Scale back up to 4.
	fmt.Println("\n>>> kubectl scale --replicas=4")
	scale(api, demoRSName, 4)
	waitConverged(runCtx, api, demoRSName, 4, 4, 100*time.Millisecond)
	printState(api, "after scale up to 4")

	fmt.Printf("\nTelemetry: reconciles=%d errors=%d conflicts=%d skipped_expectations=%d p99_reconcile=%.2fus\n",
		cpMetrics.ReconcileTotal.Value(),
		cpMetrics.ReconcileErrors.Value(),
		cpMetrics.ReconcileConflicts.Value(),
		cpMetrics.ReconcileSkippedExpectations.Value(),
		cpMetrics.ReconcileDuration.Quantile(0.99)*1e6,
	)
	fmt.Println("\n=== demo complete ===")
	fmt.Println("Every transition above was driven by the same loop:")
	fmt.Println("  declare desired state -> informer cache update -> workqueue key")
	fmt.Println("  -> reconcile (diff desired vs observed) -> act via apiserver")
	fmt.Println("  -> kubelet runs pods -> status written back -> loop repeats.")
	fmt.Println("That is the whole idea of Kubernetes in one sentence.")
	return nil
}

// ---------------------------------------------------------------------------
// Control-plane & routing benchmark suite -> bench-report-v1.1
// ---------------------------------------------------------------------------

func runBench(ctx context.Context, outArg string) error {
	startAll := time.Now()
	gitSHA := detectGitSHA()
	runID := fmt.Sprintf("%s-%s", time.Now().UTC().Format("20060102-150405"), shortSHA(gitSHA))

	outPath := outArg
	if outPath == "auto" {
		outPath = filepath.Join(".local", "runs", runID, "bench-report.json")
	}

	// 1. Control-plane primitives
	primRows := []metrics.BenchRow{
		benchStorePutGetUpdate(20000),
		benchStoreListPrefix(256, 1000),
		benchWorkqueueDedupCycle(50000),
	}

	// 2. End-to-end ReplicaSet convergence with ControlPlaneMetrics
	conv20, err := benchReplicaSetScale(ctx, "scale_20_pods", 20)
	if err != nil {
		return err
	}
	conv60, heal5, err := benchReplicaSetScaleAndHeal(ctx, 60, 5)
	if err != nil {
		return err
	}
	convRows := []metrics.BenchRow{conv20, conv60, heal5}

	// 3. LLM Serving Routing Simulation (4 policies, deterministic seed=42)
	const seed = 42
	trace := routing.GenerateWorkload(400, seed)
	cfg := routing.DefaultClusterConfig()
	policies := []routing.Policy{
		routing.PolicyRoundRobin,
		routing.PolicyLeastLoaded,
		routing.PolicyPrefixAware,
		routing.PolicyPDDisaggregated,
	}
	routingRows := make([]metrics.BenchRow, 0, len(policies))
	var bestHitPct, pdP99ITL float64
	for _, pol := range policies {
		res := routing.Simulate(trace, cfg, pol)
		hitPct := round2(res.PrefixHitRate * 100.0)
		if hitPct > bestHitPct {
			bestHitPct = hitPct
		}
		if pol == routing.PolicyPDDisaggregated {
			pdP99ITL = round2(res.P99DecodeITLMs)
		}
		routingRows = append(routingRows, metrics.BenchRow{
			Label: string(pol),
			Metrics: map[string]any{
				"prefix_hit_pct":  hitPct,
				"mean_ttft_ms":    round2(res.MeanTTFTMs),
				"p99_ttft_ms":     round2(res.P99TTFTMs),
				"mean_itl_ms":     round2(res.MeanDecodeITLMs),
				"p99_itl_ms":      round2(res.P99DecodeITLMs),
				"load_skew_ratio": round2(res.LoadSkewRatio),
			},
		})
	}

	totalDur := round3(time.Since(startAll).Seconds())
	report := metrics.BenchReport{
		SchemaVersion: "1.1",
		Lab:           "k8s-lab",
		Title:         "k8s-lab Control-Plane & Serving Routing Benchmark",
		Seed:          seed,
		Suite:         "quick",
		Env:           metrics.HostEnvInfo(gitSHA),
		Summary: map[string]any{
			"scale_60_converge_ms":    conv60.Metrics["converge_ms"],
			"scale_60_reconcile_p99":  conv60.Metrics["reconcile_p99_us"],
			"store_update_ns_per_op":  primRows[0].Metrics["ns_per_op"],
			"workqueue_ns_per_op":     primRows[2].Metrics["ns_per_op"],
			"best_prefix_hit_pct":     bestHitPct,
			"pd_disagg_p99_itl_ms":    pdP99ITL,
			"control_plane_zero_deps": true,
		},
		Sections: []metrics.BenchSection{
			{Heading: "Control-Plane Primitives", Rows: primRows},
			{Heading: "ReplicaSet End-to-End Convergence", Rows: convRows},
			{Heading: "LLM Serving Routing Policies (400 reqs)", Rows: routingRows},
		},
		Notes: []string{
			"All components run in-process with zero external dependencies (pure Go stdlib).",
			"ReplicaSet convergence uses kubelet WithStartupDelay(0) and RateLimitingQueue exponential backoff.",
		},
		Run: &metrics.BenchRun{
			RunID:     runID,
			Command:   "go run ./cmd/demo --bench-json " + outArg,
			Tags:      []string{"quick", "control-plane", "routing"},
			DurationS: totalDur,
			Status:    "ok",
		},
		MetricSpecs: map[string]metrics.MetricSpec{
			"ns_per_op":            {Unit: "ns", Direction: "lower_is_better", WarnPct: 10, FailPct: 25, Kind: "latency"},
			"ops_per_sec":          {Unit: "ops/s", Direction: "higher_is_better", WarnPct: 10, FailPct: 25, Kind: "throughput"},
			"converge_ms":          {Unit: "ms", Direction: "lower_is_better", WarnPct: 15, FailPct: 35, Kind: "latency"},
			"pods_per_sec":         {Unit: "pods/s", Direction: "higher_is_better", WarnPct: 15, FailPct: 35, Kind: "throughput"},
			"reconcile_p50_us":     {Unit: "us", Direction: "lower_is_better", WarnPct: 15, FailPct: 35, Kind: "latency"},
			"reconcile_p99_us":     {Unit: "us", Direction: "lower_is_better", WarnPct: 20, FailPct: 40, Kind: "latency"},
			"reconciles":           {Unit: "count", Direction: "info", Kind: "counter"},
			"expectations_skipped": {Unit: "count", Direction: "info", Kind: "counter"},
			"conflicts":            {Unit: "count", Direction: "lower_is_better", Kind: "counter"},
			"prefix_hit_pct":       {Unit: "%", Direction: "higher_is_better", WarnPct: 2, FailPct: 5, Kind: "ratio"},
			"mean_ttft_ms":         {Unit: "ms", Direction: "lower_is_better", WarnPct: 5, FailPct: 15, Kind: "latency"},
			"p99_ttft_ms":          {Unit: "ms", Direction: "lower_is_better", WarnPct: 5, FailPct: 15, Kind: "latency"},
			"mean_itl_ms":          {Unit: "ms", Direction: "lower_is_better", WarnPct: 5, FailPct: 15, Kind: "latency"},
			"p99_itl_ms":           {Unit: "ms", Direction: "lower_is_better", WarnPct: 5, FailPct: 15, Kind: "latency"},
			"load_skew_ratio":      {Unit: "x", Direction: "lower_is_better", WarnPct: 10, FailPct: 25, Kind: "ratio"},
		},
	}

	if err := metrics.WriteBenchReportV1(outPath, report); err != nil {
		return err
	}
	fmt.Printf("k8s-lab benchmark complete (%.3fs) -> %s\n", totalDur, outPath)
	fmt.Printf("  store_put_get_update : %.1f ns/op\n", primRows[0].Metrics["ns_per_op"])
	fmt.Printf("  workqueue_dedup_cycle: %.1f ns/op\n", primRows[2].Metrics["ns_per_op"])
	fmt.Printf("  scale_20_pods        : %.2f ms (p99 reconcile %.1f us)\n", conv20.Metrics["converge_ms"], conv20.Metrics["reconcile_p99_us"])
	fmt.Printf("  scale_60_pods        : %.2f ms (p99 reconcile %.1f us)\n", conv60.Metrics["converge_ms"], conv60.Metrics["reconcile_p99_us"])
	fmt.Printf("  self_heal_5_pods     : %.2f ms\n", heal5.Metrics["converge_ms"])
	return nil
}

func benchStorePutGetUpdate(iters int) metrics.BenchRow {
	st := store.New()
	defer st.Close()
	const key = "/pods/default/bench-0"
	_, _ = st.Create(key, &apis.Pod{
		ObjectMeta: apis.ObjectMeta{Name: "bench-0", Namespace: "default"},
		Spec:       apis.PodSpec{Image: "nginx:1.25"},
	})
	start := time.Now()
	for range iters {
		obj, _ := st.Get(key)
		p := obj.(*apis.Pod)
		rv := parseRV(p.ResourceVersion)
		p.Spec.Image = "nginx:1.26"
		_, _ = st.Update(key, p, rv)
	}
	elapsed := time.Since(start)
	nsPerOp := float64(elapsed.Nanoseconds()) / float64(iters)
	opsPerSec := float64(iters) / elapsed.Seconds()
	return metrics.BenchRow{
		Label: "store_put_get_update",
		Metrics: map[string]any{
			"ns_per_op":   round2(nsPerOp),
			"ops_per_sec": round2(opsPerSec),
			"iterations":  iters,
		},
	}
}

func benchStoreListPrefix(numPods, iters int) metrics.BenchRow {
	st := store.New()
	defer st.Close()
	for i := range numPods {
		name := fmt.Sprintf("pod-%03d", i)
		_, _ = st.Create("/pods/default/"+name, &apis.Pod{
			ObjectMeta: apis.ObjectMeta{Name: name, Namespace: "default"},
		})
	}
	start := time.Now()
	for range iters {
		_ = st.List("/pods/default/")
	}
	elapsed := time.Since(start)
	nsPerOp := float64(elapsed.Nanoseconds()) / float64(iters)
	opsPerSec := float64(iters) / elapsed.Seconds()
	return metrics.BenchRow{
		Label: fmt.Sprintf("store_list_%d", numPods),
		Metrics: map[string]any{
			"ns_per_op":   round2(nsPerOp),
			"ops_per_sec": round2(opsPerSec),
			"iterations":  iters,
		},
	}
}

func benchWorkqueueDedupCycle(iters int) metrics.BenchRow {
	q := workqueue.New()
	defer q.ShutDown()
	keys := make([]string, 64)
	for i := range keys {
		keys[i] = fmt.Sprintf("default/rs-%02d", i)
	}
	start := time.Now()
	for i := range iters {
		k := keys[i&63]
		q.Add(k)
		got, _ := q.Get()
		q.Done(got)
	}
	elapsed := time.Since(start)
	nsPerOp := float64(elapsed.Nanoseconds()) / float64(iters)
	opsPerSec := float64(iters) / elapsed.Seconds()
	return metrics.BenchRow{
		Label: "workqueue_dedup_cycle",
		Metrics: map[string]any{
			"ns_per_op":   round2(nsPerOp),
			"ops_per_sec": round2(opsPerSec),
			"iterations":  iters,
		},
	}
}

func benchReplicaSetScale(parent context.Context, label string, replicas int32) (metrics.BenchRow, error) {
	st := store.New()
	defer st.Close()
	api := apiserver.New(st)
	rsInf := informer.New(informer.NewServerListWatch(api, "replicasets"))
	podInf := informer.New(informer.NewServerListWatch(api, "pods"))
	cpMetrics := metrics.NewControlPlaneMetrics()
	rsCtrl := controller.NewReplicaSetController(api, rsInf, podInf, nil)
	rsCtrl.SetMetrics(cpMetrics)
	klet := kubelet.New(api, podInf, "bench-node", kubelet.WithStartupDelay(0))

	ctx, cancel := context.WithCancel(parent)
	var wg sync.WaitGroup
	wg.Go(func() { rsInf.Run(ctx) })
	wg.Go(func() { podInf.Run(ctx) })
	wg.Go(func() { rsCtrl.Run(ctx, 2) })
	wg.Go(func() { klet.Run(ctx) })
	defer func() {
		cancel()
		wg.Wait()
	}()

	syncCtx, cancelSync := context.WithTimeout(ctx, 5*time.Second)
	ok := rsInf.WaitForSync(syncCtx) && podInf.WaitForSync(syncCtx)
	cancelSync()
	if !ok {
		return metrics.BenchRow{}, fmt.Errorf("%s: informers failed to sync", label)
	}

	rs := makeBenchRS("bench", replicas)
	start := time.Now()
	if _, err := api.Create("replicasets", rs); err != nil {
		return metrics.BenchRow{}, fmt.Errorf("%s: create rs: %w", label, err)
	}
	if !waitConvergedFast(ctx, api, "bench", replicas, replicas) {
		return metrics.BenchRow{}, fmt.Errorf("%s: timed out waiting for convergence", label)
	}
	elapsed := time.Since(start)
	ms := elapsed.Seconds() * 1000.0
	return metrics.BenchRow{
		Label: label,
		Metrics: map[string]any{
			"converge_ms":          round2(ms),
			"pods_per_sec":         round2(float64(replicas) / elapsed.Seconds()),
			"reconciles":           cpMetrics.ReconcileTotal.Value(),
			"reconcile_p50_us":     round2(cpMetrics.ReconcileDuration.Quantile(0.50) * 1e6),
			"reconcile_p99_us":     round2(cpMetrics.ReconcileDuration.Quantile(0.99) * 1e6),
			"expectations_skipped": cpMetrics.ReconcileSkippedExpectations.Value(),
			"conflicts":            cpMetrics.ReconcileConflicts.Value(),
		},
	}, nil
}

func benchReplicaSetScaleAndHeal(parent context.Context, replicas, killCount int32) (metrics.BenchRow, metrics.BenchRow, error) {
	st := store.New()
	defer st.Close()
	api := apiserver.New(st)
	rsInf := informer.New(informer.NewServerListWatch(api, "replicasets"))
	podInf := informer.New(informer.NewServerListWatch(api, "pods"))
	cpMetrics := metrics.NewControlPlaneMetrics()
	rsCtrl := controller.NewReplicaSetController(api, rsInf, podInf, nil)
	rsCtrl.SetMetrics(cpMetrics)
	klet := kubelet.New(api, podInf, "bench-node", kubelet.WithStartupDelay(0))

	ctx, cancel := context.WithCancel(parent)
	var wg sync.WaitGroup
	wg.Go(func() { rsInf.Run(ctx) })
	wg.Go(func() { podInf.Run(ctx) })
	wg.Go(func() { rsCtrl.Run(ctx, 2) })
	wg.Go(func() { klet.Run(ctx) })
	defer func() {
		cancel()
		wg.Wait()
	}()

	syncCtx, cancelSync := context.WithTimeout(ctx, 5*time.Second)
	ok := rsInf.WaitForSync(syncCtx) && podInf.WaitForSync(syncCtx)
	cancelSync()
	if !ok {
		return metrics.BenchRow{}, metrics.BenchRow{}, fmt.Errorf("scale_60: informers failed to sync")
	}

	startScale := time.Now()
	if _, err := api.Create("replicasets", makeBenchRS("bench60", replicas)); err != nil {
		return metrics.BenchRow{}, metrics.BenchRow{}, fmt.Errorf("scale_60: create rs: %w", err)
	}
	if !waitConvergedFast(ctx, api, "bench60", replicas, replicas) {
		return metrics.BenchRow{}, metrics.BenchRow{}, fmt.Errorf("scale_60: timed out")
	}
	scaleDur := time.Since(startScale)
	scaleRow := metrics.BenchRow{
		Label: fmt.Sprintf("scale_%d_pods", replicas),
		Metrics: map[string]any{
			"converge_ms":          round2(scaleDur.Seconds() * 1000.0),
			"pods_per_sec":         round2(float64(replicas) / scaleDur.Seconds()),
			"reconciles":           cpMetrics.ReconcileTotal.Value(),
			"reconcile_p50_us":     round2(cpMetrics.ReconcileDuration.Quantile(0.50) * 1e6),
			"reconcile_p99_us":     round2(cpMetrics.ReconcileDuration.Quantile(0.99) * 1e6),
			"expectations_skipped": cpMetrics.ReconcileSkippedExpectations.Value(),
			"conflicts":            cpMetrics.ReconcileConflicts.Value(),
		},
	}

	reconcilesBefore := cpMetrics.ReconcileTotal.Value()
	podsCreatedBefore := cpMetrics.PodsCreated.Value()
	pods, _ := api.List("pods", "default")
	startHeal := time.Now()
	killed := int32(0)
	for _, p := range pods {
		if killed >= killCount {
			break
		}
		if _, err := api.Delete("pods", "default", p.GetObjectMeta().Name); err == nil {
			killed++
		}
	}
	if !waitConvergedFast(ctx, api, "bench60", replicas, replicas) {
		return metrics.BenchRow{}, metrics.BenchRow{}, fmt.Errorf("self_heal: timed out")
	}
	healDur := time.Since(startHeal)
	healRow := metrics.BenchRow{
		Label: fmt.Sprintf("self_heal_%d_pods", killCount),
		Metrics: map[string]any{
			"converge_ms":          round2(healDur.Seconds() * 1000.0),
			"pods_per_sec":         round2(float64(killCount) / healDur.Seconds()),
			"reconciles":           cpMetrics.ReconcileTotal.Value() - reconcilesBefore,
			"reconcile_p50_us":     round2(cpMetrics.ReconcileDuration.Quantile(0.50) * 1e6),
			"reconcile_p99_us":     round2(cpMetrics.ReconcileDuration.Quantile(0.99) * 1e6),
			"expectations_skipped": cpMetrics.ReconcileSkippedExpectations.Value(),
			"conflicts":            cpMetrics.ReconcileConflicts.Value(),
			"pods_recreated":       cpMetrics.PodsCreated.Value() - podsCreatedBefore,
		},
	}
	return scaleRow, healRow, nil
}

func makeBenchRS(name string, replicas int32) *apis.ReplicaSet {
	return &apis.ReplicaSet{
		ObjectMeta: apis.ObjectMeta{Name: name, Namespace: "default"},
		Spec: apis.ReplicaSetSpec{
			Replicas: replicas,
			Selector: apis.LabelSelector{MatchLabels: map[string]string{"app": name}},
			Template: apis.PodTemplateSpec{
				ObjectMeta: apis.ObjectMeta{Labels: map[string]string{"app": name}},
				Spec:       apis.PodSpec{Image: "nginx:1.25"},
			},
		},
	}
}

func waitConvergedFast(ctx context.Context, api *apiserver.Server, rsName string, replicas, ready int32) bool {
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		if ctx.Err() != nil {
			return false
		}
		pods, _ := api.List("pods", "default")
		var owned, running int32
		for _, p := range pods {
			pod, ok := p.(*apis.Pod)
			if !ok || pod.Labels[controller.OwnerLabel] != rsName {
				continue
			}
			owned++
			if pod.Status.Phase == apis.PodRunning {
				running++
			}
		}
		if owned == replicas && running == ready {
			if obj, err := api.Get("replicasets", "default", rsName); err == nil {
				if rs, ok := obj.(*apis.ReplicaSet); ok && rs.Status.Replicas == replicas && rs.Status.ReadyReplicas == ready {
					return true
				}
			}
		}
		time.Sleep(time.Millisecond)
	}
	return false
}

func detectGitSHA() string {
	out, err := exec.Command("git", "rev-parse", "HEAD").Output()
	if err != nil {
		return "unknown"
	}
	sha := strings.TrimSpace(string(out))
	if sha == "" {
		return "unknown"
	}
	return sha
}

func shortSHA(sha string) string {
	if len(sha) > 8 {
		return sha[:8]
	}
	return sha
}

func round2(v float64) float64 { return math.Round(v*100) / 100 }
func round3(v float64) float64 { return math.Round(v*1000) / 1000 }

// scale updates spec.replicas with a fresh read (optimistic concurrency).
func scale(api *apiserver.Server, name string, replicas int32) {
	cur, err := api.Get("replicasets", "default", name)
	if err != nil {
		fmt.Fprintf(os.Stderr, "scale: get failed: %v\n", err)
		return
	}
	updated, ok := cur.DeepCopyObject().(*apis.ReplicaSet)
	if !ok {
		fmt.Fprintf(os.Stderr, "scale: unexpected object type %T\n", cur)
		return
	}
	updated.Spec.Replicas = replicas
	rv := parseRV(cur.GetObjectMeta().ResourceVersion)
	if _, err := api.Update("replicasets", updated, rv); err != nil {
		fmt.Fprintf(os.Stderr, "scale: update failed: %v\n", err)
	}
}

// waitConverged blocks until the world actually matches the goal: exactly
// `replicas` Pods owned by `rsName`, of which `ready` are Running, and the RS
// status agrees.
func waitConverged(ctx context.Context, api *apiserver.Server, rsName string, replicas, ready int32, settle time.Duration) {
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		if ctx.Err() != nil {
			return
		}
		pods, _ := api.List("pods", "default")
		var owned, running int32
		for _, p := range pods {
			pod, ok := p.(*apis.Pod)
			if !ok || pod.Labels[controller.OwnerLabel] != rsName {
				continue
			}
			owned++
			if pod.Status.Phase == apis.PodRunning {
				running++
			}
		}
		if owned == replicas && running == ready {
			if obj, err := api.Get("replicasets", "default", rsName); err == nil {
				if rs, ok := obj.(*apis.ReplicaSet); ok && rs.Status.Replicas == replicas && rs.Status.ReadyReplicas == ready {
					if settle > 0 {
						time.Sleep(settle)
					}
					return
				}
			}
		}
		time.Sleep(20 * time.Millisecond)
	}
	fmt.Fprintf(os.Stderr, "  (warning: %s did not converge to %d/%d in time)\n", rsName, replicas, ready)
}

// printState shows desired vs observed for the demo RS and its Pods.
func printState(api *apiserver.Server, phase string) {
	obj, err := api.Get("replicasets", "default", demoRSName)
	if err != nil {
		fmt.Fprintf(os.Stderr, "printState: %v\n", err)
		return
	}
	rs, ok := obj.(*apis.ReplicaSet)
	if !ok {
		fmt.Fprintf(os.Stderr, "printState: unexpected object type %T\n", obj)
		return
	}
	fmt.Printf("--- %s ---\n", phase)
	fmt.Printf("ReplicaSet/%s  desired=%d  observed=%d  ready=%d  rv=%s\n",
		demoRSName, rs.Spec.Replicas, rs.Status.Replicas, rs.Status.ReadyReplicas, rs.ResourceVersion)

	pods, _ := api.List("pods", "default")
	for _, p := range pods {
		pod, ok := p.(*apis.Pod)
		if !ok {
			continue
		}
		fmt.Printf("  Pod/%-8s phase=%-8s node=%-7s rv=%s\n",
			pod.Name, pod.Status.Phase, pod.Spec.NodeName, pod.ResourceVersion)
	}
}

// parseRV converts a resourceVersion string to uint64 (garbage -> 0).
func parseRV(s string) uint64 {
	var rv uint64
	for i := range len(s) {
		if s[i] < '0' || s[i] > '9' {
			return 0
		}
		rv = rv*10 + uint64(s[i]-'0')
	}
	return rv
}
