import { webcrypto } from 'node:crypto'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { api } from '@/api/client'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { devices, type Device } from './api'
import { acceptHandoff, type Operation, type Task, type Turn } from './handoff'
import MyDevices from './MyDevices.vue'

const first = { id: 'first', label: '实验室', online: true, seen_at: null }
const second = { id: 'second', label: '宿舍', online: false, seen_at: null }
const key = Buffer.from(webcrypto.getRandomValues(new Uint8Array(32)))
const secret = await webcrypto.subtle.importKey('raw', key, 'AES-GCM', false, ['encrypt', 'decrypt'])

const confirmed = 'confirm' as Awaited<ReturnType<typeof ElMessageBox.confirm>>

const realTimeout = setTimeout, realNow = performance.now.bind(performance)
// Moves a held clock on in small steps, so that what is being encrypted meanwhile is sent in time.
async function pass(ms: number) {
  for (; ms > 0; ms -= 500) {
    await vi.advanceTimersByTimeAsync(Math.min(ms, 500))
    await new Promise(resolve => realTimeout(resolve, 20))
  }
}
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
  silent = false // the path is dead, although no close event arrived
  send(text: string) {
    this.sent.push(text)
    if (text.includes('"command"')) void this.decode(text).then(op => {
      if (op.kind === 'ping' && !this.silent) return this.publish({ kind: 'error', request: op.id, selection: op.selection, note: '' })
    })
  }
  readonly viewer = Buffer.from(webcrypto.getRandomValues(new Uint8Array(16))).toString('base64url')
  get pc() { return this.url.split('/').at(-2)! }
  selection = ''
  thread = 't1'
  async ready() {
    this.onopen?.()
    this.onmessage?.({ data: JSON.stringify({ ready: true, viewer: this.viewer }) })
    await this.waitFor('list')
  }
  async publish(data: object) {
    const iv = webcrypto.getRandomValues(new Uint8Array(12))
    const encrypted = await webcrypto.subtle.encrypt({
      name: 'AES-GCM', iv, additionalData: Buffer.from(this.pc + '/' + this.viewer + '/snapshot'),
    }, secret, Buffer.from(JSON.stringify(data)))
    const snapshot = Buffer.concat([iv, Buffer.from(encrypted)]).toString('base64url')
    this.onmessage?.({ data: JSON.stringify({ snapshot }) })
    await flushPromises()
  }
  async list(items = ['t1'], query = '', more = false, mode = 'replace') {
    await this.publish({ kind: 'catalog', query, mode, more, rows: items.map((id, i) => ({
      id, title: this.pc + '-' + id, project: '工作目录', updated: 100 - i, state: 'idle',
    })) })
  }
  async show(update: Partial<Task> = {}, history?: Turn[], more = false, selection = this.selection) {
    const task = { cwd: 'work', source: 'existing', thread: this.thread, state: 'running', turn: 'one', revision: 'v1',
      latest: { id: 't', items: [{ role: 'assistant', text: '运行中的回答' }] }, ...update }
    await this.publish({ kind: 'view', selection, task, more, history })
  }
  async decode(text: string): Promise<Operation> {
    const body = Buffer.from(JSON.parse(text).command, 'base64url')
    const plain = await webcrypto.subtle.decrypt({
      name: 'AES-GCM', iv: body.subarray(0, 12), additionalData: Buffer.from(this.pc + '/' + this.viewer + '/command'),
    }, secret, body.subarray(12))
    return JSON.parse(Buffer.from(plain).toString())
  }
  async actions() { return Promise.all(this.sent.slice(1).map(s => this.decode(s))) }
  async waitFor(kind: string, count = 1) {
    const found = () => this.actions().then(all => all.filter(op => op.kind === kind))
    // Encryption takes real time, also in a test that holds the clock.
    for (const end = realNow() + 3000; (await found()).length < count && realNow() < end;) await new Promise(resolve => realTimeout(resolve, 5))
    expect((await found()).length, kind).toBeGreaterThanOrEqual(count)
    const op = (await found())[count - 1]!
    if (kind === 'open' || kind === 'new') {
      this.selection = op.id
      this.thread = kind === 'new' ? '' : op.thread!
    }
    return op
  }
  async last() {
    await vi.waitFor(async () => expect((await this.actions()).some(op => ['start', 'steer', 'accept', 'decline', 'stop'].includes(op.kind))).toBe(true))
    return this.decode(this.sent.at(-1)!)
  }
}

let page: VueWrapper
const byIcon = (label: string) => page.get('button[aria-label="' + label + '"]')
const byText = (label: string) => page.findAll('button').find(b => b.text() === label)!
const input = () => page.get<HTMLTextAreaElement>('textarea')
const pressable = (label: string) => vi.waitFor(() => expect(byText(label)?.attributes('disabled')).toBeUndefined())
const sendable = () => vi.waitFor(() => expect(byIcon('发送问题').attributes('disabled')).toBeUndefined())
const bolt = () => document.querySelector<HTMLButtonElement>('.el-popover button.fast')
async function openSettings() {
  await vi.waitFor(() => expect(byIcon('选择模型和思考深度').attributes('disabled')).toBeUndefined())
  await byIcon('选择模型和思考深度').trigger('click')
  await vi.waitFor(() => expect(document.querySelector('.el-popover .options')).toBeTruthy())
}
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
  await byIcon('打开实验室的 Codex 对话').trigger('click')
  await flushPromises()
  const peer = Peer.all.at(-1)!
  expect(peer.url).toMatch(/\/ws\/codex\/first\/$/)
  await peer.ready()
  expect(peer.sent[0]).toBe(JSON.stringify({ ticket: 'ticket' }))
  await peer.list()
  expect((await peer.waitFor('open')).thread).toBe('t1')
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
  sessionStorage.clear()
})

it('guides a Windows user through optional remote access and one desktop restart', async () => {
  await visit([])
  expect(page.find('.device-guide').exists()).toBe(false)
  await page.setProps({ windows: true })
  await page.get('.device-guide button').trigger('click')
  expect(page.text()).toContain('只用远程')
  expect(page.text()).toContain('「重启 ChatGPT」')
  expect(page.text()).not.toContain('连接桌面版')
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

it('shows a refresh by hand until the list is in, also when it fails', async () => {
  await visit()
  let answer!: (rows: Device[]) => void, fail!: (error: Error) => void
  const list = vi.spyOn(devices, 'list').mockImplementation(() => new Promise((yes, no) => { answer = yes; fail = no }))
  const busy = () => byIcon('刷新设备').attributes('aria-busy')
  expect(busy()).toBeUndefined()
  await byIcon('刷新设备').trigger('click')
  expect(busy()).toBe('true')
  answer([first])
  await flushPromises()
  expect(busy()).toBeUndefined()
  await byIcon('刷新设备').trigger('click')
  fail(new Error('offline'))
  await flushPromises()
  expect(busy()).toBeUndefined()
  expect(page.text()).toContain('无法更新设备列表')
  document.dispatchEvent(new Event('visibilitychange')) // on its own: nothing turns
  await flushPromises()
  expect(list).toHaveBeenCalledTimes(4) // with the one on opening the page
  expect(busy()).toBeUndefined()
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

it('dismisses the file panel first when Escape reaches the outer dialog after focus is lost', async () => {
  await visit()
  const peer = await select()
  const file = { id: 'report', name: '报告.pdf' }
  await peer.show({ latest: { id: 'one', at: 0, items: [{ role: 'assistant', text: '报告' }], files: [file] } })
  await vi.waitFor(() => expect(page.find('.file-card').exists()).toBe(true))
  await byIcon('对话文件').trigger('click')
  expect(page.find('.inspector').exists()).toBe(true)
  const dialog = page.findComponent({ name: 'ElDialog' })
  const escape = dialog.props('beforeClose') as () => void
  escape()
  await flushPromises()
  expect(page.find('.inspector').exists()).toBe(false)
  expect(dialog.props('modelValue')).toBe(true)
  escape()
  await flushPromises()
  expect(dialog.props('modelValue')).toBe(false)
})

it('waits for a fresh file handle when reopening a conversation with older pages', async () => {
  const notice = vi.spyOn(ElMessage, 'info')
  await visit()
  const peer = await select()
  const recent: Turn = { id: 'recent', at: 0, items: [{ role: 'user', text: '最近的问题' }] }
  const older = (id: string): Turn => ({ id: 'older', at: 0, items: [{ role: 'assistant', text: '报告' }],
    files: [{ id, name: '报告.pdf' }] })
  await peer.show({}, [older('old'), recent])
  await vi.waitFor(() => expect(page.find('.file-card').exists()).toBe(true))
  peer.close(1006)
  await flushPromises()
  await page.get('.file-card').trigger('click')
  expect(notice).toHaveBeenCalledTimes(1)
  await byIcon('重新连接').trigger('click')
  await flushPromises()
  const next = Peer.all.at(-1)!
  await next.ready()
  await next.list()
  await next.waitFor('open')
  await next.show({}, [recent], true)
  await vi.waitFor(() => expect(page.find('.file-card').exists()).toBe(false))
  expect(page.findAll('.turn').map(t => t.text()).slice(0, 2)).toEqual([expect.stringContaining('报告'), expect.stringContaining('最近的问题')])
  expect((await next.actions()).some(op => op.kind === 'file')).toBe(false)
  await byText('查看更早的消息').trigger('click')
  await next.waitFor('earlier')
  await next.publish({ kind: 'earlier', selection: next.selection, history: [older('new')], more: false })
  await vi.waitFor(() => expect(page.find('.file-card').exists()).toBe(true))
  expect(page.findAll('.turn')).toHaveLength(3)
  await page.get('.file-card').trigger('click')
  expect((await next.waitFor('file')).file).toBe('new')
})

it('asks only for a selected file handle, ignores stale chunks and releases the original on close', async () => {
  const create = vi.fn(() => 'blob:local'), revoke = vi.fn()
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = create
    static revokeObjectURL = revoke
  })
  await visit()
  const peer = await select()
  const file = { id: 'temporary', name: 'results/表格.csv' }
  await peer.show({ latest: { id: 'one', at: 0, items: [{ role: 'assistant', text: '生成完毕' }], files: [file] } })
  await vi.waitFor(() => expect(page.find('.file-card').exists()).toBe(true))
  expect((await peer.actions()).some(op => op.kind === 'file')).toBe(false)
  await page.get('.file-card').trigger('click')
  const op = await peer.waitFor('file')
  expect(op).toMatchObject({ selection: peer.selection, file: file.id, offset: 0 })
  expect(JSON.stringify(op)).not.toContain(file.name)
  const head = { kind: 'file', request: op.id, selection: peer.selection, data: btoa('1,'), total: 3,
    version: 'first', offset: 0, more: false }
  await peer.publish({ ...head, selection: 'old' })
  await peer.publish(head)
  const rest = await peer.waitFor('file', 2)
  expect(rest).toMatchObject({ version: 'first', offset: 2 })
  await peer.publish({ ...head, request: rest.id, offset: 2, data: btoa('2') })
  await vi.waitFor(() => expect(page.findAll('.inspector td').map(cell => cell.text())).toEqual(['1', '2']))
  expect(page.get('.inspector a').attributes('download')).toBe('表格.csv')
  expect(create).toHaveBeenCalledTimes(1)
  await byIcon('关闭文件预览').trigger('click')
  expect(revoke).toHaveBeenCalledWith('blob:local')
  await byIcon('对话文件').trigger('click')
  await page.get('.inspector .file-card').trigger('click')
  const retry = await peer.waitFor('file', 3)
  await peer.publish({ ...head, request: retry.id, offset: 2 })
  await vi.waitFor(() => expect(page.get('.inspector').text()).toContain('未能传回'))
  expect(create).toHaveBeenCalledTimes(1)
})

it('zooms only the open picture, resets on reopen and highlights source without interpreting HTML', async () => {
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = () => 'blob:local'
    static revokeObjectURL = vi.fn()
  })
  await visit()
  const peer = await select()
  const files = [{ id: 'image', name: 'plot.png' }, { id: 'code', name: 'run.py' }]
  await peer.show({ latest: { id: 'one', at: 0, items: [{ role: 'assistant', text: '检查结果' }], files } })
  const open = async (index: number, n: number, text: string) => {
    await vi.waitFor(() => expect(page.findAll('.file-card')).toHaveLength(2))
    await page.findAll('.file-card')[index]!.trigger('click')
    const op = await peer.waitFor('file', n)
    await peer.publish({ kind: 'file', request: op.id, selection: peer.selection, data: btoa(text),
      total: text.length, offset: 0, more: false, version: 'v' })
    await vi.waitFor(() => expect(page.find('.inspector a').exists()).toBe(true))
  }
  // Its own size is known once it has loaded: 200 x 100 in a panel of 424 x 324.
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(424)
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(324)
  const load = async (width: number, height: number) => {
    const img = page.get('.inspector img')
    Object.defineProperties(img.element, { naturalWidth: { value: width }, naturalHeight: { value: height } })
    await img.trigger('load')
  }
  await open(0, 1, 'image')
  await load(200, 100)
  expect(page.get('.zoom').text()).toBe('100%')
  await byIcon('放大').trigger('click')
  await flushPromises()
  expect(page.get('.zoom').text()).toBe('125%')
  expect(page.get<HTMLElement>('.inspector .content').element.style).toMatchObject({ width: '250px', height: '125px' })
  await byIcon('缩小').trigger('click')
  await flushPromises()
  expect(page.get('.zoom').text()).toBe('100%')
  await byIcon('放大').trigger('click')
  await byIcon('关闭文件预览').trigger('click')
  await open(0, 2, 'image')
  await load(800, 200)
  expect(page.get('.zoom').text()).toBe('50%') // whole, whatever the zoom was before
  await byIcon('关闭文件预览').trigger('click')
  const python = 'def render():\n    return "<img src=x>"'
  await open(1, 3, python)
  expect(page.get('.source .keyword').text()).toBe('def')
  expect(page.get('.source pre').text()).toBe(python)
  expect(page.find('.source img').exists()).toBe(false)
})

it('requests a recorded change separately and never offers patch bytes as an original download', async () => {
  await visit()
  const peer = await select()
  const file = { id: 'opaque', name: 'demo.py', change: { id: 'patch', added: 1, removed: 1 } }
  await peer.show({ latest: { id: 'one', at: 0, items: [{ role: 'step', text: '文件变更' }], files: [file] } })
  await vi.waitFor(() => expect(page.get('.file-card').text()).toContain('+1'))
  await page.get('.file-card').trigger('click')
  const op = await peer.waitFor('file')
  expect(op).toMatchObject({ change: 'patch', file: 'opaque' })
  const diff = '@@ -1 +1 @@\n-before\n+<img src=x>'
  const packet = { kind: 'file', request: op.id, selection: peer.selection, data: btoa(diff),
    total: diff.length, version: 'patch', offset: 0, more: false }
  await peer.publish(packet)
  await vi.waitFor(() => expect(page.get('.diff .added').text()).toBe('+<img src=x>'))
  expect(page.find('.inspector img, .inspector a').exists()).toBe(false)
  await page.findAll('.inspector input[type="radio"]')[1]!.setValue(true)
  const next = await peer.waitFor('file', 2)
  expect(next.file).toBe('opaque')
  expect(next.change).toBeUndefined()
  await peer.publish(packet)
  expect(page.find('.diff').exists()).toBe(false)
})

it('holds an excerpt with the original draft, limits the entire question and clears both only on receipt', async () => {
  await visit()
  const peer = await select()
  const latest: Turn = { id: 'one', at: 0, items: [{ role: 'assistant', text: '参考结果\n\n' + '文'.repeat(400) }] }
  await peer.show({ latest, state: 'done' })
  await vi.waitFor(() => byIcon('引用回答'))
  await input().setValue('继续核对')
  await byIcon('引用回答').trigger('click')
  const excerpt = page.get('.quote').text()
  expect(excerpt).toMatch(/^参考结果 文+…$/)
  expect(excerpt).toHaveLength(320)
  await byIcon('移除引用').trigger('click')
  expect(input().element.value).toBe('继续核对')
  await input().setValue('长'.repeat(799))
  await byIcon('引用回答').trigger('click')
  expect(page.find('.quote').exists()).toBe(false)
  expect(input().element.value).toHaveLength(799)
  await input().setValue('继续核对')
  await byIcon('引用回答').trigger('click')
  expect(peer.sent).toHaveLength(3)
  await byIcon('发送问题').trigger('click')
  const op = await peer.waitFor('start')
  expect(op.text).toBe('> ' + excerpt + '\n\n继续核对')
  expect(page.get('.question').text()).toBe(op.text)
  expect(page.find('.quote').exists()).toBe(false)
  await peer.publish({ kind: 'error', request: op.id, note: '无法发送' })
  await sendable()
  expect(page.find('.quote').exists()).toBe(true)
  expect(input().element.value).toBe('继续核对')
  expect(page.find('.question').exists()).toBe(false)
  await byIcon('发送问题').trigger('click')
  const retry = await peer.waitFor('start', 2)
  await peer.show({ latest: question('two', retry.text!), state: 'done', receipt: retry.id, ok: true })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(page.find('.quote').exists()).toBe(false)
  expect(input().element.value).toBe('')
})

it('offers Fast in the model list when there is no effort slider', async () => {
  await visit()
  const peer = await select()
  const models = [{ id: 'm', name: 'Quick', efforts: [], fast: true }]
  const settings = { model: 'm', effort: '', serviceTier: null }
  const task = { thread: 't1', cwd: 'work', state: 'done', revision: 'v1', settings }
  await peer.publish({ kind: 'view', selection: peer.selection, task, models })
  await openSettings()
  expect(document.querySelector('.el-popover input[type=range]')).toBeNull()
  expect(bolt()?.getAttribute('aria-pressed')).toBe('false')
  expect(page.get('.model-button').attributes('aria-description')).toBe('Quick Fast 已关闭')
  bolt()!.click()
  const op = await peer.waitFor('settings')
  expect(op).toMatchObject({ model: 'm', serviceTier: 'priority', text: '' })
  expect(op).not.toHaveProperty('effort')
})

it('syncs the next turn to the PC without a prompt and follows local changes, even after a steer', async () => {
  await visit()
  const peer = await select()
  const models = [
    { id: 'm', name: 'Quick', efforts: ['low', 'high'], defaultEffort: 'low', fast: true },
    { id: 'n', name: 'Standard', efforts: ['medium'], defaultEffort: 'medium', fast: false },
  ]
  const settings = { model: 'm', effort: 'high', serviceTier: 'priority' } as const
  const task = { thread: 't1', cwd: 'work', state: 'running', turn: 'one', revision: 'v1', settings }
  await peer.publish({ kind: 'view', selection: peer.selection, task, models })
  await vi.waitFor(() => expect(page.get('.model-button').attributes('aria-description')).toContain('Fast 已开启'))
  expect(page.find('.model-button .speed').exists()).toBe(true)
  expect(page.find('.composer button.fast').exists()).toBe(false)
  await input().setValue('保留补充')
  await openSettings()
  expect(bolt()?.getAttribute('aria-pressed')).toBe('true')
  bolt()!.click()
  const update = await peer.waitFor('settings')
  expect(update).toMatchObject({ model: 'm', effort: 'high', serviceTier: null, revision: 'v1', text: '' })
  expect((await peer.actions()).some(op => op.kind === 'start')).toBe(false)
  await peer.show({ settings: { ...settings, serviceTier: null }, revision: 'v2', receipt: update.id, ok: true })
  await vi.waitFor(() => expect(byIcon('发送补充').attributes('disabled')).toBeUndefined())
  expect(page.find('.model-button .speed').exists()).toBe(false)
  expect(input().element.value).toBe('保留补充')
  await byIcon('发送补充').trigger('click')
  const steer = await peer.waitFor('steer')
  expect(steer).not.toHaveProperty('serviceTier')
  expect(steer).not.toHaveProperty('model')
  await peer.show({ state: 'done', settings, revision: 'v3', receipt: steer.id, ok: true })
  await vi.waitFor(() => expect(page.get('.model-button').attributes('aria-description')).toContain('Fast 已开启'))
  await vi.waitFor(() => expect(input().element.value).toBe(''))
  const picker = page.getComponent({ name: 'ModelPicker' })
  picker.vm.$emit('select', 'n')
  await flushPromises()
  expect(page.find('.model-button .speed').exists()).toBe(false)
  expect(bolt()).toBeNull()
  await input().setValue('重新开始')
  await byIcon('发送问题').trigger('click')
  expect(await peer.waitFor('start')).toMatchObject({ model: 'n', effort: 'medium', serviceTier: null, text: '重新开始' })
})

it('confirms full access for the selected draft, then follows the computer without reapplying it', async () => {
  await visit()
  const peer = await select()
  const access: Task['access'] = { current: 'read', reason: '', options: ['read', 'ask', 'review', 'full'] }
  const choose = (name: string) => page.getComponent({ name: 'AccessPicker' }).vm.$emit('choose', name)
  await peer.show({ access })
  await vi.waitFor(() => expect(byIcon('对话权限 · 只读').attributes('disabled')).toBeDefined())
  await peer.show({ state: 'done', access })
  await byText('新对话').trigger('click')
  await peer.waitFor('new')
  await peer.show({ source: 'waiting', state: 'waiting', latest: null, turn: '', access })
  await vi.waitFor(() => expect(byIcon('对话权限 · 只读').attributes('disabled')).toBeUndefined())
  vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
  choose('full')
  await flushPromises()
  expect(ElMessageBox.confirm).toHaveBeenCalledWith(expect.stringContaining('实验室'), '允许完全访问？',
    expect.objectContaining({ autofocus: false, confirmButtonType: 'danger' }))
  expect(byIcon('对话权限 · 只读').text()).toBe('只读')
  choose('full')
  await vi.waitFor(() => expect(byIcon('对话权限 · 完全访问').text()).toBe('完全访问'))
  expect((await peer.actions()).some(op => ['access', 'start'].includes(op.kind))).toBe(false)
  await input().setValue('测试')
  await byIcon('发送问题').trigger('click')
  const start = await peer.waitFor('start')
  expect(start).toMatchObject({ confirmed: true, access: 'full', text: '测试' })
  peer.thread = 't2'
  await peer.show({ access, state: 'done', revision: 'v2', receipt: start.id, ok: true })
  await vi.waitFor(() => expect(byIcon('对话权限 · 只读').attributes('disabled')).toBeUndefined())
  choose('ask')
  const update = await peer.waitFor('access')
  expect(update).toMatchObject({ access: 'ask', text: '', revision: 'v2' })
  expect(update).not.toHaveProperty('confirmed')
  expect(update).not.toHaveProperty('serviceTier')
})

it('does not reuse a previous chat’s Fast switch or publish slider edits after changing selection', async () => {
  await visit()
  const peer = await select()
  const settings = { model: 'm', effort: 'low' }
  const models = [{ id: 'm', name: 'Local', efforts: ['low', 'high'], defaultEffort: 'low', fast: true }]
  await peer.list(['t1', 't2'])
  await peer.publish({ kind: 'view', selection: peer.selection, models,
    task: { thread: 't1', cwd: 'work', state: 'done', revision: 'v1', settings } })
  await openSettings()
  expect(bolt()?.getAttribute('aria-pressed')).toBe('mixed')
  expect(page.get('.model-button').attributes('aria-description')).toContain('Fast 待确认')
  expect(page.find('.model-button .speed.unknown').exists()).toBe(true)
  const picker = page.getComponent({ name: 'ModelPicker' })
  picker.vm.$emit('update:effort', 'high')
  await page.findAll('button').find(b => b.text().includes('first-t2'))!.trigger('click')
  await peer.waitFor('open', 2)
  await peer.show({ state: 'done' })
  await vi.waitFor(() => expect(bolt()).toBeNull())
  expect(page.find('.model-button .speed').exists()).toBe(false)
  await new Promise(resolve => setTimeout(resolve, 280))
  expect((await peer.actions()).some(op => op.kind === 'settings')).toBe(false)
  await input().setValue('其他对话')
  await byIcon('发送问题').trigger('click')
  const start = await peer.waitFor('start')
  expect(start.serviceTier).toBeNull()
  expect(start).not.toHaveProperty('model')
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
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(input().element.value).toBe('')
  await input().setValue('补充图例')
  await peer.show({ state: 'waiting', turn: '', revision: 'v2' })
  await vi.waitFor(() => expect(page.find('button[aria-label="发送问题"]').exists()).toBe(true))
  expect(input().element.value).toBe('补充图例')
  vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
  await byIcon('发送问题').trigger('click')
  await flushPromises()
  expect(peer.sent).toHaveLength(4)
  await byIcon('发送问题').trigger('click')
  await vi.waitFor(() => expect(peer.sent).toHaveLength(5))
  const next = await peer.last()
  expect(next.kind).toBe('start')
  await peer.show({ state: 'failed', receipt: next.id, ok: false })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(input().element.value).toBe('补充图例')
  // Closing only hides the view: the draft stays, and the conversation reopens with it.
  await byIcon('关闭远程视图').trigger('click')
  await flushPromises()
  expect(page.findComponent({ name: 'ElDialog' }).props('modelValue')).toBe(false)
  expect(ElMessageBox.confirm).not.toHaveBeenCalledWith(expect.anything(), '关闭远程视图', expect.anything())
  await byIcon('打开实验室的 Codex 对话').trigger('click')
  await flushPromises()
  expect(input().element.value).toBe('补充图例')
})

it('says in the conversation what Codex is doing, and leaves the header to the title', async () => {
  await visit()
  const peer = await select()
  const question = { role: 'user', text: '算一下' } as const
  const run = (...items: Turn['items']) => peer.show({ state: 'running', latest: { id: 'one', at: 0, items: [question, ...items] } })
  const line = () => page.find('.doing').exists() ? page.get('.doing').text() : ''
  await run()
  await vi.waitFor(() => expect(line()).toBe('正在思考'))
  expect(page.get('.pane header').text()).toBe('first-t1')
  await run({ role: 'step', text: 'pytest', activity: 'command', status: 'inProgress' })
  await vi.waitFor(() => expect(line()).toBe('正在执行 · pytest'))
  const done = { role: 'step', text: 'pytest', activity: 'command', status: 'completed' } as const
  await run(done, { role: 'assistant', text: '结果是' })
  await vi.waitFor(() => expect(line()).toBe('正在回答'))
  // The text stops growing: Codex is thinking about the next step.
  await vi.waitFor(() => expect(line()).toBe('正在思考'), { timeout: 4000 })
  await peer.show({ state: 'failed', latest: { id: 'one', at: 0, items: [question, done] } })
  await vi.waitFor(() => expect(line()).toBe('任务失败'))
  await peer.show({ state: 'done', latest: { id: 'one', at: 0, items: [question, done] } })
  await vi.waitFor(() => expect(line()).toBe(''))
})

it('locates questions and steers without sending an action, and offers approvals while reading earlier answers', async () => {
  await visit()
  const peer = await select()
  const latest: Turn = { id: 'one', at: 0, items: [
    { role: 'user', text: '初次提问' }, { role: 'assistant', text: '回答' }, { role: 'user', text: '追加要求' },
  ] }
  await peer.show({ state: 'done', latest })
  await vi.waitFor(() => expect(page.findAll('.question')).toHaveLength(2))
  expect(page.find('.pane .status-tag').exists()).toBe(false)
  const chat = page.get<HTMLElement>('.history')
  Object.defineProperties(chat.element, { clientHeight: { value: 300 }, scrollHeight: { value: 1200 } })
  Object.defineProperty(page.findAll('.question')[1]!.element, 'getBoundingClientRect', { value: () => ({ top: 212 }) })
  chat.element.scrollTop = 0
  await byIcon('对话信息').trigger('click')
  const prompts = () => [...document.querySelectorAll<HTMLButtonElement>('.questions button')]
  await vi.waitFor(() => expect(prompts().map(b => b.textContent)).toEqual(['1初次提问', '2追加要求']))
  prompts()[1]!.click()
  await flushPromises()
  expect(chat.element.scrollTop).toBe(200)
  expect(byIcon('回到最新').attributes('disabled')).toBeUndefined()
  await peer.show({ state: 'command', approval, latest })
  await vi.waitFor(() => expect(byText('前往审批')).toBeDefined())
  expect(chat.element.scrollTop).toBe(200)
  await byText('前往审批').trigger('click')
  expect(chat.element.scrollTop).not.toBe(200)
  expect(peer.sent).toHaveLength(3)
})

it('opens the search with Ctrl K wherever the focus went, except under another dialog or once the view is closed', async () => {
  await visit()
  const holder = document.body.appendChild(page.element)
  const other = document.body.appendChild(document.createElement('div'))
  try {
    await (await select()).show({ state: 'done' })
    const box = page.get<HTMLInputElement>('input[aria-label="搜索对话"]').element
    const press = (target: Element) => !target.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true }))
    for (const target of [page.get('.codex-history').element, document.body, page.get('.entry').element]) {
      await byIcon('收起历史对话').trigger('click')
      expect(press(target)).toBe(true)
      await vi.waitFor(() => expect(document.activeElement).toBe(box))
      expect(page.find('.workspace.collapsed').exists()).toBe(false)
      box.blur()
    }
    expect(press(other)).toBe(false)
    await byIcon('关闭远程视图').trigger('click')
    expect(press(document.body)).toBe(false)
  } finally {
    holder.remove()
    other.remove()
  }
})

it('shows the original history before continuing, pages back and never creates on an unavailable selection', async () => {
  await visit()
  const peer = await select()
  const firstTurn: Turn = { id: 'one', at: 0, items: [{ role: 'user', text: '原始问题' }] }
  await peer.show({ state: 'done' }, [firstTurn], true)
  await vi.waitFor(() => expect(page.text()).toContain('原始问题'))
  await byText('查看更早的消息').trigger('click')
  expect((await peer.waitFor('earlier')).selection).toBe(peer.selection)
  await peer.publish({ kind: 'earlier', selection: peer.selection, history: [
    { id: 'older', items: [{ role: 'user', text: '更早的问题' }] },
  ], more: false })
  await vi.waitFor(() => expect(page.text()).toContain('更早的问题'))
  expect(page.text().indexOf('更早的问题')).toBeLessThan(page.text().indexOf('原始问题'))
  const line = (id: string): Turn => ({ id, at: 0, items: [{ role: 'assistant', text: id + '回答' }] })
  await peer.show({ state: 'done', latest: line('三') }, [line('t'), line('二'), line('三')])
  await vi.waitFor(() => expect(page.text()).toContain('二回答'))
  expect(page.text()).toContain('更早的问题')
  expect(page.text()).not.toContain('运行中的回答')
  expect(page.findAll('article')).toHaveLength(5)
  await input().setValue('别发到新对话')
  await peer.publish({ kind: 'unavailable', selection: peer.selection, note: '本机已关闭对话' })
  await vi.waitFor(() => expect(page.text()).toContain('本机已关闭对话'))
  expect(input().element.readOnly).toBe(true)
  expect(page.find('[aria-label="发送问题"]').exists()).toBe(false)
  expect((await peer.actions()).map(op => op.kind)).toEqual(['list', 'open', 'earlier'])
})

it('combines two PCs with identical thread IDs, keeps drafts apart and ignores superseded selections', async () => {
  await visit([first, { ...second, online: true }])
  expect(page.findAll('.pick').map(b => b.text())).toEqual(['实验室在线', '宿舍在线'])
  await byIcon('打开实验室的 Codex 对话').trigger('click')
  await flushPromises()
  // A device card opens that computer; 全部电脑 shows both.
  await page.get('select[aria-label="筛选电脑"]').setValue('')
  const [a, b] = Peer.all as [Peer, Peer]
  await a.ready()
  await b.ready()
  await a.list(['t1', 't2'])
  await b.list()
  expect((await a.waitFor('open')).thread).toBe('t1')
  await a.show({ state: 'done' })
  await vi.waitFor(() => expect(page.findAll('.entry')).toHaveLength(3))
  await vi.waitFor(() => expect(page.find('textarea').exists()).toBe(true))
  await input().setValue('实验室草稿')
  const click = (title: string) => page.get('button[title="' + title + '"]').trigger('click')
  await click('second-t1')
  await b.waitFor('open')
  await b.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.value).toBe(''))
  await input().setValue('第二台草稿')
  await click('first-t2')
  await a.waitFor('open', 2)
  await a.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.value).toBe(''))
  const previous = a.selection
  await click('first-t1')
  await a.waitFor('open', 3)
  await a.show({ state: 'done' })
  await a.show({ state: 'command', approval }, [], false, previous)
  // The draft is back at once, but can be sent only after the computer has answered.
  await sendable()
  expect(input().element.value).toBe('实验室草稿')
  expect(page.text()).not.toContain('允许一次')
  await byIcon('发送问题').trigger('click')
  expect(await a.last()).toMatchObject({ kind: 'start', selection: a.selection, text: '实验室草稿' })
  expect((await b.actions()).map(op => op.kind)).toEqual(['list', 'open', 'leave'])
})

it('opens history directly from the helper, searches, groups, and starts a new thread only on request', async () => {
  history.replaceState({}, '', '/codex#history')
  acceptHandoff()
  await visit()
  expect(location.hash).toBe('')
  const peer = Peer.all[0]!
  await peer.ready()
  await peer.list(['t1', 't2'], '', true)
  await peer.waitFor('open')
  await peer.show({ state: 'done' })
  await vi.waitFor(() => expect(page.findAll('.entry')).toHaveLength(2))
  await byText('加载更多对话').trigger('click')
  await peer.waitFor('more')
  await peer.list(['t3'], '', false, 'append')
  await vi.waitFor(() => expect(page.findAll('.entry')).toHaveLength(3))
  await byIcon('按项目分组').trigger('click')
  expect(page.findAll('.folder')).toHaveLength(1)
  await page.get('input[aria-label="搜索对话"]').setValue('旧问题')
  expect((await peer.waitFor('list', 2)).text).toBe('旧问题')
  await peer.list(['t3'], '旧问题')
  await vi.waitFor(() => expect(page.findAll('.entry')).toHaveLength(1))
  await byText('新对话').trigger('click')
  expect((await peer.waitFor('new')).thread).toBe('')
  await peer.show({ source: 'waiting', state: 'waiting', latest: null, turn: '' })
  await vi.waitFor(() => expect(page.text()).toContain('今天想研究什么？'))
  expect((await peer.actions()).some(op => op.kind === 'start')).toBe(false)
})

it('finds loaded folders and device names alongside matching messages without duplicate threads', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await peer.list(['t1', 't2'])
  const search = page.get('input[aria-label="搜索对话"]')
  await byIcon('按项目分组').trigger('click')
  await page.get('.folder').trigger('click')
  expect(page.findAll('.entry')).toHaveLength(0)
  await search.setValue('实验室')
  await peer.waitFor('list', 2)
  await peer.list([], '实验室')
  await vi.waitFor(() => expect(page.findAll('.entry')).toHaveLength(2))
  await search.setValue('工作目录')
  await peer.waitFor('list', 3)
  await peer.list(['t1', 't3'], '工作目录')
  await vi.waitFor(() => expect(page.findAll('.entry')).toHaveLength(3))
})

it('retries a list error on the same connection, preserving the active task when another PC is revoked', async () => {
  await visit([first, second])
  const peer = await select()
  await peer.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('原文')
  vi.mocked(devices.list).mockResolvedValue([first])
  document.dispatchEvent(new Event('visibilitychange'))
  await flushPromises()
  expect(input().element.value).toBe('原文')
  await page.get('input[aria-label="搜索对话"]').setValue('其他问题')
  const op = await peer.waitFor('list', 2)
  await peer.publish({ kind: 'error', request: op.id, note: '读取失败' })
  await vi.waitFor(() => expect(page.text()).toContain('读取失败'))
  await byIcon('重新连接').trigger('click')
  expect((await peer.waitFor('list', 3)).text).toBe('其他问题')
  expect(Peer.all).toHaveLength(1)
  await byIcon('发送问题').trigger('click')
  expect((await peer.waitFor('start')).selection).toBe(peer.selection)
})

it('stays connected through a short look away, after a long one shows what was read while reconnecting', async () => {
  const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('未发送')
  const away = async (ms: number) => {
    hidden.mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(ms)
    if (ms > 60_000) expect(peer.readyState).toBe(3)
    hidden.mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
  }
  vi.useFakeTimers()
  try {
    await away(60_000)
    expect(peer.readyState).toBe(1)
    expect(Peer.all).toHaveLength(1)
    await away(5 * 60_000)
  } finally { vi.useRealTimers() }
  // Back: connecting again at once, the last list and conversation still on screen.
  await vi.waitFor(() => expect(Peer.all).toHaveLength(2))
  expect(page.findAll('.entry .title').map(t => t.text())).toEqual(['first-t1'])
  expect(page.get('.pane').text()).toContain('运行中的回答')
  expect(page.get('.pane .status-tag').text()).toBe('连接中')
  expect(page.text()).not.toContain('电脑已离线')
  const next = Peer.all[1]!
  await next.ready()
  await next.list()
  expect((await next.waitFor('open')).thread).toBe('t1')
  await next.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(input().element.value).toBe('未发送')
  vi.mocked(devices.list).mockResolvedValue([{ ...first, online: false }])
  document.dispatchEvent(new Event('visibilitychange'))
  await vi.waitFor(() => expect(page.text()).toContain('电脑已离线'))
  expect(input().element.value).toBe('未发送')
})

it('renews just the viewer on provider change and discards a delete confirmation from the old connection', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('保留草稿')
  await peer.publish({ kind: 'catalog', query: '', mode: 'replace', more: false, manage: true,
    rows: [{ id: 't1', title: '原记录', project: '工作目录', updated: 1, state: 'idle' }] })
  let accept!: () => void
  vi.mocked(ElMessageBox.confirm).mockImplementationOnce(() => new Promise(resolve => { accept = () => resolve(confirmed) }))
  await vi.waitFor(() => page.get('.thread-list').getComponent({ name: 'ElDropdown' }))
  page.get('.thread-list').getComponent({ name: 'ElDropdown' }).vm.$emit('command', 'delete')
  await vi.waitFor(() => expect(accept).toBeTypeOf('function'))
  await peer.publish({ kind: 'reconnect', retry: false })
  await vi.waitFor(() => expect(Peer.all).toHaveLength(2))
  expect(page.text()).not.toContain('电脑已离线')
  expect(page.text()).not.toContain('运行中的回答')
  const next = Peer.all[1]!
  await next.ready()
  await next.list()
  expect((await next.waitFor('open')).thread).toBe('t1')
  await next.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  accept()
  await flushPromises()
  expect((await next.actions()).map(op => op.kind).sort()).toEqual(['list', 'open'])
  expect(input().element.value).toBe('保留草稿')
  await byIcon('发送问题').trigger('click')
  expect((await next.waitFor('start')).text).toBe('保留草稿')
})

it('clears each account immediately but spaces out repeat connections even after a successful list', async () => {
  await visit()
  const first = await select()
  await first.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('未发送')
  vi.useFakeTimers()
  try {
    await first.publish({ kind: 'reconnect', retry: false })
    await vi.waitFor(() => expect(Peer.all).toHaveLength(2))
    const next = Peer.all[1]!
    await next.ready()
    await next.list()
    await next.waitFor('open')
    await next.show({ state: 'done' })
    await vi.waitFor(() => expect(page.text()).toContain('运行中的回答'))
    await next.publish({ kind: 'reconnect', retry: false })
    await vi.waitFor(() => expect(next.readyState).toBe(3))
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(2000)
    expect(Peer.all).toHaveLength(2)
    expect(page.text()).not.toContain('运行中的回答')
    expect(page.text()).not.toContain('first-t1')
    expect(input().element.value).toBe('未发送')
    await vi.advanceTimersByTimeAsync(2000)
    expect(Peer.all).toHaveLength(3)
    const third = Peer.all[2]!
    await third.ready()
    await third.publish({ kind: 'catalog', query: '', mode: 'replace', more: false,
      rows: [{ id: 't1', title: '当前可见的标题', project: '工作目录', updated: 2, state: 'idle' }] })
    await third.waitFor('open')
    await vi.waitFor(() => expect(page.get('.pane h2').text()).toBe('当前可见的标题'))
    expect((await third.actions()).map(op => op.kind).sort()).toEqual(['list', 'open'])
  } finally { vi.useRealTimers() }
})

it('backs off on local Codex errors without dropping the online computer or replaying a pending approval', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'command', approval })
  await vi.waitFor(() => expect(page.text()).toContain('允许一次'))
  await pressable('允许一次')
  await byText('允许一次').trigger('click')
  await peer.waitFor('accept')
  vi.useFakeTimers()
  try {
    await peer.publish({ kind: 'reconnect', retry: true })
    await vi.waitFor(() => expect(page.text()).toContain('正在重新连接电脑上的 Codex'))
    expect(page.text()).not.toContain('电脑已离线')
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(2000)
    expect(Peer.all).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(2000)
    expect(Peer.all).toHaveLength(2)
  } finally { vi.useRealTimers() }
  const next = Peer.all[1]!
  await next.ready()
  await next.waitFor('open')
  expect((await next.actions()).map(op => op.kind).sort()).toEqual(['list', 'open'])
  expect((await peer.actions()).map(op => op.kind).sort()).toEqual(['accept', 'list', 'open'])
})

it('suggests checking the PC after three local failures and keeps retrying until the list is readable', async () => {
  await visit()
  await byIcon('打开实验室的 Codex 对话').trigger('click')
  await flushPromises()
  const hint = '请在电脑上打开 ChatGPT'
  vi.useFakeTimers()
  try {
    for (let i = 0; i < 4; i++) {
      const peer = Peer.all[i]!
      await peer.ready()
      await peer.publish({ kind: 'reconnect', retry: true })
      await vi.waitFor(() => expect(peer.readyState).toBe(3))
      expect(page.get('.issue').text()).toContain(i < 2 ? '正在重新连接' : hint)
      expect(page.text()).not.toContain('电脑已离线')
      await vi.advanceTimersByTimeAsync(4000)
      expect(Peer.all).toHaveLength(i + 2)
    }
    const recovered = Peer.all[4]!
    await recovered.ready()
    expect(page.text()).toContain(hint)
    await recovered.list()
    await vi.waitFor(() => expect(page.text()).toContain('first-t1'))
    expect(page.text()).not.toContain(hint)
    await recovered.publish({ kind: 'reconnect', retry: true })
    await vi.waitFor(() => expect(page.get('.issue').text()).toContain('正在重新连接'))
  } finally { vi.useRealTimers() }
})

it('keeps new drafts on their own computer and never carries a project onto another computer', async () => {
  await visit([first, { ...second, online: true }])
  await byIcon('打开实验室的 Codex 对话').trigger('click')
  await flushPromises()
  const [a, b] = Peer.all as [Peer, Peer]
  for (const peer of [a, b]) {
    await peer.ready()
    await peer.publish({ kind: 'catalog', mode: 'replace', query: '', more: false, rows: [],
      space: { create: true, projects: [{ key: peer.pc, name: '论文', hint: '' }] } })
  }
  await vi.waitFor(() => expect(page.find('.folder').exists()).toBe(true))
  await page.get('.folder').trigger('click')
  expect((await a.waitFor('new')).project).toBe('first')
  const fresh = { source: 'waiting', state: 'waiting', latest: null, turn: '' } as const
  await a.show({ ...fresh, project: 'first' })
  await vi.waitFor(() => expect(page.find('textarea').exists()).toBe(true))
  await input().setValue('电脑一')
  const change = (id: string) => page.get('select[aria-label="选择工作电脑"]').setValue(id)
  await change('second')
  expect((await b.waitFor('new')).project).toBeUndefined()
  await b.show(fresh)
  await vi.waitFor(() => expect(input().element.value).toBe(''))
  await input().setValue('电脑二')
  await change('first')
  expect((await a.waitFor('new', 2)).project).toBeUndefined()
  await a.show(fresh)
  await vi.waitFor(() => expect(input().element.value).toBe('电脑一'))
  expect((await a.actions()).some(op => op.kind === 'start')).toBe(false)
})

it('keeps a new draft across a location change and a thread that failed on its first turn', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await peer.publish({ kind: 'catalog', mode: 'replace', query: '', more: false, rows: [],
    space: { create: true, projects: [{ key: 'paper', name: '论文', hint: '' }] } })
  await vi.waitFor(() => expect(page.get('.folder').text()).toBe('论文'))
  await byText('新对话').trigger('click')
  await peer.waitFor('new')
  const fresh = { source: 'waiting', state: 'waiting', latest: null, turn: '' } as const
  await peer.show(fresh)
  await vi.waitFor(() => expect(page.text()).toContain('今天想研究什么？'))
  await input().setValue('核对试验记录')
  await byIcon('在「论文」中新建对话').trigger('click')
  expect(await peer.waitFor('new', 2)).toMatchObject({ thread: '', project: 'paper' })
  await peer.show({ ...fresh, cwd: 'other', project: 'paper' })
  await sendable()
  expect(input().element.value).toBe('核对试验记录')
  await byIcon('发送问题').trigger('click')
  const op = await peer.waitFor('start')
  expect(ElMessageBox.confirm).toHaveBeenCalled()
  expect(page.get('.question').text()).toBe('核对试验记录')
  expect(page.text()).toContain('发送中')
  expect(input().element.value).toBe('')
  await peer.show({ ...fresh, source: 'new', thread: 'new-id', cwd: 'other', project: 'paper', receipt: op.id, ok: false })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(page.find('.question').exists()).toBe(false)
  expect(input().element.value).toBe('核对试验记录')
})

const approval = { id: 'a1', cwd: 'work/data', detail: 'echo <img src=x>', reason: '写入文本', canAccept: true }
it('shows the exact request as text, binds a single decision and never resends after reconnect', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'command', approval, approvals: 2 })
  await vi.waitFor(() => expect(page.get('pre').text()).toBe(approval.detail))
  expect(page.html()).not.toContain('src="x"')
  expect(page.get('.review').text()).toMatch(/执行命令实验室 · 待审批 2 项work\/data/)
  await pressable('允许一次')
  await byText('允许一次').trigger('click')
  await byText('允许一次').trigger('click')
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  expect(await peer.last()).toMatchObject({ kind: 'accept', approval: 'a1', revision: 'v1' })
  expect(peer.sent).toHaveLength(4)
  peer.close(1006)
  await flushPromises()
  expect(page.text()).not.toContain('允许一次')
  await byIcon('重新连接').trigger('click')
  await flushPromises()
  const next = Peer.all.at(-1)!
  await next.ready()
  await next.list()
  await next.waitFor('open')
  expect(devices.connect).toHaveBeenCalledTimes(2)
  // Only the list and the reopening, never the approval again (the two are encrypted concurrently: either may go first).
  expect((await next.actions()).map(op => op.kind).sort()).toEqual(['list', 'open'])
})

it('never gives a tap to a request that has just replaced another, and leaves incomplete file changes to the computer', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'file', approval })
  await vi.waitFor(() => expect(page.text()).toContain('允许一次'))
  await pressable('允许一次')
  await peer.show({ state: 'file', approval: { ...approval, id: 'a2', detail: 'rm' } })
  await vi.waitFor(() => expect(page.get('pre').text()).toBe('rm'))
  await byText('允许一次').trigger('click')
  await peer.show({ state: 'file', approval: { ...approval, id: 'a2', canAccept: false } })
  await vi.waitFor(() => expect(page.text()).not.toContain('允许一次'))
  await pressable('拒绝')
  expect(peer.sent).toHaveLength(3)
  await byText('拒绝').trigger('click')
  expect(await peer.last()).toMatchObject({ kind: 'decline', approval: 'a2' })
})

it('only sends a stop for the current turn and drops access without leaking the unfinished draft', async () => {
  await visit()
  const peer = await select()
  await peer.show()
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
  expect(page.findComponent(MyDevices).emitted('draft')).toEqual([['实验室 · first-t1\n草稿']])
  expect(peer.sent).toHaveLength(4)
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
  await next.ready()
  await next.list()
  await next.waitFor('open')
  await next.show({ state: 'waiting' })
  await vi.waitFor(() => expect(page.find('button[aria-label="发送问题"]').exists()).toBe(true))
  await peer.show({ state: 'command', approval })
  await flushPromises()
  expect(page.text()).not.toContain('允许一次')
  next.onmessage?.({ data: JSON.stringify({ snapshot: 'tampered' }) })
  await vi.waitFor(() => expect(page.text()).toContain('连接无效'))
  expect(page.find('textarea').exists()).toBe(false)
  expect(next.sent).toHaveLength(3)
})

it('waits for the correct archive receipt in folder search, even if a newer list has arrived', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await page.get('input[aria-label="搜索对话"]').setValue('工作目录')
  await peer.waitFor('list', 2)
  const update = (managed = '') =>
    peer.publish({ kind: 'catalog', mode: 'replace', rows: [], query: '工作目录', more: false, manage: true, managed })
  await update()
  await vi.waitFor(() => expect(page.find('.aside').exists()).toBe(true))
  page.get('.thread-list').getComponent({ name: 'ElDropdown' }).vm.$emit('command', 'archive')
  const archive = await peer.waitFor('archive')
  await update('an-older-request')
  expect(page.get('.entry').attributes('aria-busy')).toBe('true')
  await update(archive.id)
  await vi.waitFor(() => expect(page.find('.entry').exists()).toBe(false))
})

it('refreshes recent conversations before restoring a folder search after a legacy archive', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await page.get('input[aria-label="搜索对话"]').setValue('工作目录')
  await peer.waitFor('list', 2)
  const result = { kind: 'catalog', mode: 'replace', rows: [], query: '工作目录', more: false, manage: true }
  await peer.publish(result)
  await vi.waitFor(() => expect(page.find('.aside').exists()).toBe(true))
  page.get('.thread-list').getComponent({ name: 'ElDropdown' }).vm.$emit('command', 'archive')
  await peer.waitFor('archive')
  await peer.publish(result)
  expect((await peer.waitFor('list', 3)).text).toBe('')
  await peer.list(['t2'])
  expect((await peer.waitFor('list', 4)).text).toBe('工作目录')
  await peer.publish(result)
  await vi.waitFor(() => expect(page.findAll('.entry .title').map(t => t.text())).toEqual(['first-t2']))
  expect((await peer.actions()).filter(op => op.kind === 'list')).toHaveLength(4)
})

it('does not retry archive after a timeout or disconnect', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  const catalog = () => peer.publish({ kind: 'catalog', mode: 'replace', managed: '', query: '', more: false, manage: true,
    rows: [{ id: 't1', title: 'first-t1', state: 'idle', updated: 11 }] })
  await catalog()
  await vi.waitFor(() => expect(page.find('.aside').exists()).toBe(true))
  const archive = () => page.get('.thread-list').getComponent({ name: 'ElDropdown' }).vm.$emit('command', 'archive')
  vi.useFakeTimers()
  try {
    archive()
    await peer.waitFor('archive')
    await vi.advanceTimersByTimeAsync(21000)
    await peer.waitFor('list', 2)
    expect(page.get('.entry').attributes('aria-busy')).toBe('false')
    expect((await peer.actions()).filter(op => op.kind === 'archive')).toHaveLength(1)
    await catalog()
    archive()
    await peer.waitFor('archive', 2)
    peer.close()
    await vi.advanceTimersByTimeAsync(4100)
    const next = Peer.all.at(-1)!
    await next.ready()
    await next.list()
    expect((await next.actions()).some(op => op.kind === 'archive')).toBe(false)
    expect(page.get('.entry').text()).toContain('first-t1')
  } finally { vi.useRealTimers() }
})

it('pins, archives and deletes through the computer, retaining the current conversation on refusal', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  const list = (managed = '', pinned = false, ids = ['t1', 't2']) =>
    peer.publish({ kind: 'catalog', query: '', mode: 'replace', more: false, manage: true, managed, rows: ids.map((id, i) => ({
      id, title: 'first-' + id, project: '工作目录', updated: 100 - i, state: 'idle', pinned: pinned && id === 't2',
    })) })
  const titles = () => page.findAll('.entry .title').map(t => t.text())
  await list()
  const menus = () => page.get('.thread-list').findAllComponents({ name: 'ElDropdown' })
  await vi.waitFor(() => expect(menus()).toHaveLength(2))
  menus()[1]!.vm.$emit('command', 'pin')
  const pin = await peer.waitFor('pin')
  expect(pin.thread).toBe('t2')
  expect(titles()).toEqual(['first-t1', 'first-t2'])
  await list(pin.id, true)
  await vi.waitFor(() => expect(page.findAll('.section').map(s => s.text())).toEqual(['置顶', '最近']))
  expect(page.findAll('.entry .title').map(t => t.text())).toEqual(['first-t2', 'first-t1'])
  menus()[1]!.vm.$emit('command', 'delete')
  const removed = await peer.waitFor('delete')
  expect(removed.thread).toBe('t1')
  expect(ElMessageBox.confirm).toHaveBeenLastCalledWith(expect.stringContaining('无法恢复'), '删除「first-t1」', expect.anything())
  expect((await peer.actions()).some(op => op.kind === 'leave')).toBe(false)
  await list('', true) // A background refresh is not a receipt.
  expect(titles()).toEqual(['first-t2', 'first-t1'])
  expect(page.findAll('.entry[aria-busy=true]')).toHaveLength(1)
  // the computer refuses: the page says why and asks for the list again
  await peer.publish({ kind: 'error', request: removed.id, note: '对话正在运行，请先停止再删除' })
  await peer.waitFor('list', 2)
  await list('', true)
  await vi.waitFor(() => expect(page.find('.entry[aria-busy=true]').exists()).toBe(false))
  expect(page.get('.pane').text()).toContain('运行中的回答')
  expect(titles()).toEqual(['first-t2', 'first-t1'])
  menus()[1]!.vm.$emit('command', 'archive')
  const archive = await peer.waitFor('archive')
  expect(titles()).toEqual(['first-t2', 'first-t1'])
  await peer.publish({ kind: 'unavailable', selection: peer.selection, note: '对话已归档' })
  await list(archive.id, true, ['t2'])
  await vi.waitFor(() => expect(titles()).toEqual(['first-t2']))
  expect(page.find('.entry[aria-busy=true]').exists()).toBe(false)
  expect(page.get('.pane').text()).not.toContain('运行中的回答')
})

const question = (id: string, ...texts: string[]): Turn => ({ id, at: 0, items: texts.map(text => ({ role: 'user', text })) })
async function reconnect(peer: Peer) {
  peer.close(1006)
  await flushPromises()
  await byIcon('重新连接').trigger('click')
  await flushPromises()
  const next = Peer.all.at(-1)!
  await next.ready()
  await next.list()
  return next
}

it('shows each identical addition once, including when receipts lead the transcript', async () => {
  await visit()
  const peer = await select()
  const text = '核对单位'
  const latest = question('one', text)
  await peer.show({ latest })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  for (const n of [1, 2]) {
    await input().setValue(text)
    await byIcon('发送补充').trigger('click')
    const op = await peer.waitFor('steer', n)
    expect(page.findAll('.question')).toHaveLength(n + 1)
    expect(page.text()).toContain('发送中')
    expect(input().element.value).toBe('')
    expect(input().element.readOnly).toBe(true)
    await peer.show({ latest, receipt: op.id, ok: true })
    await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
    expect(page.text()).not.toContain('发送中')
    expect(page.findAll('.question')).toHaveLength(n + 1)
  }
  for (const count of [2, 3]) {
    await peer.show({ latest: question('one', ...Array(count).fill(text)) })
    await vi.waitFor(() => expect(page.findAll('.outgoing')).toHaveLength(3 - count))
    expect(page.findAll('.question')).toHaveLength(3)
  }
})

it('says why a turn failed, what a long one left out, and why nothing moves', async () => {
  await visit()
  const peer = await select()
  const failed: Turn = { ...question('one', '算一下'), error: '额度已用完' }
  await peer.show({ state: 'failed', latest: { ...question('two', '再算'), error: '请求太频繁，请稍后再试' } }, [failed])
  await vi.waitFor(() => expect(page.findAll('.failure').map(p => p.text())).toEqual(['额度已用完', '请求太频繁，请稍后再试']))
  expect(page.text()).not.toContain('任务失败')
  const items: Turn['items'] = [{ role: 'user', text: '跑完' }, { role: 'step', text: '中间 60 项已省略', omitted: 60 },
    { role: 'step', text: 'pytest', activity: 'command', status: 'completed' }]
  await peer.show({ state: 'running', retrying: 'network', latest: { id: 'three', at: 0, items } })
  await vi.waitFor(() => expect(page.get('.doing').text()).toBe('正在等待网络恢复'))
  expect(page.get('.omitted').text()).toBe('中间 60 项已省略')
  expect(page.get('.steps').text()).toContain('1 条命令')
  await peer.show({ state: 'saved', occupied: true, latest: question('three', '跑完') })
  await vi.waitFor(() => expect(page.text()).toContain('正在电脑的其他窗口里打开'))
  await peer.show({ state: 'command', approval: { ...approval, child: true } })
  await vi.waitFor(() => expect(page.get('.review').text()).toContain('子任务 · 执行命令'))
})

it('lets the draft go on through a reconnect, and only asks when there really is a new turn', async () => {
  await visit()
  let peer = await select()
  await peer.show({ state: 'done', turn: 'handle-1', latest: question('one', '第一问') })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('接着')
  peer.close(1006)
  await flushPromises()
  expect(input().element.readOnly).toBe(false)
  expect(byIcon('发送问题').attributes('disabled')).toBeDefined()
  await input().setValue('接着写')
  await byIcon('重新连接').trigger('click')
  await flushPromises()
  peer = Peer.all.at(-1)!
  await peer.ready()
  await peer.list()
  await peer.waitFor('open')
  await peer.show({ state: 'done', turn: 'handle-2', latest: question('one', '第一问') })
  await vi.waitFor(() => expect(byIcon('发送问题').attributes('disabled')).toBeUndefined())
  await byIcon('发送问题').trigger('click')
  const op = await peer.waitFor('start')
  expect(op.text).toBe('接着写')
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  await peer.show({ state: 'done', receipt: op.id, ok: true, latest: question('two', '接着写') })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(input().element.value).toBe('')
  await input().setValue('旧草稿')
  await peer.show({ state: 'done', latest: question('three', '电脑上又问了一句') })
  await vi.waitFor(() => expect(page.text()).toContain('电脑上又问了一句'))
  await byIcon('发送问题').trigger('click')
  await vi.waitFor(() => expect(ElMessageBox.confirm).toHaveBeenCalled())
})

it('clears a question that arrived although its receipt was lost, never one that did not', async () => {
  for (const arrived of [true, false]) {
    await visit()
    const peer = await select()
    await peer.show({ state: 'done', latest: question('one', '核对温度') })
    await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
    await input().setValue('核对温度') // The same words as the turn before do not count as arrived.
    await byIcon('发送问题').trigger('click')
    await peer.waitFor('start')
    const next = await reconnect(peer)
    await next.waitFor('open')
    expect(page.find('.outgoing').exists()).toBe(false)
    await next.show({ state: 'done', latest: question(arrived ? 'two' : 'one', '核对温度') })
    // The button is there while reconnecting too: wait for what only the computer's answer brings.
    if (arrived) await vi.waitFor(() => expect(input().element.value).toBe(''))
    else await sendable()
    expect(input().element.value).toBe(arrived ? '' : '核对温度')
    expect((await next.actions()).some(op => op.kind === 'start')).toBe(false)
    page.unmount()
    Peer.all = []
    sessionStorage.clear()
  }
})

it('keeps the chosen permission and model of a new chat through a reconnect, and says when they are gone', async () => {
  const warn = vi.spyOn(ElMessage, 'warning')
  await visit()
  let peer = await select()
  await peer.show({ state: 'done' })
  await byText('新对话').trigger('click')
  const models = ['m1', 'm2'].map(id => ({ id, name: id, efforts: ['low'], defaultEffort: 'low', fast: false }))
  const fresh = (options: string[], offered = models) => peer.publish({ kind: 'view', selection: peer.selection, more: false, history: [], models: offered,
    task: { cwd: 'work', source: 'waiting', thread: '', state: 'waiting', turn: '', revision: 'v1', latest: null, approvals: 0, receipt: '', note: '', ok: false,
      settings: { model: 'm1', effort: 'low', serviceTier: null }, access: { current: 'ask', options, reason: '' } } })
  await peer.waitFor('new')
  await fresh(['read', 'ask'])
  await vi.waitFor(() => expect(page.findComponent({ name: 'AccessPicker' }).exists()).toBe(true))
  page.getComponent({ name: 'AccessPicker' }).vm.$emit('choose', 'read')
  page.getComponent({ name: 'ModelPicker' }).vm.$emit('select', 'm2')
  await input().setValue('只看，不要改文件')
  peer = await reconnect(peer)
  await peer.waitFor('new')
  await fresh(['read', 'ask'])
  await vi.waitFor(() => expect(byIcon('发送问题').attributes('disabled')).toBeUndefined())
  await byIcon('发送问题').trigger('click')
  expect(await peer.waitFor('start')).toMatchObject({ access: 'read', model: 'm2', text: '只看，不要改文件' })
  peer = await reconnect(peer)
  await peer.waitFor('new')
  warn.mockClear()
  await fresh(['ask'], models.slice(0, 1))
  await vi.waitFor(() => expect(warn.mock.calls.map(c => c[0])).toEqual([expect.stringContaining('权限'), expect.stringContaining('模型')]))
})

it('notices a connection that died without a word, and tries again at once', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'performance'] })
  try {
    await visit()
    const peer = await select()
    await peer.show({ state: 'running' })
    await pass(11_000)
    window.dispatchEvent(new Event('online'))
    await peer.waitFor('ping')
    await flushPromises()
    await pass(9_000)
    expect(Peer.all).toHaveLength(1)
    await pass(3_000)
    peer.silent = true
    window.dispatchEvent(new Event('online'))
    await peer.waitFor('ping', 2)
    await pass(8_100)
    expect(peer.readyState).toBe(3)
    expect(page.get('.pane').text()).toContain('运行中的回答')
    await vi.waitFor(() => expect(Peer.all).toHaveLength(2))
  } finally { vi.useRealTimers() }
})

it('keeps unsent text through a reload of this tab, for this account and without anything the computer sent', async () => {
  await visit()
  let peer = await select()
  await peer.show({ state: 'done', latest: { id: 'one', at: 0, items: [{ role: 'assistant', text: '机密结论' }] } })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  await input().setValue('写到一半')
  await byIcon('引用回答').trigger('click')
  await flushPromises()
  const stored = JSON.stringify({ ...sessionStorage })
  expect(stored).toContain('写到一半')
  expect(stored).not.toMatch(/机密结论|first-t1/)
  page.unmount()
  await visit()
  peer = await select()
  await peer.show({ state: 'done', latest: question('one', '第一问') })
  await vi.waitFor(() => expect(input().element.value).toBe('写到一半'))
  await input().setValue('')
  await flushPromises()
  // Only which conversation was open, by its ids.
  expect(JSON.parse(sessionStorage.getItem('lab.codex.drafts')!)).toEqual({ owner: 9, drafts: [], open: { pc: 'first', thread: 't1' } })
  sessionStorage.setItem('lab.codex.drafts', JSON.stringify({ owner: 8, drafts: [['first/t1', '别人的', '']] }))
  page.unmount()
  await visit()
  peer = await select()
  await peer.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  expect(input().element.value).toBe('')
  expect(sessionStorage.getItem('lab.codex.drafts')).not.toContain('别人的')
})

it('keeps the place read to while reconnecting', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
  const chat = page.get<HTMLElement>('.history')
  Object.defineProperties(chat.element, { clientHeight: { value: 300 }, scrollHeight: { value: 5000 } })
  chat.element.scrollTop = 4700
  await chat.trigger('scroll')
  peer.close(1006)
  await flushPromises()
  chat.element.scrollTop = 1200
  await chat.trigger('scroll')
  await byIcon('重新连接').trigger('click')
  await flushPromises()
  const next = Peer.all.at(-1)!
  await next.ready()
  await next.list()
  await next.waitFor('open')
  await next.show({ state: 'done' })
  await vi.waitFor(() => expect(byIcon('发送问题').attributes('disabled')).toBeDefined())
  await flushPromises()
  expect(chat.element.scrollTop).toBe(1200)
})

it('never takes later text for the lost one, and asks before a new chat is started twice', async () => {
  const done = vi.spyOn(ElMessage, 'success')
  await visit()
  let peer = await select()
  await peer.show({ state: 'done', latest: question('two', '第二问') }, [question('two', '第二问')], true)
  await vi.waitFor(() => expect(page.find('textarea').exists()).toBe(true))
  await input().setValue('继续')
  await byIcon('发送问题').trigger('click')
  await peer.waitFor('start')
  peer = await reconnect(peer)
  await peer.waitFor('open')
  await peer.show({ state: 'done', latest: question('two', '第二问') }, [question('two', '第二问')], true)
  await sendable()
  await byText('查看更早的消息').trigger('click')
  await peer.waitFor('earlier')
  await peer.publish({ kind: 'earlier', selection: peer.selection, history: [question('one', '继续')], more: false })
  await peer.show({ state: 'done', latest: question('two', '第二问') })
  await vi.waitFor(() => expect(page.findAll('.question')).toHaveLength(2))
  expect(input().element.value).toBe('继续')
  vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
  await byIcon('发送问题').trigger('click')
  await flushPromises()
  expect(ElMessageBox.confirm).toHaveBeenCalledWith(expect.stringContaining('可能已经送到'), expect.anything(), expect.anything())
  // Rewritten by hand: the record of the lost one is over, whatever arrives.
  await input().setValue('')
  await input().setValue('继续')
  await peer.show({ state: 'done', latest: question('three', '继续') })
  await vi.waitFor(() => expect(page.findAll('.question')).toHaveLength(3))
  expect(input().element.value).toBe('继续')
  expect(done).not.toHaveBeenCalled()

  await byText('新对话').trigger('click')
  await peer.waitFor('new')
  const fresh = { source: 'waiting', state: 'waiting', latest: null, turn: '' } as const
  await peer.show(fresh)
  await input().setValue('整理成表格')
  await sendable()
  await byIcon('发送问题').trigger('click')
  await peer.waitFor('start')
  peer = await reconnect(peer)
  await peer.waitFor('new')
  await peer.show(fresh)
  await sendable()
  vi.mocked(ElMessageBox.confirm).mockClear()
  vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
  await byIcon('发送问题').trigger('click')
  await vi.waitFor(() => expect(ElMessageBox.confirm).toHaveBeenCalledTimes(1))
  await flushPromises()
  expect((await peer.actions()).some(op => op.kind === 'start')).toBe(false)
})

it('keeps 只读 with the text of a new chat while the computer is away, after a reload and in another project', async () => {
  await visit()
  let peer = await select()
  await peer.show({ state: 'done' })
  const space = { create: true, projects: [{ key: 'paper', name: '论文' }] }
  await peer.publish({ kind: 'catalog', mode: 'replace', query: '', more: false, rows: [], space })
  await byText('新对话').trigger('click')
  const blank = (more = {}) => peer.show({ source: 'waiting', state: 'waiting', latest: null, turn: '',
    access: { current: 'ask', options: ['read', 'ask', 'full'], reason: '' }, ...more })
  const picker = () => page.getComponent({ name: 'AccessPicker' })
  const chosen = () => vi.waitFor(() => expect(picker().props('selected')).toBe('read'))
  await peer.waitFor('new')
  await blank()
  await vi.waitFor(() => expect(page.findComponent({ name: 'AccessPicker' }).exists()).toBe(true))
  picker().vm.$emit('choose', 'read')
  await input().setValue('只看，不要改')
  await chosen()
  await byIcon('在「论文」中新建对话').trigger('click')
  await peer.waitFor('new', 2)
  await blank({ project: 'paper' })
  await chosen()

  vi.mocked(devices.list).mockResolvedValue([{ ...first, online: false }])
  peer.close(4404)
  await vi.waitFor(() => expect(page.text()).toContain('电脑已离线'))
  vi.mocked(devices.list).mockResolvedValue([first])
  document.dispatchEvent(new Event('visibilitychange'))
  await vi.waitFor(() => expect(Peer.all).toHaveLength(2))
  peer = Peer.all[1]!
  await peer.ready()
  await peer.publish({ kind: 'catalog', mode: 'replace', query: '', more: false, rows: [], space })
  await peer.waitFor('new')
  await blank({ project: 'paper' })
  await chosen()

  page.unmount()
  await visit()
  peer = await select()
  await peer.show({ state: 'done' })
  await byText('新对话').trigger('click')
  await peer.waitFor('new')
  await blank()
  await chosen()
  expect(input().element.value).toBe('只看，不要改')
  picker().vm.$emit('choose', 'full')
  await vi.waitFor(() => expect(picker().props('selected')).toBe('full'))
  expect(JSON.stringify({ ...sessionStorage })).not.toContain('full')
})

it('lets a new chat be written while reconnecting, and says so when the connection does not come back', async () => {
  await visit()
  let peer = await select()
  await peer.show({ state: 'done' })
  await byText('新对话').trigger('click')
  await peer.waitFor('new')
  const fresh = { source: 'waiting', state: 'waiting', latest: null, turn: '', project: undefined } as const
  await peer.show(fresh)
  await input().setValue('写到')
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  try {
    for (let i = 0; i < 3; i++) {
      peer.close(1006)
      await vi.advanceTimersByTimeAsync(4_100)
      peer = Peer.all.at(-1)!
      expect(page.find('.stuck').exists()).toBe(i === 2)
    }
  } finally { vi.useRealTimers() }
  expect(input().element.readOnly).toBe(false)
  expect(page.text()).toContain('今天想研究什么？')
  await input().setValue('写到一半')
  expect(input().element.value).toBe('写到一半')
})

it('asks about text typed on the page read before when the computer has moved on, not about the same turn', async () => {
  await visit()
  const peer = await select()
  await peer.list(['t1', 't2'])
  await peer.show({ state: 'done', latest: question('five', '方案一还是二') })
  await vi.waitFor(() => expect(page.text()).toContain('方案一还是二'))
  const open = (id: string) => page.findAll('.entry').find(e => e.text().includes(id))!.trigger('click')
  await open('t2')
  await peer.waitFor('open', 2)
  await peer.show({ state: 'done' })
  for (const [turn, asks] of [['five', 0], ['seven', 1]] as const) {
    vi.mocked(ElMessageBox.confirm).mockClear()
    await open('t1')
    await vi.waitFor(() => expect(page.text()).toContain('方案一还是二'))
    await input().setValue('按第二种')
    await peer.waitFor('open', turn === 'five' ? 3 : 5)
    await peer.show({ state: 'done', latest: question(turn, turn === 'five' ? '方案一还是二' : '电脑上又问') })
    await sendable()
    if (asks) vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
    await byIcon('发送问题').trigger('click')
    await flushPromises()
    expect(ElMessageBox.confirm).toHaveBeenCalledTimes(asks)
    if (asks) break
    const op = await peer.waitFor('start')
    await peer.show({ state: 'done', receipt: op.id, ok: true, latest: question('five', '方案一还是二') })
    await vi.waitFor(() => expect(input().element.readOnly).toBe(false))
    expect(input().element.value).toBe('')
    await open('t2')
    await peer.waitFor('open', 4)
    await peer.show({ state: 'done' })
  }
})

it('gives up a dead path even when the whole network is gone, but not a computer that is busy with a request', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  try {
    await visit()
    const peer = await select()
    await peer.show({ state: 'done' })
    await vi.waitFor(() => expect(page.find('textarea').exists()).toBe(true))
    vi.mocked(devices.list).mockRejectedValue(new Error('offline'))
    peer.silent = true
    await input().setValue('继续')
    await pass(12_000)
    await byIcon('发送问题').trigger('click')
    await peer.waitFor('start')
    await pass(20_000)
    expect(peer.readyState).toBe(1)
    expect((await peer.actions()).some(op => op.kind === 'ping')).toBe(false)
    await peer.show({ state: 'done', receipt: (await peer.waitFor('start')).id, ok: true })
    await pass(30_000)
    await peer.waitFor('ping')
    await pass(8_100)
    expect(peer.readyState).toBe(3)
    expect(page.get('.pane').text()).toContain('运行中的回答')
  } finally { vi.useRealTimers() }
}, 15_000)

it('looks every few seconds for a computer that just went offline', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  try {
    await visit()
    const peer = await select()
    await peer.show({ state: 'done' })
    vi.mocked(devices.list).mockResolvedValue([{ ...first, online: false }])
    peer.close(4404)
    await flushPromises()
    await flushPromises()
    const before = vi.mocked(devices.list).mock.calls.length
    vi.mocked(devices.list).mockResolvedValue([first])
    await vi.advanceTimersByTimeAsync(5_100)
    expect(vi.mocked(devices.list).mock.calls.length).toBe(before + 1)
    await vi.waitFor(() => expect(Peer.all).toHaveLength(2))
  } finally { vi.useRealTimers() }
})

it('fetches opened projects one after the other, again after a replaced list, and follows pins taken off on the computer', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  const space = { create: true, fill: true, projects: [{ key: 'a', name: '论文' }, { key: 'b', name: '模型' }] }
  const chat = (id: string, more = {}) => ({ id, title: id, project: '', updated: 1, state: 'idle', group: '', ...more })
  const send = (mode: string, rows: object[], more = true) => peer.publish({ kind: 'catalog', mode, query: '', more, rows, space })
  const titles = () => page.findAll('.entry .title').map(t => t.text())
  const folder = (name: string) => page.findAll('.folder').find(f => f.text() === name)!
  await send('replace', [chat('新的'), chat('置顶的', { pinned: true, order: 0, older: true })])
  await vi.waitFor(() => expect(page.findAll('.folder')).toHaveLength(2))
  await folder('论文').trigger('click')
  await folder('模型').trigger('click')
  expect((await peer.waitFor('more')).project).toBe('a')
  expect(page.findAll('.vacant').map(v => v.text())).toEqual(['正在读取…', '正在读取…'])
  expect((await peer.actions()).filter(op => op.kind === 'more')).toHaveLength(1)
  await send('append', [chat('旧的', { group: '论文', groupKey: 'a', older: true })])
  const second = await peer.waitFor('more', 2)
  expect(second.project).toBe('b')
  await peer.publish({ kind: 'error', request: second.id, note: '无法读取对话列表' })
  await vi.waitFor(() => expect(page.get('.vacant').text()).toContain('没能读取'))
  expect(page.find('.issue').exists()).toBe(false)
  expect(titles()).toEqual(['置顶的', '旧的', '新的'])
  // Unpinned in ChatGPT: the first page no longer names it.
  await send('update', [chat('新的')])
  await vi.waitFor(() => expect(titles()).toEqual(['旧的', '新的', '置顶的']))
  // Another chat was archived: the replaced list lost what was fetched.
  await send('replace', [chat('新的')])
  expect((await peer.waitFor('more', 3)).project).toBe('a')
  await send('append', [chat('旧的', { group: '论文', groupKey: 'a', older: true })])
  await vi.waitFor(() => expect(titles()).toContain('旧的'))
  // Reached by paging, it keeps its place in the list by time although it is sent again as an extra.
  await peer.waitFor('more', 4)
  await send('append', [chat('旧的', { group: '论文', groupKey: 'a' })])
  await send('update', [chat('新的'), chat('旧的', { group: '论文', groupKey: 'a', older: true })])
  await byIcon('按最近更新排序').trigger('click')
  await vi.waitFor(() => expect(titles()).toEqual(['新的', '旧的']))
})

const ask = { id: 'q1', title: 'Codex 想先问你', text: '', items: [
  { id: 'db', header: '数据库', text: '用哪个数据库？', options: [{ label: 'Postgres', description: '现有的' }, { label: 'SQLite', description: '' }] },
  { id: 'note', header: '', text: '还有什么要求？', options: [] }] }
it('answers a question of Codex with a choice or own words, or skips it', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'attention', question: ask })
  await vi.waitFor(() => expect(page.find('.ask').exists()).toBe(true))
  expect(page.text()).not.toContain('请在电脑上确认请求')
  await pressable('跳过')
  expect(byText('回答').attributes('disabled')).toBeDefined()
  await page.findAll('.ask input[type="radio"]')[0]!.setValue()
  await page.findAll('.ask textarea')[1]!.setValue(' 只用新数据 ')
  await byText('回答').trigger('click')
  expect(await peer.waitFor('answer')).toMatchObject({ approval: 'q1', revision: 'v1', answers: { db: 'Postgres', note: '只用新数据' } })
  await peer.show({ state: 'attention', question: { ...ask, id: 'q2', title: '申请更多权限', text: '访问网络', items: [] }, revision: 'v2',
    receipt: (await peer.waitFor('answer')).id, ok: true })
  await vi.waitFor(() => expect(page.get('.ask').text()).toContain('申请更多权限'))
  await pressable('拒绝')
  expect(page.findAll('.ask button').map(b => b.text())).toEqual(['拒绝'])
  await byText('拒绝').trigger('click')
  expect(await peer.waitFor('decline')).toMatchObject({ approval: 'q2' })
})

it('counts a long text instead of cutting it, by the limit of this helper', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  await sendable().catch(() => {})
  await input().setValue('长'.repeat(801))
  expect(input().element.value).toHaveLength(801)
  expect(page.get('.count.over').text()).toBe('801 / 800')
  expect(byIcon('发送问题').attributes('disabled')).toBeDefined()
  await peer.show({ state: 'done', maxText: 2500 })
  await sendable()
  expect(page.find('.count').exists()).toBe(false)
  await input().setValue('长'.repeat(2400))
  expect(page.get('.count').text()).toBe('2400 / 2500')
  await byIcon('发送问题').trigger('click')
  expect((await peer.waitFor('start')).text).toHaveLength(2400)
})

it('brings a sent question into view, and follows by where the reader was, not by a grown input', async () => {
  await visit()
  const peer = await select()
  await peer.show({ state: 'done' })
  const chat = page.get<HTMLElement>('.history')
  let height = 300
  Object.defineProperties(chat.element, { clientHeight: { get: () => height }, scrollHeight: { value: 5000 } })
  await vi.waitFor(() => expect(page.find('.model-button, .access, textarea').exists()).toBe(true))
  chat.element.scrollTop = 1200
  await chat.trigger('scroll')
  await input().setValue('追问')
  await sendable()
  await byIcon('发送问题').trigger('click')
  const op = await peer.waitFor('start')
  expect(page.get('.question').text()).toBe('追问')
  expect(page.text()).toContain('发送中')
  expect(chat.element.scrollTop).toBe(5000)
  expect(byIcon('发送问题').attributes('disabled')).toBeDefined()
  await peer.show({ state: 'running' })
  await flushPromises()
  expect(page.text()).toContain('发送中')
  await peer.show({ state: 'running', receipt: op.id, ok: true, latest: question('new', '追问') })
  await vi.waitFor(() => expect(page.text()).not.toContain('发送中'))
  expect(page.findAll('.question')).toHaveLength(1)
  expect(chat.element.scrollTop).toBe(5000)
  chat.element.scrollTop = 4700
  await chat.trigger('scroll')
  height = 150 // five lines typed
  await peer.show({ state: 'running', revision: 'v3' })
  await vi.waitFor(() => expect(chat.element.scrollTop).toBe(5000))
})

it('keeps a half-written answer through a lost connection, and never offers one that is too long to send', async () => {
  await visit()
  let peer = await select()
  const two = { ...ask, items: ask.items.map(q => ({ ...q, options: q.options })) }
  await peer.show({ state: 'attention', question: two, maxText: 2500 })
  await vi.waitFor(() => expect(page.find('.ask').exists()).toBe(true))
  const texts = () => page.findAll<HTMLTextAreaElement>('.ask textarea')
  const radios = () => page.findAll<HTMLInputElement>('.ask input[type="radio"]')
  await radios()[0]!.setValue()
  await texts()[0]!.setValue('用 DuckDB')
  expect(radios()[0]!.element.checked).toBe(false)
  await radios()[0]!.setValue()
  expect(texts()[0]!.element.value).toBe('')
  await texts()[1]!.setValue('写了很久的回答')
  const leaving = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(leaving)
  expect(leaving.defaultPrevented).toBe(true)
  peer = await reconnect(peer)
  await peer.waitFor('open')
  await peer.show({ state: 'attention', question: { ...two, id: 'q9' }, maxText: 2500 })
  await vi.waitFor(() => expect(page.find('.ask').exists()).toBe(true))
  expect([radios()[0]!.element.checked, texts()[1]!.element.value]).toEqual([true, '写了很久的回答'])
  await pressable('跳过')
  await texts()[0]!.setValue('长'.repeat(1600))
  await texts()[1]!.setValue('长'.repeat(1600))
  expect(page.get('.ask .over').text()).toBe('3200 / 2500')
  expect(byText('回答').attributes('disabled')).toBeDefined()
})

it('stops following for somebody who opens a step at the end, and shows the time from the first moment', async () => {
  await visit()
  const peer = await select()
  const items: Turn['items'] = [{ role: 'user', text: '跑' }, { role: 'step', text: 'pytest', activity: 'command', status: 'completed' }]
  const now = Date.now()
  await peer.publish({ kind: 'view', now, selection: peer.selection, more: false, task: { cwd: 'work', source: 'existing', thread: 't1', state: 'running',
    turn: 'x', revision: 'v1', latest: { id: 'one', at: now - 65_000, items } } })
  await vi.waitFor(() => expect(page.get('.doing').text()).toMatch(/已用时 1 分 \d 秒/))
  const chat = page.get<HTMLElement>('.history')
  let height = 1000
  Object.defineProperties(chat.element, { clientHeight: { value: 300 }, scrollHeight: { get: () => height } })
  chat.element.scrollTop = 700
  await chat.trigger('scroll')
  height = 1600 // the steps open downwards
  await page.get('.steps summary').trigger('click')
  await new Promise(resolve => setTimeout(resolve, 20))
  await peer.show({ state: 'running', revision: 'v2', latest: { id: 'one', at: now, items: [...items, { role: 'assistant', text: '好' }] } })
  await vi.waitFor(() => expect(page.text()).toContain('好'))
  expect(chat.element.scrollTop).toBe(700)
  // The connection drops: the turn is not over, nothing folds.
  peer.close(1006)
  await flushPromises()
  expect(page.findComponent({ name: 'ThreadTurns' }).props('working')).toBe(true)
})
