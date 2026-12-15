// 交财务 in the dialog hands in what is on screen: an edit not saved yet goes in first (afterwards nothing can change).
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import type { Me, Reimbursement } from '@/api/types'
import { routeLocationKey } from 'vue-router'
import ReimbursementsView from './ReimbursementsView.vue'

vi.mock('element-plus', async (original) => ({
  ...(await original<typeof import('element-plus')>()),
  ElMessageBox: { confirm: vi.fn().mockResolvedValue('confirm') },
}))
afterEach(() => vi.unstubAllGlobals())

const me = { id: 1, name: '陈同学' }
const record = {
  id: 7,
  code: 'RB-2026-0007',
  owner: me,
  fund: { id: 1, code: 'NSFC-001', name: '国自然面上', active: true },
  purchase: null,
  category: 'consumable',
  amount: '120.00',
  occurred_on: '2026-11-20',
  description: '耦合剂',
  status: 'pending',
  submitted_at: null,
  paid_at: null,
  attachments: [{ id: 3, kind: 'invoice', name: '发票.pdf', size: 10, uploaded_by: me, url: '/api/attachments/3/file/', created_at: '2026-11-20T10:00:00+08:00' }],
  created_at: '2026-11-20T10:00:00+08:00',
  updated_at: '2026-11-20T10:00:00+08:00',
} as Reimbursement

it('交财务 saves an edit made in the dialog before handing it in', async () => {
  const sent: string[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    if (init.method && init.method !== 'GET') sent.push(`${init.method} ${url} ${init.body}`)
    const body = url.endsWith('/advance/')
      ? { ...record, status: 'submitted' }
      : init.method === 'PATCH'
        ? { ...record, description: '耦合剂 3 瓶' }
        : { count: url.startsWith('/api/reimbursements/') ? 1 : 0, next: null, previous: null, results: url.startsWith('/api/reimbursements/') ? [record] : [] }
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }))
  }))
  const pinia = createPinia()
  useAuthStore(pinia).user = { ...me, role: 'student', is_supervisor: false } as Me
  const wrapper = mount(ReimbursementsView, { global: { plugins: [ElementPlus, pinia] }, attachTo: document.body })
  await flushPromises()
  await wrapper.findAll('button').find((b) => b.text() === record.code)!.trigger('click')
  await flushPromises()

  const description = document.querySelector<HTMLInputElement>('input[placeholder="如 耦合剂 3 瓶、会议差旅"]')!
  description.value = '耦合剂 3 瓶'
  description.dispatchEvent(new Event('input'))
  await flushPromises()
  const handIn = [...document.querySelectorAll('.el-dialog button')].find((b) => b.textContent?.trim() === '交财务') as HTMLButtonElement
  expect(handIn.classList.contains('el-button--primary')).toBe(false) // 保存 is the dialog's one main button
  handIn.click()
  await flushPromises()

  expect(sent).toEqual([
    'PATCH /api/reimbursements/7/ {"description":"耦合剂 3 瓶"}',
    'POST /api/reimbursements/7/advance/ {"status":"submitted"}',
  ])
  wrapper.unmount()
})

it('a save answering after another record was opened leaves that record on screen', async () => {
  const other = { ...record, id: 8, code: 'RB-2026-0008', description: '差旅' } as Reimbursement
  let answer!: (r: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    if (init.method === 'PATCH') return new Promise<Response>((resolve) => (answer = resolve))
    const results = url.startsWith('/api/reimbursements/') ? [record, other] : []
    return Promise.resolve(new Response(JSON.stringify({ count: results.length, next: null, previous: null, results }), { status: 200 }))
  }))
  const pinia = createPinia()
  useAuthStore(pinia).user = { ...me, role: 'student', is_supervisor: false } as Me
  const wrapper = mount(ReimbursementsView, { global: { plugins: [ElementPlus, pinia] }, attachTo: document.body })
  await flushPromises()
  const open = async (code: string) => {
    await wrapper.findAll('button').find((b) => b.text() === code)!.trigger('click')
    await flushPromises()
  }
  const dialogButton = (text: string) =>
    [...document.querySelectorAll('.el-dialog button')].find((b) => b.textContent?.trim() === text) as HTMLButtonElement

  await open(record.code)
  const description = document.querySelector<HTMLInputElement>('input[placeholder="如 耦合剂 3 瓶、会议差旅"]')!
  description.value = '耦合剂 3 瓶'
  description.dispatchEvent(new Event('input'))
  await flushPromises()
  dialogButton('保存').click() // slow
  await flushPromises()
  await open(other.code) // jsdom lets the list be clicked under the dialog: the dialog now shows the other record
  answer(new Response(JSON.stringify({ ...record, description: '耦合剂 3 瓶' }), { status: 200 }))
  await flushPromises()

  // still open, on the record opened last (the old code closed it)
  const shown = [...document.querySelectorAll<HTMLElement>('.el-overlay')].filter((o) => o.style.display !== 'none')
  expect(shown.map((o) => o.querySelector('.el-dialog__title')?.textContent)).toEqual([`报销 ${other.code}`])
  expect(document.querySelector<HTMLInputElement>('input[placeholder="如 耦合剂 3 瓶、会议差旅"]')!.value).toBe('差旅')
  wrapper.unmount()
})

it('keeps a batch on its reimbursement and prevents closing or handing in during the upload', async () => {
  const other = { ...record, id: 8, code: 'RB-2026-0008' }
  const sent: string[] = []
  let finish!: (r: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    if (init.method === 'POST') {
      sent.push(url)
      return new Promise<Response>((resolve) => { finish = resolve })
    }
    const results = url.startsWith('/api/reimbursements/') ? [record, other] : []
    return Promise.resolve(Response.json({ count: results.length, results, next: null, previous: null }))
  }))
  const pinia = createPinia()
  useAuthStore(pinia).user = { ...me, role: 'student', is_supervisor: false } as Me
  const wrapper = mount(ReimbursementsView, { global: { plugins: [ElementPlus, pinia] }, attachTo: document.body })
  const open = async (code: string) => {
    await wrapper.findAll('button').find((b) => b.text() === code)!.trigger('click')
    await flushPromises()
  }
  const button = (text: string) =>
    [...document.querySelectorAll<HTMLButtonElement>('.el-dialog button')].find((b) => b.textContent?.trim() === text)!
  await flushPromises()
  await open(record.code)
  const input = document.querySelector<HTMLInputElement>('.el-dialog input[type=file]')!
  Object.defineProperty(input, 'files', { value: [new File([], 'a.pdf'), new File([], 'b.pdf')] })
  input.dispatchEvent(new Event('change'))
  await flushPromises()
  for (const label of ['保存', '删除报销', '交财务']) expect(button(label).disabled).toBe(true)
  button('取消').click()
  await flushPromises()
  expect(document.querySelector<HTMLElement>('.el-overlay')!.style.display).not.toBe('none')

  // Simulate a record change even with the modal open, e.g. a link from site search.
  await open(other.code)
  finish(Response.json({}))
  await flushPromises()
  expect(sent).toEqual(['/api/reimbursements/7/attachments/'])
  expect(document.querySelector('.el-dialog__title')!.textContent).toBe(`报销 ${other.code}`)
  expect(button('保存').disabled).toBe(false)
  wrapper.unmount()
  document.body.innerHTML = ''
})

it('发起报销 from a purchase request opens a new one linked to it and filled in', async () => {
  const purchase = { id: 5, code: 'PR-2026-0005', owner: me, purpose: '探头', status: 'arrived', total: '2400.00', items: [],
    fund: { id: 2, code: 'HX-002', name: '横向', active: true } }
  vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(new Response(JSON.stringify(
    url === '/api/purchases/5/' ? purchase : { count: 0, next: null, previous: null, results: [] },
  ), { status: 200 }))))
  const pinia = createPinia()
  useAuthStore(pinia).user = { ...me, role: 'student', is_supervisor: false } as Me
  const wrapper = mount(ReimbursementsView, {
    global: { plugins: [ElementPlus, pinia], provide: { [routeLocationKey as symbol]: { query: { purchase: '5' } } } },
    attachTo: document.body,
  })
  await flushPromises()
  expect(document.querySelector<HTMLInputElement>('input[placeholder="如 耦合剂 3 瓶、会议差旅"]')!.value).toBe('探头')
  expect(document.querySelector<HTMLInputElement>('.amount-input input')!.value).toBe('2400.00')
  wrapper.unmount()
  document.body.innerHTML = ''
})

it('a purchase answering after another record was opened does not fill that record', async () => {
  const purchase = { id: 5, code: 'PR-2026-0005', owner: me, purpose: '探头', status: 'arrived', total: '2400.00', items: [],
    fund: { id: 2, code: 'HX-002', name: '横向', active: true } }
  let answer!: (r: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (url === '/api/purchases/5/') return new Promise<Response>((resolve) => (answer = resolve)) // slow
    const results = url.startsWith('/api/reimbursements/') ? [record] : []
    return Promise.resolve(new Response(JSON.stringify({ count: results.length, next: null, previous: null, results }), { status: 200 }))
  }))
  const pinia = createPinia()
  useAuthStore(pinia).user = { ...me, role: 'student', is_supervisor: false } as Me
  const wrapper = mount(ReimbursementsView, {
    global: { plugins: [ElementPlus, pinia], provide: { [routeLocationKey as symbol]: { query: { purchase: '5' } } } },
    attachTo: document.body,
  })
  await flushPromises()
  await wrapper.findAll('button').find((b) => b.text() === record.code)!.trigger('click') // the ¥120 one, meanwhile
  await flushPromises()
  answer(new Response(JSON.stringify(purchase), { status: 200 }))
  await flushPromises()

  expect(document.querySelector<HTMLInputElement>('.amount-input input')!.value).toBe('120.00')
  expect(document.querySelector<HTMLInputElement>('input[placeholder="如 耦合剂 3 瓶、会议差旅"]')!.value).toBe('耦合剂')
  wrapper.unmount()
  document.body.innerHTML = ''
})

it('keeps the last reimbursement selected in search when the first request finishes late', async () => {
  const other = { ...record, id: 8, code: 'RB-2026-0008' }
  let answerFirst!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (url === '/api/reimbursements/7/') return new Promise<Response>((resolve) => { answerFirst = resolve })
    return Promise.resolve(Response.json(url === '/api/reimbursements/8/' ? other : { count: 0, results: [] }))
  }))
  const pinia = createPinia()
  useAuthStore(pinia).user = { ...me, role: 'student', is_supervisor: false } as Me
  const route = reactive({ query: {} as Record<string, string> })
  const wrapper = mount(ReimbursementsView, {
    global: { plugins: [ElementPlus, pinia], provide: { [routeLocationKey as symbol]: route } },
    attachTo: document.body,
  })
  await flushPromises()
  route.query = { item: '7' } // the site search, while already on this page
  await flushPromises()
  route.query = { item: '8' }
  await flushPromises()
  expect(document.querySelector('.el-dialog__title')?.textContent).toBe(`报销 ${other.code}`)
  answerFirst(Response.json(record))
  await flushPromises()
  expect(document.querySelector('.el-dialog__title')?.textContent).toBe(`报销 ${other.code}`)
  wrapper.unmount()
  document.body.innerHTML = ''
})
