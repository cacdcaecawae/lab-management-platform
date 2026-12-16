import { ref, watch, type Ref } from 'vue'
import { api, type Page } from '@/api/client'
import { showError } from '@/utils/errors'

// Small group directories only. For growing records, use useRemoteOptions instead.
export async function loadOptions<T extends { id: number }>(first: Promise<Page<T>>): Promise<T[]> {
  let page = await first
  if (!page.next) return page.results
  const total = page.count
  const rows = [...page.results]
  for (let number = 2; page.next; number++) {
    // DRF's absolute link can point at the backend behind a proxy. Keep the filters, always use our own origin.
    const url = new URL(page.next, location.origin)
    if (!url.pathname.startsWith('/api/') || url.searchParams.get('page') !== String(number) || rows.length >= total) {
      throw new Error('Invalid directory pagination')
    }
    page = await api.get<Page<T>>(url.pathname + url.search)
    rows.push(...page.results)
    if (!page.results.length || page.count !== total) throw new Error('Directory changed while loading')
  }
  if (rows.length !== total || new Set(rows.map((row) => row.id)).size !== total) {
    throw new Error('Incomplete directory')
  }
  return rows
}

export function useDirectory<T extends { id: number }>(fetchPage: () => Promise<Page<T>>, enabled?: () => boolean) {
  const list = ref([]) as Ref<T[]>
  let latest = 0
  async function reload() {
    const mine = ++latest
    try {
      const rows = await loadOptions(fetchPage())
      // Publish once: the booking calendar uses the first completed list to resolve a linked device.
      if (mine === latest) list.value = rows
    } catch (e) {
      if (mine === latest) showError(e)
    }
  }
  if (enabled) {
    watch(enabled, on => {
      if (on) void reload()
      else {
        latest++
        list.value = []
      }
    }, { immediate: true })
  } else reload()
  return { list, reload }
}

export function useOptions<T extends { id: number }>(fetchPage: () => Promise<Page<T>>, enabled?: () => boolean): Ref<T[]> {
  return useDirectory(fetchPage, enabled).list
}
