import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { ApiError } from '@/api/client'
import { systemApi, type ModulePanel } from '../api'
import SystemModules from './SystemModules.vue'

afterEach(() => vi.restoreAllMocks())

async function openPanel() {
  const panel: ModulePanel = {
    enabled: null, revision: 4, defaults: ['projects'], compact_default: false,
    modules: ['ai', 'reports', 'projects', 'codex', 'handoff'].map(key => ({ key, label: key, configured: key !== 'codex' && key !== 'handoff' })),
  }
  vi.spyOn(systemApi, 'modules').mockResolvedValue(panel)
  const save = vi.spyOn(systemApi, 'saveModules').mockImplementation(async body => ({ ...panel, ...body, revision: 5 }))
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/system/modules', component: SystemModules }, { path: '/system/ai', name: 'system-ai', component: {} }],
  })
  await router.push('/system/modules')
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  const button = (name: string) => wrapper.findAll('button').find(b => b.text() === name)!
  const toggle = (key: string) => wrapper.get('#feature-' + key).element as HTMLInputElement
  return { wrapper, save, button, toggle }
}

it('drafts the pilot selection, permits individual changes and restores inherited defaults', async () => {
  const { wrapper, save, button, toggle } = await openPanel()
  expect(toggle('projects').checked).toBe(true)
  await button('只开 AI 和周报').trigger('click')
  expect(toggle('projects').checked).toBe(false)
  expect(toggle('reports').checked && toggle('ai').checked).toBe(true)
  expect(toggle('handoff').disabled).toBe(true)
  toggle('codex').click()
  await flushPromises()
  expect(toggle('handoff').disabled).toBe(false)
  toggle('handoff').click()
  await flushPromises()
  expect(toggle('handoff').checked).toBe(true)
  toggle('codex').click()
  await flushPromises()
  expect(toggle('handoff').checked).toBe(false)
  toggle('projects').click()
  await flushPromises()
  expect(save).not.toHaveBeenCalled()
  await button('保存').trigger('click')
  await flushPromises()
  expect(save).toHaveBeenCalledWith({ enabled: ['ai', 'projects', 'reports'], revision: 4 })
  await button('恢复部署默认').trigger('click')
  await button('保存').trigger('click')
  await flushPromises()
  expect(save).toHaveBeenLastCalledWith({ enabled: null, revision: 5 })
  wrapper.unmount()
})

it('keeps an unsaved choice after a conflict until ops explicitly reloads', async () => {
  const { wrapper, save, button, toggle } = await openPanel()
  save.mockRejectedValueOnce(new ApiError(409, { code: 'modules_changed', message: '已修改' }))
  await button('全选').trigger('click')
  await button('保存').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('其他运维已修改')
  expect(toggle('codex').checked).toBe(true)
  expect(button('保存').attributes('disabled')).toBeDefined()
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  await wrapper.get('button[aria-label="重新加载"]').trigger('click')
  await flushPromises()
  expect(wrapper.text()).not.toContain('其他运维已修改')
  expect(toggle('codex').checked).toBe(false)
  wrapper.unmount()
})
