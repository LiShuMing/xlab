package walkv

import (
	"errors"
	"slices"
	"strings"
	"testing"
)

func TestGoldenWireFormatAndMVCCReplay(t *testing.T) {
	s := New()
	s1, err := s.Put("user:1", "alice")
	if err != nil || s1 != 1 {
		t.Fatalf("Put user:1 failed: seq=%d err=%v", s1, err)
	}
	s2, _ := s.Put("user:2", "bob")
	s3, _ := s.Put("user:1", "alice-v2")
	s4, _ := s.Delete("user:2")
	if s2 != 2 || s3 != 3 || s4 != 4 {
		t.Fatalf("unexpected seqs: %d %d %d", s2, s3, s4)
	}

	wantWAL := strings.Join([]string{
		"PUT 1 user:1 alice #73e7c4c1",
		"PUT 2 user:2 bob #768d7ee8",
		"PUT 3 user:1 alice-v2 #1bf9e24e",
		"DEL 4 user:2 #c38a8355",
	}, "\n") + "\n"
	if got := s.EncodeWAL(); got != wantWAL {
		t.Fatalf("WAL mismatch:\ngot:\n%s\nwant:\n%s", got, wantWAL)
	}

	// Replay from canonical wire format and verify MVCC time-travel reads.
	replayed, err := Replay(wantWAL)
	if err != nil {
		t.Fatalf("Replay failed: %v", err)
	}
	if v, ok := replayed.GetAt("user:1", 1); !ok || v != "alice" {
		t.Fatalf("GetAt(user:1, 1) = (%q, %v), want (alice, true)", v, ok)
	}
	if v, ok := replayed.GetAt("user:2", 2); !ok || v != "bob" {
		t.Fatalf("GetAt(user:2, 2) = (%q, %v), want (bob, true)", v, ok)
	}
	if _, ok := replayed.Get("user:2"); ok {
		t.Fatal("user:2 should be deleted at latest seq")
	}
	if v, ok := replayed.Get("user:1"); !ok || v != "alice-v2" {
		t.Fatalf("Get(user:1) = (%q, %v), want (alice-v2, true)", v, ok)
	}
}

func TestPrefixScanAndCompactionPreservesLiveState(t *testing.T) {
	s := New()
	_, _ = s.Put("cfg:timeout", "30s")
	_, _ = s.Put("user:2", "bob")
	_, _ = s.Put("user:1", "alice")
	_, _ = s.Put("user:1", "alice-v2")
	_, _ = s.Delete("user:2")
	_, _ = s.Put("user:3", "carol")

	var beforeKeys []string
	for k := range s.ScanPrefix("user:") {
		beforeKeys = append(beforeKeys, k)
	}
	if !slices.Equal(beforeKeys, []string{"user:1", "user:3"}) {
		t.Fatalf("ScanPrefix = %v, want [user:1 user:3]", beforeKeys)
	}

	report := s.Compact()
	if report.BeforeRecords != 6 || report.AfterRecords != 3 {
		t.Fatalf("unexpected compact report: %+v", report)
	}

	// Compacted WAL replays cleanly with identical live state.
	replayed, err := Replay(s.EncodeWAL())
	if err != nil {
		t.Fatalf("Replay after compact failed: %v", err)
	}
	if v, ok := replayed.Get("user:1"); !ok || v != "alice-v2" {
		t.Fatalf("user:1 lost after compact: (%q, %v)", v, ok)
	}
	if _, ok := replayed.Get("user:2"); ok {
		t.Fatal("deleted user:2 resurrected after compact")
	}
}

func TestReplayRejectsCorruptedChecksumAndBadSequence(t *testing.T) {
	tampered := "PUT 1 user:1 mallory #73e7c4c1\n"
	_, err := Replay(tampered)
	var we *WalError
	if !errors.As(err, &we) || we.Kind != ErrChecksum || we.Line != 1 {
		t.Fatalf("expected ErrChecksum on line 1, got %v", err)
	}

	reordered := "PUT 2 user:2 bob #768d7ee8\nPUT 1 user:1 alice #73e7c4c1\n"
	_, err = Replay(reordered)
	if !errors.As(err, &we) || we.Kind != ErrNonMonotonicSeq || we.Line != 2 {
		t.Fatalf("expected ErrNonMonotonicSeq on line 2, got %v", err)
	}
}
