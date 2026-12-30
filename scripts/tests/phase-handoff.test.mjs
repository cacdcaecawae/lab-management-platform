import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { randomBytes, randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { linkSync, mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync, truncateSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'

import { accessOptions, bundledCLI, channel, checkDevice, desktopFiles, difference, desktopRequest, loginEnvironment, memoryFiles, packets, sharedServer, task, viewerSession, workspace } from '../../clients/phase-codex/phase-handoff.mjs'
import { assemble, command, reader } from '../../frontend/src/modules/codex/handoff.ts'

const cwd = realpathSync.native(process.cwd())
const secret = () => randomBytes(32).toString('base64url')

test('the Windows bridge accepts one leading UTF-8 BOM without loosening startup validation', { skip: process.platform === 'darwin' }, () => {
  const script = join(import.meta.dirname, '../../clients/phase-codex/phase-handoff.mjs')
  function start(prefix, site = 'https://phase.invalid') {
    const input = prefix + JSON.stringify({ site, cwd, codex: join(cwd, 'codex.exe') }) + '\n'
    const child = spawnSync(process.execPath, [script], { input, encoding: 'utf8', timeout: 8000, windowsHide: true })
    assert.equal(child.status, 0, child.stderr)
    return JSON.parse(child.stdout).type
  }
  assert.equal(start(''), 'authorize')
  assert.equal(start('\uFEFF'), 'authorize')
  assert.equal(start('\uFEFF\uFEFF'), 'status')
  assert.equal(start('\uFEFF', 'http://phase.invalid'), 'status')
})

test('the Mac server gets the login shell environment, or the current one if the shell fails', { skip: process.platform === 'win32' }, async t => {
  const folder = mkdtempSync(join(tmpdir(), 'phase-shell-'))
  t.after(() => rmSync(folder, { recursive: true }))
  const shell = join(folder, 'shell'), signal = new AbortController().signal
  writeFileSync(shell, `#!/bin/sh
echo 'Welcome back'
export PATH="/opt/homebrew/bin:$PATH" MODEL_KEY='a=b
c' CODEX_HOME=/elsewhere CODEX_ACCESS_TOKEN=private
[ "$1" = -ilc ] && exec /bin/sh -c "$2"
`, { mode: 0o700 })
  const env = await loginEnvironment(signal, shell)
  assert.equal(env.PATH, '/opt/homebrew/bin:' + process.env.PATH)
  assert.equal(env.MODEL_KEY, 'a=b\nc')
  assert.equal(env.HOME, process.env.HOME)
  assert.ok(!('CODEX_HOME' in env) && !('CODEX_ACCESS_TOKEN' in env))
  for (const broken of ['/bin/false', join(folder, 'missing')]) assert.equal(await loginEnvironment(signal, broken), process.env)
})

test('a Mac must use the CLI next to its own bundled Node', { skip: process.platform === 'win32' }, () => {
  const resources = '/Users/test/My Apps/ChatGPT.app/Contents/Resources/'
  const node = resources + 'cua_node/bin/node'
  const cli = resources + 'codex-cli/CodexCLI.app/Contents/MacOS/codex'
  assert.equal(bundledCLI(cli, 'darwin', node), true)
  for (const bad of ['/tmp/codex', '/tmp/codex.exe', cli.replace('My Apps', 'Other'), 'codex', cli + '.exe']) {
    assert.equal(bundledCLI(bad, 'darwin', node), false)
  }
  assert.equal(bundledCLI(cli, 'darwin', '/usr/local/bin/node'), false)
  assert.equal(bundledCLI(cli, 'win32', node), false)
})

test('saved device authorization binds one site and canonical work directory', () => {
  const site = 'https://phase.invalid'
  const device = { site, cwd, history: true, id: randomUUID(), token: secret(), key: secret() }
  assert.throws(() => checkDevice({ ...device, history: undefined }, site, cwd))
  assert.equal(checkDevice(device, site, cwd), device)
  assert.throws(() => checkDevice(device, 'https://elsewhere.invalid', cwd))
  assert.throws(() => checkDevice(device, site, join(cwd, 'elsewhere')))
  assert.throws(() => checkDevice({ ...device, token: '' }, site, cwd))
})

test('only the matching device, key and direction can read each packet', async () => {
  const id = randomUUID()
  const key = secret()
  const viewer = randomBytes(16).toString('base64url')
  const link = channel({ id, key }, viewer)
  const snapshot = { kind: 'view', task: { cwd, thread: 'a', source: 'existing', revision: 'one', state: 'running' } }
  const packet = link.encode(snapshot)
  assert.deepEqual(await reader(key, id, viewer)(packet), snapshot)
  await assert.rejects(reader(key, randomUUID(), viewer)(packet))
  await assert.rejects(reader(secret(), id, viewer)(packet))
  assert.throws(() => link.decode(packet))
  assert.throws(() => link.decode('A'.repeat(12289)))
  assert.throws(() => link.encode({ answer: '文'.repeat(30000) }))
  const op = { kind: 'steer', revision: randomUUID(), id: randomUUID(), text: '核对温度' }
  const { ts, ...decoded } = link.decode(await command(key, id, viewer, op))
  assert.ok(Math.abs(ts - Date.now()) < 20000)
  assert.deepEqual(decoded, op)
  const other = await command(key, randomUUID(), viewer, op)
  assert.throws(() => link.decode(other))
})

test('changing providers or losing the local subscription renews viewers without dropping the device or replaying actions', async () => {
  const device = { id: randomUUID(), key: secret() }
  const site = new AbortController(), replies = [], calls = []
  let work, local, connections = 0
  const viewers = viewerSession(device, site.signal, frame => replies.push(frame), async () => {
    connections++
    local = new AbortController()
    work = workspace(cwd, async method => {
      calls.push(method)
      return { data: [{ id: 'one', cwd, status: { type: 'idle' } }] }
    }, assert.fail)
    return Object.assign(work, { closed: local.signal, close: () => local.abort() })
  })
  const tab = () => randomBytes(16).toString('base64url')
  const queue = async (viewer, kind = 'list') => viewers.receive({ viewer,
    command: await command(device.key, device.id, viewer, { kind, id: randomUUID(), thread: 'one' }) })
  async function check(viewer, kind, retry) {
    const reply = replies.shift()
    assert.equal(reply.viewer, viewer)
    const packet = await reader(device.key, device.id, viewer)(reply.snapshot)
    assert.equal(packet.kind, kind)
    assert.equal(packet.retry, retry)
  }
  for (const change of ['account', 'disconnect']) {
    const a = tab(), b = tab()
    for (const viewer of [a, b]) {
      await queue(viewer)
      await viewers.poll()
      await check(viewer, 'catalog')
    }
    await queue(a, 'delete')
    if (change === 'account') work.observe({ method: 'account/updated', params: { authMode: 'chatgpt' } })
    else local.abort()
    await viewers.poll()
    assert.ok(local.signal.aborted)
    assert.equal(site.signal.aborted, false)
    await check(a, 'reconnect', change === 'disconnect')
    await check(b, 'reconnect', change === 'disconnect')
    await queue(b, 'delete') // Already on the wire when the computer told the browser to reconnect.
    await viewers.poll()
    assert.equal(replies.length, 0)
    viewers.receive({ left: a })
    viewers.receive({ left: b })
  }
  const fresh = tab()
  await queue(fresh)
  await viewers.poll()
  await check(fresh, 'catalog')
  assert.equal(connections, 3)
  assert.deepEqual(calls, Array(5).fill(['project/list', 'thread/list', 'thread/list']).flat())
})

test('a temporary local client startup failure asks the tab to back off without disconnecting the site', async () => {
  const device = { id: randomUUID(), key: secret() }, site = new AbortController(), replies = []
  const viewers = viewerSession(device, site.signal, frame => replies.push(frame), async () => { throw Error('local') })
  const viewer = randomBytes(16).toString('base64url')
  viewers.receive({ viewer, command: await command(device.key, device.id, viewer, { kind: 'list', id: randomUUID() }) })
  await viewers.poll()
  assert.deepEqual(await reader(device.key, device.id, viewer)(replies[0].snapshot), { kind: 'reconnect', retry: true })
  assert.equal(site.signal.aborted, false)
})

function mock({ existing = true, folder = cwd } = {}) {
  const calls = []
  const views = []
  const thread = { id: 'local', cwd: folder, modelProvider: 'personal', status: { type: 'active' } }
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
    if (method === 'thread/list') {
      assert.deepEqual(params, { currentAccountOnly: true, modelProviders: [], archived: false, sortKey: 'recency_at',
        includedThreadIds: ['local'], limit: 1 })
      return { data: listed }
    }
    if (method === 'thread/resume') {
      assert.ok(params.excludeTurns)
      assert.equal(params.threadId, 'local')
      resumed++
      return { thread: listed.find(t => t.id === params.threadId), cwd: folder }
    }
    if (method === 'thread/turns/list') {
      views.push(params.itemsView)
      return { data: params.itemsView === 'notLoaded' ? turns.map(t => ({ ...t, items: [] })) : turns }
    }
    calls.push({ method, params })
    if (method === 'thread/start') return { thread, cwd, sandbox: { type: 'readOnly' } }
  }
  const client = task(folder, rpc, reply => calls.push(reply), existing ? 'local' : '')
  const send = (kind, revision = client.view.revision, overrides = {}) => client.apply({
    id: randomUUID(), kind, revision, text: '补充', threadId: 'other', turnId: 'other', cwd: 'other',
    approval: client.view.approval?.id, ts: Date.now(), ...overrides,
  })
  return { ...client, send, calls, turn, turns, thread, views, listed, resumes: () => resumed }
}

test('the chosen thread stays pinned across concurrent tasks, new turns and account changes', async () => {
  for (const change of [{ cwd: 'elsewhere' }, { parentThreadId: 'p' }, { attachedToThreadId: 'p' },
    { id: 'unlisted' }, { agentRole: 'tool' }, { archived: true }, { ephemeral: true }]) {
    const c = mock()
    Object.assign(c.thread, change)
    await assert.rejects(c.refresh)
    assert.equal(c.resumes(), 0)
    assert.equal(c.view.latest, null)
  }
  const c = mock()
  c.listed.push({ ...c.thread, id: 'another' })
  await c.refresh()
  await c.send('stop')
  assert.equal(c.calls.at(-1).params.threadId, 'local')
  const previous = c.view.revision
  c.turn.status = 'completed'
  c.thread.status.type = 'idle'
  await c.refresh()
  assert.equal(c.resumes(), 1)
  assert.equal(c.view.thread, 'local')
  c.observe({ method: 'account/updated' })
  await assert.rejects(c.refresh)
  await c.send('start', previous)
  assert.equal(c.calls.length, 1)
  assert.equal(c.view.latest, null)
})

test('a change of folder case never redirects a session on a case-sensitive volume', async () => {
  const c = mock({ folder: join(cwd, 'Work') })
  c.thread.cwd = join(cwd, 'work')
  if (process.platform === 'win32') {
    await c.refresh()
    assert.equal(c.resumes(), 1)
  } else {
    await assert.rejects(c.refresh, /对话或目录已变化/)
    assert.equal(c.resumes(), 0)
    assert.equal(c.view.latest, null)
  }
})

test('an unloaded thread is read without acquiring a writer, and only resumed on explicit send', async () => {
  const c = mock()
  c.turn.status = 'completed'
  c.thread.status.type = 'notLoaded'
  await c.refresh()
  assert.equal(c.resumes(), 0)
  assert.equal(c.view.latest.items[0].text, '42\n[图片]')
  await c.send('start')
  assert.equal(c.resumes(), 1)
  assert.deepEqual(c.calls, [{ method: 'turn/start', params: { threadId: 'local', serviceTier: null, input: [{ type: 'text', text: '补充' }] } }])
})

function viewer(work) {
  const name = randomUUID(), messages = []
  const send = data => messages.push(structuredClone(data))
  const call = async (kind, fields = {}) => {
    const index = messages.length
    await work.dispatch(name, { kind, id: randomUUID(), ts: Date.now(), ...fields }, send)
    return messages[index]
  }
  return { call, messages, leave: () => work.leave(name) }
}

test('live and historical command outlines never carry scripts, search arguments, credentials or output', async () => {
  const c = mock()
  const pwsh = '"C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -Command '
  const cmd = command => ({ type: 'commandExecution', command: pwsh + '"' + command + '"',
    commandActions: [{ type: 'unknown', command }], aggregatedOutput: 'private-output', status: 'inProgress' })
  c.turn.items = [
    cmd("Get-Content -LiteralPath 'C:\\Users\\private-user\\notes\\测试报告.md' | Select-Object -First 12"),
    cmd("$env:PRIVATE_KEY='private-value'; $script = @'\nfrom docx import Document\nprint('private-text')\n'@\npython report.py"),
    { type: 'commandExecution', command: 'private', commandActions: [
      { type: 'read', path: 'private/notes.txt', command: 'private' },
      { type: 'listFiles', path: 'private' }, { type: 'search', query: 'private' },
    ] },
    cmd('Get-Content .env; echo private-token; git status'),
    { type: 'webSearch', query: 'private-search' },
    { type: 'mcpToolCall', arguments: { body: 'private-input' }, result: 'private-output', status: 'completed' },
    { type: 'reasoning', text: 'private' },
  ]
  await c.refresh()
  const steps = c.view.latest.items
  assert.equal(steps.length, 6)
  assert.equal(steps[0].status, 'inProgress')
  assert.equal(steps[0].text, '读取 测试报告.md')
  assert.match(steps[0].detail, /Get-Content.*\n.*Select-Object/)
  assert.match(steps[1].text, /Python/)
  assert.match(steps[1].detail, /docx/)
  assert.match(steps[2].detail, /notes\.txt.*\n.*目录.*\n.*搜索/)
  assert.match(steps[3].detail, /git status/)
  assert.doesNotMatch(JSON.stringify(steps), /private|\.env|Users|system32|print\(/i)
  c.turn.status = 'completed'
  Object.assign(c.turn.items[0], { status: 'completed', exitCode: 0, durationMs: 232 })
  await c.refresh()
  const saved = (await c.history()).history[0].items
  assert.equal(saved[0].durationMs, 232)
  assert.deepEqual(saved, c.view.latest.items)
})

test('a started command is visible before it reaches the turn list and is never duplicated or replayed', async () => {
  const c = mock()
  c.turn.items = []
  await c.refresh()
  const command = { type: 'commandExecution', status: 'inProgress', id: 'busy', command: 'git status --private' }
  const params = { threadId: 'local', turnId: 'current', item: command }
  c.observe({ method: 'item/started', params })
  c.observe({ method: 'item/started', params: { ...params, turnId: 'earlier', item: { ...command, id: 'older' } } })
  await c.refresh()
  assert.equal(c.view.latest.items.length, 1)
  assert.equal(c.view.latest.items[0].status, 'inProgress')
  assert.doesNotMatch(JSON.stringify(c.view.latest), /private/)
  c.turn.items.push(command)
  await c.refresh()
  assert.equal(c.view.latest.items.length, 1)
  command.status = 'completed'
  c.observe({ method: 'item/completed', params })
  await c.refresh()
  assert.deepEqual(c.view.latest.items.map(i => i.status), ['completed'])
  c.turn.items = []
  await c.refresh()
  assert.equal(c.view.latest.items.length, 0)
})

test('a pending command stays between the preceding and following messages when the list catches up', async () => {
  const c = mock()
  c.turn.items = [{ id: 'first', type: 'agentMessage', text: '先读报告' }]
  await c.refresh()
  const command = { type: 'commandExecution', id: 'active', status: 'inProgress', command: 'cat report.md' }
  const params = { turnId: 'current', threadId: 'local', item: command }
  c.observe({ method: 'item/started', params })
  c.observe({ method: 'item/agentMessage/delta', params: { ...params, itemId: 'next', delta: '进度' } })
  await c.refresh()
  const messages = () => c.view.latest.items.map(item => item.text)
  assert.deepEqual(messages(), ['先读报告', '读取 report.md', '进度'])
  c.turn.items.push({ id: 'next', type: 'agentMessage', text: '进度' })
  await c.refresh()
  assert.deepEqual(messages(), ['先读报告', '读取 report.md', '进度'])
  command.status = 'completed'
  c.observe({ method: 'item/completed', params })
  await c.refresh()
  assert.deepEqual(messages(), ['先读报告', '读取 report.md', '进度'])
  assert.equal(c.view.latest.items[1].status, 'completed')
  c.turn.items.splice(1, 0, command)
  await c.refresh()
  assert.deepEqual(messages(), ['先读报告', '读取 report.md', '进度'])
})

test('viewing an image does not grant access unless the same turn also offered that exact file', async () => {
  const row = { id: 'image', cwd, status: { type: 'notLoaded' } }
  const items = ['../private.png', 'other/result.png', 'demo/result.png'].map(path => ({ type: 'imageView', path }))
  items.push({ type: 'agentMessage', text: '[预览](demo/result.png)' })
  const rpc = async method => {
    if (method === 'thread/list') return { data: [row] }
    if (method === 'thread/turns/list') return { data: [{ id: 'turn', status: 'completed', items }] }
    throw Error(method)
  }
  for (const authorized of [false, true]) {
    const peer = viewer(workspace(cwd, rpc, assert.fail, undefined, false, authorized))
    const turn = (await peer.call('open', { thread: row.id })).history[0]
    const images = turn.items.filter(i => i.activity === 'image')
    assert.equal(images.length, 3)
    assert.doesNotMatch(JSON.stringify(images), /private|other/)
    assert.equal(turn.files?.length ?? 0, authorized ? 1 : 0)
    assert.deepEqual(images.map(i => i.ref), [undefined, undefined, turn.files?.[0].id])
  }
})

test('a recorded text patch is separate from the original, scoped to the turn, and never in the transcript', async () => {
  const row = { id: 'local', cwd, status: { type: 'notLoaded' } }
  const diff = '@@ -1 +1,2 @@\n-original\n+changed\n+new line\n'
  const update = (path, patch = diff) => ({ kind: { type: 'update' }, path, diff: patch })
  const items = [
    { type: 'commandExecution', command: 'hidden', aggregatedOutput: 'hidden', durationMs: 237,
      status: 'failed', exitCode: 3 },
    { type: 'fileChange', status: 'completed', changes: [
      update('calc.py'), update('large.txt', diff.repeat(1024)), update('../private.txt'), update('.secret/data.csv'),
      update('plot.png'), update('another.py', '@@ -1 +1 @@\n-one\n+two\n'),
    ] },
  ]
  const rpc = async method => {
    if (method === 'thread/list') return { data: [row] }
    if (method === 'thread/turns/list') return { data: [{ id: 't', status: 'completed', items }] }
    throw Error(method)
  }
  const connect = consent => viewer(workspace(cwd, rpc, () => {}, undefined, false, consent))
  const old = connect(false), browser = connect(true)
  const original = await old.call('open', { thread: row.id })
  const view = await browser.call('open', { thread: row.id })
  const { files, items: steps } = view.history[0]
  assert.doesNotMatch(JSON.stringify([view, original]), /hidden|original|new line/)
  assert.deepEqual(steps[0], { role: 'step', activity: 'command', text: '终端命令', status: 'failed', durationMs: 237, exitCode: 3 })
  assert.equal(original.history[0].files, undefined)
  assert.deepEqual(files.map(f => f.name), ['calc.py', 'large.txt', 'plot.png', 'another.py'])
  assert.deepEqual(files, view.task.latest.files)
  assert.equal(files[1].change, undefined)
  assert.equal(files[2].change, undefined)
  const change = files[0].change
  assert.equal(change.added, 2)
  assert.equal(change.removed, 1)
  const op = { file: files[0].id, selection: view.selection, offset: 0, change: change.id }
  const response = await browser.call('file', op)
  assert.equal(Buffer.from(response.data, 'base64').toString(), diff)
  assert.equal(response.more, false)
  for (const wrong of [{ file: files[3].id }, { change: 'missing' }, { selection: 'stale' }, { offset: 1 }]) {
    assert.equal((await browser.call('file', { ...op, ...wrong })).kind, 'error')
  }
  assert.equal((await old.call('file', { ...op, selection: original.selection })).kind, 'error')
})

test('desktop output citations become authorized cards in place, even when a script wrote the files', async t => {
  const dir = realpathSync.native(mkdtempSync(join(tmpdir(), 'phase (paper) ')))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const names = ['对比总结.docx', '对比总结_v2.pdf']
  const cite = path => ':codex-file-citation{path="' + path + '" purpose="output"}'
  const refs = names.map(name => cite(join(dir, name).replaceAll('\\', '/')))
  const row = { id: 'chat', cwd: dir, status: { type: 'notLoaded' } }
  const answer = { type: 'agentMessage', text: '总结\n\n' + refs[0] + '\n\n另附 PDF\n\n' + refs[1] }
  let status = 'completed'
  const rpc = async method => {
    if (method === 'thread/list') return { data: [row] }
    if (method === 'thread/turns/list') return { data: [{ id: 't', status, items: [answer] }] }
    throw Error(method)
  }
  const web = consent => viewer(workspace(dir, rpc, assert.fail, undefined, false, consent))
  const open = async peer => (await peer.call('open', { thread: row.id }))
  const denied = (await open(web(false))).history[0]
  assert.equal(denied.files, undefined)
  assert.match(denied.items.find(i => i.role === 'attachment').note, /授权/)
  assert.doesNotMatch(JSON.stringify(denied), /phase \(paper\)|codex-file-citation/)
  const peer = web(true)
  const view = await open(peer)
  const { files, items } = view.history[0]
  assert.deepEqual(files.map(f => f.name), names)
  assert.deepEqual(items.map(i => i.text.trim()), ['总结', names[0], '另附 PDF', names[1]])
  assert.deepEqual(items.filter(i => i.role === 'attachment').map(i => i.ref), files.map(f => f.id))
  for (const file of files) {
    writeFileSync(join(dir, file.name), file.name)
    const packet = await peer.call('file', { selection: view.selection, file: file.id, offset: 0 })
    assert.equal(Buffer.from(packet.data, 'base64').toString(), file.name)
  }
  answer.text = [cite('../report.pdf'), cite('.secrets/report.pdf'), cite('https://example.invalid/test.pdf'),
    '`' + cite('snippet.pdf') + '`', '```', cite('code.pdf'), '[示例](new.pdf)', '```',
    '普通文字报告.pdf 和 `[示例](old.pdf)`'].join('\n')
  const skipped = (await open(web(true))).history[0]
  assert.equal(skipped.files, undefined)
  assert.equal(skipped.items.filter(i => i.role === 'attachment' && !i.ref && i.note).length, 3)
  answer.text = ['```markdown', '```python', cite('example.pdf'), '[示例](demo.docx)', '``` ', refs[1]].join('\n')
  const example = (await open(web(true))).history[0]
  assert.deepEqual(example.files.map(f => f.name), [names[1]])
  assert.ok(example.items[0].text.includes(cite('example.pdf')))
  status = 'inProgress'
  answer.text = refs[0] + '\n' + refs[1].slice(0, -6)
  const writing = (await open(web(true))).history[0]
  assert.equal(writing.files, undefined)
  assert.doesNotMatch(JSON.stringify(writing), /codex-file-citation/)
})

test('file cards fetch the current local bytes only on request and only inside the selected thread', async t => {
  const root = realpathSync.native(mkdtempSync(join(tmpdir(), 'phase-files-')))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const dir = join(root, 'project')
  mkdirSync(dir)
  const row = { id: 'session', cwd: dir, status: { type: 'notLoaded' } }
  const items = [
    { type: 'userMessage', content: [{ type: 'text', text: '[not authorized](private.csv)' }] },
    { type: 'fileChange', status: 'completed', changes: [
      { kind: { type: 'add' }, path: join(dir, 'data.csv'), diff: 'history' },
      { kind: { type: 'delete' }, path: join(dir, 'deleted.txt') },
      { kind: { type: 'update', move_path: join(root, 'private.txt') }, path: join(dir, 'moved.txt') },
    ] },
    { type: 'agentMessage' },
    { type: 'agentMessage', text: '缺少标签](not-a-link.txt) [报告](<报告%20A.docx>) [表](data.csv) [图](out/plot.svg) [pdf](large.pdf) ' +
      '[外部](../out.csv) [x](https://host/log.txt) [e](.secret/log.txt) [s](doc.txt:s.txt) [key](key.pem) ' +
      '[notes](<my notes.md:3>) [code](run.py:12:5) [case](DATA.CSV) [book](实验.xlsx) [macro](unsafe.xlsm)' },
  ]
  const rpc = async method => {
    if (method === 'thread/list') return { data: [row] }
    if (method === 'thread/turns/list') return { data: [{ id: 'turn', status: 'completed', items }] }
    throw Error(method)
  }
  const connect = consent => viewer(workspace(dir, rpc, () => {}, undefined, false, consent))
  const old = connect(false), browser = connect(true)
  const original = await old.call('open', { thread: row.id })
  assert.equal(original.history[0].files, undefined)
  assert.equal(original.history[0].items.find(i => i.role === 'csv').text, 'history')
  const view = await browser.call('open', { thread: row.id })
  const files = view.history[0].files
  assert.deepEqual(files.map(f => f.name), ['data.csv', '报告 A.docx', 'out/plot.svg', 'large.pdf', 'my notes.md', 'run.py', 'DATA.CSV', '实验.xlsx'])
  assert.deepEqual(files[1].refs, ['报告%20A.docx'])
  assert.deepEqual(files[5].refs, ['run.py:12:5'])
  assert.deepEqual(files, view.task.latest.files)
  const op = { file: files[0].id, selection: view.selection, offset: 0 }
  assert.equal((await old.call('file', { ...op, selection: original.selection })).kind, 'error')
  assert.equal((await browser.call('file', { ...op, selection: 'stale' })).kind, 'error')
  assert.equal((await browser.call('file', { ...op, file: 'data.csv' })).kind, 'error')
  assert.equal((await browser.call('file', op)).kind, 'error')
  const data = join(dir, 'data.csv')
  writeFileSync(data, '新数据')
  const response = await browser.call('file', op)
  assert.equal(Buffer.from(response.data, 'base64').toString(), '新数据')
  assert.equal((await browser.call('file', { ...op, file: files[6].id })).kind, process.platform === 'win32' ? 'file' : 'error')
  const large = join(dir, 'large.pdf')
  const bytes = randomBytes(1600000)
  writeFileSync(large, bytes)
  const start = browser.messages.length
  const download = { ...op, file: files[3].id }
  const packet = await browser.call('file', download)
  const batch = browser.messages.slice(start)
  assert.ok(batch.length === 4 && batch.every(p => packets(p).length === 1))
  assert.equal(batch.at(-1).more, false)
  const collect = () => Buffer.concat(browser.messages.slice(start).map(p => Buffer.from(p.data, 'base64')))
  let received = collect(), rest
  while (received.length < bytes.length) {
    rest = { ...download, version: packet.version, offset: received.length }
    assert.equal((await browser.call('file', rest)).kind, 'file')
    received = collect()
  }
  assert.ok(received.equals(bytes))
  truncateSync(large, bytes.length + 1)
  assert.equal((await browser.call('file', rest)).kind, 'error')
  truncateSync(large, 20 * 1024 * 1024 + 1)
  assert.equal((await browser.call('file', download)).kind, 'error')
  linkSync(data, join(root, 'link.csv'))
  assert.equal((await browser.call('file', op)).kind, 'error')
  const outside = join(root, 'other')
  mkdirSync(outside)
  symlinkSync(outside, join(dir, 'out'), 'junction')
  writeFileSync(join(outside, 'plot.svg'), 'private')
  assert.equal((await browser.call('file', { ...op, file: files[2].id })).kind, 'error')
  row.archived = true
  assert.equal((await browser.call('file', download)).kind, 'error')
})

test('routing discovery for the same account preserves the first list and the active task', async () => {
  const ready = { method: 'account/updated', params: {
    reason: 'workspaceRoutingReady', authMode: 'chatgpt', planType: 'pro',
  } }
  const thread = { id: 'main', cwd, status: { type: 'notLoaded' } }
  const work = workspace(cwd, async method => {
    if (method === 'thread/list') {
      work.observe(ready)
      return { data: [thread] }
    }
    if (method === 'thread/turns/list') return { data: [] }
    assert.fail(method)
  }, assert.fail)
  const web = viewer(work)
  assert.equal((await web.call('list')).rows[0].id, thread.id)
  const page = await web.call('open', { thread: thread.id })
  assert.equal(page.task.thread, thread.id)
  work.observe(ready)
  await work.refresh()
  assert.deepEqual(web.messages.map(m => m.kind), ['catalog', 'view'])
  assert.equal(work.changedAccount, false)
})

test('only the explicit same-owner notification can keep a viewer after an account update', async () => {
  for (const reason of [null, undefined, 'unknown', 'futureReason']) {
    const work = workspace(cwd, async () => ({ data: [] }), assert.fail)
    await viewer(work).call('list')
    work.observe({ method: 'account/updated', params: { reason, authMode: 'chatgpt', planType: 'pro' } })
    assert.equal(work.changedAccount, true)
    await assert.rejects(work.refresh, /账号已变化/)
  }
})

test('new chats show the default model and normalize the local fast alias before the first turn', async () => {
  const work = task(cwd, async method => {
    if (method === 'config/read') return { config: { service_tier: 'fast' } }
    if (method === 'model/list') return { data: [{ model: 'local', isDefault: true, serviceTiers: [{ id: 'priority' }],
      defaultReasoningEffort: 'low', supportedReasoningEfforts: [{ reasoningEffort: 'low' }] }] }
  }, assert.fail)
  await work.loadModels()
  assert.deepEqual(work.view.settings, { model: 'local', effort: 'low', serviceTier: 'priority' })
})

test('local catalog, budget tier and depth are bound to the provider and validated before the first turn', async () => {
  const calls = []
  // The view legitimately includes cwd, which on macOS can start with /private/tmp.
  const token = secret(), description = 'internal-tier-' + randomUUID()
  const thread = { id: 'main', cwd, status: { type: 'idle' } }
  const work = workspace(cwd, async (method, params) => {
    if (method === 'config/read') return { config: { model: 'sample', model_provider: 'pc', service_tier: 'priority',
      model_reasoning_effort: 'high', experimental_bearer_token: token } }
    if (method === 'model/list') {
      assert.equal(params.modelProvider, 'pc')
      assert.equal(params.includeHidden, false)
      return params.cursor ? { data: [{ model: 'standard' }] } : {
        data: [{ model: 'sample', displayName: 'Local', defaultReasoningEffort: 'low',
          supportedReasoningEfforts: [{ reasoningEffort: 'low' }, { reasoningEffort: 'high' }],
          serviceTiers: [{ id: 'priority', description }] }, { model: 'hidden', hidden: true }],
        nextCursor: 'more',
      }
    }
    calls.push({ method, params })
    if (method === 'thread/start') return { cwd, thread, model: 'sample', reasoningEffort: 'low', serviceTier: null,
      sandbox: { type: 'readOnly' } }
    if (method === 'turn/start') return { turn: { id: 'turn' } }
  }, assert.fail)
  const web = viewer(work)
  let page = await web.call('new')
  assert.deepEqual(page.task.settings, { model: 'sample', effort: 'high', serviceTier: 'priority' })
  assert.deepEqual(page.models.map(m => [m.id, m.fast]), [['sample', true], ['standard', false]])
  const serialized = JSON.stringify(page)
  assert.ok(!serialized.includes(token))
  assert.ok(!serialized.includes(description))
  assert.ok(!serialized.includes('experimental_bearer_token'))
  const options = { model: 'sample', effort: 'low', serviceTier: null }
  const start = extra => web.call('start', { selection: page.selection, revision: page.task.revision,
    text: '使用普通速度', ...options, ...extra })
  for (const extra of [{ serviceTier: true }, { serviceTier: 'default' }, { serviceTier: 'fast' },
    { serviceTier: ['priority'] }, { model: 'hidden' }, { model: 'standard', effort: undefined, serviceTier: 'priority' },
    { model: 'other' }, { effort: 'ultra' }]) {
    page = await start(extra)
    assert.equal(page.task.ok, false)
    assert.equal(calls.length, 0)
  }
  page = await start({ modelProvider: 'other', sandbox: 'danger-full-access' })
  assert.equal(page.task.ok, true)
  assert.deepEqual(calls, [
    { method: 'thread/start', params: { cwd, ...options, approvalPolicy: 'on-request', approvalsReviewer: 'user', sandbox: 'read-only' } },
    { method: 'turn/start', params: { threadId: 'main', input: [{ type: 'text', text: '使用普通速度' }], ...options } },
  ])
  assert.deepEqual(page.task.settings, options)
  assert.equal(page.models, undefined)
})

function accessCatalog(method, requirements = null, status = 'ready') {
  if (method === 'permissionProfile/list') return { data: [':read-only', ':workspace', ':danger-full-access', 'custom']
    .map(id => ({ id, allowed: true })) }
  if (method === 'configRequirements/read') return { requirements }
  if (method === 'windowsSandbox/readiness') return { status }
  if (method === 'config/read') return { config: { sandbox_mode: 'workspace-write', approvals_reviewer: 'auto_review' } }
  if (method === 'model/list') return { data: [] }
}

test('Mac uses the returned local profiles and policy without asking for Windows sandbox status', async () => {
  const calls = []
  const rpc = method => {
    calls.push(method)
    return accessCatalog(method, { allowedApprovalPolicies: ['on-request'], allowedApprovalsReviewers: ['user'] }, 'notConfigured')
  }
  assert.deepEqual(await accessOptions(rpc, cwd, 'darwin'), { options: ['read', 'ask'], reason: '' })
  assert.deepEqual(calls, ['permissionProfile/list', 'configRequirements/read'])
  assert.deepEqual(await accessOptions(rpc, cwd, 'win32'), { options: ['read'], reason: 'sandbox' })
  assert.deepEqual((await accessOptions(method => accessCatalog(method, { allowRemoteControl: false }), cwd, 'darwin')).options, [])
  assert.deepEqual(await accessOptions(() => { throw Error() }, cwd, 'darwin'), { options: [], reason: 'unavailable' })
})

test('new permissions require local consent, current policy and an exact match before the first question', async () => {
  const calls = []
  let requirements = null, status = 'ready'
  const rpc = async (method, params) => {
    const result = accessCatalog(method, requirements, status)
    if (result) return result
    calls.push({ method, params })
    if (method === 'thread/start') return { cwd, thread: { id: 'new', cwd }, sandbox: { type: 'readOnly' } }
  }
  const web = viewer(workspace(cwd, rpc, assert.fail, undefined, true))
  let page = await web.call('new')
  const send = (access, confirmed) => web.call('start', { selection: page.selection, revision: page.task.revision,
    text: '测试', access, confirmed, permissions: 'custom', cwd: 'different' })
  assert.deepEqual(page.task.access, { current: 'review', options: ['read', 'ask', 'review', 'full'], reason: '' })
  for (const access of ['custom', 'full', ['ask']]) {
    page = await send(access)
    assert.equal(page.task.ok, false)
  }
  requirements = { allowedApprovalPolicies: ['on-request'], allowedApprovalsReviewers: ['user'] }
  page = await send('full', true)
  assert.equal(page.task.ok, false)
  assert.deepEqual(page.task.access.options, ['read', 'ask'])
  assert.equal(page.task.access.current, 'read')
  assert.deepEqual(calls, [])
  page = await send('ask')
  assert.equal(page.task.ok, false)
  assert.deepEqual(calls, [
    { method: 'thread/start', params: { cwd, approvalPolicy: 'on-request', approvalsReviewer: 'user',
      permissions: ':workspace', serviceTier: null } },
    { method: 'thread/unsubscribe', params: { threadId: 'new' } },
  ])
  status = 'notConfigured'
  assert.deepEqual((await web.call('new')).task.access, process.platform === 'darwin'
    ? { current: 'read', options: ['read', 'ask'], reason: '' }
    : { current: 'read', options: ['read'], reason: 'sandbox' })
  const old = viewer(workspace(cwd, rpc, assert.fail))
  page = await old.call('new')
  assert.equal(page.task.access.reason, 'consent')
  assert.equal((await old.call('start', { selection: page.selection, revision: page.task.revision, text: '测试',
    access: 'full', confirmed: true })).task.ok, false)
  assert.equal(calls.length, 2)
})

test('no first turn, even with confirmed permissions, if Codex silently omits the chosen project', async () => {
  const calls = []
  const client = task(cwd, async (method, params) => {
    const result = accessCatalog(method)
    if (result) return result
    calls.push(method)
    if (method === 'thread/start') {
      assert.equal(params.projectId, 'chosen')
      return { cwd, thread: { id: 'new', cwd, projectId: null }, sandbox: { type: 'dangerFullAccess' }, approvalPolicy: 'never' }
    }
  }, assert.fail, '', { id: 'chosen', key: 'key' }, true)
  await client.loadModels()
  await client.apply({ id: randomUUID(), kind: 'start', revision: client.view.revision, ts: Date.now(),
    access: 'full', confirmed: true, text: '测试' })
  assert.deepEqual(calls, ['thread/start', 'thread/unsubscribe'])
  assert.equal(client.view.ok, false)
  assert.equal(client.view.thread, '')
})

test('a sleeping thread checks full access on resume, updates only while idle and follows desktop changes', async () => {
  const thread = { id: 'old', cwd, status: { type: 'notLoaded' } }
  const calls = []
  let available = false
  let policy = { sandbox: { type: 'dangerFullAccess' }, approvalPolicy: 'never', approvalsReviewer: 'user' }
  const work = workspace(cwd, async (method, params) => {
    if (!available && method === 'permissionProfile/list') throw Error('temporary failure')
    if (method === 'thread/list') return { data: [thread] }
    if (method === 'thread/turns/list') return { data: [{ id: 'one', status: 'completed', items: [] }] }
    if (method === 'thread/resume') return { thread, cwd, ...policy }
    if (method === 'thread/settings/update') {
      calls.push(params)
      policy = { sandbox: { type: 'workspaceWrite' }, approvalPolicy: 'on-request', approvalsReviewer: 'auto_review' }
      return {}
    }
    if (method === 'turn/start') { calls.push(params); return { turn: { id: 'two' } } }
    return accessCatalog(method)
  }, assert.fail, undefined, true)
  const web = viewer(work)
  let page = await web.call('open', { thread: 'old' })
  const act = (kind, extra) => web.call(kind, { selection: page.selection, revision: page.task.revision, ...extra })
  page = await act('start', { text: '继续' })
  assert.equal(page.task.ok, false)
  assert.equal(page.task.access.current, 'full')
  assert.equal(calls.length, 0)
  assert.equal(page.task.access.reason, 'unavailable')
  available = true
  const oldRevision = page.task.revision
  page = await web.call('open', { thread: 'old' })
  assert.equal(page.task.access.current, 'full')
  assert.ok(page.task.access.options.includes('read'))
  assert.notEqual(page.task.revision, oldRevision)
  page = await act('access', { access: 'review' })
  assert.equal(page.task.ok, true)
  assert.deepEqual(calls, [{ threadId: 'old', permissions: ':workspace', approvalsReviewer: 'auto_review', approvalPolicy: 'on-request' }])
  const revision = page.task.revision
  work.observe({ method: 'thread/settings/updated', params: { threadId: 'old',
    threadSettings: { sandboxPolicy: { type: 'readOnly' }, approvalPolicy: 'on-request', approvalsReviewer: 'user' } } })
  page = await act('access', { access: 'full', confirmed: true, revision })
  assert.equal(page.task.ok, false)
  assert.equal(page.task.access.current, 'read')
  assert.equal(calls.length, 1)
  page = await act('access', { access: 'full', confirmed: true })
  assert.equal(page.task.ok, false)
  assert.equal(page.task.access.current, 'review')
  assert.deepEqual(calls[1], { threadId: 'old', permissions: ':danger-full-access', approvalsReviewer: 'user', approvalPolicy: 'never' })
  page = await act('start', { text: '继续' })
  assert.equal(page.task.state, 'running')
  assert.equal((await act('access', { access: 'read' })).task.ok, false)
  assert.equal(calls.length, 3)
})

test('a sleeping chat stays read-only until asked, and a stored Fast tier never causes an unexpected charge', async () => {
  const thread = { id: 'old', cwd, status: { type: 'notLoaded' }, modelProvider: 'here', model: 'local', reasoningEffort: 'low' }
  const calls = []
  const work = workspace(cwd, async (method, params) => {
    if (method === 'thread/list') return { data: [thread] }
    if (method === 'thread/turns/list') return { data: [{ id: 'one', status: 'completed', items: [] }] }
    if (method === 'model/list') {
      assert.equal(params.modelProvider, 'here')
      return { data: [{ model: 'local', serviceTiers: [{ id: 'priority' }],
        supportedReasoningEfforts: [{ reasoningEffort: 'low' }, { reasoningEffort: 'high' }] }] }
    }
    calls.push({ method, params })
    if (method === 'thread/resume') return { cwd, thread, model: 'local', reasoningEffort: 'low', serviceTier: 'priority' }
    if (method === 'turn/start') return { turn: { id: 'two' } }
  }, assert.fail)
  const web = viewer(work)
  let page = await web.call('open', { thread: 'old' })
  assert.equal(page.task.settings.serviceTier, undefined)
  assert.equal(calls.length, 0)
  const act = (kind, extra) => web.call(kind, { selection: page.selection, revision: page.task.revision,
    model: 'local', effort: 'low', serviceTier: null, ...extra })
  page = await act('start', { text: '继续' })
  assert.equal(page.task.ok, false)
  assert.equal(page.task.settings.serviceTier, 'priority')
  assert.deepEqual(calls.map(c => c.method), ['thread/resume'])
  page = await act('settings', { effort: 'high', cwd: 'elsewhere', permissions: 'all', tierChosen: true })
  assert.deepEqual(calls[1], { method: 'thread/settings/update',
    params: { threadId: 'old', model: 'local', effort: 'high', serviceTier: null } })
  const last = page.task.revision
  work.observe({ method: 'thread/settings/updated', params: { threadId: 'old',
    threadSettings: { model: 'local', effort: 'high', serviceTier: 'default' } } })
  await work.refresh()
  assert.equal(web.messages.at(-1).task.revision, last)
  work.observe({ method: 'thread/settings/updated', params: { threadId: 'old',
    threadSettings: { model: 'local', effort: 'low', serviceTier: 'priority', sandboxPolicy: 'private' } } })
  await work.refresh()
  page = web.messages.at(-1)
  assert.notEqual(page.task.revision, last)
  assert.deepEqual(page.task.settings, { model: 'local', effort: 'low', serviceTier: 'priority' })
  page = await act('settings', { revision: last })
  assert.equal(page.task.ok, false)
  assert.equal(calls.length, 2)
  page = await act('start', { text: '继续', serviceTier: 'priority' })
  assert.equal(calls[2].method, 'turn/start')
  assert.equal(calls[2].params.serviceTier, 'priority')
  page = await act('settings', { effort: 'high' })
  assert.equal(calls[3].method, 'thread/settings/update')
  assert.equal(page.task.state, 'running')
  await act('steer', { text: '补充', serviceTier: 'priority' })
  assert.deepEqual(calls[4], { method: 'turn/steer',
    params: { threadId: 'old', expectedTurnId: 'two', input: [{ type: 'text', text: '补充' }] } })
})

test('windows search and page independently across providers, without listing agents or leaking paths', async () => {
  const row = { id: 'main', cwd, preview: '工作记录', modelProvider: 'personal' }
  const hidden = [{ parentThreadId: 'main' }, { agentRole: 'explorer' }, { ephemeral: true }, { archived: true }]
  let archived = false
  const work = workspace(cwd, async (method, params) => {
    assert.equal(params.currentAccountOnly, true)
    assert.equal(params.archived, false)
    assert.equal(params.limit, params.sectionId || (params.searchTerm && method === 'thread/list') ? 100 : 40)
    if (method === 'thread/search') {
      assert.equal(params.searchTerm, '早期记录')
      return { data: [{ thread: row }] }
    }
    assert.equal(method, 'thread/list')
    if (params.searchTerm) assert.equal(params.useStateDbOnly, true) // the files of thousands of chats take seconds
    if (params.sectionId) return { data: [] }
    assert.deepEqual(params.modelProviders, [])
    if (params.cursor === 'older') return { data: [{ ...row, id: 'old', modelProvider: 'phase' }] }
    return { data: archived ? [] : [row, ...hidden.map(flag => ({ ...row, ...flag }))], nextCursor: 'older' }
  })
  const a = viewer(work), b = viewer(work)
  const first = await a.call('list')
  assert.deepEqual(first.rows.map(r => r.id), ['main'])
  assert.equal(first.rows[0].cwd, undefined)
  assert.ok(first.more)
  assert.equal((await b.call('list', { text: '早期记录' })).query, '早期记录')
  assert.equal((await a.call('more')).rows[0].id, 'old')
  assert.equal((await b.call('more')).kind, 'error')
  archived = true
  work.observe({ method: 'thread/archived', params: { threadId: 'main' } })
  await work.refresh()
  assert.equal(a.messages.at(-1).mode, 'replace')
  assert.deepEqual(a.messages.at(-1).rows, [])
  assert.equal(b.messages.length, 2)
})

test('only the selected original thread can be resumed, and a busy writer never creates a substitute', async () => {
  const row = { id: 'original', cwd, status: { type: 'notLoaded' } }
  const calls = []
  const work = workspace(cwd, async (method, params) => {
    if (method === 'thread/list') return { data: params.includedThreadIds[0] === row.id ? [row] : [] }
    if (method === 'thread/turns/list') {
      assert.equal(params.threadId, row.id)
      const turn = { id: params.cursor || 'now', status: 'completed', items: [] }
      return { data: [turn], nextCursor: params.cursor ? null : 'past' }
    }
    calls.push([method, params.threadId])
    throw Error('active writer')
  })
  const phone = viewer(work), browser = viewer(work)
  assert.equal((await phone.call('open', { thread: 'private' })).kind, 'error')
  const open = await phone.call('open', { thread: row.id })
  const other = await browser.call('open', { thread: row.id })
  const op = { selection: open.selection, revision: open.task.revision, text: '继续', cwd: 'elsewhere' }
  assert.equal((await browser.call('start', op)).kind, 'error')
  assert.equal((await phone.call('earlier', op)).history[0].id, 'past')
  assert.equal((await phone.call('earlier', op)).kind, 'error')
  assert.equal((await browser.call('earlier', { selection: other.selection })).history[0].id, 'past')
  const result = await phone.call('start', op)
  assert.equal(result.task.ok, false)
  assert.match(result.task.note, /占用.*保存.*重启 ChatGPT/)
  assert.deepEqual(calls, [['thread/resume', 'original']])
  phone.leave()
  browser.leave()
  await work.refresh()
  assert.equal(work.idle, true)
})

test('desktop turns between refreshes replace the partial answer and include intermediate turns', async () => {
  const thread = { id: 'main', cwd, status: { type: 'active' } }
  const turn = id => ({ id, status: 'completed', items: [{ type: 'agentMessage', text: id }] })
  const data = [{ id: 'a', status: 'inProgress', items: [] }]
  const work = workspace(cwd, async (method, p) => {
    if (method === 'thread/list') return { data: [thread] }
    if (method === 'thread/resume') return { thread, cwd }
    assert.equal(method, 'thread/turns/list')
    return { data: data.slice(0, p.limit), nextCursor: 'older' }
  }, assert.fail)
  const phone = viewer(work)
  await phone.call('open', { thread: thread.id })
  data.splice(0, 1, turn('c'), turn('b'), turn('a'))
  work.observe({ method: 'turn/completed', params: { threadId: thread.id } })
  await work.refresh()
  const update = phone.messages.at(-1)
  assert.deepEqual(update.history.map(t => t.items[0].text), ['a', 'b', 'c'])
  assert.ok(update.more)
})

test('losing a folder still permits declining and stopping, never starting or steering', async () => {
  const c = mock({ folder: join(cwd, randomUUID()) })
  await c.refresh()
  await c.send('steer')
  assert.equal(c.view.ok, false)
  c.observe({ method: 'item/commandExecution/requestApproval', id: 7,
    params: { threadId: 'local', turnId: 'current' } })
  await c.send('decline')
  await c.send('stop')
  assert.deepEqual(c.calls, [
    { id: 7, result: { decision: 'decline' } },
    { method: 'turn/interrupt', params: { threadId: 'local', turnId: 'current' } },
  ])
  c.turn.status = 'completed'
  await c.refresh()
  await c.send('start')
  assert.equal(c.view.ok, false)
  assert.equal(c.calls.length, 2)
})

test('long UTF-8 pages survive authenticated fragmentation, never crossing windows', async () => {
  const device = { id: randomUUID(), key: secret() }
  const viewer = randomBytes(16).toString('base64url')
  const link = channel(device, viewer)
  const payload = { kind: 'earlier', selection: 'x', history: [{ id: 'long', items: [{ role: 'user', text: '试验🙂'.repeat(30000) }] }] }
  const pages = packets(payload).map(link.encode)
  assert.ok(pages.length > 2)
  const read = reader(device.key, device.id, viewer)
  for (const piece of pages.slice(0, -1)) assert.equal(await read(piece), undefined)
  assert.deepEqual(await read(pages.at(-1)), payload)
  await assert.rejects(reader(device.key, device.id, viewer)(pages[1]))
  await assert.rejects(reader(device.key, device.id, randomBytes(16).toString('base64url'))(pages[0]))
})

test('only the desktop with this launch URL can upgrade on the loopback listener', () => {
  const host = '127.0.0.1:32123', url = '/' + secret()
  const headers = { host, upgrade: 'websocket', 'sec-websocket-version': '13',
    'sec-websocket-key': Buffer.alloc(16).toString('base64') }
  const req = { method: 'GET', url, headers }
  assert.ok(desktopRequest(req, host, url))
  for (const change of [{ method: 'POST' }, { url: '/' }, { url: url + '?' }, { url: '/' + secret() }]) {
    assert.equal(desktopRequest({ ...req, ...change }, host, url), false)
  }
  for (const change of [{ host: 'example.invalid' }, { origin: 'null' }, { origin: 'https://example.invalid' },
    { 'sec-fetch-site': 'same-origin' }, { 'sec-websocket-key': '' }, { 'sec-websocket-version': '8' }]) {
    assert.equal(desktopRequest({ ...req, headers: { ...headers, ...change } }, host, url), false)
  }
})

test('one authenticated server survives remote revocation and desktop reload, then exits', { timeout: 12000 }, async t => {
  const stop = new AbortController()
  const states = []
  let address
  t.after(() => stop.abort())
  const endpoint = await sharedServer(process.execPath, join(import.meta.dirname, 'fixtures', 'codex'), stop.signal,
    (state, url) => { states.push(state); if (url) address = url })
  assert.deepEqual(states, ['ready'])
  assert.match(address, /^ws:\/\/127\.0\.0\.1:\d+\/[\w-]{43}$/)
  assert.ok(!address.includes(endpoint.headers.Authorization.slice(7)))
  await once(new WebSocket(address, { headers: { Origin: 'https://example.invalid' } }), 'error')
  await once(new WebSocket(address + 'x'), 'error')

  async function connect(url, headers) {
    const ws = new WebSocket(url, { headers })
    t.after(() => ws.close())
    await once(ws, 'open')
    ws.send(JSON.stringify({ method: 'initialize', id: 1 }))
    const [response] = await once(ws, 'message')
    const { id, result } = JSON.parse(response.data)
    assert.equal(id, 1)
    return { pid: result.pid, close: async () => {
      const closed = once(ws, 'close')
      ws.close()
      await closed
    } }
  }
  const remote = await connect(endpoint.url, endpoint.headers)
  const desktop = await connect(address)
  assert.equal(desktop.pid, remote.pid)
  assert.deepEqual(states, ['ready', 'connected'])
  await remote.close()
  stop.abort()
  await desktop.close()
  const reloaded = await connect(address)
  assert.equal(reloaded.pid, desktop.pid)
  await reloaded.close()
  await wait(2000)
  await once(new WebSocket(address), 'error')
  assert.deepEqual(states, ['ready', 'connected'])
})

test('resume failure identifies a timeout without exposing local errors or reporting a busy writer', async () => {
  for (const [error, expected] of [['timeout', /超时/], ['secret path', /账号与工作目录/]]) {
    const client = task(cwd, async method => {
      assert.equal(method, 'thread/resume')
      throw Error(error)
    }, assert.fail, 'original')
    await client.apply({ kind: 'start', id: randomUUID(), revision: client.view.revision, ts: Date.now(), text: '继续' })
    assert.match(client.view.note, expected)
    assert.doesNotMatch(client.view.note, /占用|secret/)
    assert.equal(client.view.ok, false)
  }
})

test('disconnect while preparing a new thread never sends the actual turn', async () => {
  const link = new AbortController()
  const c = task(cwd, async method => {
    assert.equal(method, 'thread/start')
    link.abort()
    return { cwd, thread: { id: 'local', cwd }, sandbox: { type: 'readOnly' } }
  }, assert.fail)
  await c.apply({ kind: 'start', id: randomUUID(), revision: c.view.revision, ts: Date.now(), text: 'hello' }, link.signal)
  assert.equal(c.view.ok, false)
  assert.equal(c.view.source, 'waiting')
})

test('phone-initiated task takes no provider, workspace or approval overrides from the browser', async () => {
  const c = mock({ existing: false })
  await c.refresh()
  assert.equal(c.view.state, 'waiting')
  assert.equal(c.view.source, 'waiting')
  await c.send('start', c.view.revision, { modelProvider: 'someone', sandbox: 'danger-full-access' })
  assert.equal(c.view.source, 'new')
  await new Promise(resolve => setTimeout(resolve, 510))
  await c.refresh()
  await c.send('start')
  assert.deepEqual(c.calls, [
    { method: 'thread/start', params: { cwd, serviceTier: null, approvalPolicy: 'on-request', approvalsReviewer: 'user', sandbox: 'read-only' } },
    { method: 'turn/start', params: { threadId: 'local', serviceTier: null, input: [{ type: 'text', text: '补充' }] } },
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
  assert.equal(c.view.latest, null)
  assert.equal(c.view.turn, '')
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
  assert.equal(c.view.latest.items[0].text, '42\n[图片]')
  assert.equal(c.view.latest.items.filter(i => i.role === 'assistant').map(i => i.text).join('\n'), '测量值')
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
  c.thread.status.activeFlags = ['waitingOnUserInput']
  c.observe({ method: 'thread/status/changed', params: { threadId: 'local', status: c.thread.status } })
  await c.refresh()
  assert.equal(c.view.state, 'attention')
  assert.equal(c.view.latest.items.filter(i => i.role === 'assistant').map(i => i.text).join('\n'), '测量值\n42 MPa')
  await c.send('steer')
  await c.send('decline')
  assert.deepEqual(c.calls, [])
  c.turn.id = 'next'
  await c.refresh()
  assert.equal(c.view.latest.items.filter(i => i.role === 'assistant').map(i => i.text).join('\n'), '测量值')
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
  assert.equal(c.view.latest.items.filter(i => i.role === 'assistant').map(i => i.text).join('\n'), '测量值\n暂不通过')
  const turn = c.view.turn
  c.turn.items.push({ type: 'agentMessage', id: 'a', text: '暂不通过' })
  c.turn.status = 'completed'
  c.thread.status.type = 'idle'
  await c.refresh()
  await c.refresh()
  assert.equal(c.views.at(-1), 'notLoaded')
  assert.equal(c.view.latest.items.filter(i => i.role === 'assistant').map(i => i.text).join('\n'), '测量值\n暂不通过')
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

test('the project picker includes empty projects, checks the selected root again and starts only on send', async () => {
  const folder = join(cwd, 'frontend'), starts = []
  const first = { id: 'a', name: '论文', roots: [{ path: folder }] }
  const second = { id: 'b', name: '论文', roots: [] }
  const work = workspace(cwd, async (method, p) => {
    if (method === 'project/list') return p.cursor ? { data: [second] } : { data: [first], nextCursor: 'more' }
    if (method === 'thread/list') return { data: [{ id: 'existing', cwd: folder, projectId: 'b' }] }
    if (method === 'thread/start') {
      starts.push(p)
      return { cwd: p.cwd, thread: { id: 'started', cwd: p.cwd, projectId: p.projectId }, sandbox: { type: 'readOnly' } }
    }
    if (method === 'turn/start') return { turn: { id: 'turn' } }
    throw Error(method)
  }, assert.fail)
  const web = viewer(work)
  const { rows, space } = await web.call('list')
  const [a, b] = space.projects
  assert.notEqual(a.key, b.key)
  assert.equal(a.path, folder)
  assert.equal(b.path, '')
  assert.equal(rows[0].groupKey, b.key)
  assert.equal((await web.call('new', { project: folder })).kind, 'error')
  assert.equal((await web.call('new')).task.cwd, cwd)
  const open = await web.call('new', { project: a.key })
  assert.equal(open.task.cwd, folder)
  assert.equal(starts.length, 0)
  first.roots = [{ path: cwd }]
  assert.equal((await web.call('start', { selection: open.selection, revision: open.task.revision, text: 'draft' })).kind, 'error')
  assert.equal(starts.length, 0)
  const empty = await web.call('new', { project: b.key })
  assert.equal(empty.task.cwd, cwd)
  const sent = await web.call('start', { selection: empty.selection, revision: empty.task.revision, text: 'draft' })
  assert.equal(sent.task.ok, true)
  assert.equal(starts[0].projectId, 'b')
  assert.equal(starts[0].cwd, cwd)
})

test('creates only at the default or a currently visible folder, verifies the result and handles missing project APIs', async () => {
  const folder = join(cwd, 'frontend'), writes = []
  let data = [], visible = true, ready = true
  const work = workspace(cwd, async (method, params) => {
    if (method === 'project/list' && ready) return { data }
    if (method === 'thread/list') return { data: visible ? [{ id: 'old', cwd: folder }] : [] }
    if (method === 'project/create') {
      writes.push(params)
      const project = { ...params, id: 'server-id' }
      data = [project]
      return { project }
    }
    throw Error(method)
  }, assert.fail)
  const web = viewer(work)
  const { rows } = await web.call('list')
  const op = { id: randomUUID(), folder: rows[0].folder, thread: 'old', text: '' }
  assert.equal((await web.call('createProject', { ...op, folder })).kind, 'error')
  visible = false
  assert.equal((await web.call('createProject', op)).kind, 'error')
  assert.equal(writes.length, 0)
  visible = true
  const result = await web.call('createProject', op)
  assert.deepEqual(writes[0], { idempotencyKey: op.id, name: 'frontend', roots: [{ path: folder }], metadata: { phaseSource: 'remote' } })
  assert.deepEqual(result.created, { request: op.id, project: result.space.projects[0].key })
  await web.call('createProject', { text: '独立项目' })
  assert.deepEqual(writes.at(-1).roots, [])
  ready = false
  assert.equal((await web.call('list')).space.create, false)
  assert.equal((await web.call('createProject', { text: '未能回读' })).kind, 'error')
})

test('lists chats under ChatGPT\'s projects, pins on this computer, and archives or deletes only an idle chat', async () => {
  const paper = join(cwd, 'paper')
  const threads = new Map([
    ['a', { id: 'a', cwd: join(paper, 'ch1'), preview: '第一章', status: { type: 'idle' } }],
    ['b', { id: 'b', cwd: join(cwd, 'Codex', 'new-chat'), preview: '新聊天', status: { type: 'idle' } }],
    ['c', { id: 'c', cwd: paper, preview: '跑着', status: { type: 'active' } }],
    ['old', { id: 'old', cwd, preview: '很早', status: { type: 'idle' } }],
  ])
  const changes = [], moves = []
  const files = memoryFiles([{ name: '论文', roots: [paper] }, { name: '章节', roots: [join(paper, 'ch1')] }])
  const work = workspace(cwd, async (method, params) => {
    if (method === 'project/list') return { data: [] }
    if (method === 'thread/list') {
      if (params.includedThreadIds) return { data: params.includedThreadIds.map(id => threads.get(id)).filter(Boolean) }
      return { data: [...threads.values()].filter(t => params.sectionId ? t.section?.id === params.sectionId : t.id !== 'old') }
    }
    if (method === 'thread/section/move') {
      threads.get(params.threadId).section = params.sectionId && { id: params.sectionId, name: 'Pinned' }
      moves.push([params.threadId, !!params.sectionId, params.beforeThreadId])
      return {}
    }
    changes.push([method, params.threadId])
    threads.delete(params.threadId)
    return {}
  }, () => {}, files)
  const a = viewer(work)
  const first = await a.call('list')
  assert.equal(first.manage, true)
  // only exactly a project's folder counts, as in ChatGPT; a chat begun from 新聊天 has no project
  assert.deepEqual(first.rows.map(r => [r.id, r.group, r.pinned]), [['a', '章节', false], ['b', '', false], ['c', '论文', false]])
  // a pinned chat older than the first page still leads it
  const pinned = await a.call('pin', { thread: 'old' })
  assert.deepEqual(pinned.rows.map(r => [r.id, r.pinned]), [['old', true], ['a', false], ['b', false], ['c', false]])
  assert.deepEqual((await a.call('pin', { thread: 'a' })).rows.map(r => [r.id, r.order]).slice(0, 2), [['old', 1], ['a', 0]])
  assert.deepEqual((await a.call('unpin', { thread: 'a' })).rows.filter(r => r.pinned).map(r => r.id), ['old'])
  assert.deepEqual(moves, [['old', true, null], ['a', true, 'old'], ['a', false, null]])
  assert.deepEqual(files.pins(), []) // ChatGPT keeps them
  for (const kind of ['archive', 'delete']) {
    assert.equal((await a.call(kind, { thread: 'c' })).kind, 'error')
  }
  const request = randomUUID()
  const archived = await a.call('archive', { thread: 'old', id: request })
  assert.equal(archived.kind, 'catalog')
  assert.equal(archived.managed, request)
  assert.deepEqual(files.pins(), [])
  assert.deepEqual((await a.call('delete', { thread: 'b' })).rows.map(r => r.id), ['a', 'c'])
  assert.deepEqual(changes, [['thread/archive', 'old'], ['thread/delete', 'b']])
  assert.match((await a.call('pin', { thread: 'gone' })).note, /无法置顶/)
})

test('an attached conversation stays usable on refusal and is only released after Codex accepts archiving', async () => {
  const thread = { id: 'last', cwd, status: { type: 'active' } }
  const calls = []
  let archived = false
  const work = workspace(cwd, async method => {
    if (method === 'thread/list') return { data: archived ? [] : [thread] }
    if (method === 'thread/turns/list') return { data: [{ id: 'one', status: 'completed', items: [] }] }
    if (method === 'thread/resume') return { thread, cwd }
    if (method === 'project/list') return { data: [] }
    calls.push(method)
    if (method === 'thread/archive') {
      if (calls.length === 1) throw Error('refused')
      archived = true
    }
    return {}
  })
  const a = viewer(work)
  const view = await a.call('open', { thread: 'last' })
  thread.status.type = 'idle'
  assert.equal((await a.call('archive', { thread: 'last' })).kind, 'error')
  assert.deepEqual(calls, ['thread/archive'])
  assert.equal((await a.call('archive', { thread: 'last' })).selection, view.selection)
  assert.deepEqual(calls, ['thread/archive', 'thread/archive', 'thread/unsubscribe'])
  assert.deepEqual(a.messages.at(-1).rows, [])
})

test('archive and delete never act after the account changes, and stale pins never block pinning', async () => {
  const threads = new Map([['a', { id: 'a', cwd, preview: '空闲', status: { type: 'idle' } }]])
  const calls = []
  let switching = false
  const files = memoryFiles()
  const work = workspace(cwd, async (method, params) => {
    if (params.sectionId) throw Error('unknown variant') // an older Codex: the helper keeps the pins
    calls.push(method)
    if (method !== 'thread/list') return {}
    if (switching) work.observe({ method: 'account/updated' }) // while the chat is looked up
    const ids = params.includedThreadIds
    return { data: ids ? ids.map(id => threads.get(id)).filter(Boolean) : [...threads.values()] }
  }, () => {}, files)
  const a = viewer(work)
  await a.call('list')
  // fifty chats pinned once, then archived or deleted in ChatGPT: never listed, they must not block a new pin
  files.savePins(Array.from({ length: 50 }, (_, i) => 'gone' + i))
  assert.deepEqual((await a.call('pin', { thread: 'a' })).rows.map(r => [r.id, r.pinned]), [['a', true]])
  assert.deepEqual(files.pins(), ['a'])
  files.savePins(['a', 'gone'])
  await a.call('unpin', { thread: 'gone' }) // its chat is gone, the pin still comes off
  assert.deepEqual(files.pins(), ['a'])
  switching = true
  calls.length = 0
  await a.call('delete', { thread: 'a' })
  assert.deepEqual(calls, ['thread/list'])
  assert.ok(threads.has('a'))
})

test('uses the desktop order, migration ids and memberships even when the only chat is beyond page one', async () => {
  const { DatabaseSync } = await import('node:sqlite')
  const dir = mkdtempSync(join(tmpdir(), 'phase-projects-'))
  try {
    const old = randomUUID(), hidden = randomUUID(), recent = randomUUID(), moved = randomUUID()
    const db = new DatabaseSync(join(dir, '.codex-global-state.sqlite'))
    const paper = join(cwd, 'frontend')
    db.exec('create table settings (scope text, key text, value text)')
    const put = (key, value) => db.prepare('insert into settings values (?, ?, ?)').run('global', key, JSON.stringify(value))
    put('local-projects', {
      a: { name: '论文', rootPaths: [paper] }, b: { name: '空项目', rootPaths: [] },
      c: { name: '论文', rootPaths: [cwd] },
    })
    put('project-order', ['c', 'a'])
    put('pinned-project-ids', ['b'])
    put('app-server-project-id-by-legacy-project-id-by-host', {
      'local:other': { a: 'obsolete' }, ['local:' + dir]: { a: 'current', c: 'other' },
    })
    put('thread-project-assignments', {
      [old]: { projectId: 'a', projectKind: 'local' }, [hidden]: { projectId: 'a', projectKind: 'local' },
      [moved]: { projectId: 'c', projectKind: 'local' },
    })
    put('projectless-thread-ids', [recent])
    db.close()
    const files = desktopFiles({ CODEX_HOME: dir, LOCALAPPDATA: dir })
    const api = (id, name, path) => ({ id, name, roots: [{ path }] })
    const projects = [
      api('ghost', '历史目录', dir), api('obsolete', '论文', paper), api('current', '旧名称', paper),
      api('other', '论文', cwd), { ...api('new', '网页新建', dir), metadata: { phaseSource: 'remote' } },
    ]
    const calls = []
    const web = viewer(workspace(cwd, async (method, params) => {
      if (method === 'project/list') return { data: projects }
      if (method === 'thread/list') {
        assert.equal(params.currentAccountOnly, true)
        if (params.includedThreadIds) {
          calls.push(params.includedThreadIds)
          return { data: [{ id: old, cwd: paper }, { id: hidden, cwd: paper, archived: true }, { id: 'unrequested', cwd }] }
        }
        return { data: [{ id: recent, cwd: paper }, { id: moved, cwd: paper }], nextCursor: 'later' }
      }
      if (method === 'thread/start') {
        assert.equal(params.projectId, 'current')
        return { cwd: paper, thread: { id: 'new-chat', cwd: paper, projectId: params.projectId }, sandbox: { type: 'readOnly' } }
      }
      if (method === 'turn/start') return { turn: { id: 'new-turn' } }
      throw Error(method)
    }, assert.fail, files))
    const { space, rows } = await web.call('list')
    assert.deepEqual(space.projects.map(p => p.name), ['空项目', '论文', '论文', '网页新建'])
    const [pin, other, selected] = space.projects
    assert.equal(pin.pinned, true)
    assert.equal(selected.path, paper)
    assert.notEqual(selected.key, other.key)
    assert.deepEqual(calls, [[old, hidden]])
    assert.deepEqual(rows.map(r => r.id).sort(), [old, recent, moved].sort())
    assert.equal(rows.find(r => r.id === old).groupKey, selected.key)
    assert.equal(rows.find(r => r.id === recent).group, '')
    assert.equal(rows.find(r => r.id === moved).groupKey, other.key)
    const open = await web.call('new', { project: selected.key })
    assert.equal(open.task.cwd, paper)
    const sent = await web.call('start', { selection: open.selection, revision: open.task.revision, text: 'test' })
    assert.equal(sent.task.ok, true)
    projects.find(p => p.id === 'current').roots = [{ path: dir }]
    const changed = (await web.call('list')).space.projects.find(p => p.path === paper)
    assert.notEqual(changed.key, selected.key)
    for (const project of [changed, selected, pin]) assert.equal((await web.call('new', { project: project.key })).kind, 'error')
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('fills older projects fairly without exceeding the indexed lookup limit or advancing the page', async () => {
  const ids = Array.from({ length: 120 }, () => randomUUID())
  const data = {
    projects: [{ localId: 'a', name: '甲', roots: [cwd] }, { localId: 'b', name: '乙', roots: [join(cwd, 'frontend')] }],
    assignments: new Map(ids.map((id, i) => [id, i === ids.length - 1 ? 'b' : 'a'])),
  }
  const web = viewer(workspace(cwd, async (method, params) => {
    if (method === 'project/list') return { data: [] }
    if (params.includedThreadIds) {
      assert.equal(params.includedThreadIds.length, 100)
      return { data: [{ id: ids.at(-1), cwd }] }
    }
    return params.cursor === 'two' ? { data: [{ id: ids[115], cwd }] } : { data: [], nextCursor: 'two' }
  }, assert.fail, { ...memoryFiles(), projects: async () => data }))
  assert.equal((await web.call('list')).rows[0].group, '乙')
  assert.equal((await web.call('more')).rows[0].group, '甲')
})

test('reads ChatGPT\'s project list read-only in its order, and keeps pins in the helper\'s folder', async () => {
  const { DatabaseSync } = await import('node:sqlite')
  const dir = mkdtempSync(join(tmpdir(), 'phase-pins-'))
  try {
    const db = new DatabaseSync(join(dir, '.codex-global-state.sqlite'))
    db.exec('create table settings (scope text, key text, value text)')
    const put = db.prepare('insert into settings values (?, ?, ?)')
    put.run('global', 'local-projects', JSON.stringify({
      w: { name: '周报', rootPaths: [join(dir, 'w')] }, p: { name: ' 论文 ', rootPaths: [join(dir, 'p'), 'relative'] }, z: { rootPaths: [] },
    }))
    put.run('global', 'project-order', JSON.stringify(['p', 'gone']))
    db.close()
    const files = desktopFiles({ CODEX_HOME: dir, LOCALAPPDATA: dir })
    const { projects } = await files.projects()
    // The saved order does not know 周报 yet: a new project comes first.
    assert.deepEqual(projects.map(p => [p.name, p.roots]), [['周报', [join(dir, 'w')]], ['论文', [join(dir, 'p')]]])
    files.savePins(['a', 'a', '../x', 'b'])
    assert.deepEqual(desktopFiles({ CODEX_HOME: dir, LOCALAPPDATA: dir }).pins(), ['a', 'b'])
    rmSync(join(dir, '.codex-global-state.sqlite'))
    assert.deepEqual((await files.projects()).projects, projects) // unreadable now: the last list read
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('a very long turn keeps the question, the additions and the conclusion, and says how much it left out', async () => {
  const c = mock()
  const say = text => ({ type: 'userMessage', content: [{ type: 'text', text }] })
  const run = i => ({ type: 'commandExecution', id: 'c' + i, status: 'completed', command: 'git status' })
  c.turn.status = 'completed'
  c.turn.items = [say('算强度'), ...Array.from({ length: 140 }, (_, i) => run(i)), say('用新数据'),
    ...Array.from({ length: 150 }, (_, i) => run(150 + i)), { type: 'agentMessage', text: '结论：42 MPa' }]
  await c.refresh()
  let items = c.view.latest.items
  assert.ok(items.length <= 256)
  assert.deepEqual(items.filter(i => i.role === 'user').map(i => i.text), ['算强度', '用新数据'])
  assert.equal(items.at(-1).text, '结论：42 MPa')
  assert.equal(items.filter(i => i.activity === 'command').length + items[1].omitted, 290)
  // Another operation must not shift everything already on the phone.
  c.turn.items.splice(-1, 0, run(300))
  c.turn.items.push({ type: 'agentMessage', text: '补充' })
  await c.refresh()
  assert.equal(c.view.latest.items[1].omitted, items[1].omitted)

  const csv = i => ({ type: 'fileChange', status: 'completed',
    changes: [{ path: join(cwd, i + '.csv'), kind: { type: 'add' }, diff: '1,2\n'.repeat(3900) }] })
  c.turn.items = [say('导出'), ...[1, 2, 3, 4, 5].map(csv), { type: 'agentMessage', text: '已导出五份' }]
  await c.refresh()
  items = c.view.latest.items
  assert.equal(items.at(-1).text, '已导出五份')
  assert.ok(items.reduce((n, i) => n + i.text.length, 0) < 66000)
  c.turn.items = [say('长'.repeat(70000)), { type: 'agentMessage', text: '答'.repeat(70000) }]
  await c.refresh()
  assert.deepEqual(c.view.latest.items.map(i => i.role), ['user', 'assistant'])
  assert.match(c.view.latest.items[1].text, /^答+\n…内容过长/)
  // Cut by size, not by number: the conclusion stays although short steps follow it.
  c.turn.items = [say('导出'), ...[1, 2, 3, 4, 5].map(csv), { type: 'agentMessage', text: '结论：42 MPa' }, ...Array.from({ length: 6 }, (_, i) => run(i)),
    { type: 'agentMessage', text: '已清理' }]
  await c.refresh()
  assert.ok(c.view.latest.items.some(i => i.text === '结论：42 MPa'))
  c.turn.items = [say('开头'), ...Array.from({ length: 300 }, (_, i) => i % 7 ? run(i) : say('补充' + i))]
  await c.refresh()
  items = c.view.latest.items
  assert.equal(items[0].text, '开头')
  assert.equal(items.filter(i => i.role === 'user').at(-1).text, '补充294')
  assert.equal(items.length - 1 + items.find(i => i.omitted).omitted, 301)
})

test('a failed turn says why in the helper\'s own words, also in the history', async () => {
  const c = mock()
  c.turn.status = 'failed'
  const why = async codexErrorInfo => {
    c.turn.error = { message: 'secret sk-1 C:\\Users\\someone https://upstream.invalid', codexErrorInfo }
    await c.refresh()
    const [turn] = (await c.history()).history
    assert.doesNotMatch(JSON.stringify([c.view, turn]), /secret|someone|upstream/)
    return turn.error
  }
  assert.match(await why('usageLimitExceeded'), /额度/)
  assert.match(await why('projectSpendLimitExceeded'), /额度/)
  assert.match(await why({ responseTooManyFailedAttempts: { httpStatusCode: 429 } }), /频繁/)
  assert.match(await why({ httpConnectionFailed: { httpStatusCode: 401 } }), /凭证/)
  assert.match(await why('contextWindowExceeded'), /太长/)
  assert.match(await why('modelNotFound'), /换一个模型/)
  assert.match(await why({ httpConnectionFailed: { httpStatusCode: 502 } }), /暂时出错/)
  for (const unknown of ['other', null, undefined, 'somethingNew', { somethingNew: null }]) assert.match(await why(unknown), /没有完成/)
  c.turn.status = 'completed'
  assert.equal(await why('other'), undefined)
})

test('a turn that cannot reach the model says so until the next sign of life', async () => {
  const c = mock()
  await c.refresh()
  const info = { threadId: 'local', turnId: 'current' }
  const retry = message => c.observe({ method: 'error', params: { ...info, willRetry: true, error: { message, additionalDetails: 'http://private' } } })
  const revision = c.view.revision
  retry('Reconnecting... waiting for network')
  assert.equal(c.view.retrying, 'network')
  retry('Reconnecting... 1/5')
  assert.equal(c.view.retrying, 'service')
  assert.equal(c.view.state, 'running')
  assert.equal(c.view.revision, revision)
  c.observe({ method: 'item/agentMessage/delta', params: { ...info, itemId: 'a', delta: '好' } })
  assert.equal(c.view.retrying, undefined)
  retry('Reconnecting... 1/5')
  c.turn.status = 'failed'
  await c.refresh()
  assert.equal(c.view.retrying, undefined)
})

test('a plan, a review, a compaction and subagents are never an empty turn', async () => {
  const c = mock()
  c.turn.status = 'completed'
  const reply = '<send_user_message_question_reply>' + JSON.stringify([{ questionItemId: 'x', question: '用哪个？', answer: '甲' }]) +
    '</send_user_message_question_reply>'
  c.turn.items = [{ type: 'userMessage', content: [{ type: 'text', text: reply }] }, { type: 'plan', text: '# 计划' },
    { type: 'contextCompaction' }, { type: 'enteredReviewMode', review: 'private' }, { type: 'exitedReviewMode', review: 'private' },
    { type: 'subAgentActivity', kind: 'started', agentThreadId: 'child', agentPath: '/private' },
    { type: 'collabAgentToolCall', tool: 'wait', status: 'completed', receiverThreadIds: [], prompt: 'private' }, { type: 'hookPrompt' }]
  await c.refresh()
  assert.deepEqual(c.view.latest.items.map(i => [i.role, i.text]), [['user', '用哪个？\n甲'], ['assistant', '# 计划'],
    ['step', '压缩上下文'], ['step', '开始审查'], ['step', '启动子任务'], ['step', '等待子任务']])
})

test('one failed read keeps the conversation and the list, three in a row or an archived chat end it', async () => {
  const thread = { id: 'main', cwd, status: { type: 'active' } }
  const turn = { id: 'a', status: 'inProgress', items: [] }
  let failing = ''
  const work = workspace(cwd, async (method, p) => {
    if (method === failing || (failing === 'list' && method === 'thread/list' && !p.includedThreadIds)) throw Error('busy')
    if (method === 'thread/list') return { data: [thread] }
    if (method === 'thread/resume') return { thread, cwd }
    if (method === 'thread/turns/list') return { data: [turn] }
    return {}
  }, assert.fail)
  const phone = viewer(work)
  await phone.call('list')
  await phone.call('open', { thread: thread.id })
  const count = phone.messages.length
  failing = 'thread/turns/list'
  await work.refresh()
  await work.refresh()
  assert.equal(phone.messages.length, count)
  failing = ''
  turn.items.push({ type: 'agentMessage', text: '还在' })
  await work.refresh()
  assert.equal(phone.messages.at(-1).task.latest.items[0].text, '还在')

  failing = 'list'
  work.observe({ method: 'thread/name/updated', params: { threadId: 'other' } })
  await work.refresh()
  failing = 'thread/turns/list'
  work.observe({ method: 'item/completed', params: { threadId: thread.id, turnId: 'a', item: { id: 'x' } } })
  for (let i = 0; i < 3; i++) await work.refresh()
  assert.equal(phone.messages.at(-1).kind, 'unavailable')
  assert.match(phone.messages.at(-1).note, /无法读取/)

  failing = ''
  await phone.call('open', { thread: thread.id })
  work.observe({ method: 'thread/archived', params: { threadId: thread.id } })
  await work.refresh()
  assert.equal(phone.messages.find(m => m.note?.includes('归档')).kind, 'unavailable')
})

test('a chat created here stays open while Codex has not listed it yet', async () => {
  const thread = { id: 'new', cwd, status: { type: 'active' } }
  const listed = []
  const c = task(cwd, async method => {
    if (method === 'thread/list') return { data: listed }
    if (method === 'thread/start') return { thread, cwd, sandbox: { type: 'readOnly' } }
    if (method === 'turn/start') return { turn: { id: 'one' } }
    if (method === 'thread/turns/list') return { data: [{ id: 'one', status: 'completed', items: [] }] }
  }, assert.fail)
  await c.apply({ id: randomUUID(), kind: 'start', ts: Date.now(), text: '开始', revision: c.view.revision })
  assert.equal(c.view.ok, true)
  await wait(520)
  await c.refresh()
  assert.equal(c.view.state, 'running')
  listed.push(thread)
  await c.refresh()
  assert.equal(c.view.state, 'done')
  listed.length = 0
  c.observe({ method: 'turn/completed', params: { threadId: 'new', turn: {} } })
  await assert.rejects(c.refresh())
})

test('a chat held by another Codex is marked before anything is sent, and only while it is not loaded here', async () => {
  const thread = { id: 'main', cwd, status: { type: 'notLoaded' } }
  let busy = true
  const held = id => { assert.equal(id, 'main'); return busy }
  const c = task(cwd, async method => method === 'thread/list' ? { data: [thread] }
    : { data: [{ id: 'one', status: 'completed', items: [] }] }, assert.fail, 'main', undefined, false, false, held)
  await c.refresh()
  assert.equal(c.view.occupied, true)
  const { revision } = c.view
  busy = false
  await c.refresh()
  assert.equal(c.view.occupied, undefined)
  assert.equal(c.view.revision, revision)
  busy = true
  thread.status.type = 'idle'
  await c.refresh()
  assert.equal(c.view.occupied, undefined)
})

test('a subagent\'s approval is answered from the chat that started it, even when this client came late', async () => {
  for (const late of [false, true]) {
    const thread = { id: 'main', cwd, status: { type: 'active', activeFlags: [] } }
    const child = { id: 'child', cwd, parentThreadId: 'main', status: { type: 'active', activeFlags: ['waitingOnApproval'] } }
    const spawned = { type: 'collabAgentToolCall', tool: 'spawnAgent', status: 'completed', receiverThreadIds: ['child'] }
    const turn = { id: 'one', status: 'inProgress', items: late ? [spawned] : [] }
    const request = { method: 'item/commandExecution/requestApproval', id: 0, params: { threadId: 'child', turnId: 'inner', itemId: 'x',
      kind: 'command', environmentId: 'local', cwd, command: 'echo 1 > a.txt', reason: '写入' } }
    const calls = [], replies = []
    let begun = late
    const c = task(cwd, async (method, p) => {
      if (method === 'thread/list') return { data: p.ancestorThreadId ? begun ? [child] : [] : [thread] }
      if (method === 'thread/turns/list') return { data: [turn] }
      calls.push([method, p.threadId])
      if (method === 'thread/resume' && p.threadId === 'child') c.observe(request)
      return { thread, cwd }
    }, reply => {
      replies.push(reply)
      child.status.activeFlags = []
    }, 'main')
    await c.refresh()
    c.observe({ ...request, params: { ...request.params, threadId: 'stranger' } })
    assert.equal(c.view.state, late ? 'command' : 'running')
    if (!late) {
      begun = true
      c.observe({ method: 'item/completed', params: { threadId: 'main', turnId: 'one', item: spawned } })
      c.observe(request)
      await c.refresh()
    }
    assert.deepEqual(calls, late ? [['thread/resume', 'main'], ['thread/resume', 'child']] : [['thread/resume', 'main']])
    assert.equal(c.view.state, 'command')
    assert.equal(c.view.approval.child, true)
    assert.equal(c.view.approval.canAccept, true)
    // The parent can finish first. What its subagent asks still needs an answer.
    turn.status = 'completed'
    thread.status.type = 'idle'
    c.observe({ method: 'turn/completed', params: { threadId: 'main', turn } })
    await c.refresh()
    assert.equal(c.view.state, 'command')
    await c.apply({ id: randomUUID(), kind: 'accept', ts: Date.now(), revision: c.view.revision, approval: c.view.approval.id })
    assert.deepEqual(replies, [{ id: 0, result: { decision: 'accept' } }])
    await c.refresh()
    assert.equal(c.view.state, 'done')
    await c.release()
    assert.deepEqual(calls.slice(-2), [['thread/unsubscribe', 'child'], ['thread/unsubscribe', 'main']])
  }
})

test('a folder recorded in another spelling can be continued, a linked one cannot', { skip: process.platform !== 'win32' }, async t => {
  const dir = realpathSync.native(mkdtempSync(join(tmpdir(), 'phase-folder-')))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  mkdirSync(join(dir, 'Work'))
  symlinkSync(join(dir, 'Work'), join(dir, 'link'), 'junction')
  const spellings = [join(dir, 'Work'), join(dir, 'work').replace(/^./, d => d.toLowerCase()), '\\\\?\\' + join(dir, 'Work')]
  for (const folder of [...spellings, join(dir, 'link')]) {
    const c = mock({ folder })
    c.turn.status = 'completed'
    c.thread.status.type = 'notLoaded'
    await c.refresh()
    await c.send('start')
    assert.equal(c.view.ok, folder !== join(dir, 'link'), folder)
  }
})

test('a quiet connection can be checked without a conversation, and without reading the computer', async () => {
  const work = workspace(cwd, assert.fail, assert.fail)
  const phone = viewer(work)
  assert.deepEqual((await phone.call('ping', { selection: 'ping' })).kind, 'error')
})

test('finds a waiting subagent after its parent has finished, survives one failed look and one failed join, and never adopts other chats', async () => {
  const thread = { id: 'main', cwd, status: { type: 'idle' } }
  const child = { id: 'child', cwd, parentThreadId: 'main', status: { type: 'active', activeFlags: ['waitingOnApproval'] } }
  let failures = 1, refusals = 1, older = false
  const open = () => {
    const c = task(cwd, async (method, p) => {
      if (method === 'thread/list' && p.ancestorThreadId) {
        if (failures-- > 0) throw Error('busy')
        return { data: older ? [{ ...child, id: 'other', parentThreadId: null }] : [child] }
      }
      if (method === 'thread/list') return { data: [thread] }
      if (method === 'thread/turns/list') return { data: [{ id: 'one', status: 'completed', items: [] }] }
      if (method === 'thread/resume' && p.threadId === 'child' && refusals-- > 0) throw Error('busy')
      if (method === 'thread/resume' && p.threadId === 'child') c.observe({ method: 'item/commandExecution/requestApproval', id: 0,
        params: { threadId: 'child', turnId: 'inner', itemId: 'x', kind: 'command', environmentId: 'local', cwd, command: 'dir' } })
      return { thread, cwd, model: 'm' }
    }, () => {}, 'main')
    c.view.settings = { model: 'm', effort: '', serviceTier: null } // an idle chat is joined once its models are known
    return c
  }
  const c = open()
  await c.refresh()
  assert.equal(c.view.state, 'done')
  await c.refresh()
  assert.equal(c.view.state, 'done')
  await c.refresh()
  assert.equal(c.view.state, 'command')
  older = true
  const other = open()
  await other.refresh()
  other.observe({ method: 'item/commandExecution/requestApproval', id: 1, params: { threadId: 'other', turnId: 'x', itemId: 'y' } })
  assert.equal(other.view.state, 'done')
})

test('after one of two requests is answered the other still shows, although Codex sends nothing about it', async () => {
  const c = mock()
  await c.refresh()
  c.thread.status.activeFlags = ['waitingOnApproval']
  c.observe({ method: 'thread/status/changed', params: { threadId: 'local', status: c.thread.status } })
  c.observe({ method: 'item/commandExecution/requestApproval', id: 1, params: { threadId: 'local', turnId: 'current', itemId: 'x',
    kind: 'command', environmentId: 'local', cwd, command: 'dir' } })
  await c.send('accept')
  assert.equal(c.view.state, 'running')
  await c.refresh()
  assert.equal(c.view.state, 'attention')
  c.thread.status.activeFlags = []
  await c.refresh()
  assert.equal(c.view.state, 'running')
})

test('a new chat stays open when Codex lists its folder in another spelling', { skip: process.platform !== 'win32' }, async () => {
  const thread = { id: 'new', cwd, status: { type: 'idle' } }
  const low = cwd[0].toLowerCase() + cwd.slice(1)
  const c = task(low, async method => method === 'thread/list' ? { data: [thread] } : method === 'thread/start' ? { thread, cwd, sandbox: { type: 'readOnly' } }
    : method === 'turn/start' ? { turn: { id: 'one' } } : { data: [{ id: 'one', status: 'completed', items: [] }] }, assert.fail)
  await c.apply({ id: randomUUID(), kind: 'start', ts: Date.now(), text: '开始', revision: c.view.revision })
  await wait(520)
  await c.refresh()
  assert.equal(c.view.state, 'done')
})

test('an idle chat that can no longer be read is reported as well', async () => {
  const thread = { id: 'main', cwd, status: { type: 'notLoaded' } }
  let broken = false
  const work = workspace(cwd, async method => {
    if (method === 'thread/list') return { data: [thread] }
    if (method === 'thread/turns/list' && broken) throw Error('unreadable')
    return { data: [{ id: 'one', status: 'completed', items: [] }] }
  }, assert.fail)
  const phone = viewer(work)
  await phone.call('open', { thread: 'main' })
  broken = true
  work.observe({ method: 'turn/completed', params: { threadId: 'main', turn: {} } })
  for (let i = 0; i < 3; i++) await work.refresh()
  assert.equal(phone.messages.at(-1).kind, 'unavailable')
})

test('follows the order ChatGPT saved for projects and pins, and places a chat by its exact folder', async () => {
  const { DatabaseSync } = await import('node:sqlite')
  const dir = mkdtempSync(join(tmpdir(), 'phase-order-'))
  try {
    const [one, two, late, moved] = Array.from({ length: 4 }, () => randomUUID())
    const db = new DatabaseSync(join(dir, '.codex-global-state.sqlite'))
    db.exec('create table settings (scope text, key text, value text)')
    const put = (key, value, scope = 'global') => db.prepare('insert into settings values (?, ?, ?)').run(scope, key, JSON.stringify(value))
    put('local-projects', Object.fromEntries(['a', 'b', 'c', 'd', 'pin'].map(id => [id, { name: id, rootPaths: [join(cwd, id)] }])))
    put('project-order', ['c', 'a'])
    put('pinned-project-ids', ['pin'])
    put('thread-project-assignments', { [moved]: { projectId: 'removed', projectKind: 'local' } })
    put('unified-sidebar-project-order-v1', ['codex:project:d', 'chatgpt:project:x', 'codex:project:b'], 'atom')
    put('unified-sidebar-pinned-order-v1', ['codex:thread:local:' + two, 'codex:project:pin', 'codex:thread:local:gone', 'codex:thread:local:' + one], 'atom')
    db.close()
    const PIN = '01984de2-8f74-7c91-a3b2-5c5e937cf318', section = { id: PIN, name: 'Pinned' }
    const pins = [{ id: one, cwd, section, recencyAt: 1 }, { id: two, cwd, section, recencyAt: 9 }, { id: late, cwd, section, recencyAt: 5 }]
    const web = viewer(workspace(cwd, async (method, params) => {
      if (method === 'project/list') return { data: [] }
      if (params.sectionId) return { data: pins }
      if (params.includedThreadIds) return { data: [] }
      if (params.cursor) return { data: [pins[2]] }
      return { data: [{ id: moved, cwd: join(cwd, 'a'), updatedAt: 90, recencyAt: 10 }, { id: 'below', cwd: join(cwd, 'a', 'sub') }], nextCursor: 'two' }
    }, assert.fail, desktopFiles({ CODEX_HOME: dir, LOCALAPPDATA: dir })))
    const { rows, space } = await web.call('list')
    assert.deepEqual(space.projects.map(p => p.name), ['pin', 'c', 'a', 'd', 'b'])
    // Saved: two, the project, one. Chats among themselves follow the section, and what is not placed comes last.
    const order = Object.fromEntries([...rows.filter(r => r.pinned).map(r => [r.id, r.order]), ['pin', space.projects[0].order]])
    assert.deepEqual(Object.keys(order).sort((x, y) => order[x] - order[y]), [one, 'pin', two, late])
    assert.deepEqual(rows.filter(r => !r.pinned).map(r => [r.id, r.group, r.updated]), [[moved, 'a', 10], ['below', '', 0]])
    assert.deepEqual(rows.filter(r => r.older).map(r => r.id).sort(), [one, two, late].sort())
    // A later page keeps the same order, for the project and for a pinned chat that sits on it.
    const second = await web.call('more')
    assert.deepEqual([second.space.projects[0].order, second.rows.map(r => [r.id, r.order])], [space.projects[0].order, [[late, order[late]]]])
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('finds a renamed chat by its title, and fetches the old chats of one project without moving the page', async () => {
  const project = { localId: 'a', name: '论文', roots: [join(cwd, 'frontend')], serverId: 'server' }
  const chat = (id, extra) => ({ id, cwd: project.roots[0], ...extra })
  const asked = []
  const web = viewer(workspace(cwd, async (method, params) => {
    if (method === 'project/list') return { data: [{ id: 'server', name: '论文', roots: [{ path: project.roots[0] }] }] }
    if (method === 'thread/search') return { data: [{ thread: chat('text') }, { thread: chat('both') }] }
    if (params.searchTerm) return { data: [chat('both'), chat('title')] }
    if (params.sectionId) return { data: [] }
    if (params.projectId) throw Error('unknown filter')
    if (params.cwd) {
      asked.push(params.cwd)
      return { data: [chat('old'), chat('listed'), chat('private', { parentThreadId: 'x' }), { id: 'elsewhere', cwd }] }
    }
    return params.cursor ? { data: [chat('third')] } : { data: [chat('listed')], nextCursor: 'two' }
  }, assert.fail, memoryFiles([project])))
  assert.deepEqual((await web.call('list', { text: '论' })).rows.map(r => r.id), ['both', 'title', 'text'])
  const { space } = await web.call('list')
  const page = await web.call('more', { project: space.projects[0].key })
  assert.deepEqual([page.mode, page.more, page.rows.map(r => [r.id, r.older])], ['append', true, [['old', true]]])
  assert.deepEqual(asked, [project.roots])
  assert.deepEqual((await web.call('more')).rows.map(r => r.id), ['third'])
  assert.equal((await web.call('more', { project: 'gone' })).kind, 'error')
})

test('has one record of a pin, says when ChatGPT refuses one, and never pins after the account changed', async () => {
  const PIN = '01984de2-8f74-7c91-a3b2-5c5e937cf318', section = { id: PIN, name: 'Pinned' }
  const chats = new Map(['a', 'b'].map(id => [id, { id, cwd, status: { type: 'idle' } }]))
  let move = () => ({}), reading = () => {}
  const moves = [], files = memoryFiles()
  const work = workspace(cwd, async (method, params) => {
    if (method === 'project/list') return { data: [] }
    if (method === 'thread/section/move') {
      moves.push([params.threadId, params.beforeThreadId])
      return move(params)
    }
    if (params.sectionId) reading()
    return { data: [...chats.values()].filter(t => params.sectionId ? t.section : !params.includedThreadIds || params.includedThreadIds.includes(t.id)) }
  }, assert.fail, files)
  const a = viewer(work)
  const pinned = m => m.rows.filter(r => r.pinned).map(r => r.id)
  chats.get('a').section = section
  files.savePins(['a'])
  assert.deepEqual(pinned(await a.call('list')), ['a'])
  assert.deepEqual(files.pins(), [])
  chats.get('a').section = null // taken off in ChatGPT
  assert.deepEqual(pinned(await a.call('list')), [])

  move = () => { throw Error('refused') }
  assert.match((await a.call('pin', { thread: 'b' })).note, /无法置顶/)
  assert.deepEqual(files.pins(), [])
  chats.get('a').section = section
  moves.length = 0
  move = p => { if (p.beforeThreadId) throw Error('not in section'); return {} } // it left the section a moment ago
  assert.equal((await a.call('pin', { thread: 'b' })).kind, 'catalog')
  assert.deepEqual(moves, [['b', 'a'], ['b', null]])

  moves.length = 0
  reading = () => work.observe({ method: 'account/updated' })
  await a.call('pin', { thread: 'b' })
  assert.deepEqual(moves, [])
  assert.deepEqual(files.pins(), [])
})

test('sorts pins by time when ChatGPT does, breaks ties between projects by age, and reads a large project whole', async () => {
  const PIN = '01984de2-8f74-7c91-a3b2-5c5e937cf318', section = { id: PIN }
  const ids = Array.from({ length: 260 }, (_, i) => '01a2a114-0000-7000-8000-' + String(i).padStart(12, '0'))
  const root = join(cwd, 'frontend')
  const data = { projects: [{ localId: 'young', name: '新', roots: [root], createdAt: 9 }, { localId: 'old', name: '旧', roots: [root], createdAt: 3 },
    { localId: 'pin', name: '钉', roots: [], pinned: true }], assignments: new Map(ids.map(id => [id, 'young'])),
  pinned: { recent: true, order: ['codex:project:pin', 'codex:thread:local:late', 'codex:thread:local:new'] } }
  const web = viewer(workspace(cwd, async (method, params) => {
    if (method === 'project/list') return { data: [] }
    if (params.sectionId) return { data: [{ id: 'late', cwd, section, recencyAt: 1 }, { id: 'new', cwd, section, recencyAt: 8 }] }
    if (params.includedThreadIds) return { data: params.includedThreadIds.map(id => ({ id, cwd })) }
    if (params.cwd) return params.cursor ? { data: [{ id: 'second', cwd: root }] } : { data: [{ id: 'first', cwd: root }], nextCursor: 'more' }
    return { data: [{ id: 'cli', cwd: root }], nextCursor: 'two' }
  }, assert.fail, { ...memoryFiles(), projects: async () => data }))
  const { rows, space } = await web.call('list')
  assert.equal(rows.find(r => r.id === 'cli').group, '旧')
  const order = { late: rows.find(r => r.id === 'late').order, new: rows.find(r => r.id === 'new').order, pin: space.projects.find(p => p.name === '钉').order }
  assert.deepEqual(order, { new: 0, late: 1, pin: 2 })
  const key = name => space.projects.find(p => p.name === name).key
  const listed = rows.filter(r => r.group === '新').length
  assert.equal((await web.call('more', { project: key('新') })).rows.length + listed, 260)
  assert.deepEqual((await web.call('more', { project: key('旧') })).rows.map(r => r.id), ['first', 'second'])
})

test('a question is passed on and answered in full or skipped, and other requests can only be refused', async () => {
  const c = mock()
  await c.refresh()
  const base = { threadId: 'local', turnId: 'current', itemId: 'q' }
  const request = (method, params, id = 0) => c.observe({ method, id, params: { ...base, ...params } })
  const questions = [{ id: 'db', header: '数据库', question: '用哪个？', isSecret: false, options: [{ label: '甲', description: '现有的' }, { label: '乙' }] },
    { id: 'more', header: '', question: '还有吗？', options: null }]
  request('item/tool/requestUserInput', { questions })
  assert.equal(c.view.state, 'attention') // a state every page knows
  assert.deepEqual(c.view.question.items.map(q => [q.id, q.text, q.options.map(o => o.label)]), [['db', '用哪个？', ['甲', '乙']], ['more', '还有吗？', []]])
  const reply = (kind, answers) => c.send(kind, c.view.revision, { approval: c.view.question?.id, answers })
  for (const bad of [undefined, {}, { db: '甲' }, { db: '甲', more: ' ' }, { db: '甲', more: ['x'] }, { db: '长'.repeat(1500), more: '长'.repeat(1500) }]) {
    await reply('answer', bad)
    assert.equal(c.view.ok, false)
  }
  assert.deepEqual(c.calls, [])
  await reply('answer', { db: ' 都不要 ', more: '没有了', other: '不该传' })
  assert.deepEqual(c.calls.pop(), { id: 0, result: { answers: { db: { answers: ['都不要'] }, more: { answers: ['没有了'] } } } })
  assert.equal(c.view.question, undefined)

  request('item/tool/requestUserInput', { questions: [{ ...questions[0], isSecret: true }] }, 1)
  assert.equal(c.view.question.items.length, 0)
  await reply('answer', { db: '密码' })
  assert.deepEqual(c.calls, [])
  await reply('decline')
  assert.deepEqual(c.calls.pop(), { id: 1, result: { answers: {} } })

  request('item/permissions/requestApproval', { reason: '要联网', permissions: { network: { enabled: true }, fileSystem: { write: ['C:\\Users\\someone'] } } }, 2)
  assert.match(c.view.question.text, /要联网\n访问网络\n写入工作区以外的文件/)
  assert.doesNotMatch(JSON.stringify(c.view), /someone/)
  await reply('accept')
  assert.deepEqual(c.calls, [])
  await reply('decline')
  assert.deepEqual(c.calls.pop(), { id: 2, result: { permissions: {}, scope: 'turn' } })

  request('mcpServer/elicitation/request', { serverName: 'ask', message: '请确认' }, 3)
  await reply('decline')
  assert.deepEqual(c.calls.pop(), { id: 3, result: { action: 'decline' } })
  request('item/tool/requestUserInput', { questions }, 4)
  c.observe({ method: 'serverRequest/resolved', params: { threadId: 'local', requestId: 4 } }) // answered on the computer
  assert.equal(c.view.question, undefined)
})

test('a page that puts a turn together from its changes always ends up with the same turn', () => {
  let seed = 7
  const random = n => (seed = seed * 48271 % 2147483647) % n
  const word = () => ['甲', '结论🙂', '\n', 'abc '][random(4)]
  let turn = { id: 'one', at: 1, items: [{ role: 'user', text: '问' }] }, shown = structuredClone(turn), grown = 0
  for (let i = 0; i < 4000; i++) {
    const next = structuredClone(turn), { items } = next, last = items.at(-1)
    const kind = random(12)
    if (kind < 6) last.text += word()
    else if (kind < 8) items.push({ role: random(2) ? 'assistant' : 'step', text: word(), ...(random(2) && { status: 'inProgress' }) })
    else if (kind === 8) items[random(items.length)].status = 'completed'
    else if (kind === 9 && items.length > 3) items.splice(1 + random(items.length - 2), 1 + random(2))
    else if (kind === 10) next.files = [{ id: 'f' + random(3), name: 'a' }]
    else if (items.length > 40) items.splice(1, 32, { role: 'step', text: '已省略', omitted: 32 })
    const patch = JSON.parse(JSON.stringify(difference(turn, next)))
    if (patch.grown) grown++
    shown = assemble(shown, patch)
    assert.deepEqual(shown, next)
    turn = next
  }
  assert.ok(grown > 1000)
  assert.equal(difference(turn, { ...turn, id: 'two' }), undefined)
  assert.equal(assemble({ ...turn, id: 'two' }, difference(turn, turn)), undefined)
  // A page that missed a step must notice instead of showing a wrong text.
  const a = { id: 'x', items: [{ role: 'assistant', text: '一' }] }, b = { id: 'x', items: [{ role: 'assistant', text: '一二' }] }, c = { id: 'x', items: [{ role: 'assistant', text: '一二三' }] }
  assert.equal(assemble(a, difference(b, c)), undefined)
})

test('a confirmed steer is visible on the next poll without a Codex notification', async () => {
  const c = mock()
  await c.refresh()
  await c.send('steer')
  assert.ok(c.view.ok)
  const addition = { type: 'userMessage', content: [{ type: 'text', text: '补充' }] }
  c.turns[0] = { ...c.turn, items: [...c.turn.items, addition] }
  await c.refresh(true)
  assert.ok(c.view.latest.items.some(i => i.role === 'user' && i.text === '补充'))
  await c.refresh(true)
  assert.deepEqual(c.views, ['full', 'full'])
})

test('a streaming answer costs its new words, an older page still gets whole turns, and Codex is not read for every word', async () => {
  const thread = { id: 'main', cwd, status: { type: 'active' } }
  const turn = { id: 'one', status: 'inProgress', items: [{ type: 'userMessage', content: [{ type: 'text', text: '问' }] },
    ...Array.from({ length: 100 }, (_, i) => ({ type: 'commandExecution', id: 'c' + i, status: 'completed', command: 'git status' }))] }
  let reads = 0
  const work = workspace(cwd, async (method, p) => {
    if (method === 'thread/list') return { data: [thread] }
    if (method === 'thread/resume') return { thread, cwd }
    if (method === 'thread/turns/list') { reads++; return { data: [structuredClone(turn)] } }
    return {}
  }, assert.fail)
  const page = viewer(work), old = viewer(work)
  let shown = (await page.call('open', { thread: 'main', patches: true })).task.latest
  await old.call('open', { thread: 'main' })
  reads = 0
  const size = list => JSON.stringify(list).length
  const from = [page.messages.length, old.messages.length]
  for (let i = 0; i < 20; i++) {
    work.observe({ method: 'item/agentMessage/delta', params: { threadId: 'main', turnId: 'one', itemId: 'a', delta: '十个字的一段新内容。' } })
    await work.refresh()
  }
  for (const m of page.messages.slice(from[0])) shown = assemble(shown, m.patch)
  const whole = old.messages.at(-1).task.latest
  assert.equal(whole.items.at(-1).text.length, 200)
  assert.deepEqual(shown, whole)
  assert.ok(reads <= 1)
  assert.ok(size(page.messages.slice(from[0])) < size(old.messages.slice(from[1])) / 8)
  assert.ok(old.messages.every(m => !m.patch))
  // Another step is read at once.
  turn.items.push({ type: 'agentMessage', id: 'a', text: '定稿' })
  work.observe({ method: 'item/completed', params: { threadId: 'main', turnId: 'one', item: { id: 'a', type: 'agentMessage' } } })
  await work.refresh()
  assert.equal(assemble(shown, page.messages.at(-1).patch).items.at(-1).text, '定稿')
})

test('one changed chat sends one row, also into a search, and a chat that enters or leaves the list is followed', async () => {
  const chats = Array.from({ length: 60 }, (_, i) => ({ id: 'c' + i, cwd, preview: '对话' + i, recencyAt: 100 - i, status: { type: 'idle' } }))
  let lists = 0
  const work = workspace(cwd, async (method, p) => {
    if (method === 'project/list') return { data: [] }
    if (method === 'thread/search') return { data: [{ thread: chats[3] }, { thread: chats[50] }] }
    if (p.searchTerm || p.sectionId) return { data: [] }
    if (p.includedThreadIds) return { data: chats.filter(t => p.includedThreadIds.includes(t.id)) }
    lists++
    return { data: chats.toSorted((a, b) => b.recencyAt - a.recencyAt).slice(0, 40), nextCursor: 'two' }
  }, assert.fail)
  const page = viewer(work), search = viewer(work), old = viewer(work)
  await page.call('list', { patches: true })
  await search.call('list', { patches: true, text: '对话' })
  await old.call('list')
  await work.refresh()
  lists = 0
  const count = [page, search, old].map(v => v.messages.length)
  chats[3].status = { type: 'active' }
  work.observe({ method: 'thread/status/changed', params: { threadId: 'c3', status: chats[3].status } })
  await work.refresh()
  const news = v => v.messages.slice(count[[page, search, old].indexOf(v)])
  assert.deepEqual(news(page).map(m => [m.partial, m.rows.map(r => [r.id, r.state]), m.space]), [[true, [['c3', 'running']], undefined]])
  assert.deepEqual(news(search).map(m => [m.query, m.rows.map(r => r.state)]), [['对话', ['running']]])
  assert.equal(news(old).at(-1).rows.length, 40) // an older page: the whole list, as before
  count.splice(0, 3, ...[page, search, old].map(v => v.messages.length))
  chats[50].recencyAt = 200
  work.observe({ method: 'turn/completed', params: { threadId: 'c50', turn: {} } })
  await work.refresh()
  const update = news(page).at(-1)
  assert.deepEqual([update.rows.map(r => r.id), update.removed], [['c50'], ['c39']])
})

test('a command ends the pause between two rounds', async () => {
  const device = { id: randomUUID(), key: secret() }, site = new AbortController()
  let wake
  const session = viewerSession(device, site.signal, () => {}, async rouse => { wake = rouse; throw Error('local') })
  const started = performance.now(), pause = session.rest(5000)
  const viewer = randomBytes(16).toString('base64url')
  session.receive({ viewer, command: await command(device.key, device.id, viewer, { kind: 'list', id: randomUUID() }) })
  await pause
  await session.rest(5000) // one is waiting already
  assert.ok(performance.now() - started < 1000)
  await session.poll()
  wake() // an approval that comes in during a round
  await session.rest(5000)
  assert.ok(performance.now() - started < 1000)
  const last = session.rest(5000)
  site.abort()
  await last
  assert.ok(performance.now() - started < 1000)
})

test('what happens while Codex is being read is read again at once, not three seconds later', async () => {
  const thread = { id: 'main', cwd, status: { type: 'active' } }
  const turn = { id: 'one', status: 'inProgress', items: [] }
  let meanwhile
  const work = workspace(cwd, async method => {
    if (method === 'thread/list') return { data: [structuredClone(thread)] }
    if (method === 'thread/resume') return { thread, cwd }
    if (method === 'thread/turns/list') {
      const data = [structuredClone(turn)]
      meanwhile?.()
      return { data }
    }
    return {}
  }, assert.fail)
  const page = viewer(work)
  await page.call('open', { thread: 'main' })
  const event = (method, more) => work.observe({ method, params: { threadId: 'main', turnId: 'one', ...more } })
  event('item/agentMessage/delta', { itemId: 'a', delta: '最终回答' })
  event('item/started', { item: { id: 'x', type: 'reasoning' } })
  meanwhile = () => { // the answer ends just after Codex has written down what it returns
    meanwhile = undefined
    turn.items.push({ id: 'a', type: 'agentMessage', text: '最终回答' })
    turn.status = 'completed'
    thread.status = { type: 'idle' }
    event('item/completed', { item: { id: 'a', type: 'agentMessage' } })
    event('turn/completed', { turn: {} })
  }
  await work.refresh()
  await work.refresh()
  const { task } = page.messages.at(-1)
  assert.deepEqual([task.state, task.latest.items.map(i => i.text)], ['done', ['最终回答']])
})

test('partial lists never lose a fetched project, a chat that comes back to the top, or a failed look', async () => {
  const project = { localId: 'p', name: '论文', roots: [join(cwd, 'frontend')] }
  const chats = Array.from({ length: 90 }, (_, i) => ({ id: 'c' + i, cwd: i >= 60 ? project.roots[0] : cwd, preview: '对话' + i, recencyAt: 1000 - i, status: { type: 'idle' } }))
  let failing = false
  const work = workspace(cwd, async (method, p) => {
    if (method === 'project/list') return { data: [] }
    if (p.sectionId) return { data: [] }
    if (p.includedThreadIds) {
      if (failing) { failing = false; throw Error('busy') }
      return { data: chats.filter(t => p.includedThreadIds.includes(t.id)) }
    }
    const list = chats.filter(t => !t.archived && (!p.cwd || p.cwd.includes(t.cwd))).toSorted((a, b) => b.recencyAt - a.recencyAt)
    return { data: list.slice(0, p.limit), nextCursor: list.length > p.limit ? 'two' : null }
  }, assert.fail, memoryFiles([project]))
  const page = viewer(work), last = () => page.messages.at(-1)
  const { space } = await page.call('list', { patches: true })
  await page.call('more', { patches: true, project: space.projects[0].key })
  assert.equal(last().rows.length, 30)
  // An old chat of the project goes on: it belongs to the latest ones now, which a single row cannot say.
  Object.assign(chats[80], { recencyAt: 2000, status: { type: 'active' } })
  work.observe({ method: 'thread/status/changed', params: { threadId: 'c80' } })
  await work.refresh()
  const row = last().rows.find(r => r.id === 'c80')
  assert.deepEqual([row.state, row.older], ['running', undefined])
  // One lookup fails: the next full look must not take the old state for the present one.
  chats[80].status = { type: 'active', activeFlags: ['waitingOnApproval'] }
  work.observe({ method: 'thread/status/changed', params: { threadId: 'c80' } })
  await work.refresh()
  assert.equal(last().rows[0].state, 'attention')
  chats[80].status = { type: 'active' }
  failing = true
  work.observe({ method: 'thread/status/changed', params: { threadId: 'c80' } })
  await work.refresh()
  assert.equal(last().rows.find(r => r.id === 'c80').state, 'running')
  // Something unrelated is archived: the page is told to start over, and asks for the project again.
  chats[3].archived = true
  work.observe({ method: 'thread/archived', params: { threadId: 'c3' } })
  await work.refresh()
  assert.deepEqual([last().mode, last().partial, last().rows.length], ['replace', undefined, 40])
})
