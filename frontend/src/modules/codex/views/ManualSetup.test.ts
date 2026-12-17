import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { expect, it, vi } from 'vitest'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import CodexView from './CodexView.vue'

vi.mock('../api', () => ({ codex: {
  overview: async () => ({
    available: true, models: ['lab/group-model'],
    members: [{ id: 2, active: true, issued: true, suffix: '演练', enabled: true, quota: { period: 'month', amount: 10, used: 2 } }],
  }),
} }))

async function manualSetup() {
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
    expect(page.text()).toContain('模型提供商 → 添加 → 网关或自定义提供商')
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

it('copies separate desktop and command line settings without the personal key', async () => {
  const page = await manualSetup()
  const copy = vi.fn()
  try {
    vi.stubGlobal('navigator', { clipboard: { writeText: copy } })
    for (const summary of page.findAll('summary')) await summary.trigger('click')
    for (const label of ['复制 Mac 启动命令', '复制提供商配置', '复制命令行配置', '复制密钥输入命令', '复制启动命令']) {
      await page.get(`button[aria-label="${label}"]`).trigger('click')
    }
    expect(copy.mock.calls.map(([text]) => text)).toEqual([
      `(printf 'Phase 密钥：' && read -rs PHASE_CODEX_KEY && export PHASE_CODEX_KEY && echo && test -n "$PHASE_CODEX_KEY" && open -a ChatGPT)`,
      `[model_providers.phase]\nname = "Phase"\nbase_url = "${location.origin}/codex/v1"\nenv_key = "PHASE_CODEX_KEY"\nwire_api = "responses"`,
      'model_provider = "phase"\nmodel = "group-model"',
      "printf 'Phase 密钥：' && read -rs PHASE_CODEX_KEY && export PHASE_CODEX_KEY && echo",
      'codex --profile phase',
    ])
    await flushPromises()
    expect(document.querySelectorAll('.el-message--success')).toHaveLength(1)
  } finally {
    vi.unstubAllGlobals()
    page.unmount()
  }
})
