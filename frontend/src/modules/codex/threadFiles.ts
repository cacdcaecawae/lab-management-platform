import { Unzip, UnzipInflate } from 'fflate'
import { decodePreviewText, isDelimitedFile, parseDelimitedRows, previewKindOf } from '@/utils/preview'

export function fileKind(name: string) {
  if (/\.docx$/i.test(name)) return 'Word'
  if (isDelimitedFile(name)) return '表格'
  if (/\.svg$/i.test(name) || previewKindOf(name) === 'image') return '图片'
  if (previewKindOf(name) === 'pdf') return 'PDF'
  return /\.(txt|md)$/i.test(name) ? '文本' : '代码'
}

type Paragraph = { text: string; heading?: boolean; rows?: string[][] }

// Inflate just the document body. ZIP headers alone cannot bound the expanded size.
function word(raw: Uint8Array): Paragraph[] {
  const xml: Uint8Array[] = []
  let size = 0, complete = false
  const zip = new Unzip(file => {
    if (file.name !== 'word/document.xml') return
    file.ondata = (err, chunk, final) => {
      if (err || complete || (size += chunk.length) > 3 * 1024 * 1024) throw Error()
      xml.push(chunk)
      complete = final
    }
    file.start()
  })
  zip.register(UnzipInflate)
  for (let i = 0; i < raw.length && !complete; i += 2048) {
    zip.push(raw.subarray(i, i + 2048), i + 2048 >= raw.length)
  }
  if (!complete) throw Error()
  const bytes = new Uint8Array(size)
  let start = 0
  for (const chunk of xml) { bytes.set(chunk, start); start += chunk.length }
  const source = new TextDecoder().decode(bytes)
  if (/<!DOCTYPE/i.test(source)) throw Error()
  const doc = new DOMParser().parseFromString(source, 'application/xml')
  const body = doc.getElementsByTagNameNS('*', 'body')[0]
  if (!body || doc.querySelector('parsererror')) throw Error()
  const children = (node: Element, tag: string) => [...node.children].filter(c => c.localName === tag)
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

export function preview(name: string, data: Uint8Array<ArrayBuffer>) {
  const kind = fileKind(name)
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
