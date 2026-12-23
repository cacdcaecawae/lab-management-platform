import { Unzip, UnzipInflate, type UnzipFile } from 'fflate'
import { decodePreviewText, isDelimitedFile, parseDelimitedRows, previewKindOf } from '@/utils/preview'

export function fileKind(name: string) {
  if (/\.docx$/i.test(name)) return 'Word'
  if (/\.xlsx$/i.test(name) || isDelimitedFile(name)) return '表格'
  if (/\.svg$/i.test(name) || previewKindOf(name) === 'image') return '图片'
  if (previewKindOf(name) === 'pdf') return 'PDF'
  return /\.(txt|md)$/i.test(name) ? '文本' : '代码'
}

type Paragraph = { text: string; heading?: boolean; rows?: string[][] }

function unzip(raw: Uint8Array, each: (file: UnzipFile) => void) {
  let entries = 0
  const zip = new Unzip(file => {
    if (++entries > 4000) throw Error()
    each(file)
  })
  zip.register(UnzipInflate)
  for (let i = 0; i < raw.length; i += 2048) {
    zip.push(raw.subarray(i, i + 2048), i + 2048 >= raw.length)
  }
}

// Throws for a document that is too large to lay out here. Counts what it really unpacks to: headers can lie.
export function checkWord(raw: Uint8Array) {
  let text = 8 * 1024 * 1024, all = 80 * 1024 * 1024
  unzip(raw, file => {
    const picture = /\.(?:png|jpe?g|gif|bmp|tiff?|webp|svg|emf|wmf|wdp|odttf|bin)$/i.test(file.name)
    file.ondata = (err, chunk) => {
      if (!picture) text -= chunk.length
      all -= chunk.length
      if (err || text < 0 || all < 0) throw Error()
    }
    file.start()
  })
}

// Bound the bytes actually inflated across the selected parts, regardless of ZIP headers.
function office(raw: Uint8Array, include: RegExp, limit: number) {
  const parts = new Map<string, XMLDocument>()
  unzip(raw, file => {
    if (!include.test(file.name)) return
    if (parts.has(file.name) || parts.size >= 40) throw Error()
    const decoder = new TextDecoder('utf-8', { fatal: true })
    let xml = ''
    file.ondata = (err, chunk, final) => {
      if (err || (limit -= chunk.length) < 0) throw Error()
      xml += decoder.decode(chunk, { stream: !final })
      if (!final) return
      if (/<!DOCTYPE/i.test(xml)) throw Error()
      const doc = new DOMParser().parseFromString(xml, 'application/xml')
      if (doc.querySelector('parsererror')) throw Error()
      parts.set(file.name, doc)
    }
    file.start()
  })
  return parts
}

const children = (node: Element, tag: string) => [...node.children].filter(c => c.localName === tag)

function word(raw: Uint8Array): Paragraph[] {
  const doc = office(raw, /^word\/document\.xml$/, 3 * 1024 * 1024).get('word/document.xml')
  const body = doc?.getElementsByTagNameNS('*', 'body')[0]
  if (!body) throw Error()
  function text(node: Element) {
    let result = '', paragraph = false
    for (const el of node.querySelectorAll('*')) {
      if (el.localName === 'p') {
        if (paragraph) result += '\n'
        paragraph = true
      } else if (el.localName === 't') result += el.textContent
      else if (el.localName === 'tab' && el.parentElement?.localName === 'r') result += '\t'
      else if (el.localName === 'br' || el.localName === 'cr') result += '\n'
    }
    return result
  }
  const content: Paragraph[] = []
  for (const block of body.children) {
    if (block.localName === 'p') {
      const style = block.getElementsByTagNameNS('*', 'pStyle')[0]?.getAttribute('w:val')
      content.push({ text: text(block), heading: /^(Title|Heading|标题)/i.test(style || '') })
    } else if (block.localName === 'tbl') {
      const rows = children(block, 'tr').map(row => children(row, 'tc').map(text))
      content.push({ text: rows.map(row => row.join('\t')).join('\n'), rows })
    }
  }
  if (!content.some(p => p.text.trim())) throw Error()
  return content
}

function workbook(raw: Uint8Array) {
  const parts = office(raw, /^xl\/(?:workbook\.xml|_rels\/workbook\.xml\.rels|sharedStrings\.xml|worksheets\/[^/]+\.xml)$/, 6 * 1024 * 1024)
  const book = parts.get('xl/workbook.xml'), rels = parts.get('xl/_rels/workbook.xml.rels')
  if (!book || !rels) throw Error()
  const sheets = [...book.getElementsByTagNameNS('*', 'sheet')].filter(s => (s.getAttribute('state') ?? 'visible') === 'visible')
  if (!sheets.length || sheets.length > 32) throw Error()
  const targets = new Map<string, string>()
  for (const rel of rels.documentElement.children) {
    const id = rel.getAttribute('Id'), target = rel.getAttribute('Target')
    if (id && target && rel.getAttribute('TargetMode') !== 'External') {
      targets.set(id, target.startsWith('/') ? target.slice(1) : 'xl/' + target.replace(/^\.\//, ''))
    }
  }
  // Phonetic guides (rPh) have their own text nodes, separate from the cell value.
  const text = (el?: Element) => el ? [...el.children].map(part => {
    if (part.localName === 't') return part.textContent
    if (part.localName === 'r') return children(part, 't').map(t => t.textContent).join('')
    return ''
  }).join('') : ''
  const strings = parts.get('xl/sharedStrings.xml')
  const shared = strings ? children(strings.documentElement, 'si').map(text) : []
  // Shared strings can expand repeatedly. Sparse coordinates must not allocate arbitrary arrays.
  let remaining = 1024 * 1024
  return sheets.flatMap(sheet => {
    const name = sheet.getAttribute('name')
    const id = [...sheet.attributes].find(a => a.localName === 'id')?.value
    const target = id && targets.get(id)
    // A chart on its own sheet has no cells.
    if (target?.startsWith('xl/chartsheets/')) return []
    const data = target?.startsWith('xl/worksheets/') && parts.get(target)?.getElementsByTagNameNS('*', 'sheetData')[0]
    if (!name || !data) throw Error()
    const rows: string[][] = []
    let width = 0, clipped = false
    for (const row of children(data, 'row')) {
      const r = Number(row.getAttribute('r') ?? rows.length + 1)
      if (!Number.isInteger(r) || r <= rows.length || r > 1048576) throw Error()
      if (r > 500) { clipped = true; break }
      while (rows.length < r) rows.push([])
      const cells = rows[r - 1]!
      for (const cell of children(row, 'c')) {
        const address = cell.getAttribute('r')
        if (address) {
          const match = /^([A-Z]{1,3})(\d+)$/.exec(address)
          if (!match || Number(match[2]) !== r) throw Error()
          const column = [...match[1]!].reduce((n, c) => n * 26 + c.charCodeAt(0) - 64, 0)
          if (column <= cells.length || column > 16384) throw Error()
          if (column > 50) { clipped = true; break }
          while (cells.length < column - 1) cells.push('')
        }
        if (cells.length >= 50) { clipped = true; break }
        const type = cell.getAttribute('t'), cached = children(cell, 'v')[0], value = cached?.textContent ?? ''
        const shown = type === 'inlineStr' ? text(children(cell, 'is')[0])
          : type === 'str' && cached ? value
          : !value ? (children(cell, 'f').length ? '未缓存' : '')
          : type === 's' ? shared[Number(value)] : type === 'b' ? (value === '1' ? 'TRUE' : 'FALSE') : value
        if (shown === undefined || (remaining -= shown.length) < 0) throw Error()
        cells.push(shown)
      }
      width = Math.max(width, cells.length)
    }
    for (const row of rows) while (row.length < width) row.push('')
    return [{ name, rows, clipped }]
  })
}

export function preview(name: string, data: Uint8Array<ArrayBuffer>) {
  const kind = fileKind(name)
  if (/\.xlsx$/i.test(name)) return { sheets: workbook(data) }
  if (kind === 'Word') {
    const paragraphs = word(data)
    return { paragraphs, text: paragraphs.map(p => p.text).join('\n') }
  }
  if (kind === '图片' || kind === 'PDF') return {}
  const truncated = data.length > 128 * 1024
  const text = decodePreviewText(data.subarray(0, 128 * 1024), truncated)
  const delimiter = isDelimitedFile(name)
  const rows = delimiter && !truncated ? parseDelimitedRows(text, delimiter) : null
  return { text, truncated, rows: rows?.length && rows.length <= 500 && rows.every(r => r.length <= 50) ? rows : null }
}
