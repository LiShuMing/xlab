// Minimal ambient declarations so `tsc --noEmit` works 100% offline
// without installing `node_modules/@types/node`.
declare class AbortSignal {
  readonly aborted: boolean;
  readonly reason: unknown;
  throwIfAborted(): void;
  addEventListener(type: "abort", listener: () => void, options?: { once?: boolean }): void;
  removeEventListener(type: "abort", listener: () => void): void;
}

declare class AbortController {
  readonly signal: AbortSignal;
  abort(reason?: unknown): void;
}

declare class TextEncoder {
  encode(input?: string): Uint8Array;
}

declare module "node:assert/strict" {
  type AssertPredicate =
    | RegExp
    | (new (...args: never[]) => unknown)
    | ((err: unknown) => boolean);
  const assert: {
    equal<T>(actual: unknown, expected: T, message?: string): asserts actual is T;
    deepEqual(actual: unknown, expected: unknown, message?: string): void;
    ok(value: unknown, message?: string): asserts value;
    throws(fn: () => unknown, error?: AssertPredicate, message?: string): void;
    rejects(
      fn: (() => Promise<unknown>) | Promise<unknown>,
      error?: AssertPredicate,
      message?: string,
    ): Promise<void>;
  };
  export default assert;
}

declare module "node:test" {
  export default function test(name: string, fn: () => void | Promise<void>): void;
}
