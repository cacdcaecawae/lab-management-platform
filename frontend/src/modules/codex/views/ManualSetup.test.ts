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

afterEach(() => { vi.restoreAllMocks() })

async function manualSetup(windows = false) {
  vi.spyOn(api, 'get').mockResolvedValue({
    available: true, windows, handoff: false,
    members: [{ id: 2, active: true, issued: true, suffix: '演练', enabled: true, quota: { period: 'month', amount: 10, used: 2 } }],
  })
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 2, codex_enabled: true } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/codex', component: CodexView }] })
  await router.push('/codex')
  // ElDialog releases its contents in the transition's after-leave hook.
  const page = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router], stubs: { transition: false } } })
  await flushPromises()
  await page.get('.el-collapse-item__header').trigger('click')
  return page
}

it('opens the Mac walkthrough on demand and releases the player on close', async () => {
  const page = await manualSetup()
  try {
    // numbered in the order a new member follows: the key, then the manual setup under 配置 Codex
    const steps = page.findAll('.steps > li')
    expect(steps.map(s => s.get('h3').text())).toEqual(['领取个人密钥', '配置 Codex'])
    expect(steps[1]!.text()).toContain('模型提供商 → 添加 → 网关或自定义提供商')
    expect(page.find('details[open]').exists()).toBe(false)
    expect(page.find('video').exists()).toBe(false)
    await page.findAll('button').find(b => b.text() === '播放 Mac 设置演示')!.trigger('click')
    await flushPromises()
    const video = page.get('video')
    expect(video.attributes('src')).toContain('codex-mac.mp4')
    expect(video.element.controls).toBe(true)
    expect(video.element.playsInline).toBe(true)
    await page.get('.el-dialog__headerbtn').trigger('click')
    await vi.waitFor(() => expect(page.find('video').exists()).toBe(false))
  } finally {
    page.unmount()
  }
})

it('copies only the site endpoint, the environment variable name and a one-launch prompt', async () => {
  const page = await manualSetup()
  const copy = vi.fn()
  try {
    vi.stubGlobal('navigator', { clipboard: { writeText: copy } })
    expect(page.find('[aria-label="下载 Windows 配置助手"]').exists()).toBe(false)
    expect(page.text()).not.toMatch(/命令行配置|可用模型|\.toml|--profile/)
    await page.get('summary').trigger('click')
    for (const label of ['复制接口地址', '复制变量名', '复制 Mac 启动命令']) {
      await page.get(`button[aria-label="${label}"]`).trigger('click')
    }
    expect(copy.mock.calls.map(([text]) => text)).toEqual([
      `${location.origin}/codex/v1`, 'PHASE_CODEX_KEY',
      `(printf 'Phase 密钥：' && read -rs PHASE_CODEX_KEY && export PHASE_CODEX_KEY && echo && test -n "$PHASE_CODEX_KEY" && open -a ChatGPT)`,
    ])
    await flushPromises()
    expect(document.querySelectorAll('.el-message--success')).toHaveLength(1)
  } finally {
    vi.unstubAllGlobals()
    page.unmount()
  }
})

it('downloads a reusable Windows program independently of rotating the personal key', async () => {
  const page = await manualSetup(true)
  expect(page.findAll('.steps > li')[1]!.find('button[aria-label="下载 Windows 配置助手"]').exists()).toBe(true)
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
    .mockResolvedValue('confirm' as Awaited<ReturnType<typeof ElMessageBox.confirm>>)
  const post = vi.spyOn(api, 'post').mockResolvedValue({ key: 'mock-private-key' })
  try {
    const download = page.get('button[aria-label="下载 Windows 配置助手"]')
    for (let i = 0; i < 2; i++) {
      await download.trigger('click')
      await flushPromises()
    }
    expect(downloadAttachment).toHaveBeenCalledTimes(2)
    expect(downloadAttachment).toHaveBeenCalledWith('/api/codex/assistant/', 'PhaseCodex.exe')
    expect(confirm).not.toHaveBeenCalled()
    const refresh = page.get('button[aria-label="刷新密钥"]')
    await refresh.trigger('click')
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    await refresh.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledExactlyOnceWith('/api/codex/key/', { replace: true })
    expect(downloadAttachment).toHaveBeenCalledTimes(2)
    const key = page.get<HTMLInputElement>('input[aria-label="个人密钥"]')
    expect(key.element.value).toBe('mock-private-key')
    await page.findAll('button').find(b => b.text() === '关闭')!.trigger('click')
    await vi.waitFor(() => expect(key.element.value).toBe(''))
  } finally {
    page.unmount()
  }
})
