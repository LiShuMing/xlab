// Package iterators demonstrates Go 1.23+ range-over-func (`iter.Seq` / `iter.Seq2`),
// `slices`/`maps` composition, and `unique.Handle` canonical value interning.
package iterators

import (
	"iter"
	"slices"
	"unique"
)

// Range returns a lazy iterator yielding integers in [start, end).
func Range(start, end int) iter.Seq[int] {
	return func(yield func(int) bool) {
		for i := start; i < end; i++ {
			if !yield(i) {
				return
			}
		}
	}
}

// FilterSeq lazily yields elements from seq satisfying pred, honoring early break.
func FilterSeq[T any](seq iter.Seq[T], pred func(T) bool) iter.Seq[T] {
	return func(yield func(T) bool) {
		for v := range seq {
			if pred(v) && !yield(v) {
				return
			}
		}
	}
}

// Take yields at most n items from seq and immediately stops upstream iteration.
func Take[T any](seq iter.Seq[T], n int) iter.Seq[T] {
	return func(yield func(T) bool) {
		if n <= 0 {
			return
		}
		count := 0
		for v := range seq {
			if !yield(v) {
				return
			}
			count++
			if count >= n {
				return
			}
		}
	}
}

// Enumerate wraps an iter.Seq[T] into an indexed iter.Seq2[int, T].
func Enumerate[T any](seq iter.Seq[T]) iter.Seq2[int, T] {
	return func(yield func(int, T) bool) {
		idx := 0
		for v := range seq {
			if !yield(idx, v) {
				return
			}
			idx++
		}
	}
}

// CanonicalKey demonstrates Go's `unique.Handle` for O(1) comparable interning
// of repeated strings (useful for metric labels, column names, or AST symbols).
type CanonicalKey struct {
	handle unique.Handle[string]
}

// Intern returns a canonical handle for s; equal strings share one backing value.
func Intern(s string) CanonicalKey {
	return CanonicalKey{handle: unique.Make(s)}
}

// String returns the underlying string value.
func (k CanonicalKey) String() string {
	return k.handle.Value()
}

// CollectChunks groups seq into slices of at most size elements using slices.Chunk.
func CollectChunks[T any](in []T, size int) [][]T {
	var out [][]T
	for chunk := range slices.Chunk(in, size) {
		out = append(out, slices.Clone(chunk))
	}
	return out
}
