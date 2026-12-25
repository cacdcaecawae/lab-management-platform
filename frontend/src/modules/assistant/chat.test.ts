import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import type { Component } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import { api, ApiError } from '@/api/client'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { assistant, type Attachment, type Question } from './api'
import AnswerText from '@/components/AnswerText.vue'
import { useChat } from './useChat'
import ChatView from './views/ChatView.vue'

vi.mock('@/composables/useUnsavedGuard', () => ({ useUnsavedGuard: vi.fn() }))
vi.mock('@/utils/errors', () => ({ showActionError: vi.fn(), showError: vi.fn() }))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

// useChat follows the address (/ai/<id>), so it runs as the page of that route.
async function onRoute(page: Component, attachTo?: HTMLElement) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/ai/:id(\\d+)?', name: 'ai', component: page }] })
  await router.push('/ai')
  return mount(RouterView, { attachTo, global: { plugins: [ElementPlus, createPinia(), router], stubs: { teleport: true } } })
}
const useChatPage = (set: (chat: ReturnType<typeof useChat>) => void) => onRoute({ setup() { set(useChat(vi.fn())); return () => null } })

const question: Question = {
  question: '试件', request_id: crypto.randomUUID(), files: [], model: 'test', effort: '',
}

it('decodes a split Chinese character and requires a final status before closing the stream', async () => {
  const bytes = new TextEncoder().encode('{"delta":"试件"}\n{"state":"done","error":"","sources":[]}\n')
  const fetch = vi.fn()
    .mockResolvedValueOnce(new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(bytes.slice(0, 11))
        controller.enqueue(bytes.slice(11))
        controller.close()
      },
    })))
    .mockResolvedValueOnce(new Response('{"delta":"半句"}\n'))
  vi.stubGlobal('fetch', fetch)
  const receive = vi.fn()
  const signal = new AbortController().signal
  await assistant.send(question, signal, receive)
  expect(receive.mock.calls.map(([frame]) => frame)).toEqual([{ delta: '试件' }, { state: 'done', error: '', sources: [] }])
  await expect(assistant.send(question, signal, receive)).rejects.toThrow('连接中断')
  expect(fetch).toHaveBeenCalledTimes(2)
})

it('only asks for a personal model catalog after activation', async () => {
  const info = vi.spyOn(api, 'get').mockResolvedValue({ configured: true, enabled: false })
  const catalog = vi.spyOn(assistant, 'catalog').mockResolvedValue([{ id: 'p/new', name: 'New', efforts: ['max'] }])
  expect((await assistant.overview()).models).toEqual([])
  expect(catalog).not.toHaveBeenCalled()
  info.mockResolvedValue({ configured: true, enabled: true })
  expect((await assistant.overview()).models[0]?.id).toBe('p/new')
})

it('renders text and tables without loading model-supplied images or HTML', () => {
  const wrapper = mount(AnswerText, { props: { text: '# 试件\n<img src=x> **对比**\n|编号|值|\n|---|---|\n|A\\|B|52|\n|C\\\\|28|' } })
  expect(wrapper.find('img').exists()).toBe(false)
  expect(wrapper.text()).toContain('<img src=x>')
  expect(wrapper.get('strong').text()).toBe('对比')
  expect(wrapper.findAll('td').map(cell => cell.text())).toEqual(['A|B', '52', 'C\\', '28'])
  wrapper.unmount()
})

it('waits for all files and keeps a failed upload visible until the user dismisses it', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: ['low', 'high'] }],
    documents: true, search: false, history_days: 14, drafts: [],
  })
  const file = { id: 7, name: '报告.docx', size: 128, pages: 2, truncated: false }
  let finish!: (item: Attachment) => void
  vi.spyOn(assistant, 'upload')
    .mockRejectedValueOnce(new Error('无法打开文档'))
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  const send = vi.spyOn(assistant, 'send').mockRejectedValue(new Error('额度已用完'))
  let chat!: ReturnType<typeof useChat>
  const wrapper = await useChatPage(c => (chat = c))
  await flushPromises()
  chat.prompt.value = '问题'
  const uploading = chat.upload([new File([], '损坏.docx'), new File([], file.name)])
  await flushPromises()
  expect(chat.locked.value).toBe(true)
  await chat.send()
  finish(file)
  await uploading
  expect(chat.failed.value).toEqual(['损坏.docx'])
  await chat.send()
  expect(send).not.toHaveBeenCalled()
  chat.failed.value = []
  chat.prompt.value = ''
  const unsaved = vi.mocked(useUnsavedGuard).mock.lastCall![2]!
  expect(unsaved()).toBe(true)
  chat.prompt.value = '问题'
  await chat.send()
  expect(send.mock.calls[0]![0]).toMatchObject({ files: [7], question: '问题' })
  expect(chat.prompt.value).toBe('问题')
  expect(chat.files.value).toEqual([file])
  await chat.send()
  expect(send.mock.calls[1]![0].request_id).toBe(send.mock.calls[0]![0].request_id)
  const remove = vi.spyOn(assistant, 'discard').mockRejectedValue(new ApiError(404, { code: 'not_found', message: '已删除' }))
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValue('confirm' as never)
  chat.preview.value = file
  const current = { id: 9, title: '原对话', updated_at: '' }
  chat.current.value = current
  vi.spyOn(assistant, 'open').mockResolvedValue({ ...current, turns: [
    { id: 3, question: '旧问题', answer: '新回答', state: 'done', files: [], pictures: [], effort: '', sources: [], model: 'test' },
  ] })
  await chat.open(current.id)
  expect(chat.turns.value[0]?.answer).toBe('新回答')
  expect(chat.files.value).toEqual([file])
  expect(chat.preview.value).toEqual(file)
  expect(chat.prompt.value).toBe('问题')
  expect(confirm).not.toHaveBeenCalled()
  chat.detach(file)
  expect(chat.files.value).toHaveLength(0)
  chat.restore(file)
  await chat.discard(file)
  expect(remove).not.toHaveBeenCalled()
  expect(chat.files.value).toEqual([file])
  await chat.discard(file)
  expect(remove).toHaveBeenCalledWith(file.id)
  expect(chat.preview.value).toBeUndefined()
  expect(chat.files.value).toHaveLength(0)
  expect(chat.prompt.value).toBe('问题')
  await chat.send()
  expect(send.mock.calls[2]![0].request_id).not.toBe(send.mock.calls[1]![0].request_id)
  wrapper.unmount()
})

it('uses the last turn settings only when switching chats and never selects an unavailable model', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: ['default', 'second'].map(id => ({ id, name: id, efforts: ['low', 'high'] })),
    documents: true, search: false, history_days: 14, drafts: [],
  })
  const prior = { id: 3, title: '试验报告', updated_at: '' }
  const other = { ...prior, id: 4 }
  const turn = { id: 1, question: '问题', answer: '回答', state: 'done' as const, files: [], pictures: [], effort: '', sources: [], model: 'default' }
  const open = vi.spyOn(assistant, 'open').mockResolvedValue({ ...prior, turns: [
    turn, { ...turn, id: 2, model: 'second', effort: 'high' },
  ] })
  const warn = vi.spyOn(ElMessage, 'warning')
  let chat!: ReturnType<typeof useChat>
  const wrapper = await useChatPage(c => (chat = c))
  try {
    await flushPromises()
    await chat.open(prior.id)
    expect([chat.model.value, chat.effort.value]).toEqual(['second', 'high'])
    chat.model.value = 'default'
    chat.effort.value = 'low'
    await chat.open(prior.id)
    expect([chat.model.value, chat.effort.value]).toEqual(['default', 'low'])
    expect(warn).not.toHaveBeenCalled()
    open.mockResolvedValue({ ...other, turns: [{ ...turn, model: 'retired' }] })
    await chat.open(other.id)
    expect(chat.model.value).toBe('default')
    expect(warn).toHaveBeenCalledOnce()
  } finally {
    wrapper.unmount()
  }
})

it('reloads a stale transcript without resending and restarts history pagination after deletion', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: ['low', 'high'] }],
    documents: true, search: false, history_days: 14, drafts: [],
  })
  const current = { id: 9, title: '当前', updated_at: '' }
  const prior = { id: 12, question: '原问题', answer: '回答', state: 'done' as const, files: [], pictures: [], effort: '', sources: [], model: 'test' }
  vi.spyOn(assistant, 'open').mockResolvedValue({ ...current, turns: [prior, { ...prior, id: 13 }] })
  const send = vi.spyOn(assistant, 'send').mockRejectedValue(new ApiError(409, { code: 'stale_conversation', message: '有新内容' }))
  let chat!: ReturnType<typeof useChat>
  const wrapper = await useChatPage(c => (chat = c))
  await flushPromises()
  chat.current.value = current
  chat.turns.value = [prior]
  chat.prompt.value = '追问'
  await chat.send()
  expect(send).toHaveBeenCalledTimes(1)
  expect(send.mock.calls[0]![0].last_turn_id).toBe(12)
  expect(chat.turns.value.at(-1)?.id).toBe(13)
  expect(chat.prompt.value).toBe('追问')
  const history = vi.spyOn(assistant, 'history').mockResolvedValue({ results: [current], count: 21, next: '2', previous: null })
  vi.spyOn(assistant, 'remove').mockResolvedValue(undefined)
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  await chat.history()
  await chat.remove(current)
  expect(history.mock.calls).toEqual([[1, ''], [1, '']])
  wrapper.unmount()
})

it('refreshes drafts from other tabs without replacing the composer when opening history', async () => {
  const initial = {
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: ['low', 'high'] }],
    documents: true, search: false, history_days: 14, drafts: [],
  }
  const local = { id: 1, name: '甲.txt', size: 1, pages: 0, truncated: false }
  const other = { ...local, id: 2, name: '乙.txt' }
  vi.spyOn(assistant, 'overview').mockResolvedValueOnce(initial).mockResolvedValue({ ...initial, drafts: [other, local] })
  vi.spyOn(assistant, 'history').mockResolvedValue({ results: [], count: 0, next: null, previous: null })
  let chat!: ReturnType<typeof useChat>
  const wrapper = await useChatPage(c => (chat = c))
  await flushPromises()
  chat.prompt.value = '未发问题'
  chat.files.value = [local]
  await chat.history()
  expect(chat.overview.value?.drafts).toEqual([other, local])
  expect(chat.files.value).toEqual([local])
  expect(chat.prompt.value).toBe('未发问题')
  wrapper.unmount()
})

it('fills the list from the newest search only', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [], documents: true, search: false, history_days: 14, drafts: [],
  })
  const old = { id: 1, title: '温', updated_at: '' }
  const found = { id: 2, title: '温度', updated_at: '' }
  let late!: () => void
  vi.spyOn(assistant, 'history')
    .mockImplementationOnce(() => new Promise(resolve => { late = () => resolve({ results: [old], count: 1, next: null, previous: null }) }))
    .mockResolvedValueOnce({ results: [found], count: 1, next: '2', previous: null })
  let chat!: ReturnType<typeof useChat>
  const wrapper = await useChatPage(c => (chat = c))
  const first = chat.find('温')
  await chat.find('温度')
  late()
  await first
  expect([chat.chats.value, chat.more.value, chat.listing.value]).toEqual([[found], true, 0])
  wrapper.unmount()
})

it('matches closing fences and keeps short inner examples in code', () => {
  for (const fence of ['````', '~~~~']) {
    const text = fence + 'md\n```ts\n# example\n```\n' + fence + '\n# end'
    const wrapper = mount(AnswerText, { props: { text } })
    expect(wrapper.get('pre').text()).toBe('```ts\n# example\n```')
    expect(wrapper.get('h3').text()).toBe('end')
    wrapper.unmount()
  }
})

it('reads the canonical answer after a lost final frame and recovers files without overwriting edits', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: ['low', 'high'] }],
    documents: true, search: false, history_days: 14, drafts: [],
  })
  const file = { id: 44, name: '试件.docx', pages: 2, size: 600, truncated: false }
  const conversation = { id: 1, title: '测试', updated_at: '' }
  const turn = { id: 5, question: '问题', answer: '', files: [file], pictures: [], model: 'test', effort: 'high', sources: [] }
  const send = vi.spyOn(assistant, 'send').mockImplementation(async (_, __, receive) => {
    receive({ conversation, turn: { ...turn, state: 'running' } })
    receive({ delta: '一半' })
    throw new Error('lost final')
  })
  vi.spyOn(assistant, 'open').mockResolvedValue({
    ...conversation, turns: [{ ...turn, answer: '全部回答', state: 'done' }],
  })
  let chat!: ReturnType<typeof useChat>
  const wrapper = await useChatPage(c => (chat = c))
  await flushPromises()
  chat.prompt.value = '问题'
  await chat.send()
  expect(chat.turns.value[0]).toMatchObject({ state: 'done', answer: '全部回答' })
  const interrupted = { ...turn, state: 'interrupted' as const }
  chat.prompt.value = '未发送的草稿'
  chat.recover(interrupted)
  expect(chat.prompt.value).toBe('未发送的草稿')
  chat.prompt.value = ''
  chat.recover(interrupted)
  expect([chat.prompt.value, chat.files.value, chat.effort.value]).toEqual(['问题', [file], 'high'])
  expect(send).toHaveBeenCalledTimes(1)
  const fresh = { ...file, id: 45 }
  chat.files.value.push(fresh)
  vi.spyOn(assistant, 'remove').mockResolvedValue(undefined)
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  await chat.remove(conversation)
  expect(chat.files.value).toEqual([fresh])
  expect(chat.prompt.value).toBe('问题')
  wrapper.unmount()
})

it('keeps the turn locked after Stop until the server settles it', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: ['low', 'high'] }],
    documents: true, search: false, history_days: 14, drafts: [],
  })
  let signal!: AbortSignal
  let settle!: () => void
  vi.spyOn(assistant, 'send').mockImplementation((_draft, request, receive) => new Promise(resolve => {
    signal = request
    receive({
      conversation: { id: 1, title: '测试', updated_at: '' },
      turn: { id: 5, model: 'test', question: '问题', answer: '', effort: '', files: [], pictures: [], state: 'running', sources: [] },
    })
    settle = () => {
      receive({ state: 'interrupted', error: '', sources: [] })
      resolve()
    }
  }))
  const stop = vi.spyOn(assistant, 'stop').mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ stopped: true })
  let chat!: ReturnType<typeof useChat>
  const wrapper = await useChatPage(c => (chat = c))
  await flushPromises()
  chat.prompt.value = '问题'
  const sent = chat.send()
  await chat.stop()
  expect(signal.aborted).toBe(false)
  await chat.stop()
  expect(stop).toHaveBeenCalledWith(5)
  expect(signal.aborted).toBe(false)
  expect(chat.turns.value[0]?.state).toBe('stopping')
  expect(chat.stopping.value).toBe(true)
  chat.prompt.value = '再试'
  expect(chat.canSend.value).toBe(false)
  await chat.stop()
  expect(stop).toHaveBeenCalledTimes(2)
  settle()
  await sent
  expect(chat.canSend.value).toBe(true)
  expect(chat.stopping.value).toBe(false)
  expect(chat.turns.value[0]?.state).toBe('interrupted')
  const saved = chat.turns.value[0]!
  const refresh = vi.spyOn(assistant, 'open').mockResolvedValue({ ...chat.current.value!, turns: [{ ...saved }] })
  saved.state = 'running'
  chat.prompt.value = '在另一个窗口写到一半'
  await chat.stop()
  expect(stop).toHaveBeenCalledTimes(3)
  expect(refresh).toHaveBeenCalledWith(1)
  expect(chat.turns.value[0]?.state).toBe('interrupted')
  expect(chat.prompt.value).toBe('在另一个窗口写到一半')
  expect(chat.canSend.value).toBe(true)
  wrapper.unmount()
})

it('copies the answer with its Markdown on a plain HTTP page, which has no clipboard API', async () => {
  vi.spyOn(assistant, 'history').mockResolvedValue({ count: 0, results: [], previous: null, next: null })
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: ['low', 'high'] }],
    documents: false, search: false, history_days: 14, drafts: [],
  })
  vi.spyOn(assistant, 'send').mockImplementation(async (_draft, _signal, receive) => {
    receive({
      conversation: { id: 1, title: '测试', updated_at: '' },
      turn: { id: 5, model: 'test', question: '问题', answer: '', effort: '', files: [], pictures: [], state: 'running', sources: [] },
    })
    receive({ delta: '**结论**' })
    receive({ state: 'done', error: '', sources: [] })
  })
  expect(navigator.clipboard).toBeUndefined() // jsdom, like a browser on http://<LAN address>
  let copied = ''
  document.execCommand = vi.fn(() => {
    copied = Array.from(document.querySelectorAll('textarea')).at(-1)!.value
    return true
  })
  const wrapper = await onRoute(ChatView, document.body)
  await flushPromises()
  expect(wrapper.get('input[type=file]').attributes('accept')).not.toContain('.pdf')
  expect(wrapper.text()).not.toContain('读一篇论文')
  await wrapper.get('textarea').setValue('问题')
  await wrapper.get('button[aria-label="发送"]').trigger('click')
  await flushPromises()
  await wrapper.get('button[aria-label="复制回答"]').trigger('click')
  await flushPromises()
  expect(copied).toBe('**结论**')
  expect(document.querySelectorAll('textarea')).toHaveLength(1) // only the composer is left
  wrapper.unmount()
  Reflect.deleteProperty(document, 'execCommand')
})

it('lets the next question be typed while an answer streams, never while the sent one is still in the box', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: [] }],
    documents: true, search: false, history_days: 14, drafts: [],
  })
  vi.spyOn(assistant, 'history').mockResolvedValue({ count: 0, results: [], previous: null, next: null })
  let taken!: () => void, settle!: () => void
  const send = vi.spyOn(assistant, 'send').mockImplementation((_draft, _signal, receive) => new Promise(resolve => {
    taken = () => receive({
      conversation: { id: 1, title: '测试', updated_at: '' },
      turn: { id: 5, model: 'test', question: '问题', answer: '', effort: '', files: [], pictures: [], state: 'running', sources: [] },
    })
    settle = () => {
      receive({ state: 'done', error: '', sources: [] })
      resolve()
    }
  }))
  const page = await onRoute(ChatView)
  await flushPromises()
  const box = page.get<HTMLTextAreaElement>('textarea[aria-label="问题"]')
  await box.setValue('问题')
  await page.get('[aria-label="发送"]').trigger('click')
  expect(box.element.readOnly).toBe(true) // the box still holds the question on its way
  taken()
  await flushPromises()
  expect(box.element.value).toBe('')
  expect(box.element.readOnly).toBe(false)
  await box.setValue('下一句')
  await box.trigger('keydown', { key: 'Enter' })
  expect(send).toHaveBeenCalledTimes(1)
  expect(page.find('[aria-label="停止"]').exists()).toBe(true)
  settle()
  await flushPromises()
  expect(box.element.value).toBe('下一句')
  expect(page.get('[aria-label="发送"]').attributes('disabled')).toBeUndefined()
  page.unmount()
})

it('shows a drawing under the answer, opens it beside the chat and offers Word without any text', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, usage: null, models: [{ id: 'test', name: 'test', efforts: [] }],
    documents: true, search: false, history_days: 14, drafts: [],
  })
  vi.spyOn(assistant, 'history').mockResolvedValue({ count: 0, results: [], previous: null, next: null })
  let draw!: () => void, finish!: () => void
  vi.spyOn(assistant, 'send').mockImplementation((_draft, _signal, receive) => new Promise(resolve => {
    receive({
      conversation: { id: 1, title: '测试', updated_at: '' },
      turn: { id: 5, model: 'test', question: '画一片叶子', answer: '', effort: '', files: [], pictures: [], state: 'running', sources: [] },
    })
    receive({ drawing: true })
    draw = () => receive({ picture: { id: 31, name: '画图.jpg', size: 9, pages: 0, truncated: false } })
    finish = () => {
      receive({ state: 'done', error: '', sources: [] })
      resolve()
    }
  }))
  const page = await onRoute(ChatView)
  await flushPromises()
  await page.get('textarea[aria-label="问题"]').setValue('画一片叶子')
  await page.get('[aria-label="发送"]').trigger('click')
  await flushPromises()
  expect(page.get('.messages [role=status]').text()).toBe('正在画图…')
  draw()
  await flushPromises()
  expect(page.get('.messages [role=status]').text()).toBe('正在生成…')
  expect(page.get('.pictures img').attributes('src')).toBe('/api/ai/files/31/')
  finish()
  await flushPromises()
  expect(page.find('[aria-label="复制回答"]').exists()).toBe(false)
  expect(page.find('[aria-label="下载 Word"]').exists()).toBe(true)
  await page.get('[aria-label="预览 画图.jpg"]').trigger('click')
  expect(page.get('.doc-view strong').text()).toBe('画图.jpg')
  page.unmount()
})
