import { computed, getCurrentScope, onScopeDispose, ref, watch, type Ref } from 'vue'
import type { Page } from '@/api/client'
import type { ListQuery } from '@/api/types'
import { isNotFound, showListError } from '@/utils/errors'

// Paginated table state. `filters` is a reactive object; changing it goes back to page 1.
export function usePagedList<T>(fetchPage: (q: ListQuery) => Promise<Page<T>>, filters: ListQuery, pageSize = 20) {
  const items = ref([]) as Ref<T[]>
  const count = ref(0)
  const page = ref(1)
  const loading = ref(false)
  let latest = 0 // only the newest request may fill the table: answers can arrive out of order
  let message: ReturnType<typeof showListError> | undefined
  let disposed = false
  if (getCurrentScope()) onScopeDispose(() => {
    disposed = true
    latest++
    message?.close()
  })

  async function load() {
    if (disposed) return
    const mine = ++latest
    message?.close()
    message = undefined
    loading.value = true
    try {
      const res = await fetchPage({ ...filters, page: page.value, page_size: pageSize })
      if (mine !== latest) return
      items.value = res.results
      count.value = res.count
    } catch (e) {
      if (mine !== latest) return
      // When another user removes the last row DRF may no longer have this page.
      if (page.value > 1 && isNotFound(e)) {
        page.value = 1
        return
      }
      items.value = [] // drop the old table selection too
      // On later pages keep the pager for this same query. Resetting total would force page 1.
      if (page.value === 1) count.value = 0
      message = showListError(e, () => {
        if (mine === latest) void load()
      })
    } finally {
      if (mine === latest) loading.value = false
    }
  }

  const query = computed(() => ({ ...filters }))
  watch([query, page], ([current], [previous]) => {
    if (current !== previous && page.value !== 1) page.value = 1
    else void load()
  })
  load()
  // <el-table @sort-change="sort">: a column's `prop` is the server's ordering name; sorted on the server, so pages agree.
  const sort = ({ prop, order }: { prop: string | null; order: 'ascending' | 'descending' | null }) => {
    filters.ordering = prop && order ? `${order === 'descending' ? '-' : ''}${prop}` : undefined
  }
  return { items, count, page, pageSize, loading, load, sort }
}
