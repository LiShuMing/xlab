package xlab.idioms;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.NavigableMap;
import java.util.Objects;
import java.util.Optional;
import java.util.TreeMap;

/**
 * Unified zero-dependency Mini-WAL MVCC Key-Value Store assignment in idiomatic Java 21:
 * sealed {@link WalRecord} hierarchy, exhaustive pattern-matching {@code switch},
 * {@link NavigableMap} O(log N) prefix scans, binary-searched MVCC history, and canonical
 * FNV-1a 32-bit wire checksums.
 */
public final class WalKv {

    /** Categorized WAL validation and replay failure kind. */
    public enum ErrorKind {
        INVALID_KEY,
        INVALID_VALUE,
        MALFORMED_LINE,
        CHECKSUM_MISMATCH,
        NON_MONOTONIC_SEQ
    }

    /** Structured error carrying optional 1-based line number and reason. */
    public record WalError(int line, ErrorKind kind, String detail) {
    }

    /** Single immutable WAL log entry. */
    public sealed interface WalRecord permits Put, Del {
        long seq();
        String key();
    }

    /** Upsert WAL record. */
    public record Put(long seq, String key, String value) implements WalRecord {
    }

    /** Tombstone delete WAL record. */
    public record Del(long seq, String key) implements WalRecord {
    }

    /** Summary returned by {@link #compact()}. */
    public record CompactReport(int beforeRecords, int afterRecords) {
    }

    /** Live key-value entry returned by {@link #scanPrefix(String)}. */
    public record Entry(String key, String value) {
    }

    private record Version(long seq, String value, boolean alive) {
    }

    private long seq;
    private final List<WalRecord> wal = new ArrayList<>();
    private final NavigableMap<String, List<Version>> history = new TreeMap<>();

    /** Computes canonical 8-hex-digit 32-bit FNV-1a checksum over UTF-8 bytes. */
    public static String fnv1a32Hex(String payload) {
        int hash = 0x811c9dc5;
        for (byte b : payload.getBytes(StandardCharsets.UTF_8)) {
            hash ^= (b & 0xff);
            hash *= 0x01000193;
        }
        return String.format("%08x", Integer.toUnsignedLong(hash));
    }

    private static Optional<WalError> validateKey(String key, int line) {
        if (key == null || key.isEmpty()) {
            return Optional.of(new WalError(line, ErrorKind.INVALID_KEY, "empty key"));
        }
        for (int i = 0; i < key.length(); i++) {
            char c = key.charAt(i);
            if (Character.isWhitespace(c) || c == '#') {
                return Optional.of(new WalError(line, ErrorKind.INVALID_KEY, "invalid key: " + key));
            }
        }
        return Optional.empty();
    }

    private static Optional<WalError> validateValue(String value, int line) {
        if (value == null) {
            return Optional.of(new WalError(line, ErrorKind.INVALID_VALUE, "null value"));
        }
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c == '\r' || c == '\n' || c == '#') {
                return Optional.of(new WalError(line, ErrorKind.INVALID_VALUE,
                        "value must not contain newline or '#'"));
            }
        }
        return Optional.empty();
    }

    private static String encodeRecord(WalRecord rec) {
        String payload = switch (rec) {
            case Put(long s, String k, String v) -> "PUT " + s + " " + k + " " + v;
            case Del(long s, String k) -> "DEL " + s + " " + k;
        };
        return payload + " #" + fnv1a32Hex(payload);
    }

    /** Returns the latest committed sequence number. */
    public long seq() {
        return seq;
    }

    /** Appends a PUT record and returns the assigned sequence number. */
    public Result<Long, WalError> put(String key, String value) {
        Optional<WalError> keyErr = validateKey(key, 0);
        if (keyErr.isPresent()) {
            return new Result.Err<>(keyErr.get());
        }
        Optional<WalError> valErr = validateValue(value, 0);
        if (valErr.isPresent()) {
            return new Result.Err<>(valErr.get());
        }
        seq++;
        apply(new Put(seq, key, value));
        return new Result.Ok<>(seq);
    }

    /** Appends a DEL tombstone and returns the assigned sequence number. */
    public Result<Long, WalError> delete(String key) {
        Optional<WalError> keyErr = validateKey(key, 0);
        if (keyErr.isPresent()) {
            return new Result.Err<>(keyErr.get());
        }
        seq++;
        apply(new Del(seq, key));
        return new Result.Ok<>(seq);
    }

    private void apply(WalRecord rec) {
        wal.add(rec);
        List<Version> versions = history.computeIfAbsent(rec.key(), ignored -> new ArrayList<>());
        switch (rec) {
            case Put(long s, String k, String v) -> versions.add(new Version(s, v, true));
            case Del(long s, String k) -> versions.add(new Version(s, null, false));
        }
    }

    /** Returns the latest live value for {@code key}. */
    public Optional<String> get(String key) {
        return getAt(key, seq);
    }

    /** Performs an O(log V) MVCC snapshot read at {@code snapshotSeq}. */
    public Optional<String> getAt(String key, long snapshotSeq) {
        Objects.requireNonNull(key, "key must not be null");
        List<Version> versions = history.get(key);
        if (versions == null || versions.isEmpty()) {
            return Optional.empty();
        }
        int lo = 0;
        int hi = versions.size();
        while (lo < hi) {
            int mid = (lo + hi) >>> 1;
            if (versions.get(mid).seq() <= snapshotSeq) {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        if (lo == 0) {
            return Optional.empty();
        }
        Version v = versions.get(lo - 1);
        return v.alive() ? Optional.of(v.value()) : Optional.empty();
    }

    /** Scans currently live entries matching {@code prefix} in lexicographical order. */
    public List<Entry> scanPrefix(String prefix) {
        Objects.requireNonNull(prefix, "prefix must not be null");
        List<Entry> out = new ArrayList<>();
        for (Map.Entry<String, List<Version>> entry : history.tailMap(prefix, true).entrySet()) {
            if (!entry.getKey().startsWith(prefix)) {
                break;
            }
            List<Version> vers = entry.getValue();
            Version latest = vers.get(vers.size() - 1);
            if (latest.alive()) {
                out.add(new Entry(entry.getKey(), latest.value()));
            }
        }
        return List.copyOf(out);
    }

    /** Serializes all WAL records into canonical line-delimited wire format. */
    public String encodeWal() {
        StringBuilder sb = new StringBuilder();
        for (WalRecord rec : wal) {
            sb.append(encodeRecord(rec)).append('\n');
        }
        return sb.toString();
    }

    /** Compacts the WAL to live keys only while preserving current state. */
    public CompactReport compact() {
        int before = wal.size();
        List<Entry> live = scanPrefix("");
        seq = 0L;
        wal.clear();
        history.clear();
        for (Entry e : live) {
            put(e.key(), e.value());
        }
        return new CompactReport(before, wal.size());
    }

    /** Reconstructs a {@link WalKv} store from canonical WAL text, failing loud on corruption. */
    public static Result<WalKv, WalError> replay(String walText) {
        WalKv store = new WalKv();
        String[] lines = walText.split("\n", -1);
        for (int i = 0; i < lines.length; i++) {
            String line = lines[i].endsWith("\r")
                    ? lines[i].substring(0, lines[i].length() - 1)
                    : lines[i];
            if (line.trim().isEmpty()) {
                continue;
            }
            Result<WalRecord, WalError> parsed = parseLine(line, i + 1);
            if (parsed instanceof Result.Err<WalRecord, WalError>(WalError err)) {
                return new Result.Err<>(err);
            }
            WalRecord rec = ((Result.Ok<WalRecord, WalError>) parsed).value();
            if (rec.seq() <= store.seq) {
                return new Result.Err<>(new WalError(
                        i + 1,
                        ErrorKind.NON_MONOTONIC_SEQ,
                        "seq " + rec.seq() + " <= previous " + store.seq));
            }
            store.seq = rec.seq();
            store.apply(rec);
        }
        return new Result.Ok<>(store);
    }

    private static Result<WalRecord, WalError> parseLine(String line, int lineNo) {
        int sep = line.lastIndexOf(" #");
        if (sep < 0) {
            return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE,
                    "missing ' #crc'"));
        }
        String payload = line.substring(0, sep);
        String gotCrc = line.substring(sep + 2);
        if (gotCrc.length() != 8) {
            return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE,
                    "crc must be 8 hex chars"));
        }
        String wantCrc = fnv1a32Hex(payload);
        if (!gotCrc.equals(wantCrc)) {
            return new Result.Err<>(new WalError(lineNo, ErrorKind.CHECKSUM_MISMATCH,
                    "got " + gotCrc + ", want " + wantCrc));
        }
        int firstSpace = payload.indexOf(' ');
        if (firstSpace < 0) {
            return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE, "missing seq"));
        }
        String op = payload.substring(0, firstSpace);
        int secondSpace = payload.indexOf(' ', firstSpace + 1);
        if (secondSpace < 0) {
            return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE, "missing key"));
        }
        long seq;
        try {
            seq = Long.parseLong(payload.substring(firstSpace + 1, secondSpace));
        } catch (NumberFormatException ex) {
            return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE, "invalid seq"));
        }
        if (seq <= 0L) {
            return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE,
                    "seq must be positive"));
        }
        String rest = payload.substring(secondSpace + 1);
        if (op.equals("PUT")) {
            int keyEnd = rest.indexOf(' ');
            if (keyEnd < 0) {
                return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE,
                        "PUT missing value"));
            }
            String key = rest.substring(0, keyEnd);
            String value = rest.substring(keyEnd + 1);
            Optional<WalError> keyErr = validateKey(key, lineNo);
            if (keyErr.isPresent()) {
                return new Result.Err<>(keyErr.get());
            }
            Optional<WalError> valErr = validateValue(value, lineNo);
            if (valErr.isPresent()) {
                return new Result.Err<>(valErr.get());
            }
            return new Result.Ok<>(new Put(seq, key, value));
        }
        if (op.equals("DEL")) {
            Optional<WalError> keyErr = validateKey(rest, lineNo);
            if (keyErr.isPresent()) {
                return new Result.Err<>(keyErr.get());
            }
            return new Result.Ok<>(new Del(seq, rest));
        }
        return new Result.Err<>(new WalError(lineNo, ErrorKind.MALFORMED_LINE, "unknown op " + op));
    }
}
