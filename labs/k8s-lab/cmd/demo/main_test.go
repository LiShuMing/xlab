package main

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestRunBenchWritesValidReport(t *testing.T) {
	out := filepath.Join(t.TempDir(), "bench-report.json")
	if err := runBench(context.Background(), out); err != nil {
		t.Fatalf("runBench: %v", err)
	}
	raw, err := os.ReadFile(filepath.Clean(out)) //nolint:gosec // test reads temp file under t.TempDir()
	if err != nil {
		t.Fatalf("ReadFile: %v", err)
	}
	var doc map[string]any
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatalf("Unmarshal: %v", err)
	}
	if doc["schema_version"] != "1.1" || doc["lab"] != "k8s-lab" {
		t.Fatalf("unexpected header: schema=%v lab=%v", doc["schema_version"], doc["lab"])
	}
	sections, ok := doc["sections"].([]any)
	if !ok || len(sections) != 3 {
		t.Fatalf("expected 3 benchmark sections, got %T len=%d", doc["sections"], len(sections))
	}
}
