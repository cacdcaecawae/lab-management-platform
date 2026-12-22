<script setup lang="ts">
import { h, type VNode } from 'vue'
import { CopyDocument } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { copyText } from '@/utils/clipboard'
import { highlight } from '@/utils/highlight'
import AnswerFormula from './AnswerFormula.vue'

type LocalFile = { id: string; name: string; refs?: string[] }
const source = defineProps<{ text: string; live?: boolean; files?: LocalFile[] }>()
const emit = defineEmits<{ preview: [file: LocalFile] }>()

// Deliberately render a small, inert subset. No HTML, embeds or remote images from model output; links only to
// http(s), opened in a new tab. Local citations can only open files the computer has offered for this turn.
// One level of parentheses belongs to the address (wiki/Stress_(mechanics)); an unmatched one is the text's own.
const stop = '\\s<>"\'`，。、；：！？）】」()'
const paren = '\\([^' + stop + ']*\\)'
// A price followed by prose (e.g. $20，公式为$x$) must not consume the next opening delimiter.
const math = /(?<!\\)\\\(.+?\\\)|(?<![\\$])\$(?![\s$]|\d[\d.,]*(?:[，。、；：！？\u3400-\u9fff]|\|\$))(?:[^\\$\n]|\\.)+?(?<!\s)\$(?![\d$])/
const formula = new RegExp('(' + math.source + ')')
const token = new RegExp('(' + math.source + '|\\*\\*[^*]+\\*\\*|`[^`]+`|\\[[^\\]\\n]+\\]\\((?:<[^>\\n]+>|(?:[^\\s()]|\\([^\\s()]*\\))+)\\)|' +
  'https?://(?:[^' + stop + ']|' + paren + ')*(?:[^' + stop + '.,;:!?]|' + paren + '))', 'g')
const link = (href: string, text: string) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text)
const inline = (line: string) => line.split(token).map((piece, index) => {
  if (index % 2 === 0) return piece
  if (piece.startsWith('\\(') || piece.startsWith('$')) return h(AnswerFormula, { raw: piece })
  // Bold text stays plain but for its formulas.
  if (piece.startsWith('**')) return h('strong', piece.slice(2, -2).split(formula).map((part, i) => i % 2 ? h(AnswerFormula, { raw: part }) : part))
  if (piece.startsWith('`')) return h('code', piece.slice(1, -1))
  const named = piece.match(/^\[([^\]]+)\]\(<?(.+?)>?\)$/)
  if (!named) return link(piece, piece)
  if (/^https?:\/\//.test(named[2]!)) return link(named[2]!, named[1]!)
  const file = source.files?.find(f => f.refs?.includes(named[2]!))
  if (file) return h('button', { type: 'button', class: 'open-file', title: file.name, onClick: () => emit('preview', file) }, named[1])
  return h('span', { class: 'file-ref', title: named[2] }, named[1])
})
// The line the model is still writing: close its open ** or ` and drop a half-typed marker, so `为 **52` shows
// bold 52 instead of the raw stars. Finished answers render as written.
function settle(line: string) {
  const done = [...line.matchAll(/\*\*[^*]+\*\*|`[^`]+`/g)].at(-1)
  const cut = done ? done.index + done[0].length : 0
  const tail = line.slice(cut).replace(/[*`]+$/, '')
  const open = tail.match(/\*\*|`/)
  if (!open) return line.slice(0, cut) + tail
  const inner = tail.slice(open.index! + open[0].length)
  return line.slice(0, cut) + tail.slice(0, open.index) + (inner ? open[0] + inner + open[0] : '')
}
function cells(line: string) {
  const result = ['']
  // TeX owns its bars and escapes, including \| for a norm and \\ between matrix rows.
  for (const [i, part] of line.trim().slice(1, -1).split(formula).entries()) {
    if (i % 2) result[result.length - 1] += part
    else for (const token of part.match(/\\[|\\]|[^\\|]+|./g) ?? []) {
      if (token === '|') result.push('')
      else result[result.length - 1] += token.startsWith('\\') && token.length === 2 ? token.slice(1) : token
    }
  }
  return result
}
const code = (language: string, text: string) => h('div', { class: 'code-block' }, [
  h('div', { class: 'code-head' }, [
    h('span', language),
    h(IconButton, { icon: CopyDocument, label: '复制代码', onClick: () => copyText(text) }),
  ]),
  h('pre', { tabindex: 0 }, highlight(text, language).map(token => token.kind ? h('span', { class: token.kind }, token.text) : token.text)),
])

const listItem = /^\s*([-*+]|\d+[.)])\s+(.*)$/

const blocks = (props: { value: string; live?: boolean }) => {
  const lines = props.value.split(/\r?\n/)
  const nodes: VNode[] = []
  for (let i = 0; i < lines.length; i++) {
    let line = lines[i]
    const start = line.trimStart().slice(0, 2)
    if (start === '\\[' || start === '$$') {
      const end = start === '\\[' ? '\\]' : '$$'
      // It ends at the first closing mark: a full stop or more text may follow on that line.
      let last = i, at = line.indexOf(end, line.indexOf(start) + 2)
      while (at < 0 && ++last < lines.length && !/^\s*(?:`{3}|~{3}|\\\[)/.test(lines[last])) at = lines[last].indexOf(end)
      if (at >= 0) {
        nodes.push(h(AnswerFormula, { raw: [...lines.slice(i, last), lines[last].slice(0, at + 2)].join('\n').trim(), block: true }))
        lines[last] = lines[last].slice(at + 2)
        i = /^[\s，。、；,.;]*$/.test(lines[last]) ? last : last - 1
        continue
      }
      if (props.live && last === lines.length) {
        nodes.push(h('div', { class: 'pending-formula', role: 'status', 'aria-label': '正在排版公式' }))
        break
      }
    }
    const fence = line.trimStart().match(/^(`{3,}|~{3,})(.*)/)
    if (fence) {
      const begin = ++i
      while (i < lines.length) {
        const close = lines[i].trim()
        if (close.startsWith(fence[1]) && /^(`+|~+)$/.test(close)) break
        i++
      }
      nodes.push(code(fence[2].trim().split(/\s/)[0], lines.slice(begin, i).join('\n')))
    } else if (/^\|.*\|\s*$/.test(line) && /^\|[-: |]+\|\s*$/.test(lines[i + 1] ?? '')) {
      const row = (s: string, tag: string) => h('tr', cells(s).map(c => h(tag, inline(c.trim()))))
      const rows: VNode[] = []
      i++
      while (/^\|.*\|\s*$/.test(lines[i + 1] ?? '')) rows.push(row(lines[++i], 'td'))
      nodes.push(h('div', { class: 'table-scroll', tabindex: 0 }, h('table', [h('thead', [row(line, 'th')]), h('tbody', rows)])))
    } else if (props.live && line.startsWith('|') && lines.slice(i).every(l => l.startsWith('|'))) {
      break // a table header or row still arriving
    } else if (/^>\s/.test(line)) {
      const quote: VNode[] = []
      while (i < lines.length && /^>\s/.test(lines[i])) quote.push(h('p', inline(lines[i++].slice(2))))
      i--
      nodes.push(h('blockquote', quote))
    } else if (/^(?:-{3,}|\*{3,})\s*$/.test(line)) {
      nodes.push(h('hr'))
    } else if (listItem.test(line)) {
      // Consecutive items form one list (no gaps between them); a change of bullet kind starts a new one.
      const ordered = /^\s*\d/.test(line)
      const items: VNode[] = []
      for (; i < lines.length; i++) {
        const item = lines[i].match(listItem)
        if (!item || /^\s*\d/.test(lines[i]) !== ordered) { i--; break }
        items.push(h('li', inline(props.live && i === lines.length - 1 ? settle(item[2]!) : item[2]!)))
      }
      nodes.push(ordered ? h('ol', { start: parseInt(line) }, items) : h('ul', items))
    } else {
      if (props.live && i === lines.length - 1) line = settle(line)
      if (/^#{1,6}\s/.test(line)) nodes.push(h('h3', { class: /^#{1,2}\s/.test(line) ? 'major' : '' }, inline(line.replace(/^#+\s+/, ''))))
      else if (line.trim()) nodes.push(h('p', inline(line)))
    }
  }
  return nodes
}
</script>

<template>
  <div class="answer"><component :is="blocks" :value="text" :live="live" /></div>
</template>

<style scoped>
.answer { line-height: 1.8; overflow-wrap: anywhere; min-width: 0; }
.answer :deep(.pending-formula) { height: 3em; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
.answer :deep(blockquote) { margin: 12px 0; padding-left: 12px; border-left: 3px solid var(--lab-border); color: var(--lab-text-2); }
.answer :deep(hr) { border: 0; border-top: 1px solid var(--lab-border); margin: 18px 0; }
.answer :deep(p) { margin: 12px 0; white-space: pre-wrap; text-wrap: pretty; }
.answer :deep(h3) { margin: 22px 0 10px; line-height: 1.45; font-size: var(--lab-heading); }
.answer :deep(h3.major) { font-size: 1.25em; letter-spacing: -.02em; }
.answer :deep(> :first-child) { margin-top: 0; }
.answer :deep(> :last-child) { margin-bottom: 0; }
.answer :deep(:is(ul, ol)) { margin: 8px 0; padding-left: 1.4em; }
.answer :deep(li) { margin: 2px 0; white-space: pre-wrap; }
.answer :deep(pre), .answer :deep(code), .answer :deep(.code-block) { background: var(--lab-bg); font-family: var(--lab-mono); border-radius: var(--lab-radius); }
.answer :deep(pre) { overflow: auto; padding: 12px; }
.answer :deep(code) { padding: 0 4px; }
.answer :deep(a) { color: var(--lab-link); text-decoration: none; }
.answer :deep(a:hover) { text-decoration: underline; }
.answer :deep(.file-ref) { font-family: var(--lab-mono); font-size: .92em; padding: 0 4px; border-radius: 4px; background: var(--lab-bg); }
.answer :deep(.open-file) { background: none; border: 0; padding: 0; color: var(--lab-selected-fg); font: inherit;
  cursor: pointer; max-width: 100%; overflow-wrap: anywhere; text-align: start; }
.answer :deep(.open-file:hover) { text-decoration: underline; }
.answer :deep(.code-block) { margin: 12px 0; border-radius: var(--lab-radius-lg); overflow: hidden; }
.answer :deep(.code-block pre) { margin: 0; padding-top: 0; }
.answer :deep(.code-head) { display: flex; align-items: center; justify-content: space-between; padding: 4px 4px 0 12px; font-family: var(--lab-font); font-size: var(--lab-caption); color: var(--lab-text-3); }
/* Each colour keeps at least 4.5:1 on the code background (--lab-bg). */
.answer :deep(.code-block .comment) { color: var(--lab-text-3); font-style: italic; }
.answer :deep(.code-block .string) { color: var(--el-color-success); }
.answer :deep(.code-block .number) { color: var(--el-color-warning); }
.answer :deep(.code-block .keyword) { color: var(--lab-reasoning); }
.answer :deep(.table-scroll) { max-width: 100%; overflow-x: auto; margin: 12px 0; }
.answer :deep(table) { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
.answer :deep(th), .answer :deep(td) { text-align: left; vertical-align: top; border-bottom: 1px solid var(--lab-border);
  line-height: 1.55; padding: 10px; min-width: 4.5em; }
.answer :deep(th) { font-weight: 600; white-space: nowrap; }
.answer :deep(:is(th, td):first-child) { padding-left: 0; }
.answer :deep(:is(th, td):last-child) { padding-right: 0; }
@media (max-width: 768px) {
  .answer :deep(table) { font-size: var(--el-font-size-base); }
  .answer :deep(:is(th, td)) { padding-inline: 6px; }
}
</style>
