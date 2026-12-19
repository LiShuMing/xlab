package xlab.idioms;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.function.Function;

/**
 * Java 21 Project Loom virtual-thread concurrency patterns.
 */
public final class VirtualConcurrency {

    private VirtualConcurrency() {
    }

    /**
     * Maps {@code fn} across {@code items} using one Java 21 virtual thread per item,
     * preserving input order and closing the executor deterministically via try-with-resources.
     *
     * @param items input elements
     * @param fn pure transformation applied to each element
     * @param <T> input element type
     * @param <U> output element type
     * @return immutable list of results in input order
     */
    public static <T, U> List<U> mapVirtual(List<T> items, Function<T, U> fn) {
        Objects.requireNonNull(items, "items must not be null");
        Objects.requireNonNull(fn, "fn must not be null");
        if (items.isEmpty()) {
            return List.of();
        }
        try (ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor()) {
            List<Future<U>> futures = new ArrayList<>(items.size());
            for (T item : items) {
                futures.add(executor.submit(() -> fn.apply(item)));
            }
            List<U> results = new ArrayList<>(items.size());
            for (Future<U> future : futures) {
                results.add(future.get());
            }
            return List.copyOf(results);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("virtual thread map interrupted", ex);
        } catch (ExecutionException ex) {
            if (ex.getCause() instanceof RuntimeException runtime) {
                throw runtime;
            }
            throw new IllegalStateException("virtual thread task failed", ex.getCause());
        }
    }
}
