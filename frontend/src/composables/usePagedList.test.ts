import { beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, reactive } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { ApiError, type Page } from '@/api/client'
import { showListError } from '@/utils/errors'
import { usePagedList } from './usePagedList'

vi.mock('@/utils/errors', async (original) => ({
  ...await original<typeof import('@/utils/errors')>(),
  showListError: vi.fn(() => ({ close: vi.fn() })),
}))

const page = (item: string, count = 1) => ({ count, results: [item], previous: null, next: null })
const gone = new ApiError(404, { code: 'not_found', message: '无效页码' })

describe('usePagedList', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('shows the answer to the latest request even when an older one arrives later', async () => {
    const answers: ((page: Page<string>) => void)[] = []
    const fetchPage = vi.fn(() => new Promise<Page<string>>((resolve) => answers.push(resolve)))
    const filters = reactive({ status: 'draft' })
    const list = usePagedList(fetchPage, filters)
    filters.status = 'approved' // the user changes the filter before the first page arrives
    await nextTick()
    expect(fetchPage).toHaveBeenCalledTimes(2)

    answers[1]!({ count: 1, next: null, previous: null, results: ['approved'] })
    await flushPromises()
    answers[0]!({ count: 5, next: null, previous: null, results: ['draft'] })
    await flushPromises()
    expect(list.items.value).toEqual(['approved'])
    expect(list.count.value).toBe(1)
    expect(list.loading.value).toBe(false)
  })

  it('withdraws stale rows and retries only the current search, preserving the sort order', async () => {
    const fetchPage = vi.fn().mockResolvedValueOnce(page('old', 80)).mockRejectedValueOnce(new Error())
      .mockResolvedValueOnce(page('new'))
    const filters = reactive({ search: '', ordering: '-code' })
    const list = usePagedList(fetchPage, filters)
    await flushPromises()
    filters.search = 'new'
    await flushPromises()
    expect(list.items.value).toEqual([])
    expect(list.count.value).toBe(0)
    expect(list.loading.value).toBe(false)
    const retry = vi.mocked(showListError).mock.calls[0]![1]
    retry()
    retry()
    await flushPromises()
    expect(fetchPage).toHaveBeenCalledTimes(3)
    expect(fetchPage).toHaveBeenLastCalledWith({ search: 'new', ordering: '-code', page: 1, page_size: 20 })
    expect(list.items.value).toEqual(['new'])
    expect(vi.mocked(showListError).mock.results[0]!.value.close).toHaveBeenCalledOnce()
  })

  it('returns from a missing page to the first once, then stops even if it is also missing', async () => {
    const fetchPage = vi.fn().mockResolvedValueOnce(page('old', 21)).mockRejectedValue(gone)
    const list = usePagedList(fetchPage, reactive({ status: 'pending' }))
    await flushPromises()
    list.page.value = 2
    await flushPromises()
    expect(fetchPage.mock.calls.map(([q]) => q.page)).toEqual([1, 2, 1])
    expect(fetchPage).toHaveBeenLastCalledWith({ status: 'pending', page: 1, page_size: 20 })
    expect(list.items.value).toEqual([])
    expect(list.count.value).toBe(0)
    expect(showListError).toHaveBeenCalledOnce()
  })

  it('retains navigation on a later-page network failure and invalidates retry when filters change', async () => {
    const fetchPage = vi.fn().mockResolvedValueOnce(page('first', 21)).mockRejectedValueOnce(new Error())
      .mockResolvedValueOnce(page('filtered'))
    const filters = reactive({ status: '' })
    const list = usePagedList(fetchPage, filters)
    await flushPromises()
    list.page.value = 2
    await flushPromises()
    expect(list.page.value).toBe(2)
    expect(list.count.value).toBe(21)
    expect(list.items.value).toEqual([])
    filters.status = 'approved'
    await flushPromises()
    vi.mocked(showListError).mock.calls[0]![1]()
    expect(fetchPage.mock.calls.map(([q]) => q.page)).toEqual([1, 2, 1])
    expect(list.items.value).toEqual(['filtered'])
  })

  it('ignores old failures, including requests still running after the list is gone', async () => {
    const scope = effectScope()
    const rejects: ((e: Error) => void)[] = []
    const fetchPage = vi.fn(() => new Promise<Page<string>>((_, reject) => rejects.push(reject)))
      .mockImplementationOnce(() => new Promise<Page<string>>((_, reject) => rejects.push(reject)))
      .mockResolvedValueOnce(page('current'))
    const filters = reactive({ search: 'a' })
    const list = scope.run(() => usePagedList(fetchPage, filters))!
    filters.search = 'ab'
    await flushPromises()
    rejects[0]!(gone)
    await flushPromises()
    expect(list.items.value).toEqual(['current'])
    const pending = list.load()
    scope.stop()
    rejects[1]!(gone)
    await pending
    expect(showListError).not.toHaveBeenCalled()
  })
})
