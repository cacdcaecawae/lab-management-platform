// Embedded in the Windows and Mac helpers. Only user-visible conversations resolved locally can be continued.
import { execFile, spawn } from 'node:child_process'
import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { closeSync, fstatSync, lstatSync, mkdirSync, openSync, readFileSync, readSync, realpathSync, statSync, writeFileSync } from 'node:fs'
import { createServer, request } from 'node:http'
import { homedir, userInfo } from 'node:os'
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { stripVTControlCharacters } from 'node:util'

// Fits into one encrypted command, also in Chinese.
const MAX_QUESTION = 2500
const nonce = () => randomBytes(16).toString('base64url')
const clip = text => text.length > 64000 ? text.slice(0, 64000) + '…' : text
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/
const validKey = value => typeof value === 'string' && /^[\w-]{43}$/.test(value)
const output = message => process.stdout.write(JSON.stringify(message) + '\n')
const status = (state, message) => output({ type: 'status', state, message })

export function channel({ id, key: secret }, viewer) {
  if (!uuid.test(id) || !validKey(secret) || typeof viewer !== 'string' || !/^[\w-]{22}$/.test(viewer)) throw Error('设备凭证无效')
  const key = Buffer.from(secret, 'base64url')
  return {
    encode(snapshot) {
      const iv = randomBytes(12)
      const cipher = createCipheriv('aes-256-gcm', key, iv)
      cipher.setAAD(Buffer.from(id + '/' + viewer + '/snapshot'))
      const packet = Buffer.concat([iv, cipher.update(JSON.stringify(snapshot)), cipher.final(), cipher.getAuthTag()])
      if (packet.length > 73_000) throw Error('任务详情过长')
      return packet.toString('base64url')
    },
    decode(command) {
      if (typeof command !== 'string' || command.length > 12288 || !/^[\w-]+$/.test(command)) throw Error('指令无效')
      const buf = Buffer.from(command, 'base64url')
      const cipher = createDecipheriv('aes-256-gcm', key, buf.subarray(0, 12))
      cipher.setAAD(Buffer.from(id + '/' + viewer + '/command'))
      cipher.setAuthTag(buf.subarray(-16))
      return JSON.parse(Buffer.concat([cipher.update(buf.subarray(12, -16)), cipher.final()]).toString())
    },
  }
}

// Check both the displayed path and the nearest existing parent of a new file.
function inside(cwd, path) {
  if (typeof path !== 'string' || !isAbsolute(path)) return false
  cwd = displayPath(cwd)
  path = displayPath(path)
  function under(dir) {
    const part = relative(cwd, dir)
    return !isAbsolute(part) && part !== '..' && !part.startsWith('..' + sep)
  }
  if (!under(path)) return false
  try {
    while (!lstatSync(path, { throwIfNoEntry: false })) {
      const parent = dirname(path)
      if (parent === path) return false
      path = parent
    }
    return under(realpathSync.native(path))
  } catch { return false }
}

function review(cwd, kind, p, changes) {
  const pending = { id: nonce(), cwd, detail: '', reason: '请在电脑上核对这项请求', canAccept: false }
  const reason = p.reason ?? ''
  let detail
  if (kind === 'command') {
    if (p.kind !== 'command' || p.environmentId !== 'local' || !inside(cwd, p.cwd) ||
      !p.command?.trim() || p.networkApprovalContext || p.additionalPermissions ||
      (p.availableDecisions && !p.availableDecisions.includes('accept'))) return pending
    pending.cwd = p.cwd
    detail = p.command
  } else {
    if (p.grantRoot || !changes?.length) return pending
    const lines = []
    for (const file of changes) {
      const verb = { add: '添加', delete: '删除', update: '修改' }[file.kind.type]
      const moved = file.kind.move_path
      if (!verb || !inside(cwd, file.path) || (moved != null && !inside(cwd, moved)) || typeof file.diff !== 'string') return pending
      lines.push(verb + ' ' + file.path + (moved ? ' → ' + moved : ''), file.diff)
    }
    detail = lines.join('\n')
  }
  // Never authorize a shortened, misleading or partially shown request.
  if (Buffer.byteLength(JSON.stringify([pending.cwd, reason, detail])) > 40000 ||
    /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u202A-\u202E\u2066-\u2069]/u.test(detail + reason)) return pending
  return { ...pending, detail, reason, canAccept: true }
}

// What Codex asks besides commands and files. A question can be answered. The others can only be refused from here,
// because granting them needs the full request on the computer.
const plain = (text, max) => typeof text === 'string' ? text.replace(/[\u0000-\u0008\u000B-\u001F\u007F\u202A-\u202E\u2066-\u2069]/gu, '').slice(0, max) : ''
function inquiry(method, p) {
  const asked = { id: nonce(), title: '', text: '', items: [] }
  if (method === 'item/tool/requestUserInput') {
    asked.title = 'Codex 想先问你'
    asked.items = (p.questions ?? []).slice(0, 8).map(q => ({ id: String(q.id).slice(0, 200), header: plain(q.header, 60), text: plain(q.question, 2000),
      options: (q.options ?? []).slice(0, 12).map(o => ({ label: plain(o.label, 200), description: plain(o.description, 500) })) }))
    // A password must not pass through the web page.
    if (p.questions?.some(q => q.isSecret)) Object.assign(asked, { items: [], text: '这个问题涉及保密内容，请在电脑上回答。' })
  } else if (method === 'item/permissions/requestApproval') {
    const { network, fileSystem } = p.permissions ?? {}
    asked.title = '申请更多权限'
    asked.text = [plain(p.reason, 500), network?.enabled && '访问网络', (fileSystem?.write?.length || fileSystem?.entries?.some(e => e.access === 'write')) &&
      '写入工作区以外的文件', '只能在电脑上同意。'].filter(Boolean).join('\n')
  } else {
    asked.title = '工具「' + plain(p.serverName, 60) + '」需要确认'
    asked.text = [plain(p.message || p.title, 1000), '只能在电脑上同意。'].filter(Boolean).join('\n')
  }
  return asked
}
const refusal = { 'item/tool/requestUserInput': { answers: {} }, 'item/permissions/requestApproval': { permissions: {}, scope: 'turn' },
  'mcpServer/elicitation/request': { action: 'decline' } }

// Only current-account, interactive parent threads. An empty provider filter includes
// Phase and the user's other providers. Never accept a path, a provider or an RPC from the web.
// By last activity, as ChatGPT's sidebar: updated_at also moves when only a setting changed, and stands still on
// Windows while Codex keeps an older chat's file open.
const scope = { currentAccountOnly: true, modelProviders: [], archived: false, sortKey: 'recency_at' }
function visible(t) {
  return !!t?.id && typeof t.cwd === 'string' && isAbsolute(t.cwd) && !t.parentThreadId && !t.attachedToThreadId &&
    !t.agentRole && !t.agentNickname && !t.ephemeral && !t.archived && !t.source?.subAgent
}
async function lookup(rpc, id) {
  if (typeof id !== 'string' || !id || id.length > 128) throw Error('无效的对话')
  const list = await rpc('thread/list', { ...scope, includedThreadIds: [id], limit: 1 })
  const row = list.data.find(t => t.id === id && visible(t))
  if (!row) throw Error('对话已不可用')
  return row
}

// Names can collide, and a project can move between selection and the first send.
const locationKey = value => createHash('sha256').update(value).digest('base64url')
const folderName = path => (basename(path) || path).slice(0, 180)
// The desktop writes drive paths; older Codex records may include the Windows namespace prefix.
const displayPath = path => process.platform === 'win32' ? path.replace(/^\\\\\?\\(?=[a-z]:\\)/i, '') : path
async function projectCatalog(rpc, files) {
  const items = []
  let create = false
  try {
    let cursor
    do {
      const page = await rpc('project/list', { cursor, limit: 100 })
      for (const p of page.data) {
        if (!p.id || !p.name?.trim() || !p.roots.every(r => isAbsolute(r.path))) continue
        items.push({ id: p.id, name: p.name.trim(), roots: p.roots.map(r => r.path),
          native: p.recencyAt != null || p.metadata?.phaseSource === 'remote' })
      }
      cursor = page.nextCursor
    } while (cursor)
    create = true
  } catch {
    // The project API is experimental. Do not present a partial list as an authoritative one.
    items.length = 0
  }
  // Migration can leave several server ids for the very same folder. Only the desktop knows which it kept.
  const desktop = await files.projects()
  const matched = new Set()
  const projects = desktop.projects.map(p => {
    const candidates = items.filter(item => (p.serverId ? item.id === p.serverId : p.roots.length && item.name === p.name) &&
      item.roots.length === p.roots.length && item.roots.every((r, i) => !relative(displayPath(r), displayPath(p.roots[i]))))
    const id = candidates.length === 1 ? candidates[0].id : undefined
    if (id) matched.add(id)
    return { ...p, id, desktop: true }
  })
  for (const item of items) {
    if (!matched.has(item.id) && (!desktop.projects.length || item.native)) projects.push(item)
  }
  for (const p of projects) p.key = locationKey(JSON.stringify([p.id ?? p.localId ?? p.name, p.roots]))
  return { projects, create, assignments: desktop.assignments, pinned: desktop.pinned }
}

// ChatGPT's own rule: its assignment, else the project it was started in, else the project with exactly this folder.
function projectOf({ id, projectId, cwd }, { projects, assignments }) {
  if (assignments?.has(id)) {
    const localId = assignments.get(id)
    return localId ? projects.find(p => p.localId === localId) : undefined
  }
  const own = projectId && projects.find(p => p.id === projectId)
  if (own) return own
  const same = projects.filter(p => p.desktop && p.roots.some(root => sameFolder(root, cwd)))
    .sort((a, b) => a.createdAt < b.createdAt ? -1 : a.createdAt > b.createdAt ? 1 : 0)
  return same.find(p => p.roots.length === 1) ?? same.find(p => sameFolder(p.roots[0], cwd)) ?? same[0]
}

// The section of App Server that ChatGPT shows as 置顶.
const PINNED = '01984de2-8f74-7c91-a3b2-5c5e937cf318'
// ChatGPT mixes pinned chats and projects in one order it saves. What it has not placed follows; chats among themselves
// keep the order of the section. Sorted by time instead, the chats come first.
function pinnedOrder(chats, projects, { order = [], recent } = {}) {
  const chat = 'codex:thread:local:', project = 'codex:project:'
  const all = new Set([...chats.map(t => chat + t.id), ...projects.filter(p => p.pinned).map(p => project + p.localId)])
  const sorted = [...new Set([...recent ? [] : order.filter(key => all.has(key)), ...all])]
  const ids = (recent ? chats.toSorted((a, b) => (b.recencyAt ?? 0) - (a.recencyAt ?? 0)) : chats).map(t => chat + t.id)
  return new Map(sorted.map((key, i) => [key.startsWith(chat) ? ids.shift() : key, i]))
}

function summary(t, source, pins, older) {
  const name = t.name?.trim() || t.preview?.trim() || '未命名对话'
  const active = t.status?.type === 'active'
  const group = projectOf(t, source)
  return {
    id: t.id, title: name.slice(0, 160).replace(/\s+/gu, ' '), project: folderName(t.cwd),
    folder: locationKey(t.cwd), parent: basename(dirname(t.cwd)).slice(0, 120),
    group: group?.name.slice(0, 180) ?? '', groupKey: group?.key, pinned: t.section?.id === PINNED || pins.includes(t.id),
    updated: t.recencyAt || t.updatedAt || t.createdAt || 0, ...(older ? { older } : {}),
    state: active ? (t.status.activeFlags?.length ? 'attention' : 'running') : 'idle',
  }
}

// Pins kept by the helper, for a Codex without sections and from before it used them.
const pinId = /^[\w-]{1,128}$/
const cleanPins = ids => Array.isArray(ids) ? [...new Set(ids.filter(id => typeof id === 'string' && pinId.test(id)))].slice(0, 50) : []
export function memoryFiles(projects = []) {
  let pins = []
  return { projects: async () => ({ projects }), pins: () => pins, savePins: ids => { pins = cleanPins(ids) }, held: () => false }
}
export function desktopFiles(env = process.env) {
  const home = env.CODEX_HOME || join(homedir(), '.codex')
  const state = join(home, '.codex-global-state.sqlite')
  const file = join(env.LOCALAPPDATA || homedir(), 'Phase', 'Remote', 'pins.json')
  let known = { projects: [] }
  return {
    // ChatGPT's sidebar projects, opened read-only. Unreadable (busy, or a ChatGPT that stores them elsewhere): the last list.
    async projects() {
      try {
        const { DatabaseSync } = await import('node:sqlite')
        const db = new DatabaseSync(state, { readOnly: true })
        try {
          const get = (key, scope = 'global') => JSON.parse(db.prepare('select value from settings where scope = ? and key = ?').get(scope, key)?.value ?? 'null')
          const keys = key => { const list = get(key, 'atom'); return Array.isArray(list) ? list.filter(k => typeof k === 'string') : [] }
          db.exec('BEGIN')
          const all = get('local-projects') ?? {}, order = get('project-order') ?? [], pins = get('pinned-project-ids') ?? []
          const ids = get('app-server-project-id-by-legacy-project-id-by-host')?.['local:' + home] ?? {}
          const projects = []
          // A project missing from a saved order is a new one, and ChatGPT puts it first.
          const place = (list, saved) => [...list.filter(id => !saved.includes(id)), ...saved.filter(id => list.includes(id))]
          const prefix = 'codex:project:', dragged = keys('unified-sidebar-project-order-v1').filter(k => k.startsWith(prefix)).map(k => k.slice(prefix.length))
          const sorted = place(place(Object.keys(all), order), dragged)
          for (const localId of new Set([...pins, ...sorted])) {
            const p = all[localId]
            if (typeof p?.name !== 'string' || !p.name.trim() || !Array.isArray(p.rootPaths)) continue
            const roots = p.rootPaths.filter(root => typeof root === 'string' && isAbsolute(root))
            if (p.rootPaths.length && !roots.length) continue
            projects.push({ localId, serverId: ids[localId], name: p.name.trim(), roots, pinned: pins.includes(localId), createdAt: p.createdAt })
          }
          const links = get('thread-project-assignments'), hosts = get('thread-project-membership-host-ids') ?? {}
          const assignments = new Map()
          for (const [id, link] of Object.entries(links ?? {})) {
            const local = link?.projectKind === 'local' && (!hosts[id] || hosts[id] === 'local')
            // The project was removed: the chat's folder can still place it.
            if (local && !all[link.projectId]) continue
            assignments.set(id, local ? link.projectId : null)
          }
          for (const id of get('projectless-thread-ids') ?? []) if (!assignments.has(id)) assignments.set(id, null)
          known = { projects, assignments: links || assignments.size ? assignments : undefined,
            pinned: { order: keys('unified-sidebar-pinned-order-v1'), recent: ['updated_at', 'priority'].includes(get('pinned-sidebar-sort-mode-v1', 'atom')) } }
        } finally { db.close() }
      } catch {}
      return known
    },
    // Another Codex process keeps an OS lock on this file while it has the chat open. Reading it takes nothing from
    // that process, while resuming the chat to find out could stop ChatGPT from opening it.
    // shortcut: only Windows refuses the read. On macOS the chat looks free until a message is sent ("active writer").
    held(id) {
      try { if (uuid.test(id)) readFileSync(join(home, 'thread-writer-locks', id + '.lock')) }
      catch (error) { return error.code === 'EBUSY' && error.syscall === 'read' }
      return false
    },
    pins() {
      try { return cleanPins(JSON.parse(readFileSync(file, 'utf8'))) } catch { return [] }
    },
    savePins(ids) {
      mkdirSync(dirname(file), { recursive: true })
      writeFileSync(file, JSON.stringify(cleanPins(ids)))
    },
  }
}

// Whitelist visible messages, never include reasoning, environment, shell output or image bytes.
// The browser gets opaque handles for this task, never a path to send back.
function filePath(cwd, path) {
  if (typeof path !== 'string' || path.length > 1024 || /^[\\/]{2}/.test(path) ||
      /[\p{Cc}\p{Cf}]/u.test(path) || !/\.(?:docx|xlsx|pdf|png|jpe?g|gif|webp|svg|csv|tsv|txt|md|py|js|ts|vue|css|m|c|h|cpp|rs|go|java|tex)$/i.test(path)) return
  if (path.replace(/^[a-z]:[\\/]/i, '').includes(':') || path.split(/[\\/]/).includes('..')) return
  const full = resolve(cwd, path)
  const local = relative(cwd, full)
  if (!local || isAbsolute(local) || local.split(sep).some(name => name.startsWith('.') || /[. ]$/.test(name))) return
  return full
}

// Mac volumes can be case-sensitive. Never fold two different projects together there.
const samePath = (a, b) => process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b
// Codex keeps the spelling a chat was started with: f:\work and \\?\F:\work are the same folder.
const sameFolder = (a, b) => typeof a === 'string' && typeof b === 'string' && samePath(displayPath(a), displayPath(b))
// Four frames. The relay drops a browser that takes over 2 s for a frame, and a longer burst does that to a slow phone.
const BATCH = 4 * 48000

function readBatch(cwd, path, offset, expected) {
  if (!path || !Number.isSafeInteger(offset) || offset < 0 || !directory(cwd)) throw Error()
  let current = cwd
  for (const part of relative(cwd, path).split(sep)) {
    current = join(current, part)
    if (lstatSync(current).isSymbolicLink()) throw Error()
  }
  function version(stat) {
    if (!stat.isFile() || stat.nlink !== 1n || stat.size > 20n * 1024n * 1024n) throw Error()
    return locationKey([stat.dev, stat.ino, stat.size, stat.mtimeNs, stat.ctimeNs].join('/'))
  }
  const before = version(lstatSync(path, { bigint: true }))
  if (!samePath(realpathSync.native(path), path) || (offset && before !== expected)) throw Error()
  const fd = openSync(path, 'r')
  try {
    const stat = fstatSync(fd, { bigint: true })
    const total = Number(stat.size)
    if (version(stat) !== before || offset > total) throw Error()
    const data = Buffer.allocUnsafe(Math.min(total - offset, BATCH))
    if (readSync(fd, data, 0, data.length, offset) !== data.length ||
        version(fstatSync(fd, { bigint: true })) !== before || !samePath(realpathSync.native(path), path)) throw Error()
    return { data, total, version: before }
  } finally { closeSync(fd) }
}

// Only completed text updates. Keep small hunks on the computer until the viewer requests one.
function recordChange(patches, turn, file, diff) {
  if (typeof diff !== 'string' || diff.length > 24000 || Buffer.byteLength(diff) > 24000 ||
      /\.(?:docx|xlsx|pdf|png|jpe?g|gif|webp|svg)$/i.test(file.name) || /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(diff)) return
  const start = diff.search(/^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@/m)
  if (start < 0) return
  const body = diff.slice(start)
  const id = locationKey(file.id + '/' + turn + '/' + body)
  if (patches.size >= 64 && !patches.has(id)) patches.delete(patches.keys().next().value)
  patches.set(id, { file: file.id, body })
  file.change = { id, added: body.match(/^\+/gm)?.length ?? 0, removed: body.match(/^-/gm)?.length ?? 0 }
}

// Desktop scripts report their outputs in the answer, without a fileChange event.
// Quoted examples inside Markdown code must stay literal.
function* citations(text) {
  let fence = '', offset = 0
  for (const line of text.split('\n')) {
    const marker = line.trimStart().match(/^(?:\x60{3,}|~{3,})/)?.[0]
    if (marker) {
      if (!fence) fence = marker
      else if (marker.startsWith(fence) && line.trim() === marker) fence = ''
    } else if (!fence) {
      for (const hit of line.matchAll(/(\x60+).*?\1|:codex-file-citation\{((?:"[^"\r\n]*"|[^"}\r\n])*)\}|\[[^\]\r\n]{1,1024}\]\((?:<([^<>\r\n]{1,1024})>|([^()\r\n]{1,1024}))\)/g)) {
        if (hit[1]) continue
        if (hit[2] == null) yield { link: hit[3] || hit[4] }
        else {
          const path = hit[2].trim().match(/^(?:purpose="output"\s+)?path="([^"]+)"(?:\s+purpose="output")?$/)?.[1]
          const start = offset + hit.index
          yield { start, end: start + hit[0].length, path }
        }
      }
    }
    offset += line.length + 1
  }
}

// Command lines can contain credentials, scripts and private prompts. Only keep known
// operations and the basename of an explicit read, never arbitrary argument values.
function commandOutline(item) {
  function read(path) {
    const name = typeof path === 'string' && basename(path.replaceAll('\\', '/'))
    return name && /^[\p{L}\p{N}_][\p{L}\p{N}_. ()-]{0,100}\.(?:txt|md|csv|py|mjs|js|ts|vue|json|toml|css|rs|cpp|c|h|go|ps1|sh|tex)$/iu.test(name) &&
      !/(?:secret|token|passwd|password|credential|auth\.json)/i.test(name) ? '读取 ' + name : '读取文件'
  }
  const actions = []
  for (const action of item.commandActions ?? []) {
    if (action.type === 'read') actions.push(read(action.path || action.name))
    if (action.type === 'listFiles') actions.push('列出目录')
    if (action.type === 'search') actions.push('搜索文件')
    if (actions.length === 6) break
  }
  if (actions.length) return [actions[0], actions.length > 1 ? actions.join('\n') : undefined]

  // Windows frequently reports every PowerShell invocation as "unknown".
  const source = String(item.command ?? '').slice(0, 24000)
  const shell = source.match(/^(?:"[^"\n]*\\)?(?:powershell|pwsh)(?:\.exe)?"?\s+(?:-\w+\s+)*?-command\s+"?/i)
  const body = source.slice(shell?.[0].length ?? 0)
  const first = body.match(/^(Get-Content|Get-Item|cat|type)\s+(?:-(?:Literal)?Path\s+)?(?:'([^']+)'|"([^"]+)"|([^\s|;"]+))/i)
  const name = first && read(first[2] || first[3] || first[4])
  const tools = new Set()
  for (const hit of body.matchAll(/\b(?:Get-(?:Content|ChildItem|Command|Item|Location|Process)|Select-(?:Object|String)|(?:Copy|Remove|Move|New)-Item|(?:Set|Add)-Content|Test-Path|Measure-Object|Out-File|Expand-Archive|Compress-Archive|Word\.Application|git (?:status|diff|log|show|branch|add|commit|push)|(?:npm|pnpm) (?:run|test|install)|python3?|pytest|node|cmd|where|rg|grep|cat|ls|cargo|soffice|libreoffice|pdftoppm|magick|make)\b/gi)) {
    let step = hit[0]
    if (hit.index === 0 && name?.startsWith('读取 ')) step += ' ' + name.slice(3)
    if (/^Select-Object$/i.test(step)) step += body.slice(hit.index + step.length).match(/^ -(?:First|Last) \d{1,4}\b/i)?.[0] ?? ''
    tools.add(step)
    if (tools.size === 8) break
  }
  const library = body.match(/^\s*(?:from|import)\s+(docx|openpyxl|PIL|fitz|pypdf|reportlab|numpy|matplotlib|pandas)\b/im)?.[1]
  if (library) tools.add('import ' + library)
  const tool = [...tools][0]
  const text = name || (
      /^Get-ChildItem\b/i.test(body) ? '列出目录'
    : /^Get-Command\b/i.test(body) ? '查找程序'
    : tools.has('Word.Application') ? 'Word 自动化'
    : library ? 'Python 脚本 · ' + library
    : tools.has('pdftoppm') ? 'pdftoppm'
    : tool || (shell ? 'PowerShell 脚本' : '终端命令'))
  return [text, [...tools].join('\n')]
}

// Codex's own message can quote the provider's reply, with addresses, paths and keys. Only its kind leaves this computer.
function failure(error) {
  const info = error?.codexErrorInfo
  const kind = typeof info === 'string' ? info : ''
  const http = info && typeof info === 'object' ? Object.values(info)[0]?.httpStatusCode : undefined
  if (/^(?:usageLimit|sessionBudget|\w+SpendLimit)Exceeded$/.test(kind) || http === 402) return '额度已用完，请核对电脑上的账号或预算'
  if (kind === 'rateLimitExceeded' || http === 429) return '请求太频繁，请稍后再试'
  if (kind === 'unauthorized' || http === 401 || http === 403) return '模型服务没有接受登录凭证，请在电脑上重新登录或核对密钥'
  if (kind === 'contextWindowExceeded') return '对话太长，超出了模型的上限。请新建对话，或在电脑上压缩后继续'
  if (kind === 'modelNotFound') return '这个模型现在不能用，请换一个模型'
  if (/^(?:cyber|bio)Policy$|^misalignmentPolicyViolation$|^inferenceHookDenied$/.test(kind)) return '请求被安全策略拦下了'
  if (/^(?:internalServerError|serverOverloaded|policyCapacityUnavailable|flexUnavailable)$/.test(kind) || http >= 500) {
    return '模型服务暂时出错，请稍后重试'
  }
  return '回答没有完成。请重试，或在电脑上查看原因'
}

// A turn can hold hundreds of operations. What was asked and how it ended matter most, so the middle goes.
const MAX_ITEMS = 256, MAX_TEXT = 64000
function fit(items) {
  if (items.length <= MAX_ITEMS && items.reduce((n, i) => n + i.text.length, 0) <= MAX_TEXT) return items
  const cut = (item, max) => item.text.length <= max ? item
    : { ...item, text: item.text.slice(0, max) + '\n…内容过长，请在电脑上查看完整记录' }
  let asked = [...items.keys()].filter(i => items[i].role === 'user')
  if (asked.length > 32) asked = [asked[0], ...asked.slice(-31)]
  const shown = new Map(asked.map(i => [i, cut(items[i], 4000)]))
  let left = MAX_TEXT, room = MAX_ITEMS - 1 - shown.size
  for (const item of shown.values()) left -= item.text.length
  const rest = [...items.keys()].filter(i => items[i].role !== 'user')
  let start = rest.length
  while (start > 0 && start > rest.length - room) {
    const { text } = items[rest[start - 1]]
    if (start < rest.length && text.length > left) break
    left -= text.length
    start--
  }
  // By number, move the cut in steps, or every new operation of a running task would shift the whole page.
  if (start === rest.length - room) start = Math.ceil(start / 16) * 16
  for (const i of rest.slice(start)) shown.set(i, cut(items[i], MAX_TEXT))
  const omitted = items.length - shown.size
  const result = [...shown.keys()].sort((a, b) => a - b).map(i => shown.get(i))
  if (omitted) result.splice(asked.filter(i => i < (rest[start] ?? Infinity)).length, 0,
    { role: 'step', text: '中间 ' + omitted + ' 项已省略，请在电脑上查看', omitted })
  return result
}

// ChatGPT wraps the reply to a question of Codex in a tag with JSON inside.
function spoken(text) {
  const reply = /^\s*<send_user_message_question_reply>([\s\S]*)<\/send_user_message_question_reply>\s*$/.exec(text ?? '')
  if (!reply) return text
  try { return [JSON.parse(reply[1])].flat().map(r => [r.question, r.answer].filter(Boolean).join('\n')).join('\n\n') || text } catch { return text }
}

// Subagents named by an item of their parent, in either form Codex records.
const agents = item => item?.type === 'subAgentActivity' ? [item.agentThreadId]
  : item?.type === 'collabAgentToolCall' ? item.receiverThreadIds ?? [] : []

function transcript(turn, partial, cwd, handles, pending = []) {
  cwd = displayPath(cwd)
  const items = []
  const files = []
  const images = new Map()
  function offer(raw) {
    if (!handles) return
    const path = filePath(cwd, raw)
    if (!path) return
    const { paths } = handles
    const existing = files.find(file => file.id === paths.get(path))
    if (existing) return existing
    if (files.length >= 16) return
    if (!paths.has(path)) {
      if (paths.size >= 1024) paths.delete(paths.keys().next().value)
      paths.set(path, nonce())
    }
    const file = { id: paths.get(path), name: relative(cwd, path).replaceAll(sep, '/') }
    files.push(file)
    return file
  }
  const push = (role, text, name) => {
    if (!text) return
    const item = { role, text, ...(name ? { name } : {}) }
    items.push(item)
    return item
  }
  function step(item, activity, text, detail) {
    const op = push('step', text)
    op.activity = activity
    if (detail) op.detail = detail
    if (['inProgress', 'completed', 'declined', 'failed'].includes(item.status)) op.status = item.status
    if (Number.isSafeInteger(item.durationMs) && item.durationMs >= 0) op.durationMs = item.durationMs
    if (Number.isSafeInteger(item.exitCode)) op.exitCode = item.exitCode
    return op
  }
  function answer(text) {
    let start = 0
    const complete = turn.status === 'completed'
    for (const ref of citations(text)) {
      if (ref.link) {
        if (!handles || !complete) continue
        // Codex writes app.py:12, app.py:12:5 or app.py#L12.
        const url = ref.link.replace(/(?:#L\d+(?:C\d+)?(?:-L?\d+(?:C\d+)?)?|:\d+(?::\d+)?(?:[-–]\d+(?::\d+)?)?)$/, '')
        try {
          const file = offer(/^file:\/\/\/(?!\/)/i.test(url) ? fileURLToPath(url) : decodeURIComponent(url))
          if (file) {
            file.refs ??= []
            if (file.refs.length < 16 && !file.refs.includes(ref.link)) file.refs.push(ref.link)
          }
        } catch { /* malformed URL */ }
        continue
      }
      const before = text.slice(start, ref.start)
      if (before.trim()) push('assistant', before)
      const file = complete && ref.path && offer(ref.path)
      const name = file?.name || basename(ref.path?.replaceAll('\\', '/') ?? '').slice(0, 180) || '文件'
      const card = push('attachment', name)
      if (file) card.ref = file.id
      else card.note = !handles ? '请在电脑助手中授权查看对话文件' :
        turn.status === 'inProgress' ? '正在生成文件' : '请在电脑上查看此文件'
      start = ref.end
    }
    const tail = text.slice(start)
    if (!start || tail.trim()) push('assistant', turn.status === 'inProgress'
      ? tail.replace(/:codex-file-citation(?:\{[^}\n]*)?$/, '') : tail)
  }
  const ordered = [...turn.items]
  if (partial?.turnId === turn.id && turn.status === 'inProgress' && !ordered.some(i => i.id === partial.id)) {
    ordered.push({ ...partial, type: 'agentMessage' })
  }
  // A progress message can arrive while the command that preceded it is still absent from the list.
  for (const op of pending) {
    if (op.turnId !== turn.id || ordered.some(i => i.id === op.id)) continue
    const later = op.startedAtMs == null ? -1 : ordered.findIndex(i => i.startedAtMs > op.startedAtMs)
    const after = op.after ? ordered.findIndex(i => i.id === op.after) : -1
    const index = later >= 0 ? later : after >= 0 ? after + 1 : ordered.findLastIndex(i => i.type === 'userMessage') + 1
    ordered.splice(index, 0, op)
  }
  for (const item of ordered) {
    if (pending.includes(item)) step(item, 'command', item.text, item.detail)
    if (item.type === 'userMessage') {
      push('user', item.content.map(c => c.type === 'text' ? spoken(c.text) : ['image', 'localImage'].includes(c.type) ? '[图片]' : '').filter(Boolean).join('\n'))
    }
    // In plan mode the plan is the answer, and there may be no other message.
    if (['agentMessage', 'plan'].includes(item.type) && typeof item.text === 'string') answer(item.text)
    const other = { contextCompaction: '压缩上下文', enteredReviewMode: '开始审查', sleep: '等待', imageGeneration: '生成图片',
      collabAgentToolCall: { spawnAgent: '启动子任务', wait: '等待子任务' }[item.tool] ?? '与子任务协作',
      subAgentActivity: { started: '启动子任务', completed: '子任务完成', interrupted: '子任务中断' }[item.kind] ?? '与子任务协作' }[item.type]
    if (other) step(item, 'tool', other)
    if (item.type === 'commandExecution') step(item, 'command', ...commandOutline(item))
    if (item.type === 'webSearch') step(item, 'search', item.action?.type === 'openPage' ? '查看网页' : '联网搜索')
    if (item.type === 'mcpToolCall' || item.type === 'dynamicToolCall') step(item, 'tool', item.type === 'mcpToolCall' ? '调用 MCP 工具' : '调用工具')
    if (item.type === 'imageView') {
      const op = step(item, 'image', '查看图片')
      if (handles && /\.(?:png|jpe?g|gif|webp|svg)$/i.test(item.path)) images.set(op, filePath(cwd, item.path))
    }
    if (item.type === 'fileChange') {
      for (const f of item.changes || []) {
        const name = basename(f.path).slice(0, 180)
        const verb = f.kind?.type === 'add' ? '新增' : f.kind?.type === 'delete' ? '删除' : '修改'
        const op = step(item, 'file', verb + ' ' + name)
        if (item.status === 'completed' && ['add', 'update'].includes(f.kind?.type)) {
          const file = offer(f.kind.move_path || f.kind.movePath || f.path)
          if (file) {
            op.ref = file.id
            delete file.change
            if (f.kind.type === 'update' && filePath(cwd, f.path)) recordChange(handles.patches, turn.id, file, f.diff)
          }
        }
        // Keep the recorded addition even if the original changes or disappears.
        if (item.status === 'completed' && f.kind?.type === 'add' && /\.csv$/i.test(name) &&
            typeof f.diff === 'string' && f.diff.length <= 16000) push('csv', f.diff, name)
      }
    }
  }
  // Viewing a picture alone never gives the web access to it.
  for (const [op, path] of images) {
    const file = path && files.find(f => f.id === handles.paths.get(path))
    if (file) {
      op.ref = file.id
      op.text = basename(path)
    }
  }
  return { id: turn.id, at: turn.startedAtMs ?? (turn.startedAt ? turn.startedAt * 1000 : 0), items: fit(items),
    ...(turn.status === 'failed' ? { error: failure(turn.error) } : {}),
    ...(turn.status !== 'inProgress' && turn.durationMs > 0 ? { ms: turn.durationMs } : {}),
    ...(files.length ? { files } : {}) }
}

function turns(rpc, threadId, cursor, limit, itemsView = 'full') {
  return rpc('thread/turns/list', { threadId, cursor, limit, itemsView, deferImages: true, sortDirection: 'desc' })
}

// Only advertise the active provider's visible models. Never forward config, credentials or plugin metadata.
async function modelList(rpc, modelProvider) {
  const models = []
  let cursor
  const seen = new Set()
  do {
    seen.add(cursor)
    const page = await rpc('model/list', { modelProvider, includeHidden: false, cursor, limit: 100 })
    for (const m of page.data) {
      if (m.hidden || !m.model || typeof m.model !== 'string' || m.model.length > 200) continue
      const efforts = (m.supportedReasoningEfforts ?? []).map(e => e.reasoningEffort)
        .filter(v => typeof v === 'string' && /^[a-z_]{1,24}$/.test(v))
      models.push({ id: m.model, name: m.displayName?.slice(0, 100) || m.model, efforts,
        defaultEffort: efforts.includes(m.defaultReasoningEffort) ? m.defaultReasoningEffort : efforts[0],
        fast: !!m.serviceTiers?.some(t => t.id === 'priority'), isDefault: !!m.isDefault })
    }
    cursor = page.nextCursor
  } while (cursor && !seen.has(cursor))
  return models
}

// Routing discovery completes for the same owner. Unknown or absent reasons still invalidate old work.
function accountChanged(method, params) {
  return method === 'account/updated' && params?.reason !== 'workspaceRoutingReady'
}

const finished = { completed: 'done', interrupted: 'stopped', failed: 'failed' }
const idle = state => ['waiting', 'done', 'stopped', 'failed', 'saved'].includes(state)

// Only Codex's own built-ins. The browser cannot supply roots, a policy or a profile name.
const permissions = {
  read: { permissions: ':read-only', approvalPolicy: 'on-request', approvalsReviewer: 'user' },
  ask: { permissions: ':workspace', approvalPolicy: 'on-request', approvalsReviewer: 'user' },
  review: { permissions: ':workspace', approvalPolicy: 'on-request', approvalsReviewer: 'auto_review' },
  full: { permissions: ':danger-full-access', approvalPolicy: 'never', approvalsReviewer: 'user' },
}
const sandboxes = { read: 'read-only', ask: 'workspace-write', review: 'workspace-write', full: 'danger-full-access' }

function effectiveAccess(session) {
  const sandbox = session.sandbox ?? session.sandboxPolicy
  if (!sandbox) return 'unknown'
  const profile = session.activePermissionProfile?.id
  if (profile && !Object.values(permissions).some(p => p.permissions === profile)) return 'custom'
  if (sandbox.type === 'dangerFullAccess') return session.approvalPolicy === 'never' ? 'full' : 'custom'
  if (sandbox.networkAccess || sandbox.writableRoots?.length ||
      (session.approvalPolicy && session.approvalPolicy !== 'on-request')) return 'custom'
  if (sandbox.type === 'readOnly') return 'read'
  if (sandbox.type !== 'workspaceWrite' || session.approvalPolicy !== 'on-request') return 'custom'
  if (session.approvalsReviewer === 'user') return 'ask'
  return ['auto_review', 'guardian_subagent'].includes(session.approvalsReviewer) ? 'review' : 'custom'
}

export async function accessOptions(rpc, cwd, platform = process.platform) {
  try {
    const [profiles, { requirements }, windows] = await Promise.all([
      rpc('permissionProfile/list', { cwd }), rpc('configRequirements/read', {}),
      platform === 'darwin' ? null : rpc('windowsSandbox/readiness', {}),
    ])
    const workspaceReady = platform === 'darwin' || windows.status === 'ready'
    const allowed = (values, value) => values == null || values.includes(value)
    const options = Object.keys(permissions).filter(key => {
      const preset = permissions[key]
      return requirements?.allowRemoteControl !== false &&
        (preset.permissions !== ':workspace' || workspaceReady) &&
        profiles.data.some(p => p.allowed === true && p.id === preset.permissions) &&
        allowed(requirements?.allowedSandboxModes, sandboxes[key]) &&
        allowed(requirements?.allowedApprovalPolicies, preset.approvalPolicy) &&
        allowed(requirements?.allowedApprovalsReviewers, preset.approvalsReviewer)
    })
    return { options, reason: workspaceReady ? '' : 'sandbox' }
  } catch { return { options: [], reason: 'unavailable' } }
}

export function task(cwd, rpc, reply, target = '', project, permissionChanges = false, threadFiles = false, held = () => false) {
  const handles = threadFiles ? { paths: new Map(), patches: new Map() } : null
  const view = { cwd, thread: target, source: target ? 'existing' : 'waiting', state: 'waiting', latest: null,
    turn: '', revision: nonce(), maxText: MAX_QUESTION, receipt: '', note: '', ok: false, receipts: [], approvals: 0 }
  if (project) view.project = project.key
  const requests = new Map()
  const patches = new Map()
  const commands = new Map()
  // Subagents of this chat, and whether each waits for the user.
  const children = new Map()
  let looked = false, looks = 3 // whether Codex was asked for them, and how often to try
  let lastItem
  let startingUntil = 0, unlistedUntil = 0, pollAfter = 0, ended = ''
  let threadId = target, turnId, approval, partial, needsInput = false, attached = false, invalid = false
  let models = [], ongoing = false
  // The turn as Codex returned it, good for the words that stream in until something else happens.
  let last, fullAfter = 0, happened = 0
  function reportAccess(session, initial = false) {
    if (!view.access) return
    let current = effectiveAccess(session)
    if (view.access.reason === 'sandbox' && ['ask', 'review'].includes(current)) current = 'unknown'
    if (view.access.current !== current) {
      view.access.current = current
      if (!initial) invalidate()
    }
  }
  function settings(model, effort, tier) {
    const item = models.find(m => m.id === model)
    if (!item) return { model: '', effort: '', serviceTier: null }
    return { model: item.id, effort: item.efforts.includes(effort) ? effort : item.defaultEffort ?? '',
      serviceTier: item.fast && tier === 'priority' ? 'priority' : null }
  }
  async function loadModels(thread) {
    // Reopening a thread reuses this task. Retry a failed lookup without polling on every snapshot.
    const menu = permissionChanges ? await accessOptions(rpc, cwd) : { options: [], reason: 'consent' }
    const access = { ...menu, current: view.access?.current ?? (thread ? 'unknown' : 'read') }
    if (view.access && JSON.stringify(view.access) !== JSON.stringify(access)) invalidate()
    view.access = access
    if (attached && access.current === 'unknown' && !access.reason) await attach()
    try {
      // The default provider may differ from the one that owns an existing conversation.
      if (thread && !thread.modelProvider) return
      const config = thread ? null : (await rpc('config/read', { cwd, includeLayers: false })).config
      if (config && (config.sandbox_mode === 'workspace-write' || config.default_permissions === ':workspace') &&
          (!config.approval_policy || config.approval_policy === 'on-request')) {
        const preset = ['auto_review', 'guardian_subagent'].includes(config.approvals_reviewer) ? 'review' : 'ask'
        if (view.access.options.includes(preset)) view.access.current = preset
      }
      const next = await modelList(rpc, thread ? thread.modelProvider : config.model_provider)
      if (JSON.stringify(next) === JSON.stringify(models) && (!thread || attached || view.settings?.model === thread.model)) return
      models = next
      invalidate()
      if (!models.length) {
        view.settings = undefined
        return
      }
      if (attached && view.settings) {
        const { model, effort, serviceTier } = view.settings
        view.settings = settings(model, effort, serviceTier)
        return
      }
      view.settings = thread
        ? settings(thread.model, thread.reasoningEffort, thread.serviceTier)
        : settings(config.model || models.find(m => m.isDefault)?.id, config.model_reasoning_effort,
          config.service_tier === 'fast' ? 'priority' : config.service_tier)
      if (thread && thread.serviceTier === undefined) delete view.settings.serviceTier
    } catch {
      // A failed refresh must not block history or silently turn on Fast.
      if (models.length) invalidate()
      models = []
      view.settings = undefined
    }
  }
  function selection(action) {
    const { model, effort, serviceTier } = action
    if (model === undefined && effort === undefined && (serviceTier === null || serviceTier === undefined)) return { serviceTier: null }
    if (serviceTier !== null && serviceTier !== 'priority') return
    const item = models.find(m => m.id === model)
    if (!item || (serviceTier && !item.fast) || (item.efforts.length ? !item.efforts.includes(effort) : effort !== undefined)) return
    return { model: item.id, effort, serviceTier }
  }
  function invalidate() { view.revision = nonce() }
  function change(state) {
    if (state !== view.state) invalidate()
    view.state = state
  }
  function clear() {
    requests.clear()
    patches.clear()
    commands.clear()
    lastItem = undefined
    approval = partial = view.approval = view.question = view.retrying = undefined
    needsInput = false
    view.approvals = 0
  }
  function reset() {
    clear()
    turnId = undefined
    view.latest = null
    view.turn = ''
    change('waiting')
    invalidate()
  }
  const ofChild = r => r.threadId !== threadId
  function meet(item) {
    for (const id of agents(item)) {
      if (typeof id !== 'string' || !id || id === threadId || children.has(id)) continue
      if (children.size > 63) {
        const done = [...children].find(([old, c]) => !c.waiting && ![...requests.values()].some(r => r.threadId === old))
        if (!done) continue
        children.delete(done[0])
      }
      children.set(id, { waiting: false })
    }
  }
  function ask(method, p, id) {
    if (refusal[method]) {
      const review = inquiry(method, p)
      if (p.threadId !== threadId) review.child = true
      return requests.set(id, { id, threadId: p.threadId, turnId: p.turnId, itemId: p.itemId, kind: 'question', method, params: p, review })
    }
    const kind = method.includes('fileChange') ? 'file' : 'command'
    const patch = patches.get(p.itemId)
    const item = review(cwd, kind, p, patch?.turnId === p.turnId ? patch?.changes : undefined)
    if (p.threadId !== threadId) item.child = true
    requests.set(id, { id, threadId: p.threadId, turnId: p.turnId, itemId: p.itemId, kind, params: p, review: item })
  }
  const asks = (method, id) => id != null && (Object.hasOwn(refusal, method) ||
    ['item/commandExecution/requestApproval', 'item/fileChange/requestApproval'].includes(method))
  // Only what a subagent needs from the user. Its text, steps and settings are not part of this conversation.
  function observeChild(method, p, id, child) {
    if (method === 'item/started' && p.item.type === 'fileChange') patches.set(p.item.id, { turnId: p.turnId, changes: p.item.changes })
    if (method === 'item/started' || method === 'item/completed') meet(p.item)
    if (method === 'thread/status/changed') child.waiting = !!p.status.activeFlags?.length
    if (method === 'item/completed') {
      patches.delete(p.item.id)
      for (const [key, r] of requests) if (r.itemId === p.item.id && r.turnId === p.turnId) requests.delete(key)
    }
    if (method === 'serverRequest/resolved') requests.delete(p.requestId)
    if (asks(method, id)) ask(method, p, id)
    else if (!['item/completed', 'serverRequest/resolved', 'thread/status/changed'].includes(method)) return
    pollAfter = 0
    if (attached && turnId && (!idle(view.state) || [...requests.values()].some(ofChild))) running()
  }
  // Codex tells every open client about a new subagent. One that was waiting before this client came says nothing more,
  // even when its parent has long finished: look once, and join it to have the open request repeated.
  async function join(turn) {
    turn.items.forEach(meet)
    if (looks && (!looked || [...children.values()].some(c => !c.checked))) {
      looks--
      const { data } = await rpc('thread/list', { ...scope, ancestorThreadId: threadId, limit: 100 })
      looks = 3
      looked = true
      // An older Codex ignores the question and answers with ordinary chats, which have no parent.
      for (const row of data.filter(t => t.parentThreadId)) {
        meet({ type: 'subAgentActivity', agentThreadId: row.id })
        const child = children.get(row.id)
        if (child) child.waiting = !!row.status?.activeFlags?.length
      }
      for (const c of children.values()) c.checked = true
    }
    for (const [id, child] of children) {
      if (!child.waiting || child.asked > 2 || [...requests.values()].some(r => r.threadId === id)) continue
      child.asked = (child.asked ?? 0) + 1
      await rpc('thread/resume', { threadId: id, excludeTurns: true })
      child.asked = 3
    }
  }
  function running() {
    const pending = [...requests.values()].filter(r => ofChild(r) || r.turnId === turnId)
    if (approval !== pending[0]) invalidate()
    approval = pending[0]
    view.approval = approval?.kind === 'question' ? undefined : approval?.review
    view.question = approval?.kind === 'question' ? approval.review : undefined
    view.approvals = pending.length
    // An older page knows no state for a question and points to the computer.
    change(approval?.kind === 'question' ? 'attention' : approval?.kind ?? (needsInput || [...children.values()].some(c => c.waiting) ? 'attention' : 'running'))
  }
  function observe({ method, params: p, id }) {
    if (accountChanged(method, p)) {
      invalid = true
      return reset()
    }
    if (invalid || !threadId) return
    if (children.has(p?.threadId)) return observeChild(method, p, id, children.get(p.threadId))
    if (p?.threadId !== threadId) return
    pollAfter = 0
    if (method !== 'item/agentMessage/delta') {
      fullAfter = 0
      happened++
    }
    if (method === 'thread/closed' || method === 'thread/archived' || method === 'thread/deleted') {
      invalid = true
      ended = { 'thread/archived': '对话已在电脑上归档', 'thread/deleted': '对话已在电脑上删除' }[method] ?? '对话已在电脑上关闭'
      return reset()
    }
    if ((method === 'turn/started' && p.turn?.id !== turnId) || method === 'turn/completed') invalidate()
    if (method === 'thread/settings/updated' && p.threadSettings) {
      reportAccess(p.threadSettings)
      if (!view.settings) return
      const { model, effort, serviceTier } = p.threadSettings
      const next = settings(model, effort, serviceTier)
      // A matching notification can arrive after the update receipt. Keep the send button's revision valid.
      if (next.model !== view.settings.model || next.effort !== view.settings.effort ||
          next.serviceTier !== view.settings.serviceTier) {
        view.settings = next
        invalidate()
      }
    }
    if (method === 'thread/status/changed') {
      needsInput = !!p.status.activeFlags?.some(f => f === 'waitingOnApproval' || f === 'waitingOnUserInput')
      if (turnId && !idle(view.state)) running()
    }
    // Codex keeps a turn running while it cannot reach the model service, for as long as that takes.
    if (method === 'error' && p.willRetry && p.turnId === turnId) {
      view.retrying = p.error?.message === 'Reconnecting... waiting for network' ? 'network' : 'service'
    }
    if (['item/started', 'item/agentMessage/delta', 'turn/completed'].includes(method)) view.retrying = undefined
    if (method === 'item/started' || method === 'item/completed') meet(p.item)
    if (method === 'item/started' && p.item.type === 'agentMessage') {
      partial = { id: p.item.id, turnId: p.turnId, text: clip(p.item.text ?? '') }
    }
    if (method === 'item/agentMessage/delta') {
      if (partial?.id !== p.itemId || partial?.turnId !== p.turnId) partial = { id: p.itemId, turnId: p.turnId, text: '' }
      partial.text = clip(partial.text + p.delta)
    }
    if (method === 'item/started' && p.item.type === 'fileChange') {
      patches.set(p.item.id, { turnId: p.turnId, changes: p.item.changes })
    }
    // The desktop only includes finished commands in thread/turns/list.
    if (method === 'item/started' && p.item.type === 'commandExecution' && commands.size < 256) {
      const [text, detail] = commandOutline(p.item)
      commands.set(p.item.id, { turnId: p.turnId, id: p.item.id, text, detail, startedAtMs: p.item.startedAtMs, status: 'inProgress',
        after: lastItem?.turnId === p.turnId ? lastItem.id : undefined })
    }
    if (method === 'item/started') lastItem = { turnId: p.turnId, id: p.item.id }
    if (method === 'item/completed') {
      const op = commands.get(p.item.id)
      if (op && op.turnId === p.turnId) {
        const { status, durationMs, exitCode } = p.item
        Object.assign(op, { status, durationMs, exitCode })
      }
      if (partial?.id === p.item.id) partial = undefined
      patches.delete(p.item.id)
      for (const [key, r] of requests) if (r.itemId === p.item.id && r.turnId === p.turnId) requests.delete(key)
      if (approval && !requests.has(approval.id)) running()
    }
    if (method === 'serverRequest/resolved' && requests.delete(p.requestId) && turnId && approval) running()
    if (asks(method, id)) {
      ask(method, p, id)
      if (turnId === p.turnId && !idle(view.state)) running()
    }
  }
  async function check() {
    const thread = await lookup(rpc, threadId)
    if (invalid || !sameFolder(thread.cwd, cwd) || (project?.id && thread.projectId !== project.id)) throw Error('对话或目录已变化')
    return thread
  }

  async function attach(initialAction = false) {
    const session = await rpc('thread/resume', { threadId, excludeTurns: true })
    if (invalid || !sameFolder(session.cwd, cwd) || !visible(session.thread) || !sameFolder(session.thread.cwd, cwd) ||
        session.thread.id !== threadId) throw Error('任务已变化')
    if (view.settings) view.settings = settings(session.model, session.reasoningEffort, session.serviceTier)
    reportAccess(session, initialAction)
    attached = true
    needsInput = !!session.thread.status?.activeFlags?.length
  }

  async function refresh(poll = false) {
    try { return await read(poll) } catch (error) {
      pollAfter = 0 // Try again on the next round, also for a chat that is otherwise read every few seconds.
      throw error
    }
  }
  async function read(poll) {
    if (invalid) throw Error('对话已不可用')
    if (poll && Date.now() < fullAfter && last?.id === turnId && view.state === 'running') {
      show(last)
      return
    }
    if (!threadId || (poll && Date.now() < pollAfter)) return
    // Newly started threads aren't indexed until after the first turn reaches disk.
    if (Date.now() < startingUntil) return
    const before = happened
    let thread
    try { thread = await check() } catch (error) {
      // A busy computer can need several seconds to list a chat that was just created here.
      if (!invalid && Date.now() < unlistedUntil) return
      throw error
    }
    unlistedUntil = 0
    // Only a hint to show before typing: the answer to the first message stays the final word.
    view.occupied = (!attached && thread.status?.type === 'notLoaded' && held(threadId)) || undefined
    const live = thread.status?.type === 'active'
    // Codex says nothing when one of two open requests is answered. The list still knows about the other.
    if (attached && live) needsInput = !!thread.status.activeFlags?.length
    // Reading unloaded history must never acquire the desktop client's writer lock.
    if (!attached && (live || (view.settings && thread.status?.type === 'idle'))) await attach()
    pollAfter = live ? 0 : Date.now() + 4000
    // A waiting subagent that could not be joined yet is tried again, also when nothing else happens here.
    const unjoined = attached && ((!looked && looks) || [...children.values()].some(c => c.waiting && !(c.asked > 2)))
    if (turnId && idle(view.state) && !live && !unjoined) {
      const { data } = await turns(rpc, threadId, undefined, 1, 'notLoaded')
      if (data[0]?.id === turnId && finished[data[0].status] === view.state) return
    }
    const { data } = await turns(rpc, threadId, undefined, 1)
    if (invalid) throw Error('对话已变化')
    if (!data.length) return turnId ? reset() : undefined
    const turn = data[0]
    if (turn.id !== turnId) {
      view.turn = nonce()
      invalidate()
      turnId = turn.id
      for (const [key, r] of requests) if (!ofChild(r) && r.turnId !== turnId) requests.delete(key)
    }
    ongoing = turn.status === 'inProgress'
    // The conversation itself does not depend on the answer.
    if (attached) await join(turn).catch(() => {})
    // A subagent can outlive the turn that started it. What it asks still comes first.
    if (ongoing || [...requests.values()].some(ofChild)) {
      if (attached) running()
      else change('readonly')
    } else {
      // Another process may still be writing its rollout. Its disk snapshot alone can't prove a stop.
      change((view.state === 'saved' || (!attached && thread.status?.type === 'notLoaded')) && turn.status === 'interrupted'
        ? 'saved' : finished[turn.status] ?? 'failed')
      clear()
    }
    for (const item of turn.items) commands.delete(item.id)
    if (!commands.size) lastItem = { turnId: turn.id, id: turn.items.at(-1)?.id }
    show(turn)
    last = turn
    // What came in while Codex was read may be missing from its answer.
    fullAfter = ongoing && attached && happened === before ? Date.now() + 3000 : 0
  }
  function show(turn) {
    const pending = [...commands.values()].filter(op => ![...requests.values()].some(r => r.itemId === op.id))
    view.latest = transcript(turn, partial, cwd, handles, pending)
  }

  async function history(cursor) {
    await check()
    const page = await turns(rpc, threadId, cursor, 8)
    if (invalid) throw Error('对话已变化')
    return { history: page.data.map(t => transcript(t, partial, cwd, handles)).reverse(), cursor: page.nextCursor }
  }

  async function file(op, send, signal) {
    if (!handles) throw Error()
    await check()
    if (!validAction(op, signal)) return
    if (op.change !== undefined) {
      const patch = handles.patches.get(op.change)
      if (!patch || patch.file !== op.file || op.offset !== 0) throw Error()
      const data = Buffer.from(patch.body)
      send({ kind: 'file', request: op.id, selection: op.selection, offset: 0, total: data.length,
        version: op.change, more: false, data: data.toString('base64') })
      return
    }
    const path = [...handles.paths].find(([, id]) => id === op.file)?.[0]
    const { data, total, version } = readBatch(displayPath(cwd), path, op.offset, op.version)
    // Keep each response within a single encrypted relay frame. The viewer requests the next batch.
    for (let i = 0; i < data.length || i === 0; i += 48000) {
      send({ kind: 'file', request: op.id, selection: op.selection, offset: op.offset + i, total, version,
        more: i + 48000 < data.length, data: data.subarray(i, i + 48000).toString('base64') })
    }
  }

  async function release() {
    if (!attached || invalid) return
    // A subagent stays loaded until its last subscriber leaves, this client included.
    for (const id of children.keys()) await rpc('thread/unsubscribe', { threadId: id }).catch(() => {})
    await rpc('thread/unsubscribe', { threadId })
  }
  // Until Codex is read again, nothing more is known to wait for the user.
  function settled(request) {
    const child = children.get(request.threadId)
    if (child) Object.assign(child, { waiting: false, checked: false })
    else if (![...requests.values()].some(r => r.turnId === turnId)) needsInput = false
    running()
  }
  async function apply(action, connection) {
    if (!action || typeof action.id !== 'string' || !/^[\w-]{16,50}$/.test(action.id)) return
    if (view.receipt === action.id || view.receipts.some(r => r.id === action.id)) return
    if (view.receipt) {
      view.receipts.unshift({ id: view.receipt, note: view.note, ok: view.ok })
      if (view.receipts.length > 7) view.receipts.pop()
    }
    view.receipt = action.id
    view.ok = false
    view.note = '状态已变化，未执行'
    if (action.kind !== 'stop' && action.kind !== 'decline' && !directory(cwd)) {
      view.note = '原工作目录不可用，请在电脑上核对'
      return
    }
    if (invalid || !validAction(action, connection) || action.revision !== view.revision) return
    invalidate() // Consume before I/O. A lost acknowledgement never triggers a replay.
    const text = typeof action.text === 'string' && action.text.length <= MAX_QUESTION ? action.text.trim() : ''
    const input = [{ type: 'text', text }]
    view.note = '操作未确认，请核对电脑'
    const changing = action.kind === 'access' && threadId && idle(view.state)
    const updating = action.kind === 'settings' && threadId && (idle(view.state) || view.state === 'running')
    if (changing || updating || (action.kind === 'start' && idle(view.state) && text)) {
      let preset
      if (changing || (!threadId && action.access !== undefined)) {
        const access = action.access
        if (!permissionChanges || !view.access?.options.includes(access) || (access === 'full' && action.confirmed !== true)) {
          view.note = '请在电脑上核对远程授权和可用权限'
          return
        }
        const before = view.revision
        const menu = await accessOptions(rpc, cwd)
        if (invalid || !validAction(action, connection) || before !== view.revision) return
        view.access = { ...menu, current: !threadId && !menu.options.includes(view.access.current) ? 'read' : view.access.current }
        if (!menu.options.includes(access)) {
          view.note = '电脑上的权限已变化，请重新选择'
          return
        }
        preset = permissions[access]
      }
      const options = selection(action)
      if (!options || (updating && !options.model)) {
        view.note = '模型、思考深度或 Fast 不可用，请刷新后重试'
        return
      }
      if (!threadId) {
        const session = await rpc('thread/start', { cwd, ...options, ...(project?.id && { projectId: project.id }),
          ...(preset ?? { approvalPolicy: 'on-request', approvalsReviewer: 'user', sandbox: 'read-only' }) })
        if (invalid || !validAction(action, connection) || !visible(session.thread)) return
        if (!sameFolder(session.cwd, cwd) || !sameFolder(session.thread.cwd, cwd) || (session.thread.projectId ?? null) !== (project?.id ?? null) ||
            effectiveAccess(session) !== (action.access ?? 'read')) {
          view.note = '电脑未确认项目、目录或权限，问题未发送'
          await rpc('thread/unsubscribe', { threadId: session.thread.id })
          return
        }
        reportAccess(session)
        if (view.settings) view.settings = settings(session.model, session.reasoningEffort, session.serviceTier)
        view.thread = threadId = session.thread.id
        view.source = 'new'
        unlistedUntil = Date.now() + 10000
        attached = true
      } else if (!attached) {
        const before = view.revision
        try {
          await attach(true)
        } catch (error) {
          view.note = error.message === 'active writer'
            ? '对话被占用，请先保存工作。若助手显示「ChatGPT 未连接」，点「重启 ChatGPT」。若是其他客户端占用，请退出该客户端后重试。'
            : error.message === 'timeout' ? '连接电脑上的 Codex 超时，请刷新后重试'
              : '无法接续这条对话，请在电脑上核对账号与工作目录'
          return
        }
        // A desktop turn could have started while the writer was being acquired.
        await refresh()
        if (invalid || before !== view.revision || !idle(view.state) || !validAction(action, connection)) {
          view.note = '电脑上的对话已变化，请重新核对'
          return
        }
        if (action.kind === 'start' && ['full', 'custom'].includes(view.access?.current)) {
          view.note = '这条对话有完全访问或自定义权限，请核对后再继续'
          return
        }
        // Dormant history has no tier until resume. Never accept a surprise upgrade on the first send.
        if (!changing && view.settings?.serviceTier === 'priority' && options.serviceTier === null &&
            view.settings.model === options.model && action.tierChosen !== true) {
          view.note = '这条对话开着 Fast，请核对闪电开关后再继续'
          return
        }
      }
      if (changing) {
        try {
          await rpc('thread/settings/update', { threadId, ...preset })
          if (invalid || !validAction(action, connection)) return
          // The update response is empty. Read the applied policy, not the requested value.
          await attach()
          view.ok = !invalid && view.access.current === action.access
        } catch { view.access.current = 'unknown' }
        view.note = view.ok ? '已更新对话权限' : '电脑未确认所选权限，请刷新核对'
        return
      }
      const prior = view.settings
      if (updating) {
        try {
          await rpc('thread/settings/update', { threadId, ...options })
        } catch {
          view.note = '电脑未确认设置，请刷新对话后重试'
          return
        }
        if (view.settings === prior) view.settings = settings(options.model, options.effort, options.serviceTier)
        view.ok = true
        view.note = '已同步到电脑'
        return
      }
      const result = await rpc('turn/start', { threadId, input, ...options })
      if (prior && view.settings === prior) {
        view.settings = settings(options.model ?? prior.model, options.effort ?? prior.effort, options.serviceTier)
      }
      // An immediate interrupt or steer must target the new turn before it is indexed.
      turnId = result?.turn?.id
      view.turn = nonce()
      view.latest = turnId ? { id: turnId, at: Date.now(), items: [{ role: 'user', text }] } : null
      startingUntil = Date.now() + 500
      pollAfter = 0
      change('running')
      view.note = '已发送到电脑'
    } else if (action.kind === 'steer' && view.state === 'running' && !needsInput && text) {
      await rpc('turn/steer', { threadId, expectedTurnId: turnId, input })
      pollAfter = fullAfter = 0 // Codex can accept a steer without notifying us that the transcript changed.
      view.note = '已补充到当前任务'
    } else if (action.kind === 'stop' && attached && threadId && turnId && !idle(view.state)) {
      await rpc('turn/interrupt', ongoing || !approval ? { threadId, turnId } : { threadId: approval.threadId, turnId: approval.turnId })
      view.note = '已请求停止'
    } else if (approval?.kind === 'question' && ['answer', 'decline'].includes(action.kind) && action.approval === approval.review.id) {
      let result = refusal[approval.method]
      if (action.kind === 'answer') {
        // Codex takes any answer and silently drops a malformed one: check it here.
        const { items } = approval.review, given = items.map(q => action.answers?.[q.id])
        if (!items.length || !given.every(a => typeof a === 'string' && a.trim()) || given.join('').length > MAX_QUESTION) return
        result = { answers: Object.fromEntries(items.map((q, i) => [q.id, { answers: [given[i].trim()] }])) }
      }
      reply({ id: approval.id, result })
      requests.delete(approval.id)
      settled(approval)
      view.note = action.kind === 'answer' ? '已回答' : '已拒绝'
    } else if (approval && (ofChild(approval) || approval.turnId === turnId) && approval.kind === view.state &&
        action.approval === approval.review.id && (action.kind === 'decline' || (action.kind === 'accept' && approval.review.canAccept))) {
      if (action.kind === 'accept') {
        const patch = patches.get(approval.itemId)
        const now = review(cwd, approval.kind, approval.params, patch?.turnId === approval.turnId ? patch.changes : undefined)
        if (approval.review.child) now.child = true
        if (!now.canAccept || now.detail !== approval.review.detail) {
          approval.review = now
          running()
          return
        }
      }
      reply({ id: approval.id, result: { decision: action.kind } })
      requests.delete(approval.id)
      settled(approval)
      view.note = action.kind === 'accept' ? '已发送本次同意' : '已发送拒绝请求'
    } else return
    view.ok = true
  }
  return { view, observe, refresh, apply, history, file, release, invalidate, loadModels, get models() { return models }, get ended() { return ended } }
}

function validAction(action, connection) {
  return !connection?.aborted && Number.isSafeInteger(action.ts) && Math.abs(Date.now() - action.ts) <= 20000
}

function directory(cwd) {
  try {
    const path = displayPath(cwd)
    return !path.startsWith('\\\\') && samePath(realpathSync.native(path), path) && statSync(path).isDirectory()
  } catch { return false }
}

// The relay still limits each frame to 96 KiB. Split *bounded* pages, never approvals
// or commands at arbitrary character offsets. Each encrypted fragment carries its own index.
export function packets(payload) {
  const raw = Buffer.from(JSON.stringify(payload))
  if (raw.length <= 72000) return [payload]
  if (raw.length > 4 * 1024 * 1024) throw Error('对话过长')
  const stream = nonce()
  const result = []
  for (let i = 0; i < raw.length; i += 48000) {
    result.push({ kind: 'part', stream, index: result.length, last: i + 48000 >= raw.length,
      data: raw.subarray(i, i + 48000).toString('base64url') })
  }
  return result
}

// What a page that already shows a turn needs to show its next state: the items from the first one that changed on, and
// of a growing text only its new end.
const alike = (a, b) => JSON.stringify(a) === JSON.stringify(b)
export function difference(before, after) {
  if (!before || !after || before.id !== after.id) return
  const { items, ...turn } = after, { items: old, ...previous } = before
  let from = 0
  while (from < old.length && from < items.length && alike(old[from], items[from])) from++
  const patch = { id: after.id, from, items: items.slice(from) }
  const a = old[from], b = items[from]
  if (a && b && b.text.length > a.text.length && b.text.startsWith(a.text) && alike({ ...a, text: '' }, { ...b, text: '' })) {
    Object.assign(patch, { at: a.text.length, grown: b.text.slice(a.text.length), items: items.slice(from + 1) })
  }
  if (!alike(turn, previous)) patch.turn = turn
  return patch
}

// One local App Server client. Browsers have independent page cursors and selections,
// but observing the same thread shares its live approval and single-use revision.
export function workspace(cwd, rpc, reply, files = memoryFiles(), permissionChanges = false, threadFiles = false) {
  const peers = new Map()
  const tasks = new Set()
  let listDue = 0, listMisses = 0, changedAccount = false, known
  const touched = new Set() // chats whose state or name changed since the last look
  function observe(packet) {
    if (accountChanged(packet.method, packet.params) && (peers.size || tasks.size)) changedAccount = true
    if (packet.method === 'thread/archived' || packet.method === 'thread/deleted') {
      for (const peer of peers.values()) {
        if (peer.paged) peer.rows = undefined // the pages start over, and with them what was fetched for a project
        peer.paged = false
        peer.first = undefined
      }
    }
    if (['thread/name/updated', 'thread/status/changed', 'turn/completed'].includes(packet.method)) {
      if (touched.size < 100) touched.add(packet.params?.threadId)
      else listDue = 0
    }
    if (['thread/started', 'thread/archived', 'thread/unarchived', 'thread/deleted', 'project/changed', 'thread/section/changed', 'thread/project/updated'].includes(packet.method)) listDue = 0
    for (const work of tasks) work.observe(packet)
  }
  async function catalog(cursor, query = '', source) {
    source ??= await projectCatalog(rpc, files)
    const { projects, create, assignments } = source
    known = source
    const section = await pinnedChats()
    let pins = files.pins()
    // What ChatGPT holds needs no second record, or taking it off there would not count here.
    if (section?.some(t => pins.includes(t.id))) files.savePins(pins = pins.filter(id => !section.some(t => t.id === id)))
    const pinned = (section ?? []).filter(visible)
    const orders = pinnedOrder(pinned, projects, source.pinned)
    const space = { create, fill: true, home: folderName(cwd), folder: locationKey(cwd),
      projects: projects.map(({ key, name, roots, pinned, localId }) => ({
        key, name: name.slice(0, 180), path: displayPath(roots[0] ?? ''), pinned, order: orders.get('codex:project:' + localId),
      })) }
    const row = (t, older) => ({ ...summary(t, source, pins, older), order: orders.get('codex:thread:local:' + t.id) })
    if (query) {
      const [page, titles] = await Promise.all([
        rpc('thread/search', { currentAccountOnly: true, archived: false, sortKey: 'recency_at', cursor, limit: 40, searchTerm: query }),
        // The text search does not know a chat's new name. From the index: the files of thousands of chats take seconds.
        cursor ? { data: [] } : rpc('thread/list', { ...scope, limit: 100, searchTerm: query, useStateDbOnly: true }),
      ])
      const found = new Map([...titles.data, ...page.data.map(item => item.thread)].map(t => [t.id, t]))
      return { rows: [...found.values()].filter(visible).map(t => row(t)), cursor: page.nextCursor, space }
    }
    const page = await rpc('thread/list', { ...scope, cursor, limit: 40 })
    const rows = page.data.filter(visible).map(t => row(t))
    if (!cursor) for (const t of pinned) if (!rows.some(r => r.id === t.id)) rows.unshift(row(t, true))
    // A desktop assignment can be older than the first page. Recheck visibility through the account-scoped index.
    const wanted = new Set(cursor ? [] : pins)
    if (!cursor && page.nextCursor && assignments) {
      // One representative per folder first so a large folder cannot crowd out the rest.
      const first = new Set(), other = []
      for (const [id, project] of assignments) {
        if (!project || !uuid.test(id)) continue
        if (first.has(project)) other.push(id)
        else { first.add(project); wanted.add(id) }
      }
      for (const id of other) wanted.add(id)
    }
    for (const r of rows) wanted.delete(r.id)
    // includedThreadIds accepts at most 100. Further entries are still reachable through normal pagination.
    const missing = [...wanted].slice(0, 100)
    if (missing.length) {
      const extra = await rpc('thread/list', { ...scope, includedThreadIds: missing, limit: missing.length })
      rows.unshift(...extra.data.filter(t => missing.includes(t.id) && visible(t)).map(t => row(t, true)))
    }
    return { rows, cursor: page.nextCursor, space }
  }
  let sections = false // this Codex has answered about its sections before
  const pinnedChats = () => rpc('thread/list', { ...scope, sectionId: PINNED, sortKey: 'section_position', limit: 100 })
    .then(page => {
      sections = true
      return page.data.filter(t => t.section?.id === PINNED)
    }, () => undefined)
  // The chats of one project, however old. The list itself only holds the latest, and a few of each project.
  async function projectChats(key) {
    const source = await projectCatalog(rpc, files), page = await catalog(undefined, '', source)
    const project = source.projects.find(p => p.key === key)
    if (!project) throw Error('项目不可用')
    // Ids grow with time: the latest 300, in the 100 that one request takes.
    const ids = [...source.assignments ?? []].filter(([id, local]) => local && local === project.localId && uuid.test(id)).map(([id]) => id)
      .sort().slice(-300)
    const asks = [0, 100, 200].filter(i => i < ids.length).map(i => ({ includedThreadIds: ids.slice(i, i + 100) }))
    if (project.roots.length) asks.push({ cwd: project.roots })
    if (project.id) asks.push({ projectId: project.id })
    const found = new Map()
    let answered = 0
    for (const ask of asks) {
      let cursor
      for (let n = 0; n < 3; n++) {
        // An older Codex does not know every filter. What it returns is checked below in any case.
        const list = await rpc('thread/list', { ...scope, ...ask, cursor, limit: 100 }).catch(() => undefined)
        if (!list) break
        answered++
        for (const t of list.data) if (visible(t) && projectOf(t, source)?.key === key) found.set(t.id, t)
        cursor = list.nextCursor
        if (!cursor || ask.includedThreadIds) break
      }
    }
    if (asks.length && !answered) throw Error('无法读取项目')
    const listed = new Set(page.rows.map(r => r.id)), pins = files.pins()
    return { rows: [...found.values()].filter(t => !listed.has(t.id)).map(t => summary(t, source, pins, true)), space: page.space }
  }
  async function resolveProject(key) {
    const project = (await projectCatalog(rpc, files)).projects.find(p => p.key === key)
    if (!project || (!project.id && (project.serverId || !project.roots.length)) ||
        !directory(project.roots[0] ?? cwd)) throw Error('项目或目录不可用')
    return project
  }
  async function createProject(peer, op, signal) {
    if (!uuid.test(op.id) || typeof op.text !== 'string' || op.text.length > 120 || /[\x00-\x1f]/u.test(op.text)) {
      return error(peer, op, '请核对项目名称')
    }
    // Only the bound default or a visible conversation can supply the folder. Recheck even on retry.
    let root
    if (op.folder !== undefined) {
      root = op.thread ? (await lookup(rpc, op.thread)).cwd : cwd
      if (op.folder !== locationKey(root) || !directory(root)) return error(peer, op, '文件夹已变化，请重新选择')
    }
    const name = op.text.trim() || (root && basename(root))
    if (!name || name.length > 120) return error(peer, op, '请填写项目名称')
    if (changedAccount || !validAction(op, signal)) return
    const { project } = await rpc('project/create', { name, roots: root ? [{ path: root }] : [],
      idempotencyKey: op.id, metadata: { phaseSource: 'remote' } })
    if (changedAccount || signal?.aborted) return
    const source = await projectCatalog(rpc, files)
    const item = source.projects.find(p => p.id === project.id && p.roots[0] === root && p.name === name)
    if (!item) return error(peer, op, '电脑尚未确认新项目，请刷新后核对')
    listDue = 0
    publishList(peer, await catalog(undefined, peer.query, source), 'replace', { created: { request: op.id, project: item.key } })
  }
  // ChatGPT's own pins, so both lists agree. False: not done.
  async function place(threadId, pin, stale) {
    const first = pin ? (await pinnedChats())?.[0]?.id : undefined
    if (stale() || (pin && !sections)) return false
    if (first === threadId) return true
    const move = beforeThreadId => rpc('thread/section/move', { threadId, sectionId: pin ? PINNED : null, beforeThreadId })
    // The first one can have left the section a moment ago.
    return move(first ?? null).catch(() => first && !stale() ? move(null) : Promise.reject()).then(() => true, () => false)
  }
  const verbs = { pin: '置顶', unpin: '取消置顶', archive: '归档', delete: '删除' }
  // Archive and delete are Codex's own (ChatGPT shows archived chats and can restore them). Never on a running chat.
  async function manage(peer, op, signal) {
    // A chat archived or deleted in ChatGPT can still be unpinned: no lookup for that.
    const target = op.kind === 'unpin' ? { id: op.thread } : await lookup(rpc, op.thread)
    // The account may change while a call is pending: never act for the previous one.
    const stale = () => changedAccount || signal?.aborted
    if (stale()) return
    let pins = files.pins().filter(id => id !== target.id)
    if (op.kind === 'pin' && await place(target.id, true, stale)) {
      if (stale()) return
      files.savePins(pins)
    } else if (op.kind === 'pin') {
      if (stale()) return
      if (sections) return error(peer, op, '无法置顶这条对话，请在电脑上核对')
      if (pins.length >= 50) {
        // Pins of chats archived or deleted in ChatGPT are never shown: drop them before counting.
        const live = await rpc('thread/list', { ...scope, includedThreadIds: pins, limit: pins.length })
        if (stale()) return
        pins = pins.filter(id => live.data.some(t => t.id === id && visible(t)))
      }
      if (pins.length >= 50) return error(peer, op, '最多置顶 50 条对话')
      files.savePins([target.id, ...pins])
    } else {
      if (op.kind === 'unpin') {
        const row = await lookup(rpc, target.id).catch(() => null)
        if (stale()) return
        if (row?.section?.id === PINNED && !await place(target.id, false, stale)) return error(peer, op, '无法取消置顶这条对话，请在电脑上核对')
      } else {
        const held = [...tasks].filter(work => work.view.thread === target.id)
        if (target.status?.type === 'active' || held.some(work => !idle(work.view.state))) {
          return error(peer, op, '对话正在运行，请先停止再' + verbs[op.kind])
        }
        // Unsubscribing first unloads the thread and can race Codex's archive lookup.
        await rpc(op.kind === 'archive' ? 'thread/archive' : 'thread/delete', { threadId: target.id })
        if (changedAccount) return
        for (const work of held) {
          for (const other of peers.values()) {
            if (other.work !== work) continue
            other.work = undefined
            other.send({ kind: 'unavailable', selection: other.selection, note: '对话已' + verbs[op.kind] })
          }
          await release(work)
        }
        if (stale()) return
      }
      files.savePins(pins)
    }
    listDue = 0
    publishList(peer, await catalog(undefined, peer.query), 'replace', { managed: op.id })
  }
  function publishList(peer, page, mode, receipt) {
    const rows = JSON.stringify([page.rows, page.space])
    if (mode === 'update' && rows === peer.first) return
    const next = new Map(page.rows.map(r => [r.id, r])), whole = !peer.paged || !page.cursor
    if (mode === 'update' && peer.partial && peer.rows) {
      // paged: what left the first page is still further down, only its pin is known to be gone.
      const gone = [...peer.rows.values()].filter(r => !next.has(r.id) && (whole || r.pinned)).map(r => r.id)
      const changed = page.rows.filter(r => !alike(r, peer.rows.get(r.id))), space = JSON.stringify(page.space)
      // Most of it was sent when it happened.
      if (changed.length || gone.length || space !== peer.space || (whole && !page.cursor !== !peer.next)) {
        peer.send({ kind: 'catalog', mode, partial: true, whole: whole || undefined, query: '', rows: changed, more: !!page.cursor && (whole || !!peer.next), manage: true,
          space: space === peer.space ? undefined : page.space, [whole ? 'removed' : 'unpinned']: gone.length ? gone : undefined, managed: '' })
      }
      peer.first = rows
      peer.space = space
      if (whole) {
        peer.rows = next
        peer.next = page.cursor
      } else {
        for (const id of gone) peer.rows.set(id, { ...peer.rows.get(id), pinned: false, order: undefined })
        for (const r of page.rows) peer.rows.set(r.id, r)
      }
      return
    }
    if (mode === 'update' && whole) mode = 'replace'
    if (mode !== 'append') peer.first = rows
    peer.rows = new Map([...(mode === 'replace' || !peer.rows ? [] : peer.rows), ...next])
    peer.space = JSON.stringify(page.space)
    if (mode !== 'update') {
      peer.next = page.cursor
      peer.paged = mode === 'append'
    }
    // manage: this helper takes pin, unpin, archive and delete (an older one ignores them, so the page offers none).
    peer.send({ kind: 'catalog', mode, query: peer.query, rows: page.rows, more: !!peer.next, manage: true,
      space: page.space, managed: '', ...receipt })
  }
  // A chat started, stopped, asked or was renamed: one lookup, for every list that shows it, searches included.
  async function follow() {
    const ids = [...touched].filter(id => typeof id === 'string' && id)
    touched.clear()
    if (!known || !ids.length || !peers.size) return
    const { data } = await rpc('thread/list', { ...scope, includedThreadIds: ids, limit: ids.length })
    const pins = files.pins()
    const rows = data.filter(t => ids.includes(t.id) && visible(t)).map(t => summary(t, known, pins))
    for (const peer of peers.values()) {
      if (!peer.rows) continue
      // It moves up into the latest ones: only the whole list knows its place.
      if (!peer.partial || (peer.query === '' && rows.some(r => peer.rows.get(r.id)?.older !== undefined || !peer.rows.has(r.id)))) listDue = 0
      if (!peer.partial) continue
      const changed = []
      for (const row of rows) {
        const old = peer.rows.get(row.id)
        const now = old && { ...row, ...('older' in old ? { older: old.older } : {}), order: old.order, pinned: old.pinned }
        if (!old || alike(now, old)) continue
        peer.rows.set(row.id, now)
        changed.push(now)
      }
      if (!changed.length) continue
      peer.send({ kind: 'catalog', mode: 'update', partial: true, query: peer.query, rows: changed, more: !!peer.next, manage: true, managed: '' })
      peer.first = undefined // The next full look compares with what was sent since, not with the last full look.
    }
  }
  async function publish(peer, page) {
    const view = peer.work.view
    const current = JSON.stringify(view)
    if (!page && peer.last === current) return
    // Another client may have finished several turns between polls. Replace the
    // previous partial turn too. A larger gap gets a fresh page and cursor.
    if (!page && peer.tail && view.latest && view.latest.id !== peer.tail) {
      page = await peer.work.history()
      const start = page.history.findIndex(turn => turn.id === peer.tail)
      if (start >= 0) page = { history: page.history.slice(start), cursor: peer.older }
    }
    const older = page ? page.cursor : peer.older
    const models = peer.work.models
    // now: this computer's clock, to tell how long the turn has been running without trusting the phone's.
    // The page says when it can put a turn together itself. Anything else gets the whole of it again.
    const patch = !page && peer.patches ? difference(peer.shown, view.latest) : undefined
    peer.send({ kind: 'view', now: Date.now(), selection: peer.selection, task: patch ? { ...view, latest: null } : view, patch,
      models: page || peer.models !== models ? models : undefined, history: page?.history, more: !!older })
    // Only once it is on its way: a failed round is repeated in full.
    Object.assign(peer, { older, models, tail: view.latest?.id, last: current, shown: view.latest })
  }
  function leave(viewer) {
    peers.delete(viewer)
  }
  function error(peer, op, note) {
    peer.send({ kind: 'error', request: op.id, selection: op.selection, note })
  }
  async function dispatch(viewer, op, send, signal) {
    if (changedAccount || signal?.aborted || typeof op?.id !== 'string' || !/^[\w-]{16,50}$/.test(op.id)) return
    if (!peers.has(viewer)) {
      peers.set(viewer, { send: message => {
        if (!signal?.aborted && !changedAccount) send(message)
      } })
    }
    const peer = peers.get(viewer)
    if (!validAction(op, signal)) return error(peer, op, '指令已过期，请核对电脑和手机的时间')
    // The page checks a quiet connection. An older helper answers the unknown selection with an error too.
    if (op.kind === 'ping') return error(peer, op, '')
    try {
      if (op.kind === 'list' || op.kind === 'more') {
        const more = op.kind === 'more'
        if (more && op.project !== undefined) {
          const page = await projectChats(op.project)
          return publishList(peer, { ...page, cursor: peer.next }, 'append')
        }
        if (more && !peer.next) return error(peer, op, '请刷新对话列表')
        if (!more) peer.query = typeof op.text === 'string' ? op.text.trim().slice(0, 120) : ''
        peer.partial = op.patches === true
        publishList(peer, await catalog(more ? peer.next : undefined, peer.query), more ? 'append' : 'replace')
        listDue = Date.now() + 15000
        return
      }
      if (op.kind === 'leave') {
        if (op.selection === peer.selection) peer.work = undefined
        return
      }
      if (Object.hasOwn(verbs, op.kind)) return await manage(peer, op, signal)
      if (op.kind === 'createProject') return await createProject(peer, op, signal)
      if (op.kind === 'open' || op.kind === 'new') {
        const fresh = op.kind === 'new'
        peer.work = undefined
        peer.selection = op.id
        peer.last = ''
        peer.shown = undefined
        peer.patches = op.patches === true
        const project = fresh && op.project !== undefined ? await resolveProject(op.project) : null
        const original = fresh && (project || !op.thread) ? null : await lookup(rpc, op.thread)
        if (signal?.aborted || changedAccount) return
        let work = !fresh && [...tasks].find(item => item.view.thread === original.id)
        if (!work) {
          work = task(project?.roots[0] ?? original?.cwd ?? cwd, rpc, reply, fresh ? '' : original.id, project, permissionChanges, threadFiles, files.held)
          tasks.add(work)
        }
        await work.loadModels(fresh ? null : original)
        const page = fresh ? { history: [] } : await work.history()
        await work.refresh()
        if (changedAccount || signal?.aborted) return
        peer.work = work
        await publish(peer, page)
        return
      }
      const work = peer.work
      if (!work || op.selection !== peer.selection) return error(peer, op, '对话已切换，请重新核对')
      if (op.kind === 'file') {
        try { await work.file(op, peer.send, signal) }
        catch { error(peer, op, op.change !== undefined ? '改动已不可用，请重新打开对话。' :
          '无法读取原件。请核对电脑上的文件是否已移动、变更或超过 20 MB。') }
        return
      }
      if (op.kind === 'earlier') {
        if (!peer.older) return error(peer, op, '已到最早一条消息')
        const page = await work.history(peer.older)
        peer.older = page.cursor
        peer.send({ kind: 'earlier', selection: peer.selection, history: page.history, more: !!peer.older })
        return
      }
      if (!['start', 'settings', 'access', 'stop', 'steer', 'decline', 'accept', 'answer'].includes(op.kind)) return
      if (op.kind === 'start' && !work.view.thread && work.view.project) {
        await resolveProject(work.view.project)
      }
      await work.refresh()
      if (signal?.aborted || changedAccount) return
      try {
        await work.apply(op, signal)
      } finally {
        if (work.view.thread) listDue = 0
        await publish(peer)
      }
    } catch {
      error(peer, op, op.kind === 'list' || op.kind === 'more' ? '无法读取对话列表，请在电脑上检查 Codex'
        : op.kind === 'createProject' ? '未能确认项目，请核对名称和文件夹后重试'
        : op.kind === 'new' || (op.kind === 'start' && !peer.work?.view.thread) ? '项目或工作目录不可用，请重新选择'
        : Object.hasOwn(verbs, op.kind) ? '无法' + verbs[op.kind] + '这条对话，请在电脑上核对'
          : '无法访问原对话，请在电脑上核对账号、目录或占用状态')
    }
  }
  async function release(work) {
    tasks.delete(work)
    await work.release().catch(() => {})
  }
  async function refresh() {
    if (changedAccount) throw Error('本机账号已变化')
    if (touched.size) await follow().catch(() => { listDue = 0 })
    if (peers.size && Date.now() >= listDue) {
      const live = [...peers.values()].filter(peer => peer.query === '')
      listDue = Date.now() + 15000
      if (live.length) {
        try {
          const page = await catalog()
          listMisses = 0
          for (const peer of live) publishList(peer, page, 'update')
        } catch (error) {
          // Keep the last list through a single failure. A closed local connection is noticed by the caller.
          if (++listMisses > 2) throw error
          listDue = Date.now() + 2000
        }
      }
    }
    for (const work of tasks) {
      const viewers = [...peers.values()].filter(peer => peer.work === work)
      if (!viewers.length) {
        await release(work)
        continue
      }
      try {
        await work.refresh(true)
        for (const peer of viewers) await publish(peer)
        work.misses = 0
      } catch {
        // One failed read is not the end of a conversation: keep it on screen and read again.
        work.misses = (work.misses ?? 0) + 1
        if (!work.ended && work.misses < 3) continue
        for (const peer of viewers) {
          peer.work = undefined
          peer.send({ kind: 'unavailable', selection: peer.selection, note: work.ended || '无法读取原对话，请刷新后重试' })
        }
        await release(work)
      }
    }
  }
  return { observe, dispatch, refresh, leave,
    get changedAccount() { return changedAccount },
    get idle() { return !peers.size && !tasks.size } }
}

// Each client has its own subscription and approval stream on the same App Server.
async function runtime(endpoint, signal, observe) {
  signal.throwIfAborted()
  const ws = new WebSocket(endpoint.url, { headers: endpoint.headers })
  const ended = new AbortController()
  const pending = new Map()
  function close() {
    if (ended.signal.aborted) return
    ended.abort()
    signal.removeEventListener('abort', close)
    ws.close()
    for (const receive of pending.values()) receive({})
  }
  signal.addEventListener('abort', close, { once: true })
  function reply(packet) {
    if (ended.signal.aborted || signal.aborted || ws.readyState !== WebSocket.OPEN) throw Error('本机已断开')
    ws.send(JSON.stringify(packet))
  }
  function rpc(method, params) {
    if (ended.signal.aborted) return Promise.reject(Error('本机已断开'))
    const id = nonce()
    return new Promise((ok, fail) => {
      const timer = setTimeout(() => pending.get(id)?.(), 12000)
      pending.set(id, packet => {
        pending.delete(id)
        clearTimeout(timer)
        if (!packet) {
          // A late start/resume could leave a subscription that the browser never saw.
          close()
          fail(Error('timeout'))
        } else if (method === 'thread/resume' && /already has an active writer/i.test(packet.error?.message)) fail(Error('active writer'))
        else if (packet.result == null) fail(Error('本机未接受操作'))
        else ok(packet.result)
      })
      try { reply({ method, params, id }) }
      catch { close() }
    })
  }
  function receive(line) {
    if (ended.signal.aborted) return
    try {
      const packet = JSON.parse(line)
      if (packet.method) observe(packet)
      else pending.get(packet.id)?.(packet)
    } catch { close() }
  }
  try {
    ws.onmessage = e => receive(e.data)
    ws.onclose = ws.onerror = close
    await once(ws, 'open', { signal: AbortSignal.any([ended.signal, AbortSignal.timeout(5000)]) })
    await rpc('initialize', {
      clientInfo: { name: 'phase_handoff', title: 'Phase', version: '1.0' },
      capabilities: { experimentalApi: true }, // Include additional permission scopes on approvals.
    })
    reply({ method: 'initialized' })
    return { rpc, reply, closed: ended.signal, close }
  } catch (error) {
    close()
    throw error
  }
}

async function local(cwd, endpoint, signal, device, wake) {
  let client
  const work = workspace(cwd, (...args) => client.rpc(...args), msg => client.reply(msg), desktopFiles(),
    device.permissionChanges === true, device.threadFiles === true)
  client = await runtime(endpoint, signal, packet => {
    work.observe(packet)
    // A question to the user or the end of a turn does not wait for the next round.
    if (packet.id != null || packet.method === 'turn/completed') wake()
    if (work.changedAccount) client?.close()
  })
  return Object.assign(work, { close: client.close, closed: client.closed })
}

// Only a helper-launched desktop receives this per-session URL. It is never sent
// to the website. Browsers set Origin, even for a cross-site loopback WebSocket.
export function desktopRequest(req, host, path) {
  return req.method === 'GET' && req.url === path && req.headers.host === host &&
    req.headers.origin === undefined && req.headers['sec-fetch-site'] === undefined &&
    req.headers.upgrade?.toLowerCase() === 'websocket' && req.headers['sec-websocket-version'] === '13' &&
    /^[a-zA-Z0-9+/]{22}==$/.test(req.headers['sec-websocket-key'])
}

// ChatGPT takes a URL, Codex requires an Authorization header. Forward only
// the WebSocket handshake fields, never the private path or browser headers.
function forwardDesktop(endpoint, client, key, first, connected) {
  const req = request(endpoint.url.replace('ws:', 'http:'), {
    agent: false,
    headers: { ...endpoint.headers, Connection: 'Upgrade', Upgrade: 'websocket',
      'Sec-WebSocket-Key': key, 'Sec-WebSocket-Version': '13' },
  })
  const end = () => client.destroy()
  req.on('error', end).once('response', end)
  client.once('end', end)
  client.once('close', () => req.destroy())
  client.setTimeout(5000, end)
  req.once('upgrade', (response, upstream, head) => {
    const accept = response.headers['sec-websocket-accept']
    upstream.on('error', end).once('close', end)
    if (client.destroyed || response.statusCode !== 101 || !accept) return upstream.destroy()
    client.once('close', () => upstream.destroy())
    client.setTimeout(0)
    client.write('HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n' +
      'Sec-WebSocket-Accept: ' + accept + '\r\n\r\n')
    if (head.length) client.write(head)
    if (first.length) upstream.write(first)
    upstream.pipe(client).pipe(upstream)
    connected()
  })
  req.end()
}

// ChatGPT for Mac starts its own server with the login shell's environment, by this same command and limit. Opened from
// the Dock we lack it: Homebrew and npx on PATH, a proxy, other providers' keys. On failure keep what we have.
export function loginEnvironment(signal, shell = userInfo().shell || '/bin/zsh') {
  const mark = '\0PHASE_ENV\0', print = "printf '\\0PHASE_ENV\\0'"
  return new Promise(done => {
    const child = execFile(shell, ['-ilc', `${print}; command env -0 || exit; ${print}; exit`], {
      signal, timeout: 5000, killSignal: 'SIGKILL', maxBuffer: 4 * 1024 * 1024,
      env: { ...process.env, DISABLE_AUTO_UPDATE: 'true', ZSH_TMUX_AUTOSTARTED: 'true', ZSH_TMUX_AUTOSTART: 'false' },
    }, (_, stdout) => {
      const [, found, end] = stdout.split(mark)
      if (end === undefined) return done(process.env)
      const env = Object.fromEntries(found.split('\0').filter(line => line.indexOf('=') > 0)
        .map(line => [line.slice(0, line.indexOf('=')), line.slice(line.indexOf('=') + 1)]))
      // The helper only supports the default Codex home and never hands over a shell's sign-in.
      for (const name of ['CODEX_HOME', 'CODEX_ACCESS_TOKEN', 'CODEX_APP_SERVER_WS_URL']) delete env[name]
      done({ ...process.env, ...env })
    })
    child.stdin?.end()
  })
}

export async function sharedServer(codex, cwd, signal, notify) {
  signal.throwIfAborted()
  const env = process.platform === 'darwin' ? await loginEnvironment(signal) : process.env
  signal.throwIfAborted()
  // Only the digest is visible to process listings. Codex chooses its own port.
  const secret = randomBytes(32).toString('base64url')
  // Release idle writers once the last subscriber leaves. Active turns stay loaded.
  const app = spawn(codex, ['app-server', '--listen', 'ws://127.0.0.1:0', '--ws-auth', 'capability-token',
    '--ws-token-sha256', createHash('sha256').update(secret).digest('hex'), '-c', 'thread_unload_delay_secs=0'], {
    cwd, env, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  })
  const endpoint = { headers: { Authorization: 'Bearer ' + secret } }
  const path = '/' + randomBytes(32).toString('base64url')
  const listener = createServer({ headersTimeout: 5000, requestTimeout: 5000 }, (_, res) => res.destroy())
  const desktops = new Set()
  let closing = false, ready = false, host, reload
  function close() {
    if (closing) return
    closing = true
    clearTimeout(reload)
    signal.removeEventListener('abort', disconnect)
    listener.close()
    listener.closeAllConnections()
    for (const client of desktops) client.destroy()
    app.kill()
  }
  function disconnect() {
    // Revoking remote access must not end a local desktop task.
    if (!desktops.size && !reload) close()
  }
  function failed() {
    if (closing) return
    close()
    if (ready && !signal.aborted) notify('error')
  }
  signal.addEventListener('abort', disconnect, { once: true })
  app.once('error', failed)
  app.once('exit', failed)
  listener.on('error', failed)
  listener.on('clientError', (_, client) => client.destroy())
  listener.on('upgrade', (req, client, head) => {
    client.on('error', () => client.destroy())
    if (!ready || closing || !desktopRequest(req, host, path)) return client.destroy()
    client.once('close', () => {
      if (!desktops.delete(client) || desktops.size || closing) return
      // ChatGPT briefly reconnects during setup, even if remote access was just revoked.
      reload = setTimeout(() => {
        reload = undefined
        if (signal.aborted) close()
      }, 1500)
      if (!signal.aborted) notify('disconnected')
    })
    forwardDesktop(endpoint, client, req.headers['sec-websocket-key'], head, () => {
      if (closing) return client.destroy()
      clearTimeout(reload)
      reload = undefined
      desktops.add(client)
      if (desktops.size === 1 && !signal.aborted) notify('connected')
    })
  })
  try {
    const lines = createInterface({ input: app.stderr, signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]) })
    for await (const line of lines) {
      const match = stripVTControlCharacters(line).match(/^\s*listening on: (ws:\/\/127\.0\.0\.1:\d+)$/)
      if (match) {
        endpoint.url = match[1]
        break
      }
    }
    app.stderr.resume()
    if (closing || !endpoint.url) throw Error('共享服务无法启动')
    const check = await runtime(endpoint, signal, () => {})
    check.close()
    if (closing) throw Error('共享服务已退出')
    listener.listen(0, '127.0.0.1')
    await once(listener, 'listening', { signal })
    host = '127.0.0.1:' + listener.address().port
    ready = true
    notify('ready', 'ws://' + host + path)
    return endpoint
  } catch (e) {
    close()
    throw e
  }
}

export function checkDevice(device, site, cwd) {
  if (!device || device.history !== true || device.site !== site || device.cwd !== cwd || !uuid.test(device.id) ||
      !validKey(device.token) || !validKey(device.key)) throw Error('请重新授权设备')
  return device
}

async function bind(site, cwd, read, signal) {
  const secret = randomBytes(32).toString('base64url')
  const hash = createHash('sha256').update(secret).digest('hex')
  output({ type: 'authorize', url: site + '/codex#authorize=' + hash })
  const url = site + '/api/codex/handoffs/claim/'
  const deadline = AbortSignal.any([signal, AbortSignal.timeout(120000)])
  let device
  while (!device) {
    await wait(2000, null, { signal: deadline })
    const response = await fetch(url, {
      method: 'POST', redirect: 'error', body: '{}',
      signal: AbortSignal.any([deadline, AbortSignal.timeout(6000)]),
      headers: { Authorization: 'Bearer ' + secret, 'Content-Type': 'application/json' },
    })
    if (response.status === 202) { await response.body?.cancel(); continue }
    if (response.status !== 200) throw Error('设备授权失败')
    const { id, token, key, member, label } = await response.json()
    device = checkDevice({ site, cwd, id, token, key, member, label, history: true, permissionChanges: true, threadFiles: true }, site, cwd)
  }
  try {
    output({ type: 'confirm', cwd, member: device.member, label: device.label })
    if ((await read()).confirm !== true) throw Error('用户取消')
    output({ type: 'bound', device })
    if ((await read()).saved !== true) throw Error('设备信息未保存')
    return device
  } catch (error) {
    await fetch(url, {
      method: 'DELETE', redirect: 'error', signal: AbortSignal.timeout(2500),
      headers: { Authorization: 'Bearer ' + device.token },
    }).catch(() => {})
    throw error
  }
}

// A change of local account invalidates browser subscriptions, not the device's site connection.
export function viewerSession(device, active, send, connect) {
  const commands = [], peers = new Map()
  let work, end, due = false
  // Something that must not wait for the next round. During a round, the next one follows at once.
  function wake() {
    due = true
    end?.()
  }
  async function rest(ms) {
    if (!due && !commands.length && !active.aborted) await new Promise(resolve => {
      const timer = setTimeout(resolve, ms)
      end = () => {
        clearTimeout(timer)
        resolve()
      }
      active.addEventListener('abort', end, { once: true })
    })
    active.removeEventListener('abort', end)
    end = undefined
    due = false
  }
  function receive({ left, viewer, command }) {
    if (left) {
      peers.get(left)?.abort()
      peers.delete(left)
      work?.leave(left)
      return
    }
    if (peers.get(viewer)?.signal.aborted) return
    if (commands.length >= 32) throw Error('待处理指令过多')
    const link = channel(device, viewer)
    if (!peers.has(viewer)) peers.set(viewer, new AbortController())
    const watch = AbortSignal.any([active, peers.get(viewer).signal])
    const publish = message => {
      if (watch.aborted) return
      for (const part of packets(message)) send({ viewer, snapshot: link.encode(part) })
    }
    commands.push([viewer, link.decode(command), publish, watch])
    wake()
  }
  async function poll() {
    try {
      if (work?.closed.aborted || work?.changedAccount) throw Error('本机连接已变化')
      if (!work && commands.length) work = await connect(wake)
      if (commands.length) await work.dispatch(...commands.shift())
      if (!commands.length) {
        await work?.refresh()
        if (work?.idle) { work.close(); work = undefined }
      }
      return commands.length > 0
    } catch {
      if (active.aborted) return
      // On account changes the browser must also forget the old conversations.
      const retry = !work?.changedAccount
      work?.close()
      work = undefined
      commands.length = 0
      // Keep old viewer IDs blocked until the relay confirms they left. Never replay in-flight commands.
      for (const [viewer, peer] of peers) {
        if (peer.signal.aborted) continue
        peer.abort()
        send({ viewer, snapshot: channel(device, viewer).encode({ kind: 'reconnect', retry }) })
      }
    }
  }
  return { receive, poll, rest }
}

async function run(device, codex, stop) {
  const { signal } = stop
  const { site, cwd, id, token } = device
  let endpoint, retry = 1000
  while (!signal.aborted) {
    status('connecting')
    const ws = new WebSocket('wss://' + site.slice(8) + '/ws/codex/' + id + '/')
    const gone = new AbortController()
    const active = AbortSignal.any([gone.signal, signal])
    let revoked = false
    const close = () => { gone.abort(); ws.close() }
    signal.addEventListener('abort', close, { once: true })
    ws.onopen = () => {
      if (!active.aborted && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ desktop: token }))
    }
    ws.onclose = e => {
      revoked = e.code === 4403
      gone.abort()
    }
    ws.onerror = close
    try {
      const [event] = await once(ws, 'message', { signal: AbortSignal.any([active, AbortSignal.timeout(10000)]) })
      if (event.data.length > 128 || JSON.parse(event.data).ready !== true) throw Error('未授权')
      const viewers = viewerSession(device, active, frame => {
        if (!active.aborted && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(frame))
      }, wake => local(cwd, endpoint, active, device, wake))
      ws.onmessage = e => {
        try {
          if (e.data.length > 13312) return close()
          viewers.receive(JSON.parse(e.data))
        } catch { close() }
      }
      if (!endpoint) {
        try {
          endpoint = await sharedServer(codex, cwd, signal, (state, url) => {
            output({ type: 'desktop', state, url })
            if (state === 'error') stop.abort()
          })
        } catch {
          if (!signal.aborted) output({ type: 'desktop', state: 'error' })
          return
        }
      }
      if (!active.aborted) {
        status('online')
        retry = 1000
      }
      while (!active.aborted && ws.readyState === WebSocket.OPEN) {
        if (!await viewers.poll()) await viewers.rest(700)
      }
    } catch {
      // Disconnects only trigger a fresh selection. Never queue a command for the next connection.
    } finally {
      signal.removeEventListener('abort', close)
      close()
    }
    if (revoked) return status('revoked')
    if (!signal.aborted) status('offline')
    await wait(retry, null, { signal })
    retry = Math.min(30000, retry * 2)
  }
}

// The Mac helper starts ChatGPT's own Resources/cua_node/bin/node. Keep the CLI in that same bundle.
export function bundledCLI(codex, platform = process.platform, node = process.execPath) {
  if (typeof codex !== 'string' || !isAbsolute(codex)) return false
  if (platform !== 'darwin') return basename(codex).toLowerCase() === 'codex.exe'
  return node.endsWith('/Contents/Resources/cua_node/bin/node') &&
    codex === resolve(dirname(node), '../../codex-cli/CodexCLI.app/Contents/MacOS/codex')
}

async function main() {
  const input = createInterface({ input: process.stdin })
  const stop = new AbortController()
  input.once('close', () => stop.abort())
  process.stdout.once('error', () => stop.abort())
  const lines = input[Symbol.asyncIterator]()
  const read = async (first = false) => {
    const { value } = await lines.next()
    // .NET Framework may preface the redirected input pipe with a BOM on code page 65001.
    return JSON.parse(first ? value.replace(/^\uFEFF/, '') : value)
  }
  try {
    const { site, codex, cwd: folder, device: saved } = await read(true)
    if (new URL(site).origin !== site || !site.startsWith('https://') || !bundledCLI(codex) ||
        !isAbsolute(folder)) throw Error('配置有误')
    const cwd = realpathSync.native(folder)
    if (!statSync(cwd).isDirectory() || Buffer.byteLength(cwd) > 2048) throw Error('目录无效')
    const device = saved ? checkDevice(saved, site, cwd) : await bind(site, cwd, read, stop.signal)
    await run(device, codex, stop)
  } catch {
    if (!stop.signal.aborted) status('error', '无法连接，请核对站点、工作目录和 ChatGPT 版本后重试')
  } finally {
    stop.abort()
    input.close()
    process.stdin.unref?.()
    process.stdout.end()
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  await main()
}
