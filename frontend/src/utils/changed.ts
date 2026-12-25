// What an edit form sends: only the fields that differ from the record it opened with, so a save never writes an old
// value over somebody else's change. A cleared select gives undefined, which JSON would drop: it is sent as null.
export function changed<T extends object>(form: T, opened: { [K in keyof NoInfer<T>]: unknown }): Partial<T> {
  const now = Object.entries(form).map(([key, value]) => [key, value ?? null] as const)
  return Object.fromEntries(now.filter(([key, value]) =>
    JSON.stringify(value) !== JSON.stringify(opened[key as keyof T] ?? null))) as Partial<T>
}
