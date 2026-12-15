import { computed, ref, shallowRef, watch } from 'vue'
import { errorMessage } from '@/utils/errors'

// A table and its export belong to the same successful query. Changing even to an invalid
// range cancels the old result. These filters are flat, so a shallow copy is enough.
export function useStatsQuery<Q extends object, T>(
  filters: Q,
  api: { list: (query: Q) => Promise<T>; exportUrl: (query: Q) => string },
  validate: (query: Q) => string | undefined,
  typing?: (current: Q, previous: Q) => boolean,
) {
  const query = computed(() => ({ ...filters }))
  const attempt = ref(0)
  const result = shallowRef<{ query: Q; data: T; exportUrl: string }>()
  const issue = shallowRef<{ message: string; retryable: boolean }>()

  watch([query, attempt], ([current], [previous], onCleanup) => {
    result.value = undefined
    const invalid = validate(current)
    issue.value = invalid ? { message: invalid, retryable: false } : undefined
    if (invalid) return

    let active = true
    async function fetchStats() {
      try {
        const data = await api.list(current)
        if (active) result.value = { query: current, data, exportUrl: api.exportUrl(current) }
      } catch (e) {
        if (active) issue.value = { message: errorMessage(e), retryable: true }
      }
    }

    // Number inputs update on each keystroke. A retry or a grouping change never has to wait.
    const delay = previous && previous !== current && typing?.(current, previous)
    const timer = delay ? setTimeout(fetchStats, 300) : undefined
    onCleanup(() => {
      active = false
      clearTimeout(timer)
    })
    if (!delay) void fetchStats()
  }, { immediate: true })

  return { result, issue, retry: () => { attempt.value++ } }
}
