import { webcrypto } from 'node:crypto'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { api } from '@/api/client'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { devices, type Device } from './api'
import { acceptHandoff, type Task } from './handoff'
import MyDevices from './MyDevices.vue'

const first = { id: 'first', label: '实验室', online: true, seen_at: null }
const second = { id: 'second', label: '宿舍', online: false, seen_at: null }
const key = Buffer.from(webcrypto.getRandomValues(new Uint8Array(32)))
const secret = await webcrypto.subtle.importKey('raw', key, 'AES-GCM', false, ['encrypt', 'decrypt'])

const confirmed = 'confirm' as Awaited<ReturnType<typeof ElMessageBox.confirm>>

class Peer {
  static readonly OPEN = 1
  static all: Peer[] = []
  readonly sent: string[] = []
  readyState = Peer.OPEN
  onopen?: () => void
  onclose?: (e: { code: number }) => void
  onmessage?: (e: { data: string }) => void
  constructor(readonly url: string) { Peer.all.push(this) }
  close(code = 1000) { this.readyState = 3; this.onclose?.({ code }) }
  send(text: string) { this.sent.push(text) }
  ready() {
    this.onopen?.()
    this.onmessage?.({ data: JSON.stringify({ ready: true }) })
  }
  async show(update: Partial<Task> = {}) {
    const iv = webcrypto.getRandomValues(new Uint8Array(12))
    const view = { cwd: 'work', source: 'existing', state: 'running', turn: 'one', revision: 'v1', ...update }
    const encrypted = await webcrypto.subtle.encrypt({
      name: 'AES-GCM', iv, additionalData: Buffer.from(first.id + '/snapshot'),
    }, secret, Buffer.from(JSON.stringify(view)))
    const snapshot = Buffer.concat([iv, Buffer.from(encrypted)]).toString('base64url')
    this.onmessage?.({ data: JSON.stringify({ snapshot }) })
  }
  async last() {
    await vi.waitFor(() => expect(this.sent.length).toBeGreaterThan(1))
    const body = Buffer.from(JSON.parse(this.sent.at(-1)!).command, 'base64url')
    const plain = await webcrypto.subtle.decrypt({
      name: 'AES-GCM', iv: body.subarray(0, 12), additionalData: Buffer.from(first.id + '/command'),
    }, secret, body.subarray(12))
    return JSON.parse(Buffer.from(plain).toString())
  }
}

let page: VueWrapper
const byIcon = (label: string) => page.get('button[aria-label="' + label + '"]')
const byText = (label: string) => page.findAll('button').find(b => b.text() === label)!
const input = () => page.get<HTMLTextAreaElement>('textarea')
async function visit(rows: Device[] = [first]) {
  vi.spyOn(devices, 'list').mockResolvedValue(rows)
  vi.spyOn(devices, 'connect').mockResolvedValue({ ticket: 'ticket', key: key.toString('base64url') })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/codex', component: MyDevices }] })
  await router.push('/codex')
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 9, name: '本人', username: 'member', group: { id: 1, name: '课题组' } } as Me
  page = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  await flushPromises()
}

async function select() {
  await byIcon(first.label).trigger('click')
  await flushPromises()
  const peer = Peer.all.at(-1)!
  expect(peer.url).toMatch(/\/ws\/codex\/first\/$/)
  peer.ready()
  expect(peer.sent).toEqual([JSON.stringify({ ticket: 'ticket' })])
  return peer
}

beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto)
  vi.stubGlobal('WebSocket', Peer)
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue(confirmed)
})
afterEach(() => {
  page?.unmount()
  Peer.all = []
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  history.replaceState({}, '', '/')
})

it('hides the empty list and requires explicit confirmation with the displayed owner', async () => {
  const post = vi.spyOn(api, 'post').mockResolvedValue({ id: first.id })
  await visit([])
  expect(page.text()).not.toContain('我的设备')
  const challenge = 'b'.repeat(64)
  history.replaceState({}, '', '/codex#authorize=' + challenge)
  acceptHandoff()
  await flushPromises()
  expect(location.hash).toBe('')
  expect(page.text()).toContain('本人（member）')
  expect(post).not.toHaveBeenCalled()
  await page.get('input[placeholder="例如，实验室电脑"]').setValue(' 实验室 ')
  await byText('授权连接').trigger('click')
  expect(post).toHaveBeenCalledWith('/api/codex/handoffs/', { challenge, label: first.label, owner: 9 })
})

it('keeps offline computers visible, renames and revokes only the chosen device without connecting', async () => {
  const patch = vi.spyOn(devices, 'rename').mockResolvedValue(second)
  const revoke = vi.spyOn(devices, 'revoke').mockResolvedValue()
  await visit([first, second])
  expect(page.text()).toContain('离线')
  await byIcon('重命名宿舍').trigger('click')
  await flushPromises()
  await page.get('input[placeholder="例如，实验室电脑"]').setValue('家里')
  await byText('保存').trigger('click')
  await flushPromises()
  expect(patch).toHaveBeenCalledWith(second.id, '家里')
  await byIcon('撤销宿舍的授权').trigger('click')
  await flushPromises()
  expect(revoke).toHaveBeenCalledWith(second.id)
  expect(devices.connect).not.toHaveBeenCalled()
})

it('waits for the matching receipt and preserves an unsent draft after rollback or a failed operation', async () => {
  await visit([first, second])
  const peer = await select()
  await peer.show()
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('核对单位')
  await byIcon('发送补充').trigger('click')
  const op = await peer.last()
  expect(op).toMatchObject({ revision: 'v1', kind: 'steer', text: '核对单位', ts: expect.any(Number) })
  expect(input().element.readOnly).toBe(true)
  await peer.show({ receipts: [{ id: op.id, ok: true, note: '已收到' }] })
  await vi.waitFor(() => expect(input().element.value).toBe(''))
  await input().setValue('补充图例')
  await peer.show({ state: 'waiting', turn: '', revision: 'v2' })
  await vi.waitFor(() => expect(page.text()).toContain('等待提问'))
  expect(input().element.value).toBe('补充图例')
  vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
  await byIcon('发送问题').trigger('click')
  await flushPromises()
  expect(peer.sent).toHaveLength(2)
  await byIcon('发送问题').trigger('click')
  await vi.waitFor(() => expect(peer.sent).toHaveLength(3))
  const next = await peer.last()
  expect(next.kind).toBe('start')
  await peer.show({ state: 'failed', receipt: next.id, ok: false })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(input().element.value).toBe('补充图例')
  vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
  await byIcon('宿舍').trigger('click')
  await flushPromises()
  expect(input().element.value).toBe('补充图例')
})

it('distinguishes an attached task from creating a task and cannot steer an ambiguous directory', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'attention', source: 'multiple' })
  await vi.waitFor(() => expect(page.text()).toContain('此目录有多项任务'))
  expect(page.text()).not.toContain('请在电脑上确认请求')
  expect(page.find('textarea').exists()).toBe(false)
  expect(page.find('[aria-label="停止任务"]').exists()).toBe(false)
  await peer.show({ state: 'waiting', source: 'waiting' })
  await vi.waitFor(() => expect(page.text()).toContain('发送将新建任务'))
  await peer.show({ source: 'new' })
  await vi.waitFor(() => expect(page.text()).toContain('网页发起的任务'))
  await peer.show({ source: 'existing' })
  await vi.waitFor(() => expect(page.text()).toContain('已接续电脑任务'))
  expect(peer.sent).toHaveLength(1)
})

const approval = { id: 'a1', cwd: 'work/data', detail: 'echo <img src=x>', reason: '写入文本', canAccept: true }
it('shows the exact request as text, binds a single decision and never resends after reconnect', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'command', approval, approvals: 2 })
  await vi.waitFor(() => expect(page.get('pre').text()).toBe(approval.detail))
  expect(page.html()).not.toContain('<img src=')
  expect(page.text()).toContain('work/data')
  await byText('允许一次').trigger('click')
  await byText('允许一次').trigger('click')
  expect(await peer.last()).toMatchObject({ kind: 'accept', approval: 'a1', revision: 'v1' })
  expect(peer.sent).toHaveLength(2)
  peer.close(1006)
  await flushPromises()
  expect(page.text()).not.toContain('允许一次')
  await byIcon('重新连接').trigger('click')
  await flushPromises()
  const next = Peer.all.at(-1)!
  next.ready()
  expect(devices.connect).toHaveBeenCalledTimes(2)
  expect(next.sent).toHaveLength(1)
})

it('drops an approval replaced during confirmation, and leaves incomplete file changes to the computer', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'file', approval })
  await vi.waitFor(() => expect(page.text()).toContain('允许一次'))
  let release!: () => void
  vi.mocked(ElMessageBox.confirm).mockImplementationOnce(() => new Promise(resolve => {
    release = () => resolve(confirmed)
  }))
  await byText('允许一次').trigger('click')
  await peer.show({ state: 'file', approval: { ...approval, id: 'a2', canAccept: false } })
  await vi.waitFor(() => expect(page.text()).not.toContain('允许一次'))
  release()
  await vi.waitFor(() => expect(byText('拒绝').attributes('disabled')).toBeUndefined())
  expect(peer.sent).toHaveLength(1)
  await byText('拒绝').trigger('click')
  expect(await peer.last()).toMatchObject({ kind: 'decline', approval: 'a2' })
})

it('only sends a stop for the current turn and drops access without leaking the unfinished draft', async () => {
  await visit()
  const peer = await select()
  await peer.show({ answer: '运行中的回答' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('草稿')
  await byIcon('停止任务').trigger('click')
  const stop = await peer.last()
  expect(stop).toMatchObject({ kind: 'stop', text: '', revision: 'v1' })
  await peer.show({ state: 'stopped', receipt: stop.id, ok: true })
  await vi.waitFor(() => expect(page.text()).toContain('已中断'))
  expect(input().element.value).toBe('草稿')
  vi.mocked(devices.list).mockResolvedValue([])
  peer.close(4403)
  await flushPromises()
  expect(page.text()).not.toContain('我的设备')
  expect(page.findComponent(MyDevices).emitted('draft')).toEqual([['草稿']])
  expect(peer.sent).toHaveLength(2)
})

it('ignores late packets from an old connection and hides actions if a snapshot cannot be authenticated', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'command', approval })
  await vi.waitFor(() => expect(page.text()).toContain('允许一次'))
  peer.close(1006)
  await flushPromises()
  await byIcon('重新连接').trigger('click')
  await flushPromises()
  const next = Peer.all.at(-1)!
  next.ready()
  await next.show({ state: 'waiting' })
  await vi.waitFor(() => expect(page.text()).toContain('等待提问'))
  await peer.show({ state: 'command', approval })
  await flushPromises()
  expect(page.text()).not.toContain('允许一次')
  next.onmessage?.({ data: JSON.stringify({ snapshot: 'tampered' }) })
  await vi.waitFor(() => expect(page.text()).toContain('无法访问'))
  expect(page.find('textarea').exists()).toBe(false)
  expect(next.sent).toHaveLength(1)
})
