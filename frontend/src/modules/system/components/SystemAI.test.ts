import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import ElementPlus, { ElMessageBox, ElSelect } from 'element-plus'
import { api, ApiError } from '@/api/client'
import type { AIHealth } from '@/utils/aiStatus'
import { systemApi, type AIService, type FirstUseHold } from '../api'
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
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

async function open(managed = true, status = health(), holds: FirstUseHold[] = [], path = '/system/ai?tab=health') {
  const config = panel(managed)
  config.groups.push({ id: '2', name: '二组' })
  vi.spyOn(systemApi, 'firstUseHolds').mockResolvedValue(holds)
  vi.spyOn(systemApi, 'ai').mockResolvedValue(config)
  const read = vi.spyOn(systemApi, 'health').mockResolvedValue(status)
  const tryModel = vi.spyOn(systemApi, 'probe').mockResolvedValue(health().manual!)
  const schedule = vi.spyOn(systemApi, 'schedule').mockResolvedValue(config)
  vi.spyOn(systemApi, 'modelChecks').mockResolvedValue({ configured: false })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/system/ai', component: SystemAI }, { path: '/system/modules', name: 'system-modules', component: {} }],
  })
  await router.push(path)
  const wrapper = mount(RouterView, { attachTo: document.body, global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  const button = (name: string) => wrapper.findAll('button').find(b => b.attributes('aria-label') === name || b.text() === name)!
  return { wrapper, button, read, tryModel, schedule }
}

it('ranks groups, drills into members and keeps the selected group on the management tab', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const people = [
    { id: 7, group_id: '1', name: '甲', tokens: 12 }, { id: 8, group_id: '2', name: '甲', tokens: 32 },
    { id: 9, group_id: '1', name: '乙', tokens: 11 },
  ]
  const get = vi.spyOn(api, 'get').mockResolvedValueOnce({
    to: '2026-12-17', as_of: '2026-12-17T11:15:00Z', incomplete: false, accounts: [],
    members: people.map(m => ({ ...m, days: [{ date: '2026-12-17', tokens: m.tokens, cost: 1 }],
      hours: [{ tokens: m.tokens, cost: 1 }], models: [], quota: null, unpriced: 0 })),
  }).mockResolvedValueOnce({
    available: true, members: people.map(m => ({ ...m, group_open: m.id !== 9, active: true, enabled: false })),
  })
  const { wrapper, tryModel } = await open(true, health(), [], '/system/ai')
  try {
    expect(wrapper.findAll('[role=tab]').map(t => t.text())).toEqual(['总览', '成员管理', '服务健康', '连接设置'])
    expect(wrapper.get('.group-filter').text()).toContain('全部课题组')
    expect(wrapper.get('.sums').text()).toContain('55')
    expect(wrapper.findAll('.groups strong').map(r => r.text())).toEqual(['32', '23'])
    await wrapper.get('.groups button').trigger('click')
    expect(wrapper.get('.group-filter').text()).toContain('二组')
    expect(wrapper.findAll('.rank button')).toHaveLength(1)
    expect(wrapper.get('.sums').text()).toContain('32')
    await wrapper.findAll('[role=tab]')[1]!.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.keys tbody tr')).toHaveLength(1)
    expect(wrapper.get('.keys tbody').text()).toContain('二组')
    await wrapper.get('.batch input').setValue(true)
    wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', '')
    await flushPromises()
    expect(wrapper.get('.batch').text()).toContain('全选')
    expect(wrapper.findAll('.keys tbody tr')).toHaveLength(3)
    expect(wrapper.findAll('.keys tbody tr')[2]!.get('input[type=checkbox]').attributes('disabled')).toBeDefined()
    expect(get.mock.calls.map(call => call[0])).toEqual(['/api/system/ai/dashboard/', '/api/system/ai/overview/'])
    expect(tryModel).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})

it('refreshes group names and new choices without losing the selected member filter', async () => {
  const row = { id: 7, group_id: '1', name: '学生甲', active: true, enabled: false }
  vi.spyOn(api, 'get').mockResolvedValue({ available: true, members: [row, { ...row, id: 8, group_id: '2' }] })
  const { wrapper, button } = await open(true, health(), [], '/system/ai?tab=keys')
  try {
    wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', '1')
    await flushPromises()
    expect(wrapper.get('.keys tbody').text()).toContain('测试组')
    const groups = [{ id: '1', name: '振动组' }, { id: '2', name: '二组' }, { id: '3', name: '新组' }]
    vi.mocked(systemApi.ai).mockRejectedValueOnce(new Error()).mockResolvedValueOnce({ ...panel(false), groups })
    await button('刷新数据').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('网络错误')
    expect(wrapper.get('.keys tbody').text()).toContain('测试组')
    await button('重试').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('网络错误')
    expect(wrapper.findAll('.keys tbody tr')).toHaveLength(1)
    expect(wrapper.get('.keys tbody').text()).toContain('振动组')
    expect(wrapper.get('.group-filter').text()).toContain('振动组')
    expect(wrapper.get('.group-filter').text()).not.toContain('测试组')
    expect(document.body.textContent).toContain('新组')
  } finally { wrapper.unmount() }
})

it('reads status without inference and flags a mixed hour even after recovery', async () => {
  const { wrapper, read, tryModel, schedule } = await open()
  expect(wrapper.text()).not.toContain('首次开通待核对')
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

const holds = [
  { id: 7, member: '甲', group: '测试组', label: 'Phase-abc', stage: 'create', revision: 'one' },
  { id: 9, member: '乙', group: '二组', label: 'Phase-def', stage: 'limit', revision: 'two' },
] satisfies FirstUseHold[]

it('requires a fresh confirmation for the selected first use and sends only its revision once', async () => {
  const { wrapper, button, tryModel } = await open(true, health(), holds)
  const post = vi.spyOn(api, 'post').mockResolvedValue({ ok: true })
  vi.mocked(systemApi.firstUseHolds).mockResolvedValue(holds.slice(0, 1))
  const check = () => document.querySelector<HTMLInputElement>('.el-dialog input[type=checkbox]')!
  const submit = () => document.querySelector<HTMLButtonElement>('.el-dialog .el-button--primary')!
  try {
    expect(wrapper.text()).toContain('首次开通待核对')
    await button('核对 甲').trigger('click')
    await flushPromises()
    check().click()
    await button('取消').trigger('click')
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    await button('核对 乙').trigger('click')
    await flushPromises()
    const dialog = document.querySelector('.el-dialog')!.textContent!
    for (const text of ['二组', '乙', 'Phase-def', '设置额度', '旧请求', '重复']) expect(dialog).toContain(text)
    expect(dialog).not.toContain('Phase-abc')
    expect(submit().disabled).toBe(true)
    check().click()
    await flushPromises()
    submit().click()
    submit().click()
    await flushPromises()
    expect(post).toHaveBeenCalledExactlyOnceWith('/api/system/ai/first-use/9/', { revision: 'two', confirmed: true })
    expect(systemApi.firstUseHolds).toHaveBeenCalledTimes(2)
    expect(systemApi.ai).toHaveBeenCalledTimes(1)
    expect(button('核对 甲')).toBeDefined()
    expect(button('核对 乙')).toBeUndefined()
    expect(tryModel).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})

it('requires another check after a failure and refreshes on conflict without automatic resubmission', async () => {
  const { wrapper, button } = await open(true, health(), holds)
  const post = vi.spyOn(api, 'post')
    .mockRejectedValueOnce(new ApiError(503, { code: 'unavailable', message: '网关未响应' }))
    .mockRejectedValueOnce(new ApiError(409, { code: 'conflict', message: '额度已经变化' }))
  vi.mocked(systemApi.firstUseHolds).mockResolvedValue([])
  try {
    await button('核对 甲').trigger('click')
    await flushPromises()
    const check = document.querySelector<HTMLInputElement>('.el-dialog input[type=checkbox]')!
    const submit = document.querySelector<HTMLButtonElement>('.el-dialog .el-button--primary')!
    for (const error of ['网关未响应', '额度已经变化']) {
      expect(check.checked).toBe(false)
      expect(submit.disabled).toBe(true)
      check.click()
      await flushPromises()
      submit.click()
      await flushPromises()
      expect(document.body.textContent).toContain(error)
    }
    expect(post).toHaveBeenCalledTimes(2)
    expect(systemApi.firstUseHolds).toHaveBeenCalledTimes(2)
    expect(systemApi.ai).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).not.toContain('首次开通待核对')
  } finally { wrapper.unmount() }
})

it('keeps gateway health independent of a failed review list', async () => {
  const { wrapper, button, read } = await open(true, health(), holds)
  vi.spyOn(api, 'post').mockResolvedValue({ ok: true })
  vi.mocked(systemApi.firstUseHolds).mockRejectedValueOnce(new Error('读取失败')).mockResolvedValue([])
  try {
    await button('核对 甲').trigger('click')
    await flushPromises()
    document.querySelector<HTMLInputElement>('.el-dialog input[type=checkbox]')!.click()
    await flushPromises()
    document.querySelector<HTMLButtonElement>('.el-dialog .el-button--primary')!.click()
    await flushPromises()
    expect(wrapper.text()).toContain('开通记录读取失败')
    expect(wrapper.get('.health .status-tag').text()).toBe('正常')
    await button('重试').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('开通记录读取失败')
    expect(read).toHaveBeenCalledTimes(1)
  } finally { wrapper.unmount() }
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

it('reloads the latest revision after a conflict during initial gateway setup', async () => {
  const { wrapper, button, read } = await open(false, health(), [], '/system/ai')
  const get = vi.spyOn(api, 'get').mockResolvedValue({})
  const key = () => wrapper.get<HTMLInputElement>('input[aria-label="网关管理密钥"]')
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  vi.mocked(systemApi.ai).mockResolvedValue({ ...panel(false), revision: 5 })
  const save = vi.spyOn(systemApi, 'saveAI')
    .mockRejectedValueOnce(new ApiError(409, { code: 'conflict', message: '设置已变化' }))
    .mockResolvedValue({ ...panel(true), revision: 6 })
  try {
    await key().setValue(crypto.randomUUID())
    await button('保存').trigger('click')
    await flushPromises()
    expect(button('保存').attributes('disabled')).toBeDefined()
    await button('重新加载').trigger('click')
    await flushPromises()
    expect(button('重新加载')).toBeUndefined()
    expect(key().element.value).toBe('')
    expect(save).toHaveBeenCalledTimes(1)
    await key().setValue(crypto.randomUUID())
    await button('保存').trigger('click')
    await flushPromises()
    expect(save.mock.calls.map(([body]) => body.revision)).toEqual([4, 5])
    expect(read).toHaveBeenCalledTimes(1)
    expect(get.mock.calls.map(([url]) => url)).not.toContain('/api/system/ai/dashboard/')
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
