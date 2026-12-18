import assert from 'node:assert/strict'
import { randomBytes, randomUUID } from 'node:crypto'
import { realpathSync } from 'node:fs'
import { join } from 'node:path'
import test from 'node:test'

import { channel, checkDevice, task } from '../../clients/phase-codex/phase-handoff.mjs'
import { command, readTask } from '../../frontend/src/modules/codex/handoff.ts'

const cwd = realpathSync.native(process.cwd())
const secret = () => randomBytes(32).toString('base64url')

test('saved device authorization binds one site and canonical work directory', () => {
  const site = 'https://phase.invalid'
  const device = { site, cwd, id: randomUUID(), token: secret(), key: secret() }
  assert.equal(checkDevice(device, site, cwd), device)
  assert.throws(() => checkDevice(device, 'https://elsewhere.invalid', cwd))
  assert.throws(() => checkDevice(device, site, join(cwd, 'elsewhere')))
  assert.throws(() => checkDevice({ ...device, token: '' }, site, cwd))
})

test('only the matching device, key and direction can read each packet', async () => {
  const id = randomUUID()
  const key = secret()
  const link = channel({ id, key })
  const snapshot = { cwd, source: 'existing', revision: 'one', state: 'running', question: '试件温度' }
  const packet = link.encode(snapshot)
  assert.deepEqual(await readTask(key, id, packet), snapshot)
  await assert.rejects(readTask(key, randomUUID(), packet))
  await assert.rejects(readTask(secret(), id, packet))
  assert.throws(() => link.decode(packet))
  assert.throws(() => link.decode('A'.repeat(12289)))
  assert.throws(() => link.encode({ answer: '文'.repeat(30000) }))
  const op = { kind: 'steer', revision: randomUUID(), id: randomUUID(), text: '核对温度' }
  const { ts, ...decoded } = link.decode(await command(key, id, op))
  assert.ok(Math.abs(ts - Date.now()) < 20000)
  assert.deepEqual(decoded, op)
  const other = await command(key, randomUUID(), op)
  assert.throws(() => link.decode(other))
})

function mock({ shared = true } = {}) {
  const calls = []
  const views = []
  const loaded = ['local']
  const thread = { id: 'local', cwd, modelProvider: 'personal', status: { type: 'active' } }
  const listed = [thread]
  const turn = {
    id: 'current', status: 'inProgress',
    items: [
      { type: 'userMessage', content: [{ type: 'text', text: '42' }, { type: 'localImage', path: 'hidden' }] },
      { type: 'agentMessage', text: '测量值' },
      { type: 'reasoning', text: 'hidden' }, { type: 'commandExecution', text: 'hidden' },
    ],
  }
  const turns = [turn]
  let resumed = 0
  async function rpc(method, params) {
    if (method === 'thread/read') return { thread: listed.find(t => t.id === params.threadId) }
    if (method === 'thread/loaded/list') return { data: loaded }
    if (method === 'thread/list') {
      assert.deepEqual(params, { cwd, currentAccountOnly: true, includedThreadIds: loaded, limit: 100 })
      return { data: listed }
    }
    if (method === 'thread/resume') {
      assert.ok(params.excludeTurns)
      assert.ok(loaded.includes(params.threadId))
      resumed++
      return { thread: listed.find(t => t.id === params.threadId), cwd }
    }
    if (method === 'thread/turns/list') {
      views.push(params.itemsView)
      return { data: params.itemsView === 'notLoaded' ? turns.map(t => ({ ...t, items: [] })) : turns }
    }
    calls.push({ method, params })
    if (method === 'thread/start') return { thread, cwd, sandbox: { type: 'readOnly' } }
  }
  const client = task(cwd, rpc, reply => calls.push(reply), shared)
  const send = (kind, revision = client.view.revision, overrides = {}) => client.apply({
    id: randomUUID(), kind, revision, text: '补充', threadId: 'other', turnId: 'other', cwd: 'other',
    approval: client.view.approval?.id, ts: Date.now(), ...overrides,
  })
  return { ...client, send, calls, turn, turns, thread, views, loaded, listed, resumes: () => resumed }
}

test('shared control only resumes a single active task already loaded in the approved directory', async () => {
  for (const change of [{ cwd: 'elsewhere' }, { parentThreadId: 'p' }, { status: { type: 'idle' } }, { id: 'not-loaded' }]) {
    const c = mock()
    Object.assign(c.thread, change)
    await c.refresh()
    assert.equal(c.resumes(), 0)
    assert.equal(c.view.question, '')
    assert.equal(c.view.state, 'waiting')
  }
  const c = mock()
  c.listed.push({ ...c.thread, id: 'another' })
  c.loaded.push('another')
  await c.refresh()
  assert.equal(c.resumes(), 0)
  assert.equal(c.view.state, 'attention')
  await c.send('start')
  assert.deepEqual(c.calls, [])
  c.listed.pop()
  await c.refresh()
  assert.equal(c.resumes(), 1)
  assert.equal(c.view.source, 'existing')
  c.thread.cwd = 'elsewhere'
  await c.refresh()
  await c.send('stop')
  assert.equal(c.view.question, '')
  assert.deepEqual(c.calls, [])
})

test('new active work replaces a completed conversation and account changes clear its snapshot', async () => {
  const c = mock()
  await c.refresh()
  c.turn.status = 'completed'
  await c.refresh()
  const previous = c.view.revision
  c.thread.status.type = 'idle'
  c.loaded.push('next')
  c.listed.push({ ...c.thread, id: 'next', status: { type: 'active' } })
  c.turn.id = 'second-turn'
  c.turn.status = 'inProgress'
  await c.refresh()
  assert.equal(c.resumes(), 2)
  assert.deepEqual(c.calls, [{ method: 'thread/unsubscribe', params: { threadId: 'local' } }])
  await c.send('stop', previous)
  assert.equal(c.calls.length, 1)
  await c.send('stop')
  assert.equal(c.calls.at(-1).params.threadId, 'next')
  c.observe({ method: 'account/updated' })
  assert.equal(c.view.source, 'waiting')
  assert.equal(c.view.question + c.view.answer, '')
})

test('disconnect while preparing a new thread never sends the actual turn', async () => {
  const link = new AbortController()
  const c = task(cwd, async method => {
    assert.equal(method, 'thread/start')
    link.abort()
    return { cwd, thread: { id: 'local', cwd }, sandbox: { type: 'readOnly' } }
  }, assert.fail, false)
  await c.apply({ kind: 'start', id: randomUUID(), revision: c.view.revision, ts: Date.now(), text: 'hello' }, link.signal)
  assert.equal(c.view.ok, false)
  assert.equal(c.view.source, 'waiting')
})

test('phone-initiated task takes no provider, workspace or approval overrides from the browser', async () => {
  const c = mock({ shared: false })
  await c.refresh()
  assert.equal(c.view.state, 'waiting')
  assert.equal(c.view.source, 'waiting')
  await c.send('start', c.view.revision, { modelProvider: 'someone', sandbox: 'danger-full-access' })
  assert.equal(c.view.source, 'new')
  await c.refresh()
  await c.send('start')
  assert.deepEqual(c.calls, [
    { method: 'thread/start', params: { cwd, approvalPolicy: 'on-request', approvalsReviewer: 'user', sandbox: 'read-only' } },
    { method: 'turn/start', params: { threadId: 'local', input: [{ type: 'text', text: '补充' }] } },
  ])
  c.turn.status = 'completed'
  await c.refresh()
  await c.send('start')
  assert.deepEqual(c.calls[2], c.calls[1])
})

test('reverting every turn clears the phone snapshot and invalidates old commands without detaching', async () => {
  const c = mock()
  await c.refresh()
  await c.send('steer')
  c.observe({ method: 'item/fileChange/requestApproval', id: 3, params: { threadId: 'local', turnId: 'current' } })
  assert.equal(c.view.approvals, 1)
  const { turn, revision, receipt } = c.view
  c.turns.length = 0
  await c.refresh()
  assert.equal(c.view.state, 'waiting')
  assert.equal(c.view.approvals, 0)
  assert.equal(c.view.question + c.view.answer + c.view.turn, '')
  assert.equal(c.view.receipt, receipt)
  assert.notEqual(c.view.revision, revision)
  const waiting = c.view.revision
  await c.refresh()
  assert.equal(c.view.revision, waiting)
  await c.send('stop', revision)
  assert.equal(c.calls.length, 1)
  c.turns.push({ ...c.turn, id: 'again' })
  await c.refresh()
  assert.equal(c.view.state, 'running')
  assert.notEqual(c.view.turn, turn)
})

test('fresh local thread waits for the first message, exposes only text, pins the active turn', async () => {
  const c = mock()
  c.thread.status.type = 'idle'
  await c.refresh()
  assert.equal(c.view.state, 'waiting')
  c.thread.status.type = 'active'
  await c.refresh()
  assert.equal(c.view.question, '42')
  assert.equal(c.view.answer, '测量值')
  assert.ok(!JSON.stringify(c.view).includes('hidden'))
  const first = c.view.revision
  await c.send('steer')
  await c.send('steer', first)
  await c.send('turn/start')
  assert.deepEqual(c.calls, [{
    method: 'turn/steer', params: { threadId: 'local', expectedTurnId: 'current', input: [{ type: 'text', text: '补充' }] },
  }])
  const before = c.view.revision
  c.turn.id = 'new'
  await c.refresh()
  await c.send('stop', before)
  assert.equal(c.calls.length, 1)
  await c.send('stop')
  assert.deepEqual(c.calls.at(-1), { method: 'turn/interrupt', params: { threadId: 'local', turnId: 'new' } })
  c.turn.status = 'completed'
  await c.refresh()
  await c.send('steer')
  assert.equal(c.calls.length, 2)
})

test('approval belongs to this device and turn, only an outstanding request can be declined', async () => {
  const c = mock()
  await c.refresh()
  const request = (threadId, turnId, id) => c.observe({
    method: 'item/commandExecution/requestApproval', params: { threadId, turnId, command: 'hidden' }, id,
  })
  request('other', 'current', 8)
  request('local', 'past', 8)
  assert.equal(c.view.state, 'running')
  request('local', 'current', 9)
  assert.equal(c.view.state, 'command')
  const before = c.view.revision
  c.observe({ method: 'serverRequest/resolved', params: { threadId: 'local', requestId: 9 } })
  request('local', 'current', 10)
  await c.send('decline', before)
  await c.send('accept')
  await c.send('steer')
  assert.equal(c.calls.length, 0)
  await c.send('decline')
  assert.deepEqual(c.calls, [{ id: 10, result: { decision: 'decline' } }])
})

test('in-flight answer and requests requiring local input remain visible without exposing tools', async () => {
  const c = mock()
  await c.refresh()
  c.observe({ method: 'item/agentMessage/delta', params: { threadId: 'local', turnId: 'current', itemId: 'reply', delta: '42 MPa' } })
  c.observe({ method: 'thread/status/changed', params: { threadId: 'local', status: { activeFlags: ['waitingOnUserInput'] } } })
  await c.refresh()
  assert.equal(c.view.state, 'attention')
  assert.equal(c.view.answer, '测量值\n42 MPa')
  await c.send('steer')
  await c.send('decline')
  assert.deepEqual(c.calls, [])
  c.turn.id = 'next'
  await c.refresh()
  assert.equal(c.view.answer, '测量值')
})

test('each approval has a stable target and stale replies cannot decline the next one', async () => {
  const c = mock()
  await c.refresh()
  const request = id => c.observe({
    method: 'item/fileChange/requestApproval', id, params: { threadId: 'local', turnId: 'current' },
  })
  const resolve = requestId => c.observe({ method: 'serverRequest/resolved', params: { threadId: 'local', requestId } })
  request(1)
  request(2)
  await c.refresh()
  assert.equal(c.view.approvals, 2)
  resolve(2)
  await c.refresh()
  assert.equal(c.view.state, 'file')
  assert.equal(c.view.approvals, 1)
  request(3)
  const old = c.view.revision
  resolve(1)
  await c.send('decline', old)
  assert.equal(c.calls.length, 0)
  await c.send('decline')
  assert.deepEqual(c.calls, [{ id: 3, result: { decision: 'decline' } }])
  assert.equal(c.view.approvals, 0)
})

test('a failed turn is distinct from an interrupted one and clears previous approvals', async () => {
  const c = mock()
  await c.refresh()
  c.observe({ method: 'item/fileChange/requestApproval', id: 4, params: { threadId: 'local', turnId: 'current' } })
  await c.refresh()
  const before = c.view.revision
  c.turn.status = 'failed'
  await c.refresh()
  assert.equal(c.view.state, 'failed')
  assert.equal(c.view.approvals, 0)
  await c.send('decline', before)
  await c.send('steer')
  assert.deepEqual(c.calls, [])
  c.turn.status = 'interrupted'
  await c.refresh()
  assert.equal(c.view.state, 'stopped')
})

test('resume keeps the start of a streamed reply and idle polls omit items until the next turn', async () => {
  const c = mock()
  const info = { threadId: 'local', turnId: 'current' }
  await c.refresh()
  c.observe({ method: 'item/started', params: { ...info, item: { type: 'agentMessage', id: 'a', text: '暂不' } } })
  c.observe({ method: 'item/agentMessage/delta', params: { ...info, itemId: 'a', delta: '通过' } })
  await c.refresh()
  assert.equal(c.view.answer, '测量值\n暂不通过')
  const turn = c.view.turn
  c.turn.items.push({ type: 'agentMessage', id: 'a', text: '暂不通过' })
  c.turn.status = 'completed'
  await c.refresh()
  await c.refresh()
  assert.equal(c.views.at(-1), 'notLoaded')
  assert.equal(c.view.answer, '测量值\n暂不通过')
  assert.equal(c.view.turn, turn)
  c.turn.id = 'later'
  c.turn.status = 'inProgress'
  await c.refresh()
  assert.deepEqual(c.views.slice(-2), ['notLoaded', 'full'])
  assert.notEqual(c.view.turn, turn)
})

test('two clients can see their own receipts, and replay never replaces a receipt', async () => {
  const c = mock()
  await c.refresh()
  const op = { id: randomUUID(), kind: 'steer', ts: Date.now(), text: '单位', revision: c.view.revision }
  await c.apply(op)
  await c.send('stop', op.revision)
  await c.apply(op)
  assert.deepEqual(c.view.receipts, [{ id: op.id, note: '已补充到当前任务', ok: true }])
  assert.equal(c.view.note, '状态已变化，未执行')
  assert.equal(c.calls.length, 1)
  for (let n = 0; n < 12; n++) await c.send('stop', op.revision)
  assert.equal(c.view.receipts.length, 7)
})

test('expiry, loss of connection and duplicate operations invalidate outstanding actions', async () => {
  const c = mock()
  await c.refresh()
  const revision = c.view.revision
  for (const ts of [undefined, 'now', Date.now() - 30000, Date.now() + 30000]) await c.send('steer', revision, { ts })
  c.invalidate()
  await c.send('stop', revision)
  assert.deepEqual(c.calls, [])
  const id = randomUUID()
  await c.send('steer', undefined, { id })
  await c.send('steer', undefined, { id })
  assert.equal(c.calls.length, 1)
})

test('one explicit command is approved, never an exec policy change or another concurrent request', async () => {
  const c = mock()
  await c.refresh()
  const params = { threadId: 'local', turnId: 'current', itemId: 'tool', cwd, environmentId: 'local', kind: 'command',
    reason: '核对', command: 'echo hello', availableDecisions: ['accept', 'cancel'], proposedExecpolicyAmendment: ['echo'] }
  const request = (id, extra = {}) => c.observe({ method: 'item/commandExecution/requestApproval', params: { ...params, ...extra }, id })
  request(0)
  const { approval, revision } = c.view
  assert.deepEqual(approval, { id: approval.id, cwd, reason: '核对', detail: params.command, canAccept: true })
  request(1, { itemId: 'another' })
  await c.send('accept', revision, { approval: 'another' })
  assert.deepEqual(c.calls, [])
  await c.send('accept')
  assert.equal(c.view.ok, true)
  assert.equal(c.view.approvals, 1)
  await c.send('accept', revision, { approval: approval.id })
  await c.send('accept', undefined, { approval: approval.id })
  assert.deepEqual(c.calls, [{ id: 0, result: { decision: 'accept' } }])
  await c.send('decline')
  for (const p of [{ command: '' }, { cwd: join(cwd, '..') }, { environmentId: 'remote' },
    { networkApprovalContext: {} }, { additionalPermissions: {} }, { availableDecisions: ['cancel'] },
    { command: 'x'.repeat(40960) }, { command: 'show\u202efile' }]) {
    request(2, p)
    assert.equal(c.view.approval.canAccept, false)
    await c.send('accept')
    assert.equal(c.view.ok, false)
    c.observe({ method: 'serverRequest/resolved', params: { threadId: 'local', requestId: 2 } })
  }
  assert.equal(c.calls.length, 2)
})

test('file approval needs the full matching patch, with all changes inside the authorized directory', async () => {
  const c = mock()
  await c.refresh()
  const itemId = 'patch'
  const info = { threadId: 'local', turnId: 'current' }
  const file = { path: join(cwd, 'sample.txt'), kind: { type: 'add' }, diff: '试验\n' }
  function request(id, changes) {
    c.observe({ method: 'item/started', params: { ...info, item: { id: itemId, type: 'fileChange', changes } } })
    c.observe({ method: 'item/fileChange/requestApproval', id, params: { ...info, itemId } })
  }
  request(1, [file])
  assert.ok(c.view.approval.canAccept)
  assert.ok(c.view.approval.detail.includes(file.path))
  assert.ok(c.view.approval.detail.includes(file.diff))
  await c.send('accept')
  assert.deepEqual(c.calls, [{ id: 1, result: { decision: 'accept' } }])
  request(2, [file])
  c.observe({ method: 'item/started', params: { ...info, item: {
    id: itemId, type: 'fileChange', changes: [{ ...file, diff: 'changed' }],
  } } })
  await c.send('accept')
  assert.equal(c.view.ok, false)
  assert.match(c.view.approval.detail, /changed/)
  for (const changes of [[], [{ ...file, diff: 'a'.repeat(50000) }], [file, { ...file, path: join(cwd, '../sample.txt') }],
    [{ ...file, kind: { type: 'update', move_path: join(cwd, '../sample.txt') } }]]) {
    request(2, changes)
    assert.equal(c.view.approval.canAccept, false)
    assert.equal(c.view.approval.detail, '')
    await c.send('accept')
    c.observe({ method: 'item/completed', params: { ...info, item: { id: itemId, type: 'fileChange' } } })
    assert.equal(c.view.approvals, 0)
  }
  assert.equal(c.calls.length, 1)
})
