import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { api, type Page } from '@/api/client'
import { showError } from '@/utils/errors'
import { loadOptions, useDirectory, useOptions } from './useOptions'

vi.mock('@/utils/errors', () => ({ showError: vi.fn() }))

const path = '/api/members/?is_active=true&page=2&page_size=100'
const page = (ids: number[], next: string | null = null, count = ids.length): Page<{ id: number }> =>
  ({ results: ids.map((id) => ({ id })), next, count, previous: null })

afterEach(() => {
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

it('does not refetch a complete first page', async () => {
  const get = vi.spyOn(api, 'get')
  expect(await loadOptions(Promise.resolve(page([7])))).toEqual([{ id: 7 }])
  expect(get).not.toHaveBeenCalled()
})

it('keeps filters and order across pages, discards the proxy origin and publishes only the full directory', async () => {
  let complete!: (value: Page<{ id: number }>) => void
  const last = new Promise<Page<{ id: number }>>((resolve) => { complete = resolve })
  const get = vi.spyOn(api, 'get').mockResolvedValueOnce(page([1], path.replace('page=2', 'page=3'), 3))
    .mockReturnValueOnce(last)
  const rows = useOptions(async () => page([4], 'https://proxy.invalid' + path, 3))
  await flushPromises()
  expect(get.mock.calls).toEqual([[path], [path.replace('page=2', 'page=3')]])
  expect(rows.value).toEqual([])
  complete(page([2], null, 3))
  await flushPromises()
  expect(rows.value.map((row) => row.id)).toEqual([4, 1, 2])
})

it('reports an error instead of offering a partial directory when page two fails', async () => {
  const failure = new Error('offline')
  vi.spyOn(api, 'get').mockRejectedValueOnce(failure)
  const rows = useOptions(async () => page([1], path, 2))
  await flushPromises()
  expect(rows.value).toEqual([])
  expect(showError).toHaveBeenCalledWith(failure)
})

it('keeps a refreshed directory when the initial request finishes last', async () => {
  let complete!: (value: Page<{ id: number }>) => void
  const first = new Promise<Page<{ id: number }>>((resolve) => { complete = resolve })
  const { list, reload } = useDirectory(vi.fn().mockReturnValueOnce(first).mockResolvedValueOnce(page([1, 2])))
  await reload()
  complete(page([1]))
  await flushPromises()
  expect(list.value).toEqual([{ id: 1 }, { id: 2 }])
})

it.each(['/admin/?page=2', '/api/members/?page=1', '//other.invalid//other.invalid/api/?page=2'])(
  'refuses unexpected next links (%s)', async (next) => {
    const get = vi.spyOn(api, 'get')
    await expect(loadOptions(Promise.resolve(page([1], next, 2)))).rejects.toThrow()
    expect(get).not.toHaveBeenCalled()
  },
)

it('does not silently duplicate a row if the directory moved between requests', async () => {
  vi.spyOn(api, 'get').mockResolvedValueOnce(page([1], null, 2))
  await expect(loadOptions(Promise.resolve(page([1], path, 2)))).rejects.toThrow()
})
