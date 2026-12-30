import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { api, downloadAttachment } from '@/api/client'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import CodexView from './CodexView.vue'

vi.mock('@/api/client', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/client')>(),
  downloadAttachment: vi.fn(),
}))

afterEach(() => { vi.mocked(downloadAttachment).mockClear(); vi.restoreAllMocks(); vi.unstubAllGlobals(); document.body.innerHTML = '' })

async function manualSetup(windows = false, issued = true, state = {}, macAvailable = false, handoff = false) {
  vi.spyOn(api, 'get').mockResolvedValue({
    available: true, windows, mac: macAvailable, handoff,
    members: [{ id: 2, active: true, issued, suffix: issued ? '演练' : '', enabled: true, quota: { period: 'week', amount: 10, used: 2 }, ...state }],
  })
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 2, codex_enabled: true } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/codex', component: CodexView },
    { path: '/ai/mine', name: 'my-usage', component: { template: '<div>记录</div>' } },
  ] })
  await router.push('/codex')
  // ElDialog releases its contents in the transition's after-leave hook.
  const page = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router], stubs: { transition: false } }, attachTo: document.body })
  await flushPromises()
  async function mac() {
    await page.get('input[value="mac"]').setValue()
    await flushPromises()
  }
  async function manage(action: string) {
    await page.get('button[aria-label="管理个人密钥"]').trigger('click')
    await flushPromises()
    const items = document.querySelectorAll<HTMLElement>('.el-dropdown-menu__item')
    Array.from(items).find(i => i.textContent?.trim() === action)!.click()
    await flushPromises()
  }
  return { page, mac, manage, router }
}

it.each(['retry', 'review', ''])('only offers key issuance when a pending first use can resume (%s)', async first_use => {
  const { page } = await manualSetup(false, false, { first_use, sync_pending: true, operator_required: true })
  try {
    const button = page.findAll('button').find(b => b.text() === '领取密钥')!
    expect(button.attributes('disabled') === undefined).toBe(first_use === 'retry')
    if (first_use === 'review') expect(page.text()).toContain('联系运维核对密钥')
  } finally { page.unmount() }
})

it('sets a Mac up with one command and keeps the manual steps for Windows', async () => {
  const { page, mac } = await manualSetup(true)
  try {
    expect(page.text()).toContain('Windows 配置助手')
    expect(page.find('.fields [aria-label="复制接口地址"]').exists()).toBe(false)
    expect(page.find('details [aria-label="复制接口地址"]').exists()).toBe(true)
    expect(page.text()).toContain('模型提供商 → 添加 → 网关或自定义提供商')
    expect(page.text()).toContain('画图和联网搜索需要打开上方的助手')
    expect(page.text()).not.toContain('复制命令')
    await mac()
    expect(page.find('.fields [aria-label="复制接口地址"]').exists()).toBe(true)
    expect(page.text()).not.toContain('Windows 配置助手')
    expect(page.text()).not.toContain('PHASE_CODEX_KEY')
    expect(page.text()).not.toContain('模型提供商 → 添加')
    expect(page.find('details[open]').exists()).toBe(false)
  } finally {
    page.unmount()
  }
})

it('copies the site endpoint and a command that never holds the key', async () => {
  const { page, mac } = await manualSetup()
  const copy = vi.fn()
  try {
    vi.stubGlobal('navigator', { clipboard: { writeText: copy } })
    expect(page.find('[aria-label="下载 Windows 配置助手"]').exists()).toBe(false)
    expect(page.text()).not.toMatch(/命令行配置|可用模型|\.toml|--profile/)
    expect(page.text()).toContain('用户变量')
    await mac()
    await page.get('summary').trigger('click')
    for (const label of ['复制接口地址', '复制 Mac 配置命令']) {
      await page.get(`button[aria-label="${label}"]`).trigger('click')
    }
    await page.findAll('button').find(b => b.text() === '复制命令')!.trigger('click')
    expect(copy.mock.calls.map(([text]) => text)).toEqual([
      `${location.origin}/codex/v1`, ...Array(2).fill(`curl -fsSL ${location.origin}/codex-mac.sh | bash -s ${location.origin}`),
    ])
    await flushPromises()
    expect(document.querySelectorAll('.el-message--success')).toHaveLength(1)
  } finally {
    page.unmount()
  }
})

it('downloads a reusable Windows program independently of rotating the personal key', async () => {
  const { page, manage } = await manualSetup(true)
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
    .mockResolvedValue('confirm' as Awaited<ReturnType<typeof ElMessageBox.confirm>>)
  const post = vi.spyOn(api, 'post').mockResolvedValue({ key: 'mock-private-key' })
  try {
    const download = page.get('button[aria-label="下载 Windows 配置助手"]')
    expect(page.text()).toContain('「本地 Codex」旁的铅笔')
    expect(page.text()).not.toContain('原密钥会保留')
    for (let i = 0; i < 2; i++) {
      if (i) vi.stubGlobal('location', new URL('https://phase.invalid:8443/codex?ignored=1'))
      await download.trigger('click')
      await flushPromises()
    }
    vi.unstubAllGlobals()
    expect(downloadAttachment).toHaveBeenCalledTimes(2)
    expect(page.text()).toContain('原密钥会保留')
    expect(downloadAttachment).toHaveBeenCalledWith('/api/codex/assistant/', 'PhaseCodex.exe')
    expect(downloadAttachment).toHaveBeenCalledWith('/api/codex/assistant/', 'PhaseCodex (phase.invalid_8443).exe')
    expect(confirm).not.toHaveBeenCalled()
    await manage('换新密钥')
    expect(post).not.toHaveBeenCalled()
    await manage('换新密钥')
    expect(post).toHaveBeenCalledExactlyOnceWith('/api/codex/key/', { replace: true })
    expect(page.text()).not.toContain('原密钥会保留')
    expect(downloadAttachment).toHaveBeenCalledTimes(2)
    const key = page.get<HTMLInputElement>('input[aria-label="个人密钥"]')
    expect(key.element.value).toBe('mock-private-key')
    expect(page.text()).toContain('只显示一次，复制后到助手里点铅笔换上。')
    const close = page.findAll('button').find(b => b.text() === '关闭')!
    confirm.mockClear().mockRejectedValueOnce('cancel')
    await close.trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledOnce()
    expect(page.get<HTMLInputElement>('input[aria-label="个人密钥"]').element.value).toBe('mock-private-key')
    await close.trigger('click')
    await vi.waitFor(() => expect(page.find('input[aria-label="个人密钥"]').exists()).toBe(false))
  } finally {
    page.unmount()
  }
})

it('downloads the Mac app without issuing or embedding a key and keeps platform hints separate', async () => {
  vi.stubGlobal('location', new URL('https://phase.invalid:8443/codex?ignore=private#history'))
  const { page, mac } = await manualSetup(true, false, {}, true)
  const post = vi.spyOn(api, 'post')
  try {
    await mac()
    expect(page.find('[aria-label="下载 Windows 配置助手"]').exists()).toBe(false)
    expect(page.find('.fields [aria-label="复制接口地址"]').exists()).toBe(true)
    expect(page.find('a[href^="phasecodex:"]').exists()).toBe(false)
    for (let i = 0; i < 2; i++) {
      await page.get('button[aria-label="下载 Mac 配置助手"]').trigger('click')
      await flushPromises()
    }
    expect(downloadAttachment).toHaveBeenCalledTimes(2)
    expect(downloadAttachment).toHaveBeenCalledWith('/api/codex/assistant/mac/', 'PhaseCodex.zip')
    expect(page.get('a[href^="phasecodex:"]').attributes('href')).toBe('phasecodex://setup?site=https%3A%2F%2Fphase.invalid%3A8443')
    await page.get('input[value="windows"]').setValue()
    expect(page.text()).not.toContain('解压')
    expect(page.text()).not.toContain('下一步')
    expect(post).not.toHaveBeenCalled()
  } finally { page.unmount() }
})

it('offers a Mac download for remote-only members, even without a Windows build', async () => {
  const { page } = await manualSetup(false, false, { enabled: false }, true, true)
  try {
    expect(page.text()).toContain('只用远程')
    expect(page.text()).not.toContain('领取密钥')
    expect(page.find('input[value="windows"]').exists()).toBe(false)
    await page.get('button[aria-label="下载 Mac 配置助手"]').trigger('click')
    await flushPromises()
    expect(downloadAttachment).toHaveBeenCalledWith('/api/codex/assistant/mac/', 'PhaseCodex.zip')
  } finally { page.unmount() }
})

it('keeps one grant across systems and opens the personal usage page with a return path', async () => {
  const { page, mac, router } = await manualSetup(true, false)
  const post = vi.spyOn(api, 'post').mockResolvedValue({ key: 'mock-private-key' })
  try {
    await mac()
    expect(post).not.toHaveBeenCalled()
    expect(api.get).toHaveBeenCalledOnce()
    expect(page.text()).toContain('本周用量')
    expect(page.text()).toContain('$2.00 / $10.00')
    await page.findAll('button').find(b => b.text() === '领取密钥')!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledExactlyOnceWith('/api/codex/key/', { replace: false })
    expect(page.get('input[aria-label="个人密钥"]').attributes('type')).toBe('password')
    expect(page.text()).toContain('只显示一次，复制后按「查看 Mac 配置步骤」填入。')
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn() } })
    const confirm = vi.spyOn(ElMessageBox, 'confirm')
    await page.findAll('button').find(b => b.text() === '复制密钥')!.trigger('click')
    await flushPromises()
    await page.findAll('button').find(b => b.text() === '关闭')!.trigger('click')
    expect(confirm).not.toHaveBeenCalled()
    await vi.waitFor(() => expect(page.find('input[aria-label="个人密钥"]').exists()).toBe(false))
    await page.findAll('button').find(b => b.text() === '用量明细')!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/ai/mine?from=codex')
  } finally {
    page.unmount()
  }
})

it('confirms revocation separately from refreshing the personal key', async () => {
  const { page, manage } = await manualSetup(true)
  vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
    .mockResolvedValue('confirm' as Awaited<ReturnType<typeof ElMessageBox.confirm>>)
  const revoke = vi.spyOn(api, 'delete').mockResolvedValue({ synced: true })
  try {
    await manage('撤销密钥')
    expect(revoke).not.toHaveBeenCalled()
    await manage('撤销密钥')
    expect(revoke).toHaveBeenCalledExactlyOnceWith('/api/codex/key/')
  } finally {
    page.unmount()
  }
})
