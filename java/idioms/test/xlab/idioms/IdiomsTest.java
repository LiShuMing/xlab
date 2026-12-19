package xlab.idioms;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Zero-dependency deterministic test suite for {@code java/idioms} (executed with {@code java -ea}).
 */
public final class IdiomsTest {

    private IdiomsTest() {
    }

    private static void check(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }

    private static void testRosettaExprFoldAndEval() {
        Expr program = new Expr.Let(
                "x",
                new Expr.Add(new Expr.Lit(2L), new Expr.Lit(3L)),
                new Expr.Mul(new Expr.Var("x"), new Expr.Add(new Expr.Lit(4L), new Expr.Lit(5L))));
        Expr folded = Expr.fold(program);

        check(Expr.format(folded).equals("let x = 5 in (x * 9)"),
                "unexpected fold format: " + Expr.format(folded));
        check(Expr.eval(program, Map.of()) == 45L, "expected 45 for original expr");
        check(Expr.eval(folded, Map.of()) == 45L, "expected 45 for folded expr");
    }

    private static void testRosettaExprPreservesUnboundError() {
        Expr program = new Expr.Mul(new Expr.Lit(0L), new Expr.Var("missing"));
        Expr folded = Expr.fold(program);
        for (Expr node : List.of(program, folded)) {
            boolean caught = false;
            try {
                Expr.eval(node, Map.of("other", 1L));
            } catch (Expr.UnboundVarException ex) {
                caught = "missing".equals(ex.varName());
            }
            check(caught, "expected UnboundVarException(missing) on " + Expr.format(node));
        }
    }

    private static void testRosettaExprShadowingDoesNotMutateEnv() {
        Map<String, Long> env = new HashMap<>(Map.of("x", 10L));
        Expr program = new Expr.Add(
                new Expr.Let("x", new Expr.Lit(2L),
                        new Expr.Mul(new Expr.Var("x"), new Expr.Lit(3L))),
                new Expr.Var("x"));
        check(Expr.eval(Expr.fold(program), env) == 16L, "expected 16");
        check(env.get("x") == 10L, "caller env must not be mutated");
    }

    private static void testRosettaLruEvictionAndTtl() {
        AtomicLong now = new AtomicLong(1_000L);
        LruCache<String, Integer> cache = new LruCache<>(2, now::get);
        cache.put("a", 1, 0L);
        cache.put("b", 2, 0L);
        check(cache.get("a").equals(Optional.of(1)), "a should hit");

        cache.put("c", 3, 0L);
        check(cache.get("b").isEmpty(), "b should be evicted");
        check(cache.get("a").equals(Optional.of(1)), "a should remain");
        check(cache.get("c").equals(Optional.of(3)), "c should hit");
        check(cache.stats().equals(new LruCache.CacheStats(3L, 1L, 1L, 0L)),
                "unexpected stats: " + cache.stats());

        // TTL expiration prefers purge before evicting live entries.
        AtomicLong ttlClock = new AtomicLong(5_000L);
        LruCache<String, String> ttlCache = new LruCache<>(2, ttlClock::get);
        ttlCache.put("short", "v1", 500L);
        ttlCache.put("long", "v2", 10_000L);
        ttlClock.addAndGet(500L);
        ttlCache.put("fresh", "v3", 0L);

        check(ttlCache.get("short").isEmpty(), "short should have expired");
        check(ttlCache.get("long").equals(Optional.of("v2")), "long should survive");
        check(ttlCache.get("fresh").equals(Optional.of("v3")), "fresh should hit");
        check(ttlCache.stats().equals(new LruCache.CacheStats(2L, 1L, 0L, 1L)),
                "unexpected ttl stats: " + ttlCache.stats());
    }

    private static void testBoundaryResultValidation() {
        Result<Result.RunSpec, List<Result.Issue>> ok =
                Result.RunSpec.resolve(Map.of("name", "  cache-sweep  "));
        check(ok instanceof Result.Ok<Result.RunSpec, List<Result.Issue>>(Result.RunSpec spec)
                && spec.equals(new Result.RunSpec("cache-sweep", "offline", 4)),
                "unexpected valid RunSpec: " + ok);

        Result<Result.RunSpec, List<Result.Issue>> bad =
                Result.RunSpec.resolve(Map.of("name", "", "mode", "turbo", "workers", "0"));
        check(bad instanceof Result.Err<Result.RunSpec, List<Result.Issue>>(List<Result.Issue> errs)
                && errs.size() == 3,
                "expected 3 validation issues, got " + bad);
    }

    private static void testVirtualThreadsMapOrdered() {
        AtomicInteger virtualCount = new AtomicInteger();
        List<Integer> out = VirtualConcurrency.mapVirtual(List.of(1, 2, 3, 4, 5), n -> {
            if (Thread.currentThread().isVirtual()) {
                virtualCount.incrementAndGet();
            }
            return n * n;
        });
        check(out.equals(List.of(1, 4, 9, 16, 25)), "unexpected virtual map output: " + out);
        check(virtualCount.get() == 5, "expected all 5 tasks to run on virtual threads");
    }

    private static void testRosettaWalKvGoldenMvccAndCompact() {
        WalKv store = new WalKv();
        check(store.put("user:1", "alice").equals(new Result.Ok<>(1L)), "seq 1");
        check(store.put("user:2", "bob").equals(new Result.Ok<>(2L)), "seq 2");
        check(store.put("user:1", "alice-v2").equals(new Result.Ok<>(3L)), "seq 3");
        check(store.delete("user:2").equals(new Result.Ok<>(4L)), "seq 4");

        String expected = "PUT 1 user:1 alice #73e7c4c1\n"
                + "PUT 2 user:2 bob #768d7ee8\n"
                + "PUT 3 user:1 alice-v2 #1bf9e24e\n"
                + "DEL 4 user:2 #c38a8355\n";
        check(store.encodeWal().equals(expected), "WAL mismatch:\n" + store.encodeWal());

        Result<WalKv, WalKv.WalError> replayedRes = WalKv.replay(expected);
        check(replayedRes instanceof Result.Ok<WalKv, WalKv.WalError>(WalKv replayed)
                && replayed.getAt("user:1", 1L).equals(Optional.of("alice"))
                && replayed.getAt("user:2", 2L).equals(Optional.of("bob"))
                && replayed.get("user:2").isEmpty()
                && replayed.get("user:1").equals(Optional.of("alice-v2")),
                "MVCC replay mismatch");

        WalKv compactStore = new WalKv();
        compactStore.put("cfg:timeout", "30s");
        compactStore.put("user:2", "bob");
        compactStore.put("user:1", "alice");
        compactStore.put("user:1", "alice-v2");
        compactStore.delete("user:2");
        compactStore.put("user:3", "carol");
        check(compactStore.scanPrefix("user:").equals(List.of(
                new WalKv.Entry("user:1", "alice-v2"),
                new WalKv.Entry("user:3", "carol"))), "scanPrefix mismatch");
        check(compactStore.compact().equals(new WalKv.CompactReport(6, 3)), "compact mismatch");

        Result<WalKv, WalKv.WalError> tampered = WalKv.replay("PUT 1 user:1 mallory #73e7c4c1\n");
        check(tampered instanceof Result.Err<WalKv, WalKv.WalError>(WalKv.WalError e)
                && e.line() == 1 && e.kind() == WalKv.ErrorKind.CHECKSUM_MISMATCH,
                "expected checksum mismatch");

        Result<WalKv, WalKv.WalError> reordered = WalKv.replay(
                "PUT 2 user:2 bob #768d7ee8\nPUT 1 user:1 alice #73e7c4c1\n");
        check(reordered instanceof Result.Err<WalKv, WalKv.WalError>(WalKv.WalError e)
                && e.line() == 2 && e.kind() == WalKv.ErrorKind.NON_MONOTONIC_SEQ,
                "expected non-monotonic seq");
    }

    /** Executes every test case and exits non-zero on failure. */
    public static void main(String[] args) {
        List<Map.Entry<String, Runnable>> cases = List.of(
                Map.entry("testRosettaExprFoldAndEval", IdiomsTest::testRosettaExprFoldAndEval),
                Map.entry("testRosettaExprPreservesUnboundError",
                        IdiomsTest::testRosettaExprPreservesUnboundError),
                Map.entry("testRosettaExprShadowingDoesNotMutateEnv",
                        IdiomsTest::testRosettaExprShadowingDoesNotMutateEnv),
                Map.entry("testRosettaLruEvictionAndTtl", IdiomsTest::testRosettaLruEvictionAndTtl),
                Map.entry("testBoundaryResultValidation", IdiomsTest::testBoundaryResultValidation),
                Map.entry("testVirtualThreadsMapOrdered", IdiomsTest::testVirtualThreadsMapOrdered),
                Map.entry("testRosettaWalKvGoldenMvccAndCompact",
                        IdiomsTest::testRosettaWalKvGoldenMvccAndCompact));
        for (Map.Entry<String, Runnable> entry : cases) {
            entry.getValue().run();
            System.out.println("[PASS] " + entry.getKey());
        }
        System.out.println("java/idioms: " + cases.size() + " tests passed (Java "
                + Runtime.version() + ")");
    }
}
