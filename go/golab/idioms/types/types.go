// Package types demonstrates modern Go generics, explicit functional-option
// boundary resolution, and the typed-nil interface trap.
package types

import (
	"errors"
	"fmt"
	"slices"
)

// Set is a minimal generic set backed by a Go map with zero-sized values.
type Set[T comparable] struct {
	items map[T]struct{}
}

// NewSet constructs a Set initialized with the provided elements.
func NewSet[T comparable](elems ...T) *Set[T] {
	s := &Set[T]{items: make(map[T]struct{}, len(elems))}
	for _, e := range elems {
		s.Add(e)
	}
	return s
}

// Add inserts an element into the set.
func (s *Set[T]) Add(v T) {
	if s.items == nil {
		s.items = make(map[T]struct{})
	}
	s.items[v] = struct{}{}
}

// Has reports whether v is present in the set.
func (s *Set[T]) Has(v T) bool {
	_, ok := s.items[v]
	return ok
}

// Len returns the number of distinct elements in the set.
func (s *Set[T]) Len() int {
	return len(s.items)
}

// MapSlice applies fn to every element of in and returns a new slice.
func MapSlice[T, U any](in []T, fn func(T) U) []U {
	out := make([]U, len(in))
	for i, v := range in {
		out[i] = fn(v)
	}
	return out
}

// SortedUnique returns a deduplicated ascending copy of in without mutating in.
func SortedUnique[T interface{ ~int | ~int64 | ~string }](in []T) []T {
	out := slices.Clone(in)
	slices.Sort(out)
	return slices.Compact(out)
}

// Config is an immutable resolved boundary specification.
type Config struct {
	MaxWorkers int
	QueueSize  int
	Prefix     string
}

// Option mutates a draft Config during ResolveConfig.
type Option func(*Config) error

// WithMaxWorkers configures worker parallelism; must be positive.
func WithMaxWorkers(n int) Option {
	return func(c *Config) error {
		if n <= 0 {
			return fmt.Errorf("max workers must be > 0, got %d", n)
		}
		c.MaxWorkers = n
		return nil
	}
}

// WithQueueSize configures queue capacity; must be non-negative.
func WithQueueSize(n int) Option {
	return func(c *Config) error {
		if n < 0 {
			return fmt.Errorf("queue size must be >= 0, got %d", n)
		}
		c.QueueSize = n
		return nil
	}
}

// WithPrefix sets an optional log/metric prefix.
func WithPrefix(prefix string) Option {
	return func(c *Config) error {
		c.Prefix = prefix
		return nil
	}
}

// ResolveConfig resolves explicit defaults at the boundary and fails loud on
// invalid options rather than falling back silently.
func ResolveConfig(opts ...Option) (Config, error) {
	cfg := Config{
		MaxWorkers: 4,
		QueueSize:  64,
		Prefix:     "golab",
	}
	for _, opt := range opts {
		if opt == nil {
			return Config{}, errors.New("nil option is not allowed")
		}
		if err := opt(&cfg); err != nil {
			return Config{}, err
		}
	}
	return cfg, nil
}

// CustomError is a pointer-receiver error used to illustrate the typed-nil trap.
type CustomError struct {
	Code int
	Msg  string
}

// Error implements the built-in error interface.
func (e *CustomError) Error() string {
	if e == nil {
		return "<nil CustomError>"
	}
	return fmt.Sprintf("code=%d: %s", e.Code, e.Msg)
}

// ReturnTypedNilBug demonstrates the classic Go pitfall: returning a typed nil
// pointer as an interface yields a non-nil interface value (type=*CustomError, data=nil).
func ReturnTypedNilBug(fail bool) error {
	var err *CustomError
	if fail {
		err = &CustomError{Code: 500, Msg: "boom"}
	}
	return err
}

// ReturnExplicitNil demonstrates the safe pattern: return untyped nil explicitly.
func ReturnExplicitNil(fail bool) error {
	if fail {
		return &CustomError{Code: 500, Msg: "boom"}
	}
	return nil
}
