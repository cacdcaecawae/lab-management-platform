import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, downloadAttachment, withQuery } from './client'

afterEach(() => vi.unstubAllGlobals())

function stubFetch(status: number, body: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(new Response(body === null ? null : JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

describe('api client', () => {
  it('drops empty query values', () => {
    expect(withQuery('/api/x/', { a: 1, b: '', c: undefined, d: null, e: 'y' })).toBe('/api/x/?a=1&e=y')
  })

  it('sends the csrf cookie on unsafe requests', async () => {
    document.cookie = 'csrftoken=abc123'
    const fetchMock = stubFetch(200, { ok: true })
    await api.post('/api/x/', { a: 1 })
    const init = fetchMock.mock.calls[0][1]
    expect(init.headers['X-CSRFToken']).toBe('abc123')
    expect(init.body).toBe('{"a":1}')
  })

  it('throws ApiError with the uniform error body', async () => {
    stubFetch(400, { code: 'validation_error', message: '提交的数据有误', errors: { name: ['必填'] } })
    const err = (await api.get('/api/x/').catch((e) => e)) as ApiError
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(400)
    expect(err.body.errors?.name).toEqual(['必填'])
  })

  it('returns undefined for 204', async () => {
    stubFetch(204, null)
    await expect(api.delete('/api/x/1/')).resolves.toBeUndefined()
  })
})

describe('auth expiry', () => {
  it('calls the auth handler for expired sessions but not for /me/', async () => {
    const { authRequired } = await import('./client')
    const handler = vi.fn()
    authRequired.handler = handler
    stubFetch(403, { code: 'not_authenticated', message: '未登录' })
    await api.get('/api/projects/').catch(() => {})
    expect(handler).toHaveBeenCalledWith('not_authenticated')
    handler.mockClear()
    stubFetch(403, { code: 'not_authenticated', message: '未登录' })
    await api.get('/api/auth/me/').catch(() => {})
    expect(handler).not.toHaveBeenCalled()
    authRequired.handler = undefined
  })
})

describe('bounded exports', () => {
  it('sends authorization-changing downloads as CSRF-protected POSTs without putting data in the URL', async () => {
    document.cookie = 'csrftoken=test-token'
    const fetch = vi.fn().mockResolvedValue(new Response('', { status: 409 }))
    vi.stubGlobal('fetch', fetch)
    await expect(downloadAttachment('/api/setup/', 'test.zip', undefined, { replace: false })).rejects.toMatchObject({ status: 409 })
    expect(fetch).toHaveBeenCalledWith('/api/setup/', expect.objectContaining({
      method: 'POST', credentials: 'same-origin', body: '{"replace":false}',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': 'test-token' },
    }))
    document.cookie = 'csrftoken=; Max-Age=0'
  })

  it('surfaces the server hint without trying to download an error', async () => {
    const body = { code: 'too_large_for_zip', message: '请缩小筛选范围或只导出 Excel。' }
    stubFetch(413, body)
    await expect(downloadAttachment('/api/export/', '清单.zip')).rejects.toMatchObject({ status: 413, body })
  })

  it('rejects a successful HTML response without an attachment', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html></html>')))
    await expect(downloadAttachment('/api/export/', '清单.zip')).rejects.toBeInstanceOf(ApiError)
  })

  it('keeps the dated file name and releases the temporary download URL', async () => {
    const name = '成果清单与全文-20261215.zip'
    const headers = { 'Content-Disposition': "attachment; filename*=utf-8''" + encodeURIComponent(name) }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('zip', { headers })))
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', { createObjectURL: () => 'blob:archive', revokeObjectURL })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    vi.useFakeTimers()
    try {
      await downloadAttachment('/api/export/', '清单.zip')
      expect(click.mock.instances[0]).toMatchObject({ download: name, href: 'blob:archive' })
      vi.runAllTimers()
      expect(revokeObjectURL).toHaveBeenCalledWith('blob:archive')
    } finally {
      click.mockRestore()
      vi.useRealTimers()
    }
  })
})
