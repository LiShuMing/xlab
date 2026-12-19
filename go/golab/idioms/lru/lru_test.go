package lru

import (
	"testing"
	"time"
)

func TestLRUEvictionAndPromotion(t *testing.T) {
	now := time.Unix(1000, 0)
	cache, err := New[string, int](2, func() time.Time { return now })
	if err != nil {
		t.Fatalf("New failed: %v", err)
	}

	if err := cache.Put("a", 1, 0); err != nil {
		t.Fatal(err)
	}
	if err := cache.Put("b", 2, 0); err != nil {
		t.Fatal(err)
	}
	// Promote "a" so "b" becomes LRU.
	if v, ok := cache.Get("a"); !ok || v != 1 {
		t.Fatalf("Get(a) = (%d, %v), want (1, true)", v, ok)
	}
	if err := cache.Put("c", 3, 0); err != nil {
		t.Fatal(err)
	}

	if _, ok := cache.Get("b"); ok {
		t.Fatal("expected b to be evicted")
	}
	if v, ok := cache.Get("a"); !ok || v != 1 {
		t.Fatalf("expected a=1, got (%d, %v)", v, ok)
	}
	if v, ok := cache.Get("c"); !ok || v != 3 {
		t.Fatalf("expected c=3, got (%d, %v)", v, ok)
	}
	st := cache.Stats()
	if st.Evictions != 1 || st.Hits != 3 || st.Misses != 1 {
		t.Fatalf("unexpected stats: %+v", st)
	}
}

func TestLRUTTLExpirationPrefersPurgeBeforeEviction(t *testing.T) {
	now := time.Unix(2000, 0)
	cache, err := New[string, string](2, func() time.Time { return now })
	if err != nil {
		t.Fatal(err)
	}

	if err := cache.Put("short", "v1", 5*time.Second); err != nil {
		t.Fatal(err)
	}
	if err := cache.Put("long", "v2", 60*time.Second); err != nil {
		t.Fatal(err)
	}

	now = now.Add(5 * time.Second)
	// Inserting "fresh" purges expired "short" instead of evicting "long".
	if err := cache.Put("fresh", "v3", 0); err != nil {
		t.Fatal(err)
	}
	if _, ok := cache.Get("short"); ok {
		t.Fatal("short should have expired")
	}
	if v, ok := cache.Get("long"); !ok || v != "v2" {
		t.Fatalf("long should survive, got (%q, %v)", v, ok)
	}
	st := cache.Stats()
	if st.Expirations != 1 || st.Evictions != 0 {
		t.Fatalf("unexpected stats: %+v", st)
	}
}

func TestLRUValidationErrors(t *testing.T) {
	if _, err := New[string, int](0, nil); err == nil {
		t.Fatal("expected error for zero capacity")
	}
	cache, err := New[string, int](1, nil)
	if err != nil {
		t.Fatal(err)
	}
	if err := cache.Put("k", 1, -time.Second); err == nil {
		t.Fatal("expected error for negative TTL")
	}
}
