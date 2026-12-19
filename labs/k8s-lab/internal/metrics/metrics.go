// Package metrics implements zero-dependency control-plane observability:
// atomic counters, gauges, latency histograms, Prometheus text exposition,
// standard Go /debug/vars + /debug/pprof HTTP wiring, and atomic emission of
// xlab bench-report-v1.1 JSON reports.
//
// What it teaches about Kubernetes observability:
//
//   - Real Kubernetes components (kube-apiserver, kube-controller-manager,
//     kubelet) expose Prometheus text metrics on /metrics plus Go runtime
//     introspection on /debug/pprof/. Controller health is judged by reconcile
//     latency histograms, error/conflict counters, workqueue depth, and
//     expectation-skip counts rather than log scraping.
//   - Keeping this package dependency-free (pure Go stdlib) preserves k8s-lab's
//     zero-dependency rule while emitting standard Prometheus 0.0.4 text format
//     and contract-compliant bench-report-v1.1 JSON envelopes.
package metrics

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"expvar"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/http/pprof"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Counter is a monotonically increasing atomic counter.
type Counter struct {
	v atomic.Int64
}

func (c *Counter) Inc()        { c.v.Add(1) }
func (c *Counter) Add(n int64) { c.v.Add(n) }
func (c *Counter) Value() int64 {
	return c.v.Load()
}

// Gauge is an atomic point-in-time value that can go up or down.
type Gauge struct {
	v atomic.Int64
}

func (g *Gauge) Set(v int64) { g.v.Store(v) }
func (g *Gauge) Inc()        { g.v.Add(1) }
func (g *Gauge) Dec()        { g.v.Add(-1) }
func (g *Gauge) Value() int64 {
	return g.v.Load()
}

// DefaultLatencyBucketsSec covers 50us .. 1s for in-process control-plane loops.
var DefaultLatencyBucketsSec = []float64{
	0.00005, 0.0001, 0.00025, 0.0005,
	0.001, 0.0025, 0.005, 0.01,
	0.025, 0.05, 0.1, 0.25, 0.5, 1.0,
}

// Histogram records non-negative observations into cumulative Prometheus
// buckets and retains a bounded sample ring for exact benchmark quantiles.
type Histogram struct {
	// mu guards all fields below.
	mu      sync.Mutex
	bounds  []float64
	counts  []uint64
	count   uint64
	sum     float64
	maxVal  float64
	samples []float64
	capRing int
	nextIdx int
}

// NewHistogram creates a Histogram with sorted bucket upper bounds. If bounds
// is empty, DefaultLatencyBucketsSec is used.
func NewHistogram(bounds []float64) *Histogram {
	if len(bounds) == 0 {
		bounds = DefaultLatencyBucketsSec
	}
	b := append([]float64(nil), bounds...)
	slices.Sort(b)
	return &Histogram{
		bounds:  b,
		counts:  make([]uint64, len(b)),
		capRing: 16384,
	}
}

// Observe records a single observation in seconds (negative values clamp to 0).
func (h *Histogram) Observe(v float64) {
	if v < 0 || math.IsNaN(v) || math.IsInf(v, 0) {
		v = 0
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	h.count++
	h.sum += v
	if v > h.maxVal {
		h.maxVal = v
	}
	for i, bound := range h.bounds {
		if v <= bound {
			h.counts[i]++
		}
	}
	if len(h.samples) < h.capRing {
		h.samples = append(h.samples, v)
	} else {
		h.samples[h.nextIdx] = v
		h.nextIdx = (h.nextIdx + 1) % h.capRing
	}
}

// ObserveDuration records a time.Duration in seconds.
func (h *Histogram) ObserveDuration(d time.Duration) {
	h.Observe(d.Seconds())
}

// Count returns total observations recorded.
func (h *Histogram) Count() uint64 {
	h.mu.Lock()
	defer h.mu.Unlock()
	return h.count
}

// Sum returns the sum of all recorded observations.
func (h *Histogram) Sum() float64 {
	h.mu.Lock()
	defer h.mu.Unlock()
	return h.sum
}

// Max returns the maximum observed value (0 if empty).
func (h *Histogram) Max() float64 {
	h.mu.Lock()
	defer h.mu.Unlock()
	return h.maxVal
}

// Quantile returns the empirical quantile q in [0, 1] over retained samples.
func (h *Histogram) Quantile(q float64) float64 {
	h.mu.Lock()
	defer h.mu.Unlock()
	n := len(h.samples)
	if n == 0 {
		return 0
	}
	if q <= 0 {
		q = 0
	}
	if q >= 1 {
		q = 1
	}
	cp := append([]float64(nil), h.samples...)
	slices.Sort(cp)
	idx := int(math.Ceil(q*float64(n))) - 1
	if idx < 0 {
		idx = 0
	}
	if idx >= n {
		idx = n - 1
	}
	return cp[idx]
}

// Buckets returns a copy of bucket upper bounds and their cumulative counts.
func (h *Histogram) Buckets() ([]float64, []uint64) {
	h.mu.Lock()
	defer h.mu.Unlock()
	return append([]float64(nil), h.bounds...), append([]uint64(nil), h.counts...)
}

// ControlPlaneMetrics aggregates core controller & workqueue telemetry.
type ControlPlaneMetrics struct {
	ReconcileTotal               *Counter
	ReconcileErrors              *Counter
	ReconcileConflicts           *Counter
	ReconcileSkippedExpectations *Counter
	ReconcileDuration            *Histogram
	WorkqueueAdds                *Counter
	WorkqueueRequeues            *Counter
	WorkqueueDepth               *Gauge
	PodsCreated                  *Counter
	PodsDeleted                  *Counter
}

// NewControlPlaneMetrics initializes a fresh metric set.
func NewControlPlaneMetrics() *ControlPlaneMetrics {
	return &ControlPlaneMetrics{
		ReconcileTotal:               &Counter{},
		ReconcileErrors:              &Counter{},
		ReconcileConflicts:           &Counter{},
		ReconcileSkippedExpectations: &Counter{},
		ReconcileDuration:            NewHistogram(DefaultLatencyBucketsSec),
		WorkqueueAdds:                &Counter{},
		WorkqueueRequeues:            &Counter{},
		WorkqueueDepth:               &Gauge{},
		PodsCreated:                  &Counter{},
		PodsDeleted:                  &Counter{},
	}
}

// WritePrometheus renders metrics in Prometheus text exposition format 0.0.4.
func (m *ControlPlaneMetrics) WritePrometheus(w io.Writer) error {
	var b strings.Builder
	writeCounter := func(name, help string, v int64) {
		fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s counter\n%s %d\n", name, help, name, name, v)
	}
	writeGauge := func(name, help string, v int64) {
		fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, help, name, name, v)
	}

	writeCounter("k8s_lab_reconcile_total", "Total successful ReplicaSet reconciliations.", m.ReconcileTotal.Value())
	writeCounter("k8s_lab_reconcile_errors_total", "Total failed ReplicaSet reconciliations.", m.ReconcileErrors.Value())
	writeCounter("k8s_lab_reconcile_conflicts_total", "Total optimistic-concurrency conflict errors during reconcile.", m.ReconcileConflicts.Value())
	writeCounter("k8s_lab_reconcile_skipped_expectations_total", "Total reconcile passes skipped while expectations were pending.", m.ReconcileSkippedExpectations.Value())
	writeCounter("k8s_lab_workqueue_adds_total", "Total keys added to the controller workqueue.", m.WorkqueueAdds.Value())
	writeCounter("k8s_lab_workqueue_requeues_total", "Total rate-limited requeues issued by the controller.", m.WorkqueueRequeues.Value())
	writeGauge("k8s_lab_workqueue_depth", "Current pending keys waiting in the controller workqueue.", m.WorkqueueDepth.Value())
	writeCounter("k8s_lab_pods_created_total", "Total Pods created by the ReplicaSet controller.", m.PodsCreated.Value())
	writeCounter("k8s_lab_pods_deleted_total", "Total Pods deleted by the ReplicaSet controller.", m.PodsDeleted.Value())

	bounds, counts := m.ReconcileDuration.Buckets()
	totalCount := m.ReconcileDuration.Count()
	totalSum := m.ReconcileDuration.Sum()
	b.WriteString("# HELP k8s_lab_reconcile_duration_seconds Reconcile duration in seconds.\n")
	b.WriteString("# TYPE k8s_lab_reconcile_duration_seconds histogram\n")
	for i, bound := range bounds {
		fmt.Fprintf(&b, "k8s_lab_reconcile_duration_seconds_bucket{le=\"%g\"} %d\n", bound, counts[i])
	}
	fmt.Fprintf(&b, "k8s_lab_reconcile_duration_seconds_bucket{le=\"+Inf\"} %d\n", totalCount)
	fmt.Fprintf(&b, "k8s_lab_reconcile_duration_seconds_sum %.9f\n", totalSum)
	fmt.Fprintf(&b, "k8s_lab_reconcile_duration_seconds_count %d\n", totalCount)

	_, err := io.WriteString(w, b.String())
	return err
}

// Handler returns an http.Handler serving /metrics (Prometheus text),
// /debug/vars (expvar), and /debug/pprof/ (standard Go profiler).
func (m *ControlPlaneMetrics) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/metrics", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		_ = m.WritePrometheus(w)
	})
	mux.Handle("/debug/vars", expvar.Handler())
	mux.HandleFunc("/debug/pprof/", pprof.Index)
	mux.HandleFunc("/debug/pprof/cmdline", pprof.Cmdline)
	mux.HandleFunc("/debug/pprof/profile", pprof.Profile)
	mux.HandleFunc("/debug/pprof/symbol", pprof.Symbol)
	mux.HandleFunc("/debug/pprof/trace", pprof.Trace)
	return mux
}

// ---------------------------------------------------------------------------
// bench-report-v1.1 JSON contract emitter (zero external deps)
// ---------------------------------------------------------------------------

// BenchRun captures provenance metadata for bench-report-v1.1.
type BenchRun struct {
	RunID     string   `json:"run_id,omitempty"`
	GitBranch string   `json:"git_branch,omitempty"`
	GitDirty  *bool    `json:"git_dirty,omitempty"`
	Command   string   `json:"command,omitempty"`
	Tags      []string `json:"tags,omitempty"`
	DurationS float64  `json:"duration_s,omitempty"`
	Status    string   `json:"status,omitempty"`
}

// MetricSpec declares comparison semantics for one metric key.
type MetricSpec struct {
	Unit      string  `json:"unit,omitempty"`
	Direction string  `json:"direction"`
	WarnPct   float64 `json:"warn_pct,omitempty"`
	FailPct   float64 `json:"fail_pct,omitempty"`
	Kind      string  `json:"kind,omitempty"`
}

// BenchRow is one benchmark case/variant row inside a section.
type BenchRow struct {
	Label   string         `json:"label"`
	Metrics map[string]any `json:"metrics"`
}

// BenchSection groups related benchmark rows.
type BenchSection struct {
	Heading string     `json:"heading"`
	Rows    []BenchRow `json:"rows"`
}

// BenchReport conforms to docs/contracts/bench-report-v1.schema.json (v1.1).
type BenchReport struct {
	SchemaVersion string                `json:"schema_version"`
	Lab           string                `json:"lab"`
	Title         string                `json:"title"`
	Seed          int                   `json:"seed"`
	Env           map[string]any        `json:"env"`
	Summary       map[string]any        `json:"summary"`
	Sections      []BenchSection        `json:"sections"`
	GeneratedAt   string                `json:"generated_at,omitempty"`
	Suite         string                `json:"suite,omitempty"`
	Notes         []string              `json:"notes,omitempty"`
	Run           *BenchRun             `json:"run,omitempty"`
	MetricSpecs   map[string]MetricSpec `json:"metric_specs,omitempty"`
}

// HostEnvInfo collects hardware/runtime provenance without leaking hostnames.
func HostEnvInfo(gitSHA string) map[string]any {
	if gitSHA == "" {
		gitSHA = "unknown"
	}
	cpuModel := detectCPUModel()
	osDesc := fmt.Sprintf("%s-%s", runtime.GOOS, runtime.GOARCH)
	cpus := runtime.NumCPU()
	fpSrc := fmt.Sprintf("%s|%s|%d|%s", runtime.GOOS, runtime.GOARCH, cpus, cpuModel)
	fpHash := sha256.Sum256([]byte(fpSrc))
	return map[string]any{
		"os":                osDesc,
		"cpu":               cpuModel,
		"git_sha":           gitSHA,
		"arch":              runtime.GOARCH,
		"cpu_cores_logical": cpus,
		"runtime":           runtime.Version(),
		"host_fingerprint":  hex.EncodeToString(fpHash[:6]),
	}
}

func detectCPUModel() string {
	f, err := os.Open("/proc/cpuinfo")
	if err == nil {
		defer func() { _ = f.Close() }()
		sc := bufio.NewScanner(f)
		for sc.Scan() {
			line := sc.Text()
			if strings.HasPrefix(line, "model name") {
				if _, val, ok := strings.Cut(line, ":"); ok {
					trimmed := strings.TrimSpace(val)
					if trimmed != "" {
						return trimmed
					}
				}
			}
		}
	}
	return fmt.Sprintf("%s/%s (%d cores)", runtime.GOOS, runtime.GOARCH, runtime.NumCPU())
}

// WriteBenchReportV1 validates minimal contract invariants and writes report
// atomically via a same-directory temporary file + fsync + rename.
func WriteBenchReportV1(path string, report BenchReport) error {
	if report.SchemaVersion == "" {
		report.SchemaVersion = "1.1"
	}
	if report.SchemaVersion != "1.0" && report.SchemaVersion != "1.1" {
		return fmt.Errorf("metrics: unsupported schema_version %q", report.SchemaVersion)
	}
	if report.Lab == "" || report.Title == "" {
		return errors.New("metrics: lab and title must be non-empty")
	}
	if len(report.Sections) == 0 {
		return errors.New("metrics: sections must be non-empty")
	}
	if report.GeneratedAt == "" {
		report.GeneratedAt = time.Now().UTC().Format(time.RFC3339)
	}

	payload, err := json.MarshalIndent(report, "", "  ")
	if err != nil {
		return fmt.Errorf("metrics: marshal bench report: %w", err)
	}
	payload = append(payload, '\n')

	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o750); err != nil {
		return fmt.Errorf("metrics: mkdir %s: %w", dir, err)
	}
	tmp, err := os.CreateTemp(dir, ".bench-report-*.tmp")
	if err != nil {
		return fmt.Errorf("metrics: create temp file: %w", err)
	}
	tmpName := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpName)
		}
	}()

	if _, err := tmp.Write(payload); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("metrics: write temp file: %w", err)
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("metrics: fsync temp file: %w", err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("metrics: close temp file: %w", err)
	}
	if err := os.Rename(tmpName, path); err != nil {
		return fmt.Errorf("metrics: rename temp file: %w", err)
	}
	cleanup = false
	return nil
}
