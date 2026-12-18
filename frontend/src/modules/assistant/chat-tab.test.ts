import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { api, ApiError } from '@/api/client'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import AppLayout from '@/layouts/AppLayout.vue'
import { closeAllTabs, sidebarFolded } from '@/layouts/nav'
import { phone } from '@/layouts/phone'
import { assistant } from './api'
import ChatView from './views/ChatView.vue'

vi.mock('@/composables/useNotificationPolling', () => ({ useNotificationPolling: vi.fn() }))
vi.mock('@/utils/errors', () => ({ showActionError: vi.fn(), showError: vi.fn() }))

afterEach(() => {
  closeAllTabs()
  sidebarFolded.value = false
  phone.value = false
  vi.restoreAllMocks()
  Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
})

const models = [
  { id: 'lab/astra', name: 'Astra', efforts: ['low', 'medium', 'high', 'xhigh', 'max'] },
  { id: 'lab/text', name: 'Text', efforts: [] },
]
const conversation = { id: 17, title: '温度', updated_at: '' }
const turn = { id: 8, question: '温度', answer: '温度 20', model: models[0]!.id, effort: 'max', files: [], sources: [], state: 'done' as const }

async function setup(unavailable = false, chats: typeof conversation[] = []) {
  HTMLElement.prototype.scrollIntoView = vi.fn()
  vi.spyOn(api, 'get').mockResolvedValue({ configured: true, enabled: true, history_days: 14, documents: true, drafts: [] })
  const history = vi.spyOn(assistant, 'history').mockResolvedValue({ count: chats.length, results: chats, previous: null, next: null })
  const catalog = vi.spyOn(assistant, 'catalog').mockResolvedValue(models)
  if (unavailable) catalog.mockRejectedValueOnce(new Error('offline'))
  const open = vi.spyOn(assistant, 'open').mockResolvedValue({ ...conversation, turns: [turn] })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 1, group: { id: 3 }, ai_mode: 'full', codex_enabled: true } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/login', name: 'login', component: { template: '<p />' } },
    { path: '/', component: AppLayout, children: [
      { path: '', name: 'workbench', component: { template: '<p />' } },
      { path: 'ai', name: 'ai', component: ChatView, meta: { title: 'Phase AI' } },
      { path: 'reports/:id', name: 'reports', component: { template: '<p>周报</p>' } },
      { path: 'codex', name: 'codex', component: { template: '<p>Codex</p>' } },
    ] },
  ] })
  await router.push('/ai')
  const wrapper = mount(RouterView, { attachTo: document.body, global: { plugins: [pinia, router, ElementPlus],
    stubs: { SiteSearch: true, AppMenu: true, ProfileDialog: true, PhoneTabBar: true } } })
  const go = async (path: string) => { await router.push(path); await flushPromises() }
  await flushPromises()
  return { wrapper, auth, catalog, open, go, history }
}

it('shows recent chats only on the active AI page in the expanded desktop sidebar, including full mode', async () => {
  const { wrapper, auth, go, open, history } = await setup(false, [conversation])
  const recent = '.side-nav nav[aria-label="最近对话"]'
  try {
    expect(auth.focused).toBe(false)
    expect(wrapper.get(recent).text()).toContain(conversation.title)
    await wrapper.get(recent + ' button').trigger('click')
    await flushPromises()
    expect(open).toHaveBeenCalledWith(conversation.id)
    expect(wrapper.get(recent + ' button').attributes('aria-current')).toBe('true')
    await go('/reports/3')
    expect(wrapper.find(recent).exists()).toBe(false)
    auth.user!.ai_mode = 'ai-reports'
    await go('/ai')
    expect(wrapper.get(recent).text()).toContain(conversation.title)
    phone.value = true
    await flushPromises()
    expect(wrapper.find(recent).exists()).toBe(false)
    expect(wrapper.get('button[aria-label="最近对话"]').isVisible()).toBe(true)
    phone.value = false
    await flushPromises()
    expect(wrapper.get(recent).text()).toContain(conversation.title)
    expect(history).toHaveBeenCalledOnce()
    history.mockResolvedValue({ count: 0, results: [], previous: null, next: null })
    auth.user = { ...auth.user!, id: 2 }
    await flushPromises()
    expect(history).toHaveBeenCalledTimes(2)
    expect(wrapper.find(recent).exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it('loads the first page on first expansion and reuses it until the clock requests all chats', async () => {
  sidebarFolded.value = true
  const chats = Array.from({ length: 9 }, (_, id) => ({ ...conversation, id, title: '实验 ' + id }))
  const { wrapper, history, open } = await setup(false, chats)
  try {
    expect(history).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="展开侧栏"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.recent button[title]')).toHaveLength(8)
    const more = wrapper.get('.recent button:last-child')
    let finish!: () => void
    open.mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ ...chats[0], turns: [turn] })
    }))
    await wrapper.get('.recent button[title]').trigger('click')
    expect(more.attributes('disabled')).toBeDefined()
    finish()
    await flushPromises()
    expect(more.attributes('disabled')).toBeUndefined()
    await wrapper.get('[aria-label="收起侧栏"]').trigger('click')
    expect(wrapper.find('.recent').exists()).toBe(false)
    await wrapper.get('[aria-label="展开侧栏"]').trigger('click')
    await flushPromises()
    expect(history).toHaveBeenCalledOnce()
    await wrapper.get('button[aria-label="最近对话"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.history-row')).toHaveLength(9)
  } finally {
    wrapper.unmount()
  }
})

it('keeps an open phone history drawer when resizing to desktop, without fetching twice', async () => {
  phone.value = true
  const { wrapper, history } = await setup(false, [conversation])
  try {
    expect(history).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="最近对话"]').trigger('click')
    await flushPromises()
    phone.value = false
    await flushPromises()
    expect(wrapper.get('.history-row').isVisible()).toBe(true)
    expect(wrapper.get('.recent').text()).toContain(conversation.title)
    expect(history).toHaveBeenCalledOnce()
  } finally {
    wrapper.unmount()
  }
})

it('keeps the draft and files across records and asks before closing even an inactive chat tab', async () => {
  const { wrapper, go, auth, catalog } = await setup()
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValue('confirm' as never)
  try {
    await wrapper.get('textarea').setValue('私人草稿')
    const accept = wrapper.get('input[type=file]').attributes('accept')
    expect(accept).toContain('.pdf,.doc,.docx')
    const file = new File(['draft'], '读数.txt')
    vi.spyOn(assistant, 'upload').mockResolvedValue({ id: 6, name: file.name, size: 5, pages: 0, truncated: false })
    const picker = wrapper.get('input[type=file]')
    Object.defineProperty(picker.element, 'files', { value: [file] })
    await picker.trigger('change')
    await flushPromises()
    for (let i = 1; i <= 11; i++) await go('/reports/' + i)
    await go('/ai')
    expect(wrapper.get('textarea').element.value).toBe('私人草稿')
    expect(wrapper.text()).toContain(file.name)
    expect(confirm).not.toHaveBeenCalled()
    await go('/codex')
    const unload = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(unload)
    expect(unload.defaultPrevented).toBe(true)
    const close = () => wrapper.get('[aria-label="关闭 Phase AI"]').trigger('click')
    await close()
    await flushPromises()
    expect(confirm).toHaveBeenCalledOnce()
    await close()
    await flushPromises()
    await go('/ai')
    expect(wrapper.get('textarea').element.value).toBe('')
    expect(wrapper.text()).not.toContain(file.name)
    await wrapper.get('textarea').setValue('换号前')
    auth.user = { ...auth.user!, id: 2 }
    await flushPromises()
    expect(wrapper.get('textarea').element.value).toBe('')
    await wrapper.get('textarea').setValue('换组前')
    auth.user.group = { id: 4, name: '新组' }
    await flushPromises()
    expect(wrapper.get('textarea').element.value).toBe('')
    catalog.mockClear()
    auth.user = null
    await flushPromises()
    expect(wrapper.find('textarea').exists()).toBe(false)
    expect(catalog).not.toHaveBeenCalled()
  } finally {
    wrapper.unmount()
  }
})

it.each(['others', 'all'])('keeps a temporarily hidden chat and guards closing %s including that tab', async command => {
  const { wrapper, go, auth } = await setup()
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValue('confirm' as never)
  const close = async () => {
    wrapper.get('header').getComponent({ name: 'ElDropdown' }).vm.$emit('command', command)
    await flushPromises()
  }
  try {
    await wrapper.get('textarea').setValue('草稿')
    await go('/codex')
    auth.user!.modules = ['workbench', 'codex']
    await flushPromises()
    expect(wrapper.find('[aria-label="关闭 Phase AI"]').exists()).toBe(false)
    await close()
    expect(confirm).toHaveBeenCalledOnce()
    auth.user!.modules.push('ai')
    await go('/ai')
    expect(wrapper.get('textarea').element.value).toBe('草稿')
    await go('/codex')
    auth.user!.modules = ['workbench', 'codex']
    await flushPromises()
    await close()
    expect(confirm).toHaveBeenCalledTimes(2)
    auth.user!.modules.push('ai')
    await go('/ai')
    expect(wrapper.get('textarea').element.value).toBe('')
  } finally {
    wrapper.unmount()
  }
})

it('continues one stream offscreen, then revalidates the same chat and forgets an expired transcript', async () => {
  const { wrapper, go, catalog, open, auth } = await setup()
  let finish!: () => void
  const send = vi.spyOn(assistant, 'send').mockImplementation((_body, signal, receive) => new Promise(resolve => {
    receive({ conversation, turn: { ...turn, answer: '', state: 'running' } })
    finish = () => {
      expect(signal.aborted).toBe(false)
      receive({ delta: turn.answer })
      receive({ state: 'done', error: '', sources: [] })
      resolve()
    }
  }))
  try {
    await wrapper.get('textarea').setValue(turn.question)
    await wrapper.get('[aria-label="发送"]').trigger('click')
    await go('/codex')
    await go('/ai')
    expect(open).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('正在生成')
    expect(wrapper.get('.recent').text()).toContain(conversation.title)
    await go('/reports/3')
    auth.user!.modules = ['workbench', 'reports']
    await flushPromises()
    vi.mocked(api.get).mockClear()
    finish()
    await flushPromises()
    expect(catalog).toHaveBeenCalledOnce()
    expect(api.get).not.toHaveBeenCalled()
    auth.user!.modules.push('ai')
    await go('/ai')
    expect(open).toHaveBeenCalledWith(17)
    expect(wrapper.text()).toContain(turn.answer)
    expect(send).toHaveBeenCalledOnce()
    await go('/codex')
    open.mockRejectedValueOnce(new ApiError(404, { code: 'module_disabled', message: '功能已停用' }))
    await go('/ai')
    expect(wrapper.text()).toContain(turn.answer)
    await go('/codex')
    open.mockRejectedValueOnce(new ApiError(404, { code: 'not_found', message: '已过期' }))
    await go('/ai')
    expect(wrapper.text()).not.toContain(turn.answer)
    expect(wrapper.find('.recent').exists()).toBe(false)
    expect(wrapper.get('textarea').element.value).toBe('')
  } finally {
    wrapper.unmount()
  }
})

it('can open history through a failed catalog request and recovers the last available effort on retry', async () => {
  const { wrapper, catalog } = await setup(true, [conversation])
  try {
    expect(wrapper.text()).toContain('未能读取模型')
    await wrapper.get('button[aria-label="最近对话"]').trigger('click')
    await flushPromises()
    await wrapper.get('.history-row button').trigger('click')
    await flushPromises()
    expect(catalog).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain(turn.answer)
    expect(wrapper.get('[aria-label="发送"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="刷新模型"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.model-button').text()).toBe('AstraMax')
  } finally {
    wrapper.unmount()
  }
})

it('only sends levels offered by the selected model and omits the levels when none were advertised', async () => {
  const { wrapper, go } = await setup()
  const send = vi.spyOn(assistant, 'send').mockResolvedValue()
  const panel = () => document.querySelector<HTMLElement>('.options')!
  try {
    const trigger = wrapper.get('.model-button')
    await trigger.trigger('click')
    await vi.waitFor(() => expect(panel()).toBeTruthy())
    expect(trigger.attributes('aria-expanded')).toBe('true')
    const levels = Array.from(panel().querySelectorAll<HTMLInputElement>('[aria-label="思考深度"] input[type=radio]'))
    expect(levels.map(level => level.parentElement!.textContent)).toEqual(['Low', 'Medium', 'High', 'Extra High', 'Max'])
    expect(levels.find(level => level.checked)?.value).toBe('medium')
    levels.at(-1)!.click()
    await flushPromises()
    expect(trigger.text()).toBe('AstraMax')
    await go('/reports/5')
    expect(document.querySelector('.options')).toBeNull()
    await go('/ai')
    expect(wrapper.get('.model-button').text()).toBe('AstraMax')
    await wrapper.get('textarea').setValue('第一次')
    await wrapper.get('[aria-label="发送"]').trigger('click')
    await flushPromises()
    expect(send.mock.calls[0]?.[0]).toMatchObject({ model: 'lab/astra', effort: 'max' })
    await wrapper.get('.model-button').trigger('click')
    await vi.waitFor(() => expect(panel()).toBeTruthy())
    panel().querySelector<HTMLButtonElement>('button[aria-pressed="false"]')!.click()
    await flushPromises()
    expect(panel().querySelector('input')).toBeNull()
    expect(wrapper.get('.model-button').text()).toBe('Text')
    await wrapper.get('textarea').setValue('第二次')
    await wrapper.get('[aria-label="发送"]').trigger('click')
    await flushPromises()
    expect(send.mock.calls[1]?.[0]).toMatchObject({ model: 'lab/text', effort: '' })
  } finally {
    wrapper.unmount()
  }
})
