// Package walkv implements the unified zero-dependency Mini-WAL MVCC Key-Value Store
// assignment in idiomatic Go 1.26 (`hash/fnv`, `iter.Seq2`, `errors.As`, `slices`,
// `bufio.Scanner`, and binary-searched MVCC version chains).
package walkv

import (
	"bufio"
	"errors"
	"fmt"
	"hash/fnv"
	"iter"
	"slices"
	"sort"
	"strconv"
	"strings"
)

// ErrorKind categorizes WAL validation and replay errors.
type ErrorKind string

const (
	ErrInvalidKey      ErrorKind = "invalid_key"
	ErrInvalidValue    ErrorKind = "invalid_value"
	ErrMalformedLine   ErrorKind = "malformed_line"
	ErrChecksum        ErrorKind = "checksum_mismatch"
	ErrNonMonotonicSeq ErrorKind = "non_monotonic_seq"
)

// WalError carries structured line-level context for WAL validation and replay failures.
type WalError struct {
	Line   int
	Kind   ErrorKind
	Detail string
}

// Error implements the built-in error interface.
func (e *WalError) Error() string {
	if e.Line > 0 {
		return fmt.Sprintf("wal line %d (%s): %s", e.Line, e.Kind, e.Detail)
	}
	return fmt.Sprintf("wal (%s): %s", e.Kind, e.Detail)
}

// OpKind distinguishes PUT and DEL WAL operations.
type OpKind string

const (
	OpPut OpKind = "PUT"
	OpDel OpKind = "DEL"
)

// Record is one immutable WAL log entry.
type Record struct {
	Seq   uint64
	Op    OpKind
	Key   string
	Value string
}

// CompactReport summarizes a WAL compaction pass.
type CompactReport struct {
	BeforeRecords int
	AfterRecords  int
}

type version struct {
	seq   uint64
	value string
	alive bool
}

// Store is an append-only WAL-backed MVCC key-value engine.
type Store struct {
	seq     uint64
	wal     []Record
	history map[string][]version
}

// New returns an empty Store.
func New() *Store {
	return &Store{history: make(map[string][]version)}
}

// FNV1a32 computes the canonical 8-hex-digit 32-bit FNV-1a checksum over payload's UTF-8 bytes.
func FNV1a32(payload string) string {
	h := fnv.New32a()
	_, _ = h.Write([]byte(payload))
	return fmt.Sprintf("%08x", h.Sum32())
}

func validateKey(key string) error {
	if key == "" || strings.ContainsAny(key, " \t\r\n#") {
		return &WalError{Kind: ErrInvalidKey, Detail: fmt.Sprintf("invalid key %q", key)}
	}
	return nil
}

func validateValue(value string) error {
	if strings.ContainsAny(value, "\r\n#") {
		return &WalError{Kind: ErrInvalidValue, Detail: "value must not contain newline or '#'"}
	}
	return nil
}

func (r Record) encode() string {
	var payload string
	if r.Op == OpPut {
		payload = fmt.Sprintf("PUT %d %s %s", r.Seq, r.Key, r.Value)
	} else {
		payload = fmt.Sprintf("DEL %d %s", r.Seq, r.Key)
	}
	return payload + " #" + FNV1a32(payload)
}

// Put appends a PUT record for key=value and returns the assigned sequence number.
func (s *Store) Put(key, value string) (uint64, error) {
	if err := validateKey(key); err != nil {
		return 0, err
	}
	if err := validateValue(value); err != nil {
		return 0, err
	}
	s.seq++
	rec := Record{Seq: s.seq, Op: OpPut, Key: key, Value: value}
	s.wal = append(s.wal, rec)
	s.history[key] = append(s.history[key], version{seq: s.seq, value: value, alive: true})
	return s.seq, nil
}

// Delete appends a DEL tombstone for key and returns the assigned sequence number.
func (s *Store) Delete(key string) (uint64, error) {
	if err := validateKey(key); err != nil {
		return 0, err
	}
	s.seq++
	rec := Record{Seq: s.seq, Op: OpDel, Key: key}
	s.wal = append(s.wal, rec)
	s.history[key] = append(s.history[key], version{seq: s.seq, alive: false})
	return s.seq, nil
}

// Seq returns the latest committed sequence number (0 for an empty store).
func (s *Store) Seq() uint64 {
	return s.seq
}

// Get returns the latest live value for key.
func (s *Store) Get(key string) (string, bool) {
	return s.GetAt(key, s.seq)
}

// GetAt performs an MVCC snapshot read at snapshotSeq (O(log V) binary search).
func (s *Store) GetAt(key string, snapshotSeq uint64) (string, bool) {
	vers := s.history[key]
	if len(vers) == 0 {
		return "", false
	}
	// Find first index with ver.seq > snapshotSeq; previous index is latest <= snapshotSeq.
	idx := sort.Search(len(vers), func(i int) bool { return vers[i].seq > snapshotSeq })
	if idx == 0 {
		return "", false
	}
	v := vers[idx-1]
	if !v.alive {
		return "", false
	}
	return v.value, true
}

// ScanPrefix yields all currently live (key, value) pairs matching prefix in sorted key order.
func (s *Store) ScanPrefix(prefix string) iter.Seq2[string, string] {
	return func(yield func(string, string) bool) {
		var keys []string
		for k := range s.history {
			if strings.HasPrefix(k, prefix) {
				if _, ok := s.Get(k); ok {
					keys = append(keys, k)
				}
			}
		}
		slices.Sort(keys)
		for _, k := range keys {
			val, ok := s.Get(k)
			if ok && !yield(k, val) {
				return
			}
		}
	}
}

// EncodeWAL serializes all WAL records into the canonical line-delimited wire format.
func (s *Store) EncodeWAL() string {
	var b strings.Builder
	for _, rec := range s.wal {
		b.WriteString(rec.encode())
		b.WriteByte('\n')
	}
	return b.String()
}

// Compact rewrites the WAL to contain only currently live keys in sorted order,
// reclaiming overwritten versions and tombstones while preserving live state.
func (s *Store) Compact() CompactReport {
	before := len(s.wal)
	fresh := New()
	for k, v := range s.ScanPrefix("") {
		_, _ = fresh.Put(k, v)
	}
	s.seq = fresh.seq
	s.wal = fresh.wal
	s.history = fresh.history
	return CompactReport{BeforeRecords: before, AfterRecords: len(s.wal)}
}

// Replay reconstructs a Store from canonical WAL text, failing loud on any corruption.
func Replay(walText string) (*Store, error) {
	store := New()
	scanner := bufio.NewScanner(strings.NewReader(walText))
	lineNo := 0
	for scanner.Scan() {
		lineNo++
		line := strings.TrimRight(scanner.Text(), "\r")
		if strings.TrimSpace(line) == "" {
			continue
		}
		rec, err := parseLine(line, lineNo)
		if err != nil {
			return nil, err
		}
		if rec.Seq <= store.seq {
			return nil, &WalError{
				Line:   lineNo,
				Kind:   ErrNonMonotonicSeq,
				Detail: fmt.Sprintf("seq %d <= previous %d", rec.Seq, store.seq),
			}
		}
		store.seq = rec.Seq
		store.wal = append(store.wal, rec)
		if rec.Op == OpPut {
			store.history[rec.Key] = append(store.history[rec.Key], version{
				seq: rec.Seq, value: rec.Value, alive: true,
			})
		} else {
			store.history[rec.Key] = append(store.history[rec.Key], version{
				seq: rec.Seq, alive: false,
			})
		}
	}
	if err := scanner.Err(); err != nil {
		return nil, err
	}
	return store, nil
}

func parseLine(line string, lineNo int) (Record, error) {
	sepIdx := strings.LastIndex(line, " #")
	if sepIdx < 0 {
		return Record{}, &WalError{Line: lineNo, Kind: ErrMalformedLine, Detail: "missing ' #crc'"}
	}
	payload := line[:sepIdx]
	gotCRC := line[sepIdx+2:]
	if len(gotCRC) != 8 {
		return Record{}, &WalError{Line: lineNo, Kind: ErrMalformedLine, Detail: "crc must be 8 hex chars"}
	}
	if wantCRC := FNV1a32(payload); gotCRC != wantCRC {
		return Record{}, &WalError{
			Line:   lineNo,
			Kind:   ErrChecksum,
			Detail: fmt.Sprintf("got %s, want %s", gotCRC, wantCRC),
		}
	}

	opStr, rest, ok := strings.Cut(payload, " ")
	if !ok {
		return Record{}, &WalError{Line: lineNo, Kind: ErrMalformedLine, Detail: "missing seq"}
	}
	seqStr, afterSeq, ok := strings.Cut(rest, " ")
	if !ok {
		return Record{}, &WalError{Line: lineNo, Kind: ErrMalformedLine, Detail: "missing key"}
	}
	seq, err := strconv.ParseUint(seqStr, 10, 64)
	if err != nil || seq == 0 {
		return Record{}, &WalError{Line: lineNo, Kind: ErrMalformedLine, Detail: "invalid seq"}
	}

	switch OpKind(opStr) {
	case OpPut:
		key, value, hasVal := strings.Cut(afterSeq, " ")
		if !hasVal {
			return Record{}, &WalError{Line: lineNo, Kind: ErrMalformedLine, Detail: "PUT missing value"}
		}
		if err := validateKey(key); err != nil {
			var we *WalError
			if errors.As(err, &we) {
				we.Line = lineNo
			}
			return Record{}, err
		}
		if err := validateValue(value); err != nil {
			var we *WalError
			if errors.As(err, &we) {
				we.Line = lineNo
			}
			return Record{}, err
		}
		return Record{Seq: seq, Op: OpPut, Key: key, Value: value}, nil
	case OpDel:
		key := afterSeq
		if err := validateKey(key); err != nil {
			var we *WalError
			if errors.As(err, &we) {
				we.Line = lineNo
			}
			return Record{}, err
		}
		return Record{Seq: seq, Op: OpDel, Key: key}, nil
	default:
		return Record{}, &WalError{Line: lineNo, Kind: ErrMalformedLine, Detail: "unknown op " + opStr}
	}
}
