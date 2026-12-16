import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { assistant, type Attachment, type Question } from './api'
import AnswerText from './AnswerText.vue'
import { useChat } from './useChat'

vi.mock('@/composables/useUnsavedGuard', () => ({ useUnsavedGuard: vi.fn() }))
vi.mock('@/utils/errors', () => ({ showActionError: vi.fn(), showError: vi.fn() }))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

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

it('renders text and tables without loading model-supplied images or HTML', () => {
  const wrapper = mount(AnswerText, { props: { text: '# 试件\n<img src=x> **对比**\n|编号|值|\n|---|---|\n|A|52|' } })
  expect(wrapper.find('img').exists()).toBe(false)
  expect(wrapper.text()).toContain('<img src=x>')
  expect(wrapper.get('strong').text()).toBe('对比')
  expect(wrapper.findAll('td').map(cell => cell.text())).toEqual(['A', '52'])
  wrapper.unmount()
})

it('waits for all files and keeps a failed upload visible until the user dismisses it', async () => {
  vi.spyOn(assistant, 'overview').mockResolvedValue({
    configured: true, enabled: true, monthly_requests: 0, usage: null, models: ['test'],
    documents: true, search: false, history_days: 14, drafts: [],
  })
  const file = { id: 7, name: '报告.docx', size: 128, pages: 2, truncated: false }
  let finish!: (item: Attachment) => void
  vi.spyOn(assistant, 'upload')
    .mockRejectedValueOnce(new Error('无法打开文档'))
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  const send = vi.spyOn(assistant, 'send').mockRejectedValue(new Error('额度已用完'))
  let chat!: ReturnType<typeof useChat>
  const wrapper = mount({
    setup() { chat = useChat(vi.fn()); return () => null },
  }, { global: { plugins: [createPinia()] } })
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
  await chat.send()
  expect(send.mock.calls[0]![0]).toMatchObject({ files: [7], question: '问题' })
  expect(chat.prompt.value).toBe('问题')
  expect(chat.files.value).toEqual([file])
  wrapper.unmount()
})
