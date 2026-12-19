// Idiom 02: AsyncIterable composition, AbortSignal propagation, and deterministic
// LIFO resource cleanup without timers or external libraries.

export class AbortedError extends Error {
  readonly reason: unknown;

  constructor(reason: unknown) {
    super(reason instanceof Error ? reason.message : `Operation aborted: ${String(reason)}`);
    this.name = "AbortedError";
    this.reason = reason;
  }
}

export async function* fromArrayAsync<T>(items: readonly T[]): AsyncIterable<T> {
  for (const item of items) {
    yield item;
  }
}

export async function* mapAsync<T, U>(
  source: AsyncIterable<T>,
  fn: (item: T) => U | Promise<U>,
  signal?: AbortSignal,
): AsyncIterable<U> {
  for await (const item of source) {
    if (signal?.aborted) {
      throw new AbortedError(signal.reason);
    }
    yield await fn(item);
  }
}

export async function* takeAsync<T>(
  source: AsyncIterable<T>,
  limit: number,
  signal?: AbortSignal,
): AsyncIterable<T> {
  if (limit <= 0) return;
  let seen = 0;
  for await (const item of source) {
    if (signal?.aborted) {
      throw new AbortedError(signal.reason);
    }
    yield item;
    seen += 1;
    if (seen >= limit) {
      return;
    }
  }
}

export async function collectAsync<T>(source: AsyncIterable<T>): Promise<T[]> {
  const out: T[] = [];
  for await (const item of source) {
    out.push(item);
  }
  return out;
}

export interface Closable {
  close(): void | Promise<void>;
}

// Explicit deterministic LIFO resource scope (portable across ES2023 runtimes
// without requiring TC39 `using` transpilation).
export class ResourceScope {
  readonly #resources: Closable[] = [];
  #closed = false;

  use<T extends Closable>(resource: T): T {
    if (this.#closed) {
      throw new Error("Cannot register resource on an already-closed ResourceScope");
    }
    this.#resources.push(resource);
    return resource;
  }

  async close(): Promise<void> {
    if (this.#closed) return;
    this.#closed = true;
    const errors: unknown[] = [];
    for (let i = this.#resources.length - 1; i >= 0; i -= 1) {
      const resource = this.#resources[i];
      if (!resource) continue;
      try {
        await resource.close();
      } catch (err) {
        errors.push(err);
      }
    }
    if (errors.length === 1) {
      throw errors[0];
    }
    if (errors.length > 1) {
      throw new AggregateError(errors, `${errors.length} resources failed during disposal`);
    }
  }
}

export async function withScope<T>(fn: (scope: ResourceScope) => Promise<T>): Promise<T> {
  const scope = new ResourceScope();
  let bodyError: unknown;
  let hasBodyError = false;
  try {
    return await fn(scope);
  } catch (err) {
    bodyError = err;
    hasBodyError = true;
    throw err;
  } finally {
    try {
      await scope.close();
    } catch (closeErr) {
      if (!hasBodyError) {
        throw closeErr;
      }
      throw new AggregateError([bodyError, closeErr], "Body and cleanup both failed");
    }
  }
}
