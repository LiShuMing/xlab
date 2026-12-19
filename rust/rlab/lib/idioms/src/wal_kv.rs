//! Unified zero-dependency Mini-WAL MVCC Key-Value Store assignment in idiomatic Rust:
//! zero-copy `&str` parsing, structured `WalError` + `?`, `BTreeMap` range prefix scan,
//! `partition_point` O(log V) MVCC snapshot lookup, and byte-identical FNV-1a 32-bit wire format.

use std::collections::BTreeMap;
use std::fmt;
use std::ops::Bound;

/// Categorized WAL validation and replay failure kind.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum WalErrorKind {
    /// Key is empty or contains whitespace / `#`.
    InvalidKey,
    /// Value contains newline or `#`.
    InvalidValue,
    /// Record syntax or checksum width is malformed.
    MalformedLine,
    /// FNV-1a 32-bit checksum did not match payload bytes.
    ChecksumMismatch,
    /// Sequence number was not strictly greater than the previous record.
    NonMonotonicSeq,
}

/// Structured error carrying optional 1-based WAL line number and reason.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WalError {
    /// 1-based line number during replay (`None` for direct API calls).
    pub line: Option<usize>,
    /// Machine-readable failure category.
    pub kind: WalErrorKind,
    /// Human-readable context.
    pub detail: String,
}

impl fmt::Display for WalError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self.line {
            Some(n) => write!(f, "wal line {n} ({:?}): {}", self.kind, self.detail),
            None => write!(f, "wal ({:?}): {}", self.kind, self.detail),
        }
    }
}

impl std::error::Error for WalError {}

/// Single WAL mutation operation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum WalOp {
    /// Upsert key with value.
    Put {
        /// Key string.
        key: String,
        /// Value payload.
        value: String,
    },
    /// Delete tombstone for key.
    Del {
        /// Key string.
        key: String,
    },
}

/// Sequenced WAL record.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WalRecord {
    /// Strictly monotonic 1-based sequence number.
    pub seq: u64,
    /// Operation payload.
    pub op: WalOp,
}

/// Summary returned by [`WalKvStore::compact`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CompactReport {
    /// Number of WAL records before compaction.
    pub before_records: usize,
    /// Number of WAL records after compaction.
    pub after_records: usize,
}

/// Computes the canonical 8-hex-digit 32-bit FNV-1a checksum over UTF-8 bytes.
pub fn fnv1a_32_hex(payload: &str) -> String {
    let mut hash: u32 = 0x811c_9dc5;
    for &b in payload.as_bytes() {
        hash ^= u32::from(b);
        hash = hash.wrapping_mul(0x0100_0193);
    }
    format!("{hash:08x}")
}

fn validate_key(key: &str, line: Option<usize>) -> Result<(), WalError> {
    if key.is_empty()
        || key
            .bytes()
            .any(|b| matches!(b, b' ' | b'\t' | b'\r' | b'\n' | b'#'))
    {
        return Err(WalError {
            line,
            kind: WalErrorKind::InvalidKey,
            detail: format!("invalid key {key:?}"),
        });
    }
    Ok(())
}

fn validate_value(value: &str, line: Option<usize>) -> Result<(), WalError> {
    if value.bytes().any(|b| matches!(b, b'\r' | b'\n' | b'#')) {
        return Err(WalError {
            line,
            kind: WalErrorKind::InvalidValue,
            detail: "value must not contain newline or '#'".to_string(),
        });
    }
    Ok(())
}

impl WalRecord {
    fn encode(&self) -> String {
        let payload = match &self.op {
            WalOp::Put { key, value } => format!("PUT {} {key} {value}", self.seq),
            WalOp::Del { key } => format!("DEL {} {key}", self.seq),
        };
        format!("{payload} #{}", fnv1a_32_hex(&payload))
    }
}

/// Append-only WAL-backed MVCC key-value store.
#[derive(Debug, Default)]
pub struct WalKvStore {
    seq: u64,
    wal: Vec<WalRecord>,
    history: BTreeMap<String, Vec<(u64, Option<String>)>>,
}

impl WalKvStore {
    /// Creates an empty store.
    pub fn new() -> Self {
        Self::default()
    }

    /// Returns the latest committed sequence number (`0` when empty).
    pub fn seq(&self) -> u64 {
        self.seq
    }

    /// Appends a `PUT` record for `key = value` and returns the assigned sequence number.
    ///
    /// # Errors
    /// Returns [`WalError`] if `key` or `value` violates wire-format constraints.
    pub fn put(
        &mut self,
        key: impl Into<String>,
        value: impl Into<String>,
    ) -> Result<u64, WalError> {
        let key = key.into();
        let value = value.into();
        validate_key(&key, None)?;
        validate_value(&value, None)?;
        self.seq += 1;
        let seq = self.seq;
        self.wal.push(WalRecord {
            seq,
            op: WalOp::Put {
                key: key.clone(),
                value: value.clone(),
            },
        });
        self.history
            .entry(key)
            .or_default()
            .push((seq, Some(value)));
        Ok(seq)
    }

    /// Appends a `DEL` tombstone for `key` and returns the assigned sequence number.
    ///
    /// # Errors
    /// Returns [`WalError`] if `key` is invalid.
    pub fn delete(&mut self, key: impl Into<String>) -> Result<u64, WalError> {
        let key = key.into();
        validate_key(&key, None)?;
        self.seq += 1;
        let seq = self.seq;
        self.wal.push(WalRecord {
            seq,
            op: WalOp::Del { key: key.clone() },
        });
        self.history.entry(key).or_default().push((seq, None));
        Ok(seq)
    }

    /// Returns the latest live value for `key`.
    pub fn get(&self, key: &str) -> Option<&str> {
        self.get_at(key, self.seq)
    }

    /// Performs an O(log V) MVCC snapshot read at `snapshot_seq`.
    pub fn get_at(&self, key: &str, snapshot_seq: u64) -> Option<&str> {
        let versions = self.history.get(key)?;
        let idx = versions.partition_point(|(v_seq, _)| *v_seq <= snapshot_seq);
        if idx == 0 {
            return None;
        }
        versions[idx - 1].1.as_deref()
    }

    /// Scans all currently live `(key, value)` entries whose key starts with `prefix`
    /// in lexicographical order using `BTreeMap::range`.
    pub fn scan_prefix<'a>(&'a self, prefix: &'a str) -> Vec<(&'a str, &'a str)> {
        let mut out = Vec::new();
        for (k, versions) in self
            .history
            .range::<str, _>((Bound::Included(prefix), Bound::Unbounded))
        {
            if !k.starts_with(prefix) {
                break;
            }
            if let Some((_, Some(val))) = versions.last() {
                out.push((k.as_str(), val.as_str()));
            }
        }
        out
    }

    /// Encodes all WAL records into the canonical line-delimited wire format.
    pub fn encode_wal(&self) -> String {
        let mut out = String::new();
        for rec in &self.wal {
            out.push_str(&rec.encode());
            out.push('\n');
        }
        out
    }

    /// Rewrites the WAL to retain only live keys in sorted order, dropping overwritten
    /// versions and tombstones while preserving live state.
    pub fn compact(&mut self) -> CompactReport {
        let before_records = self.wal.len();
        let live: Vec<(String, String)> = self
            .scan_prefix("")
            .into_iter()
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .collect();
        let mut fresh = Self::new();
        for (k, v) in live {
            let _ = fresh.put(k, v);
        }
        let after_records = fresh.wal.len();
        *self = fresh;
        CompactReport {
            before_records,
            after_records,
        }
    }

    /// Reconstructs a store from canonical WAL text, failing loud on corruption or bad sequence.
    ///
    /// # Errors
    /// Returns [`WalError`] with the 1-based offending line number.
    pub fn replay(wal_text: &str) -> Result<Self, WalError> {
        let mut store = Self::new();
        for (idx, raw_line) in wal_text.lines().enumerate() {
            let line_no = idx + 1;
            let line = raw_line.strip_suffix('\r').unwrap_or(raw_line);
            if line.trim().is_empty() {
                continue;
            }
            let rec = parse_line(line, line_no)?;
            if rec.seq <= store.seq {
                return Err(WalError {
                    line: Some(line_no),
                    kind: WalErrorKind::NonMonotonicSeq,
                    detail: format!("seq {} <= previous {}", rec.seq, store.seq),
                });
            }
            store.seq = rec.seq;
            match &rec.op {
                WalOp::Put { key, value } => {
                    store
                        .history
                        .entry(key.clone())
                        .or_default()
                        .push((rec.seq, Some(value.clone())));
                }
                WalOp::Del { key } => {
                    store
                        .history
                        .entry(key.clone())
                        .or_default()
                        .push((rec.seq, None));
                }
            }
            store.wal.push(rec);
        }
        Ok(store)
    }
}

fn parse_line(line: &str, line_no: usize) -> Result<WalRecord, WalError> {
    let (payload, got_crc) = line.rsplit_once(" #").ok_or_else(|| WalError {
        line: Some(line_no),
        kind: WalErrorKind::MalformedLine,
        detail: "missing ' #crc'".to_string(),
    })?;
    if got_crc.len() != 8 {
        return Err(WalError {
            line: Some(line_no),
            kind: WalErrorKind::MalformedLine,
            detail: "crc must be 8 hex chars".to_string(),
        });
    }
    let want_crc = fnv1a_32_hex(payload);
    if got_crc != want_crc {
        return Err(WalError {
            line: Some(line_no),
            kind: WalErrorKind::ChecksumMismatch,
            detail: format!("got {got_crc}, want {want_crc}"),
        });
    }

    let (op_str, rest) = payload.split_once(' ').ok_or_else(|| WalError {
        line: Some(line_no),
        kind: WalErrorKind::MalformedLine,
        detail: "missing seq".to_string(),
    })?;
    let (seq_str, after_seq) = rest.split_once(' ').ok_or_else(|| WalError {
        line: Some(line_no),
        kind: WalErrorKind::MalformedLine,
        detail: "missing key".to_string(),
    })?;
    let seq = seq_str
        .parse::<u64>()
        .ok()
        .filter(|&s| s > 0)
        .ok_or_else(|| WalError {
            line: Some(line_no),
            kind: WalErrorKind::MalformedLine,
            detail: format!("invalid seq {seq_str:?}"),
        })?;

    match op_str {
        "PUT" => {
            let (key, value) = after_seq.split_once(' ').ok_or_else(|| WalError {
                line: Some(line_no),
                kind: WalErrorKind::MalformedLine,
                detail: "PUT missing value".to_string(),
            })?;
            validate_key(key, Some(line_no))?;
            validate_value(value, Some(line_no))?;
            Ok(WalRecord {
                seq,
                op: WalOp::Put {
                    key: key.to_string(),
                    value: value.to_string(),
                },
            })
        }
        "DEL" => {
            validate_key(after_seq, Some(line_no))?;
            Ok(WalRecord {
                seq,
                op: WalOp::Del {
                    key: after_seq.to_string(),
                },
            })
        }
        other => Err(WalError {
            line: Some(line_no),
            kind: WalErrorKind::MalformedLine,
            detail: format!("unknown op {other:?}"),
        }),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn golden_wire_format_and_mvcc_replay() {
        let mut s = WalKvStore::new();
        assert_eq!(s.put("user:1", "alice"), Ok(1));
        assert_eq!(s.put("user:2", "bob"), Ok(2));
        assert_eq!(s.put("user:1", "alice-v2"), Ok(3));
        assert_eq!(s.delete("user:2"), Ok(4));

        let expected = concat!(
            "PUT 1 user:1 alice #73e7c4c1\n",
            "PUT 2 user:2 bob #768d7ee8\n",
            "PUT 3 user:1 alice-v2 #1bf9e24e\n",
            "DEL 4 user:2 #c38a8355\n",
        );
        assert_eq!(s.encode_wal(), expected);

        let replayed = WalKvStore::replay(expected).expect("valid golden WAL");
        assert_eq!(replayed.get_at("user:1", 1), Some("alice"));
        assert_eq!(replayed.get_at("user:2", 2), Some("bob"));
        assert_eq!(replayed.get("user:2"), None);
        assert_eq!(replayed.get("user:1"), Some("alice-v2"));
    }

    #[test]
    fn prefix_scan_and_compaction_preserve_live_state() {
        let mut s = WalKvStore::new();
        s.put("cfg:timeout", "30s").expect("put");
        s.put("user:2", "bob").expect("put");
        s.put("user:1", "alice").expect("put");
        s.put("user:1", "alice-v2").expect("put");
        s.delete("user:2").expect("del");
        s.put("user:3", "carol").expect("put");

        assert_eq!(
            s.scan_prefix("user:"),
            vec![("user:1", "alice-v2"), ("user:3", "carol")]
        );
        assert_eq!(
            s.compact(),
            CompactReport {
                before_records: 6,
                after_records: 3,
            }
        );

        let replayed = WalKvStore::replay(&s.encode_wal()).expect("replay compacted");
        assert_eq!(replayed.get("user:1"), Some("alice-v2"));
        assert_eq!(replayed.get("user:2"), None);
        assert_eq!(replayed.get("cfg:timeout"), Some("30s"));
    }

    #[test]
    fn replay_rejects_corrupted_checksum_and_bad_seq() {
        let err = WalKvStore::replay("PUT 1 user:1 mallory #73e7c4c1\n").unwrap_err();
        assert_eq!(err.line, Some(1));
        assert_eq!(err.kind, WalErrorKind::ChecksumMismatch);

        let reordered = "PUT 2 user:2 bob #768d7ee8\nPUT 1 user:1 alice #73e7c4c1\n";
        let err = WalKvStore::replay(reordered).unwrap_err();
        assert_eq!(err.line, Some(2));
        assert_eq!(err.kind, WalErrorKind::NonMonotonicSeq);
    }
}
