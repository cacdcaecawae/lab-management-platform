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
    members: [{ id: 2, active: true, issued: true, suffix: '演练', monthly_tokens: 10 }],
  }),
} }))

it('copies separate provider and profile settings without the personal key', async () => {
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 2, codex_enabled: true } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/codex', component: CodexView }] })
  await router.push('/codex')
  const copy = vi.fn()
  const page = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  try {
    await flushPromises()
    vi.stubGlobal('navigator', { clipboard: { writeText: copy } })
    await page.get('.el-collapse-item__header').trigger('click')
    expect(page.text()).toContain('模型提供商 → 添加 → 网关或自定义提供商')
    expect(page.text()).toContain('已有对话各用原提供商')
    for (const label of ['复制提供商配置', '复制命令行配置', '复制 Mac 密钥输入命令', '复制启动命令']) {
      await page.get(`button[aria-label="${label}"]`).trigger('click')
    }
    expect(copy.mock.calls.map(([text]) => text)).toEqual([
      `[model_providers.phase]\nname = "Phase"\nbase_url = "${location.origin}/codex/v1"\nenv_key = "PHASE_CODEX_KEY"\nwire_api = "responses"`,
      'model_provider = "phase"\nmodel = "group-model"',
      expect.stringMatching(/^read -rs 'PHASE_CODEX_KEY\?.+' && export PHASE_CODEX_KEY && echo$/),
      'codex --profile phase',
    ])
    await flushPromises()
    expect(document.querySelectorAll('.el-message--success')).toHaveLength(1)
  } finally {
    vi.unstubAllGlobals()
    page.unmount()
  }
})
