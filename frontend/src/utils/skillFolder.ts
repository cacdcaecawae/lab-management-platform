import { unzipSync, zipSync } from 'fflate'
import type { DroppedFile } from './dropped'

// A skill as people keep it on their computer: a folder, or a zip of one, with SKILL.md and whatever that mentions.
export interface SkillFolder {
  name: string
  description: string
  text: string // SKILL.md without its header
  files: Record<string, Uint8Array<ArrayBuffer>> // beside SKILL.md, by their path from it
  personal: string[] // files that name a place on this computer or hold a key
}

const LIMIT = 50 * 1024 ** 2 // the server's own
const TOO_LARGE = '文件加起来超过 50 MB'
const JUNK = /(^|\/)(__pycache__|__MACOSX|\.git|\.DS_Store|Thumbs\.db|desktop\.ini|node_modules)(\/|$)|\.pyc$/
const PERSONAL = /(?<![A-Za-z])[A-Za-z]:[\\/]{1,2}[^\s\\/]|\/(?:Users|home)\/\w|\bsk-[\w-]{20,}|PRIVATE KEY-----/

const utf8 = (data: Uint8Array) => {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(data)
  } catch {
    return undefined
  }
}

// Windows packs Chinese names as GBK and does not say so; fflate then hands out one character per byte.
function zipName(name: string) {
  if (!/[\u0080-\u00ff]/.test(name) || /[^\u0000-\u00ff]/.test(name)) return name.replaceAll('\\', '/')
  const raw = Uint8Array.from(name, (c) => c.charCodeAt(0))
  return (utf8(raw) ?? new TextDecoder('gb18030').decode(raw)).replaceAll('\\', '/')
}

/** One field of the YAML header: plain, quoted, or folded over several lines. Only a proposal, shown in the form. */
function field(head: string, name: string) {
  const found = head.match(new RegExp(`^${name}:[ \\t]*(.*(?:\\n(?:[ \\t]+.*|(?=\\n)))*)`, 'm'))?.[1] ?? ''
  const value = found.replace(/^[|>][+-]?[ \t]*(?=\n|$)/, '').split('\n').map((line) => line.trim()).join(' ').trim()
  if (/^'.*'$/.test(value)) return value.slice(1, -1).replaceAll("''", "'")
  if (!/^".*"$/.test(value)) return value
  try {
    return String(JSON.parse(value))
  } catch {
    return value.slice(1, -1)
  }
}

export const skillName = (raw: string) =>
  raw.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').replace(/^phase-/, '').slice(0, 58).replace(/-$/, '')

export async function readSkillFolder(picked: DroppedFile[]): Promise<SkillFolder> {
  let all: [string, Uint8Array][]
  if (picked.length === 1 && /\.(zip|skill)$/i.test(picked[0]!.file.name)) {
    let size = 0
    const entries = unzipSync(new Uint8Array(await picked[0]!.file.arrayBuffer()), {
      filter: (f) => !f.name.endsWith('/') && !JUNK.test(f.name) && (size += f.originalSize) < LIMIT })
    if (size >= LIMIT) throw new Error(TOO_LARGE)
    all = Object.entries(entries).map(([name, data]) => [zipName(name), data])
  } else {
    const kept = picked.map(({ file, path }) => ({ file, path: path || file.name })).filter(({ path }) => !JUNK.test(path))
    if (kept.reduce((sum, { file }) => sum + file.size, 0) >= LIMIT) throw new Error(TOO_LARGE)
    all = await Promise.all(kept.map(async ({ file, path }): Promise<[string, Uint8Array]> => [path, new Uint8Array(await file.arrayBuffer())]))
  }
  const depth = (path: string) => path.split('/').length
  const main = all.filter(([path]) => /(^|\/)skill\.md$/i.test(path)).sort(([a], [b]) => depth(a) - depth(b))[0]
  if (!main) throw new Error('文件夹里没有 SKILL.md')
  const source = utf8(main[1])?.replace(/^\uFEFF/, '').replaceAll('\r\n', '\n')
  if (source === undefined) throw new Error('SKILL.md 不是 UTF-8 编码')
  const root = main[0].slice(0, -'SKILL.md'.length)
  const files = Object.fromEntries(all.filter(([path]) => path !== main[0] && path.startsWith(root))
    .map(([path, data]) => [path.slice(root.length), new Uint8Array(data)]))
  const [whole = '', head = ''] = source.match(/^---\n([\s\S]*?)\n---[ \t]*(?:\n|$)/) ?? []
  return {
    name: skillName(field(head, 'name') || root.split('/').at(-2) || ''),
    description: field(head, 'description'),
    text: source.slice(whole.length).replace(/^\n+/, ''),
    files,
    personal: [main, ...Object.entries(files)].filter(([, data]) => data.length < 1024 ** 2 && PERSONAL.test(utf8(data) ?? ''))
      .map(([path]) => path === main[0] ? 'SKILL.md' : path),
  }
}

export const packed = (files: SkillFolder['files']) => new Blob([zipSync(files)], { type: 'application/zip' })
