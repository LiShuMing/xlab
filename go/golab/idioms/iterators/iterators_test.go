package iterators

import (
	"slices"
	"strings"
	"testing"
)

func TestLazySeqStopsOnEarlyBreak(t *testing.T) {
	produced := 0
	counting := func(yield func(int) bool) {
		for i := 0; i < 1000; i++ {
			produced++
			if !yield(i) {
				return
			}
		}
	}

	evens := FilterSeq(counting, func(v int) bool { return v%2 == 0 })
	got := slices.Collect(Take(evens, 4))

	if !slices.Equal(got, []int{0, 2, 4, 6}) {
		t.Fatalf("got %v, want [0 2 4 6]", got)
	}
	// Element 6 is the 7th item (0..6), proving Take terminated upstream early.
	if produced != 7 {
		t.Fatalf("upstream produced %d items, want 7", produced)
	}
}

func TestEnumerateAndChunks(t *testing.T) {
	var indices []int
	var values []int
	for idx, v := range Enumerate(Range(10, 13)) {
		indices = append(indices, idx)
		values = append(values, v)
	}
	if !slices.Equal(indices, []int{0, 1, 2}) || !slices.Equal(values, []int{10, 11, 12}) {
		t.Fatalf("unexpected enumerate output: idx=%v val=%v", indices, values)
	}

	chunks := CollectChunks([]int{1, 2, 3, 4, 5}, 2)
	if len(chunks) != 3 || !slices.Equal(chunks[2], []int{5}) {
		t.Fatalf("unexpected chunks: %v", chunks)
	}
}

func TestUniqueInterning(t *testing.T) {
	a := Intern("metric_latency")
	// Force a fresh backing allocation to verify canonical handle equality.
	b := Intern(strings.Clone("metric_" + "latency"))
	c := Intern("metric_errors")

	if a != b {
		t.Fatalf("expected equal canonical keys for %q", a.String())
	}
	if a == c {
		t.Fatalf("expected distinct canonical keys for %q vs %q", a.String(), c.String())
	}
}

func BenchmarkFilterTake(b *testing.B) {
	for b.Loop() {
		seq := Take(FilterSeq(Range(0, 1000), func(v int) bool { return v%3 == 0 }), 50)
		sum := 0
		for v := range seq {
			sum += v
		}
		if sum == 0 {
			b.Fatal("unexpected zero sum")
		}
	}
}
