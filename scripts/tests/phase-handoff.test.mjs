import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import test from 'node:test'

import { pairing, task } from '../../frontend/public/phase-handoff.mjs'
import { command, readTask, secret } from '../../frontend/src/modules/codex/handoff.ts'

test('only the matching device and direction can read each encrypted packet', async () => {
  const id = randomUUID()
  const key = secret()
  const code = 'https://phase.invalid/api/codex/handoffs/' + id + '/agent/#' + secret() + '.' + key
  const link = pairing(code)
  assert.equal(link.url.hash, '')
  assert.throws(() => pairing(code.replace('https:', 'http:')))
  assert.throws(() => pairing(code.replace('/agent/', '/login/')))
  assert.throws(() => pairing(code.replace('phase.invalid', 'user@phase.invalid')))
  const packet = link.encode({ question: '试件温度' })
  assert.deepEqual(await readTask(key, id, packet), { question: '试件温度' })
  await assert.rejects(readTask(key, randomUUID(), packet))
  await assert.rejects(readTask(secret(), id, packet))
  assert.throws(() => link.decode(packet))
  const op = { kind: 'steer', revision: randomUUID(), id: randomUUID(), text: '核对温度' }
  assert.deepEqual(link.decode(await command(key, id, op)), op)
  const other = await command(key, randomUUID(), op)
  assert.throws(() => link.decode(other))
})

function mock() {
  const calls = []
  const views = []
  const loaded = ['local']
  const thread = { id: 'local', cwd: 'project', modelProvider: 'phase', path: 'rollout', preview: '', status: { type: 'idle' } }
  const turn = {
    id: 'current', status: 'inProgress',
    items: [
      { type: 'userMessage', content: [{ type: 'text', text: '42' }, { type: 'localImage', path: 'hidden' }] },
      { type: 'agentMessage', text: '测量值' },
      { type: 'reasoning', text: 'hidden' }, { type: 'commandExecution', text: 'hidden' },
    ],
  }
  const turns = [turn]
  async function rpc(method, params) {
    if (method === 'thread/read') return { thread }
    if (method === 'thread/loaded/list') return { data: loaded }
    if (method === 'thread/resume') { assert.ok(thread.preview); return thread }
    if (method === 'thread/turns/list') {
      views.push(params.itemsView)
      return { data: params.itemsView === 'notLoaded' ? turns.map(t => ({ ...t, items: [] })) : turns }
    }
    calls.push({ method, params })
  }
  const client = task('project', rpc, reply => calls.push(reply))
  const send = (kind, revision = client.view.revision) => client.apply({
    id: randomUUID(), kind, revision, text: '补充', threadId: 'other', turnId: 'other', cwd: 'other',
  })
  const start = t => client.observe({ method: 'thread/started', params: { thread: t } })
  start(thread)
  return { ...client, send, start, calls, turn, turns, thread, views, loaded }
}

test('reverting every turn clears the phone snapshot and invalidates old commands without detaching', async () => {
  const c = mock()
  c.thread.preview = '42'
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
  await c.refresh()
  assert.equal(c.view.state, 'waiting')
  c.thread.preview = '42'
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
  c.thread.preview = '42'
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
  c.thread.preview = '42'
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
  c.thread.preview = '42'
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
  c.thread.preview = '42'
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
  c.thread.preview = '42'
  const info = { threadId: 'local', turnId: 'current' }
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

test('resuming another saved thread ends control even when the first stays loaded', async () => {
  const c = mock()
  c.thread.preview = '42'
  await c.refresh()
  c.start({ id: 'child', parentThreadId: c.thread.id })
  c.loaded.push('child')
  await c.refresh()
  assert.equal(c.view.state, 'running')
  c.loaded.push('saved')
  await c.refresh()
  assert.equal(c.view.state, 'detached')
  await c.send('stop')
  assert.deepEqual(c.calls, [])
})

test('two clients can see their own receipts, and replay never replaces a receipt', async () => {
  const c = mock()
  c.thread.preview = '42'
  await c.refresh()
  const op = { id: randomUUID(), kind: 'steer', text: '单位', revision: c.view.revision }
  await c.apply(op)
  await c.send('stop', op.revision)
  await c.apply(op)
  assert.deepEqual(c.view.receipts, [{ id: op.id, note: '已补充到当前任务' }])
  assert.equal(c.view.note, '状态已变化，未执行')
  assert.equal(c.calls.length, 1)
  for (let n = 0; n < 12; n++) await c.send('stop', op.revision)
  assert.equal(c.view.receipts.length, 7)
})

test('another thread, directory or personal provider ends control', async () => {
  for (const change of [{ cwd: 'elsewhere' }, { id: 'unrelated' }, { modelProvider: 'other' }]) {
    const c = mock()
    c.thread.preview = '42'
    await c.refresh()
    c.start({ ...c.thread, ...change })
    await c.refresh()
    await c.send('steer')
    assert.equal(c.view.state, 'detached')
    assert.deepEqual(c.calls, [])
  }
})
