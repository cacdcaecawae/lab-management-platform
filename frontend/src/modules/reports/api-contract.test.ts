// URL / method / body of every API module call, checked against docs/api-contract.md.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { reportsApi } from './api'

let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response('{}', { status: 200 })))
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

function lastCall() {
  const [url, init] = fetchMock.mock.calls.at(-1)!
  return { url, method: init.method, body: init.body === undefined ? undefined : JSON.parse(init.body) }
}

it('covers the report endpoints', async () => {
  await reportsApi.get(8)
  expect(lastCall()).toMatchObject({ url: '/api/reports/8/', method: 'GET' })
  await reportsApi.markRead(8, 5)
  expect(lastCall()).toEqual({ url: '/api/reports/8/read/', method: 'POST', body: { package: 5 } })
  await reportsApi.feedback(8, '加上误差条', 5)
  expect(lastCall()).toEqual({ url: '/api/reports/8/feedback/', method: 'POST', body: { content: '加上误差条', package: 5 } })
  await reportsApi.remindMissing('2026-12-14')
  expect(lastCall()).toEqual({ url: '/api/reports/remind-missing/', method: 'POST', body: { week_start: '2026-12-14' } })
  await reportsApi.owed()
  expect(lastCall()).toMatchObject({ url: '/api/reports/owed/', method: 'GET' })
  await reportsApi.owed(3)
  expect(lastCall()).toMatchObject({ url: '/api/reports/owed/?owner=3', method: 'GET' })
  await reportsApi.reporters()
  expect(lastCall()).toMatchObject({ url: '/api/reports/reporters/', method: 'GET' })
  await reportsApi.setReporters([{ id: 3, required: false }])
  expect(lastCall()).toEqual({ url: '/api/reports/reporters/', method: 'PATCH', body: [{ id: 3, required: false }] })
  await reportsApi.digest('2026-12-14')
  expect(lastCall()).toMatchObject({ url: '/api/reports/digest/?week_start=2026-12-14', method: 'GET' })
  expect(reportsApi.pageUrl(5, 0)).toBe('/api/report-packages/5/pages/0/')
  expect(reportsApi.packageUrl(5, 'ppt')).toBe('/api/report-packages/5/ppt/')
  expect(reportsApi.templateUrl).toBe('/api/reports/template/')
})

it('hands in a package, and cancelling stops the request itself', async () => {
  const xhr = { open: vi.fn(), setRequestHeader: vi.fn(), send: vi.fn(), upload: {}, onabort: () => {}, abort: vi.fn(() => xhr.onabort()) }
  vi.stubGlobal('XMLHttpRequest', function () { return xhr })
  const stop = new AbortController()
  const sent = reportsApi.handIn('2026-12-14', new File(['x'], '张三_20261219_成像.zip'), undefined, stop.signal)
  expect(xhr.open).toHaveBeenCalledWith('POST', '/api/reports/package/')
  const form = xhr.send.mock.calls[0]![0] as FormData
  expect([form.get('week_start'), (form.get('file') as File).name]).toEqual(['2026-12-14', '张三_20261219_成像.zip'])
  stop.abort()
  expect(xhr.abort).toHaveBeenCalled()
  await expect(sent).rejects.toMatchObject({ body: { code: 'aborted' } })
})

it('reads a history of more than one page to its end', async () => {
  const page = (id: number, next: string | null) => new Response(JSON.stringify({ count: 2, next, previous: null, results: [{ id }] }))
  fetchMock.mockResolvedValueOnce(page(2, '/api/reports/?page=2')).mockResolvedValueOnce(page(1, null))
  expect((await reportsApi.all(3)).map((r) => r.id)).toEqual([2, 1])
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
    '/api/reports/?owner=3&page=1&page_size=100', '/api/reports/?owner=3&page=2&page_size=100'])
})
