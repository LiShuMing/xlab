package types

import (
	"errors"
	"slices"
	"testing"
)

func TestSetAndSliceHelpers(t *testing.T) {
	s := NewSet("go", "rust", "go")
	if s.Len() != 2 || !s.Has("go") || s.Has("java") {
		t.Fatalf("unexpected set state: len=%d", s.Len())
	}

	doubled := MapSlice([]int{1, 2, 3}, func(v int) int { return v * 2 })
	if !slices.Equal(doubled, []int{2, 4, 6}) {
		t.Fatalf("MapSlice = %v, want [2 4 6]", doubled)
	}

	orig := []int{5, 1, 3, 1, 5}
	got := SortedUnique(orig)
	if !slices.Equal(got, []int{1, 3, 5}) {
		t.Fatalf("SortedUnique = %v, want [1 3 5]", got)
	}
	if orig[0] != 5 {
		t.Fatalf("SortedUnique mutated input slice: %v", orig)
	}
}

func TestResolveConfig(t *testing.T) {
	tests := []struct {
		name    string
		opts    []Option
		want    Config
		wantErr bool
	}{
		{
			name: "defaults",
			want: Config{MaxWorkers: 4, QueueSize: 64, Prefix: "golab"},
		},
		{
			name: "custom",
			opts: []Option{WithMaxWorkers(8), WithQueueSize(128), WithPrefix("bench")},
			want: Config{MaxWorkers: 8, QueueSize: 128, Prefix: "bench"},
		},
		{
			name:    "invalid workers",
			opts:    []Option{WithMaxWorkers(0)},
			wantErr: true,
		},
		{
			name:    "invalid queue",
			opts:    []Option{WithQueueSize(-1)},
			wantErr: true,
		},
		{
			name:    "nil option rejected",
			opts:    []Option{nil},
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := ResolveConfig(tc.opts...)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("expected error, got nil (cfg=%+v)", got)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got != tc.want {
				t.Fatalf("got %+v, want %+v", got, tc.want)
			}
		})
	}
}

func TestTypedNilPitfall(t *testing.T) {
	// Typed nil returned as error is NOT == nil!
	bugErr := ReturnTypedNilBug(false)
	if bugErr == nil {
		t.Fatal("expected typed-nil interface trap to be non-nil")
	}

	// Explicit nil fixes the interface comparison.
	if err := ReturnExplicitNil(false); err != nil {
		t.Fatalf("expected nil, got %v", err)
	}

	var custom *CustomError
	if err := ReturnExplicitNil(true); !errors.As(err, &custom) || custom.Code != 500 {
		t.Fatalf("expected *CustomError with code 500, got %v", err)
	}
}
