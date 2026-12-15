// One call in flight at a time: callers arriving meanwhile get the same promise instead of starting another.
export function singleFlight<T>(run: () => Promise<T>): () => Promise<T> {
  let pending: Promise<T> | null = null
  return () => (pending ??= run().finally(() => (pending = null)))
}
