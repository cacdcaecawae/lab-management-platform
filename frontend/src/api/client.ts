// Thin fetch wrapper. Session cookie auth: same origin, cookies sent automatically;
// unsafe methods carry the csrftoken cookie in X-CSRFToken (Django CSRF protection).

export interface ApiErrorBody {
  code: string
  message: string
  site_key?: string
  // usually a list of messages per field; nested serializers send objects instead (see normalizeErrors)
  errors?: Record<string, string[]>
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public body: ApiErrorBody,
  ) {
    super(body.message)
  }
}

export interface Page<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export type Query = Record<string, string | number | boolean | undefined | null>

// Set by the router for session and permission changes.
export const authRequired: {
  handler?: (code: string) => void
  modulesChanged?: () => void
  verifySession?: (token?: string) => void
} = {}

export function csrfCookie(): string {
  return document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)?.[1] ?? ''
}

// Also used by streaming requests and XMLHttpRequest uploads.
export function csrfToken(): string {
  const token = csrfCookie()
  authRequired.verifySession?.(token)
  return token
}

export function withQuery(path: string, query?: Query): string {
  if (!query) return path
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== '') params.set(k, String(v))
  const qs = params.toString()
  return qs ? `${path}?${qs}` : path
}

async function request<T>(method: string, path: string, body?: unknown, query?: Query, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  let payload: BodyInit | undefined
  if (body instanceof FormData) payload = body
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  if (method !== 'GET') headers['X-CSRFToken'] = csrfToken()
  const init: RequestInit = { method, headers, body: payload, credentials: 'same-origin' }
  if (signal) init.signal = signal
  const res = await checkedFetch(path, init, query)
  // WebKit can resolve the first 204 one task before document.cookie exposes the new token.
  if (path === '/api/auth/csrf/' && !csrfCookie()) await new Promise(resolve => setTimeout(resolve, 0))
  if (res.status === 204) return undefined as T
  return res.json().catch(() => null)
}

export async function checkedFetch(path: string, init: RequestInit, query?: Query) {
  if (path !== '/api/auth/me/' && (!init.method || init.method === 'GET')) authRequired.verifySession?.()
  const res = await fetch(withQuery(path, query), init)
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    // Non-JSON errors come from Nginx (e.g. 429 login rate limit, 413 body too large).
    const message = res.status === 429 ? '尝试次数过多，请一分钟后再试' : `请求失败（${res.status}）`
    const fallback: ApiErrorBody = { code: `http_${res.status}`, message }
    const error = new ApiError(res.status, data && typeof data.code === 'string' ? data : fallback)
    // /me/ is how the auth store asks "am I logged in?", so its 403 is an answer, not an expiry.
    const authCodes = ['not_authenticated', 'password_change_required']
    if (error.body.code === 'module_disabled') authRequired.modulesChanged?.()
    if (res.status === 403 && authCodes.includes(error.body.code) && path !== '/api/auth/me/') {
      authRequired.handler?.(error.body.code)
    }
    throw error
  }
  return res
}

// Only for size-limited exports. An ordinary download would replace the page with a JSON error.
export async function downloadAttachment(path: string, fallbackName: string, signal?: AbortSignal) {
  const res = await checkedFetch(path, { credentials: 'same-origin', signal })
  const disposition = res.headers.get('Content-Disposition') ?? ''
  if (!/^attachment\b/i.test(disposition)) {
    throw new ApiError(res.status, { code: 'missing_attachment', message: '没有收到导出文件，请重试' })
  }
  const link = document.createElement('a')
  const encoded = disposition.match(/filename\*=utf-8''([^;]+)/i)?.[1]
  link.download = encoded ? decodeURIComponent(encoded) : fallbackName
  const url = URL.createObjectURL(await res.blob())
  try {
    link.href = url
    link.click()
  } finally {
    // Give the browser time to start reading the blob.
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

export const api = {
  get: <T>(path: string, query?: Query, signal?: AbortSignal) => request<T>('GET', path, undefined, query, signal),
  post: <T>(path: string, body?: unknown, signal?: AbortSignal) => request<T>('POST', path, body, undefined, signal),
  put: <T>(path: string, body: unknown) => request<T>('PUT', path, body),
  patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body),
  delete: <T = void>(path: string) => request<T>('DELETE', path),
}
