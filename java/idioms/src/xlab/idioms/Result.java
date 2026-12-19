package xlab.idioms;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * Explicit algebraic {@code Result<T, E>} sealed hierarchy and fail-loud boundary
 * request resolution ({@code resolve(request) -> Spec}).
 *
 * @param <T> success payload type
 * @param <E> structured error type
 */
public sealed interface Result<T, E> permits Result.Ok, Result.Err {

    /** Successful result branch. */
    record Ok<T, E>(T value) implements Result<T, E> {
        public Ok {
            Objects.requireNonNull(value, "value must not be null");
        }
    }

    /** Failed result branch. */
    record Err<T, E>(E error) implements Result<T, E> {
        public Err {
            Objects.requireNonNull(error, "error must not be null");
        }
    }

    /** Structured validation issue for a single field. */
    record Issue(String field, String message) {
    }

    /** Validated immutable run specification resolved at the boundary. */
    record RunSpec(String name, String mode, int workers) {
        /**
         * Resolves explicit defaults at the boundary and collects all field validation
         * errors rather than falling back silently deep in execution code.
         */
        public static Result<RunSpec, List<Issue>> resolve(Map<String, String> raw) {
            if (raw == null) {
                return new Err<>(List.of(new Issue("$", "request map must not be null")));
            }
            List<Issue> issues = new ArrayList<>();

            String rawName = raw.get("name");
            String name = rawName == null ? "" : rawName.trim();
            if (name.isEmpty()) {
                issues.add(new Issue("name", "must be non-empty"));
            }

            String mode = raw.getOrDefault("mode", "offline").trim();
            if (!mode.equals("offline") && !mode.equals("live")) {
                issues.add(new Issue("mode", "must be offline or live"));
            }

            int workers = 4;
            if (raw.containsKey("workers")) {
                try {
                    workers = Integer.parseInt(raw.get("workers").trim());
                    if (workers < 1 || workers > 64) {
                        issues.add(new Issue("workers", "must be in [1, 64]"));
                    }
                } catch (NumberFormatException ex) {
                    issues.add(new Issue("workers", "must be an integer"));
                }
            }

            if (!issues.isEmpty()) {
                return new Err<>(List.copyOf(issues));
            }
            return new Ok<>(new RunSpec(name, mode, workers));
        }
    }
}
