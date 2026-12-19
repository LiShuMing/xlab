package metrics

import (
	"bytes"
	"encoding/json"
	"math"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestCounterAndGauge(t *testing.T) {
	var c Counter
	c.Inc()
	c.Add(4)
	if got := c.Value(); got != 5 {
		t.Fatalf("Counter = %d, want 5", got)
	}

	var g Gauge
	g.Set(10)
	g.Inc()
	g.Dec()
	g.Dec()
	if got := g.Value(); got != 9 {
		t.Fatalf("Gauge = %d, want 9", got)
	}
}

func TestHistogramBucketsAndQuantiles(t *testing.T) {
	h := NewHistogram([]float64{0.01, 0.001, 0.1}) // intentionally unsorted
	if h.Quantile(0.5) != 0 {
		t.Fatalf("empty histogram Quantile = %v, want 0", h.Quantile(0.5))
	}

	h.ObserveDuration(500 * time.Microsecond) // <= 0.001
	h.ObserveDuration(5 * time.Millisecond)   // <= 0.01
	h.ObserveDuration(50 * time.Millisecond)  // <= 0.1
	h.ObserveDuration(200 * time.Millisecond) // > 0.1
	h.Observe(-1)                             // clamps to 0
	h.Observe(math.NaN())                     // clamps to 0

	if h.Count() != 6 {
		t.Fatalf("Count = %d, want 6", h.Count())
	}
	if h.Max() < 0.199 || h.Max() > 0.201 {
		t.Fatalf("Max = %v, want ~0.2", h.Max())
	}
	if h.Sum() < 0.25 {
		t.Fatalf("Sum = %v, want >= 0.25", h.Sum())
	}
	if q := h.Quantile(0.0); q != 0 {
		t.Fatalf("P0 = %v, want 0", q)
	}
	if q := h.Quantile(1.0); q < 0.199 {
		t.Fatalf("P100 = %v, want ~0.2", q)
	}
	if q := h.Quantile(0.5); q < 0.0004 || q > 0.006 {
		t.Fatalf("P50 = %v, out of expected range", q)
	}

	bounds, counts := h.Buckets()
	if len(bounds) != 3 || bounds[0] != 0.001 || bounds[1] != 0.01 || bounds[2] != 0.1 {
		t.Fatalf("sorted bounds = %v, want [0.001 0.01 0.1]", bounds)
	}
	// Cumulative: <=0.001 has 3 (0, 0, 0.0005), <=0.01 has 4, <=0.1 has 5
	if counts[0] != 3 || counts[1] != 4 || counts[2] != 5 {
		t.Fatalf("cumulative counts = %v, want [3 4 5]", counts)
	}

	// Ring wrap check: capRing overflow stays safe.
	small := &Histogram{bounds: []float64{1.0}, counts: []uint64{0}, capRing: 3}
	for i := range 10 {
		small.Observe(float64(i) * 0.1)
	}
	if small.Count() != 10 {
		t.Fatalf("small Count = %d, want 10", small.Count())
	}
	if small.Quantile(1.0) < 0.89 {
		t.Fatalf("small P100 after ring wrap = %v, want 0.9", small.Quantile(1.0))
	}
}

func TestPrometheusExpositionAndHandler(t *testing.T) {
	m := NewControlPlaneMetrics()
	m.ReconcileTotal.Add(7)
	m.ReconcileErrors.Inc()
	m.ReconcileConflicts.Inc()
	m.ReconcileSkippedExpectations.Add(2)
	m.WorkqueueAdds.Add(12)
	m.WorkqueueRequeues.Inc()
	m.WorkqueueDepth.Set(3)
	m.PodsCreated.Add(5)
	m.PodsDeleted.Add(1)
	m.ReconcileDuration.ObserveDuration(2 * time.Millisecond)

	var buf bytes.Buffer
	if err := m.WritePrometheus(&buf); err != nil {
		t.Fatalf("WritePrometheus: %v", err)
	}
	text := buf.String()
	for _, want := range []string{
		"k8s_lab_reconcile_total 7",
		"k8s_lab_reconcile_errors_total 1",
		"k8s_lab_reconcile_conflicts_total 1",
		"k8s_lab_reconcile_skipped_expectations_total 2",
		"k8s_lab_workqueue_depth 3",
		"k8s_lab_pods_created_total 5",
		"k8s_lab_reconcile_duration_seconds_bucket{le=\"+Inf\"} 1",
		"k8s_lab_reconcile_duration_seconds_count 1",
	} {
		if !strings.Contains(text, want) {
			t.Errorf("Prometheus output missing %q\n%s", want, text)
		}
	}

	// Verify HTTP handler serves /metrics and /debug/vars.
	h := m.Handler()
	req := httptest.NewRequest(http.MethodGet, "/metrics", nil)
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), "k8s_lab_reconcile_total 7") {
		t.Fatalf("/metrics response: code=%d body=%q", rec.Code, rec.Body.String())
	}

	req2 := httptest.NewRequest(http.MethodGet, "/debug/vars", nil)
	rec2 := httptest.NewRecorder()
	h.ServeHTTP(rec2, req2)
	if rec2.Code != http.StatusOK || !strings.Contains(rec2.Body.String(), "memstats") {
		t.Fatalf("/debug/vars response: code=%d", rec2.Code)
	}
}

func TestWriteBenchReportV1(t *testing.T) {
	dir := t.TempDir()
	outPath := filepath.Join(dir, "nested", "bench-report.json")
	report := BenchReport{
		Lab:     "k8s-lab",
		Title:   "k8s-lab control-plane benchmark",
		Seed:    42,
		Env:     HostEnvInfo("deadbeef"),
		Summary: map[string]any{"pods_converged": 20},
		Sections: []BenchSection{
			{
				Heading: "ReplicaSet Convergence",
				Rows: []BenchRow{
					{Label: "scale_20", Metrics: map[string]any{"converge_ms": 12.5}},
				},
			},
		},
		MetricSpecs: map[string]MetricSpec{
			"converge_ms": {Unit: "ms", Direction: "lower_is_better", Kind: "latency"},
		},
	}
	if err := WriteBenchReportV1(outPath, report); err != nil {
		t.Fatalf("WriteBenchReportV1: %v", err)
	}

	raw, err := os.ReadFile(filepath.Clean(outPath)) //nolint:gosec // test reads temp file under t.TempDir()
	if err != nil {
		t.Fatalf("ReadFile: %v", err)
	}
	var decoded map[string]any
	if err := json.Unmarshal(raw, &decoded); err != nil {
		t.Fatalf("Unmarshal: %v", err)
	}
	if decoded["schema_version"] != "1.1" {
		t.Errorf("schema_version = %v, want 1.1", decoded["schema_version"])
	}
	if decoded["generated_at"] == "" {
		t.Error("generated_at should default to RFC3339 timestamp")
	}

	// Validation error paths.
	if err := WriteBenchReportV1(outPath, BenchReport{SchemaVersion: "2.0", Lab: "x", Title: "t", Sections: report.Sections}); err == nil {
		t.Error("expected error for unsupported schema_version")
	}
	if err := WriteBenchReportV1(outPath, BenchReport{Lab: "", Title: "t", Sections: report.Sections}); err == nil {
		t.Error("expected error for empty lab")
	}
	if err := WriteBenchReportV1(outPath, BenchReport{Lab: "x", Title: "t"}); err == nil {
		t.Error("expected error for empty sections")
	}
}
