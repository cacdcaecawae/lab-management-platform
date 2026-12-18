import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import type { AIHealth } from '@/utils/aiStatus'
import { systemApi, type AIService } from '../api'
import SystemAI from './SystemAI.vue'

const model = 'demo/sample'
const url = 'http://magpie:3425/v1'
const panel = (managed: boolean): AIService => ({
  revision: 4, enabled: null, managed, local_url: url,
  options: {
    url, models: managed ? [model] : [], groups: [], search: false, pool: '',
    handoff_groups: [], interval: managed ? 15 : 0, monitor_model: managed ? model : '',
  },
  groups: [{ id: '1', name: '测试组' }], has_web_key: managed, has_admin_key: managed,
  documents: false, intervals: [5, 15, 30, 60],
})
const health = (): AIHealth => ({
  revision: 4, configured: true, model, interval: 15, as_of: '2026-12-01T12:00:00Z', next_at: '2026-12-01T12:05:00Z', late: false,
  samples: [
    { started_at: '2026-12-01T11:35:00Z', model, status: 'limited', latency_ms: 400 },
    { started_at: '2026-12-01T11:50:00Z', model, status: 'ok', latency_ms: 1200 },
  ],
  manual: { started_at: '2026-12-01T11:25:00Z', model, status: 'ok', latency_ms: 42 },
})

afterEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

async function open(managed = true, status = health()) {
  const config = panel(managed)
  vi.spyOn(systemApi, 'ai').mockResolvedValue(config)
  const read = vi.spyOn(systemApi, 'health').mockResolvedValue(status)
  const tryModel = vi.spyOn(systemApi, 'probe').mockResolvedValue(health().manual!)
  const schedule = vi.spyOn(systemApi, 'schedule').mockResolvedValue(config)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/system/ai', component: SystemAI }, { path: '/system/modules', name: 'system-modules', component: {} }],
  })
  await router.push('/system/ai')
  const wrapper = mount(RouterView, { attachTo: document.body, global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  const button = (name: string) => wrapper.findAll('button').find(b => b.attributes('aria-label') === name || b.text() === name)!
  return { wrapper, button, read, tryModel, schedule }
}

it('reads status without inference and flags a mixed hour even after recovery', async () => {
  const { wrapper, read, tryModel, schedule } = await open()
  expect(read).toHaveBeenCalledTimes(1)
  expect(tryModel).not.toHaveBeenCalled()
  expect(schedule).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('50%')
  expect(wrapper.text()).toContain('1.20 秒')
  expect(wrapper.text()).toContain('42 ms')
  expect(wrapper.findAll('.timeline span')).toHaveLength(24)
  expect(wrapper.get('.timeline .failed').attributes('aria-label')).toContain('检测 2 次，失败 1 次')
  expect(wrapper.get('.health .status-tag').text()).toBe('正常')
  wrapper.unmount()
})

it('marks the monitor overdue instead of claiming that an old success is current', async () => {
  const { wrapper, button, schedule } = await open(true, { ...health(), late: true })
  expect(wrapper.get('.health .status-tag').text()).toBe('检测逾期')
  await button('停止检测').trigger('click')
  expect(schedule).toHaveBeenCalledWith(expect.objectContaining({ revision: 4, interval: 0, confirm: false }))
  wrapper.unmount()
})

it('shows daily request count and waits for explicit confirmation', async () => {
  const { wrapper, button, schedule } = await open()
  await button('调整').trigger('click')
  await flushPromises()
  expect(document.body.textContent).toContain('预计每天发送 96 次试问')
  const choices = document.querySelectorAll<HTMLElement>('.el-radio-button')
  choices[0]!.click()
  await flushPromises()
  expect(document.body.textContent).toContain('预计每天发送 288 次试问')
  expect(schedule).not.toHaveBeenCalled()
  document.querySelector<HTMLButtonElement>('.el-dialog .el-button--primary')!.click()
  await flushPromises()
  expect(schedule).toHaveBeenCalledWith({ revision: 4, model, interval: 5, confirm: true })
  wrapper.unmount()
})

it('discovers multiple models without a selector and forgets typed keys on host change', async () => {
  const { wrapper, button, tryModel, schedule } = await open(false)
  const check = vi.spyOn(systemApi, 'checkAI').mockResolvedValue({
    web: { models: [], status: 'unset', pools: [], latency_ms: null },
    admin: { models: [model, 'demo/new'], status: 'ok', latency_ms: 9, pools: [] },
  })
  const save = vi.spyOn(systemApi, 'saveAI').mockResolvedValue(panel(true))
  expect(wrapper.text()).not.toContain('本地 Codex 模型')
  const key = wrapper.get('input[aria-label="网关管理密钥"]')
  await key.setValue(crypto.randomUUID())
  await button('检查连接').trigger('click')
  await flushPromises()
  expect(check).toHaveBeenCalledTimes(1)
  expect(check.mock.calls[0]![0]).not.toHaveProperty('models')
  expect(wrapper.text()).not.toContain(model)
  expect(wrapper.text()).not.toContain('改用统一额度')
  expect(save).not.toHaveBeenCalled()
  expect(tryModel).not.toHaveBeenCalled()
  expect(schedule).not.toHaveBeenCalled()
  await wrapper.findAll('.el-radio-button')[1]!.trigger('click')
  await flushPromises()
  expect((key.element as HTMLInputElement).value).toBe('')
  expect(button('检查连接').attributes('disabled')).toBeDefined()
  wrapper.unmount()
})

it('only sends one manual probe after confirmation from the refresh icon', async () => {
  const { wrapper, button, tryModel, read } = await open()
  try {
    expect(button('试问一次').text()).toBe('')
    await button('试问一次').trigger('click')
    await flushPromises()
    expect(tryModel).not.toHaveBeenCalled()
    document.querySelector<HTMLButtonElement>('.el-dialog .el-button--primary')!.click()
    await flushPromises()
    expect(tryModel).toHaveBeenCalledExactlyOnceWith({ revision: 4, model, confirm: true })
    expect(read).toHaveBeenCalledTimes(2)
  } finally { wrapper.unmount() }
})

it('saves a single gateway without selecting a model or prechecking the directory', async () => {
  const { wrapper, button } = await open(false)
  const check = vi.spyOn(systemApi, 'checkAI')
  const save = vi.spyOn(systemApi, 'saveAI').mockResolvedValue(panel(true))
  const secret = crypto.randomUUID()
  await wrapper.get('input[aria-label="网关管理密钥"]').setValue(secret)
  await button('保存').trigger('click')
  await flushPromises()
  expect(check).not.toHaveBeenCalled()
  expect(save).toHaveBeenCalledExactlyOnceWith({
    url, groups: [], handoff_groups: [], pool: '', search: false,
    revision: 4, web_key: '', admin_key: secret, sync_catalog: false,
  })
  expect(wrapper.text()).not.toContain(secret)
  wrapper.unmount()
})
