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
// *a* and _a_ need a word edge outside and none inside: 2 * 3 * 4, snake_case_name and 报告_v2_最终.docx stay as they are.
const slanted = '(?<![\\w*])\\*(?![\\s*])[^*\\n]+(?<!\\s)\\*(?![\\w*])|(?<![\\p{L}\\p{N}_])_(?![\\s_])[^_\\n]+(?<!\\s)_(?![\\p{L}\\p{N}_])'
const token = new RegExp('(' + math.source + '|\\*\\*(?:[^*]|(?<!\\*)\\*(?!\\*))+\\*\\*|`[^`]+`|~~[^~\\n]+~~|' + slanted + '|!?\\[[^\\]\\n]+\\]\\((?:<[^>\\n]+>|(?:[^\\s()]|\\([^\\s()]*\\))+)\\)|' +
  'https?://(?:[^' + stop + ']|' + paren + ')*(?:[^' + stop + '.,;:!?]|' + paren + '))', 'gu')
const link = (href: string, text: string | (string | VNode)[]) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text)
const named = (text: string) => text.split(/(`[^`]+`)/).map((part, i) => i % 2 ? h('code', part.slice(1, -1)) : part)
const inline = (line: string): (string | VNode)[] => line.split(token).map((piece, index) => {
  if (index % 2 === 0) return piece
  if (piece.startsWith('\\(') || piece.startsWith('$')) return h(AnswerFormula, { raw: piece })
  if (piece.startsWith('**')) return h('strong', inline(piece.slice(2, -2)))
  if (piece.startsWith('~~')) return h('del', inline(piece.slice(2, -2)))
  if (/^[*_]/.test(piece)) return h('em', inline(piece.slice(1, -1)))
  if (piece.startsWith('`')) return h('code', piece.slice(1, -1))
  const target = piece.match(/^!?\[([^\]]+)\]\(<?(.+?)>?\)$/)
  if (!target) return link(piece, piece)
  const [, text, href] = target as unknown as [string, string, string]
  if (/^https?:\/\//.test(href)) return link(href, named(text))
  const file = source.files?.find(f => f.refs?.includes(href))
  if (file) return h('button', { type: 'button', class: 'open-file', title: file.name, onClick: () => emit('preview', file) }, named(text))
  return h('span', { class: 'file-ref', title: href }, named(text))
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
  for (const [i, part] of line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(formula).entries()) {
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

const listItem = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/
const divider = /^\s*\|?(?:\s*:?-+:?\s*\|)+(?:\s*:?-+:?)?\s*$/
const indent = (line: string) => line.length - line.trimStart().length
const outdent = (lines: string[], by: number) => lines.map(line => line.slice(Math.min(by, indent(line)))).join('\n')

// Where the content of a list item starts: at its least indented line. Only code in a fence may stand further left.
const inset = (lines: string[], base: number) => Math.min(...lines.filter(l => l.trim()).map(indent).filter(n => n >= base + 2))

// The lines under a list item: indented further, blank ones between them, and a whole fenced block.
function under(lines: string[], from: number, base: number) {
  let end = from, fence = ''
  for (let i = from; i < lines.length; i++) {
    const line = lines[i]!, mark = line.trimStart().match(/^(?:`{3,}|~{3,})/)?.[0]
    if (!fence && line.trim() && indent(line) < base + 2) break
    if (mark && !fence) fence = mark
    else if (mark?.startsWith(fence)) fence = ''
    if (line.trim()) end = i + 1
  }
  return end
}

const blocks = (props: { value: string; live?: boolean }): VNode[] => {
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
      nodes.push(code(fence[2].trim().split(/\s/)[0], outdent(lines.slice(begin, i), indent(line))))
    } else if (line.includes('|') && divider.test(lines[i + 1] ?? '')) {
      const row = (s: string, tag: string) => h('tr', cells(s).map(c => h(tag, inline(c.trim()))))
      const rows: VNode[] = []
      i++
      while (lines[i + 1]?.includes('|')) {
        const next = lines[++i]!
        // The row still arriving waits for its closing bar.
        if (props.live && i === lines.length - 1 && /^\s*\|/.test(next) && !/\|\s*$/.test(next)) break
        rows.push(row(next, 'td'))
      }
      nodes.push(h('div', { class: 'table-scroll', tabindex: 0 }, h('table', [h('thead', [row(line, 'th')]), h('tbody', rows)])))
    } else if (props.live && /^\s*\|/.test(line) && lines.slice(i).every(l => /^\s*\|/.test(l))) {
      break // a table header or row still arriving
    } else if (/^>\s/.test(line)) {
      const quote: VNode[] = []
      while (i < lines.length && /^>\s/.test(lines[i])) quote.push(h('p', inline(lines[i++].slice(2))))
      i--
      nodes.push(h('blockquote', quote))
    } else if (/^(?:-{3,}|\*{3,})\s*$/.test(line)) {
      nodes.push(h('hr'))
    } else if (listItem.test(line)) {
      // Items of one kind form one list, with a blank line between them or not. What is indented belongs to its item.
      const ordered = /^\s*\d/.test(line), base = indent(line)
      const items: VNode[] = []
      for (let next = i; next < lines.length; next++) {
        const item = lines[next]!.match(listItem)
        if (!lines[next]!.trim()) continue
        if (!item || /^\d/.test(item[2]!) !== ordered) break
        const end = under(lines, next + 1, base), inner = lines.slice(next + 1, end)
        const task = item[3]!.match(/^\[([ xX])\]\s+(.*)$/), text = task ? task[2]! : item[3]!
        const live = props.live && end === lines.length
        items.push(h('li', { class: task && 'task' }, [
          task && h('input', { type: 'checkbox', disabled: true, checked: task[1] !== ' ', 'aria-label': task[1] === ' ' ? '未完成' : '已完成' }),
          ...inline(live && !inner.length ? settle(text) : text),
          ...(inner.length ? blocks({ value: outdent(inner, inset(inner, base)), live }) : []),
        ]))
        i = next = end - 1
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
.answer { line-height: 1.625; overflow-wrap: anywhere; min-width: 0; }
.answer :deep(.pending-formula) { height: 3em; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
.answer :deep(blockquote) { margin: 12px 0; padding-left: 12px; border-left: 3px solid var(--lab-border); color: var(--lab-text-2); }
.answer :deep(hr) { border: 0; border-top: 1px solid var(--lab-border); margin: 32px 0; }
.answer :deep(p) { margin: 16px 0; white-space: pre-wrap; text-wrap: pretty; }
.answer :deep(h3) { margin: 24px 0 8px; line-height: 1.4; font-size: 1.125em; }
.answer :deep(h3.major) { font-size: 1.5em; margin-top: 32px; }
.answer :deep(h3 + p) { margin-top: 0; }
/* Doubled to outrank the heading margins above. */
.answer :deep(> *:first-child:first-child) { margin-top: 0; }
.answer :deep(> *:last-child:last-child) { margin-bottom: 0; }
.answer :deep(:is(ul, ol)) { margin: 16px 0; padding-left: 1.75em; }
.answer :deep(li :is(ul, ol)) { margin: 0; }
.answer :deep(li) { padding-left: .15em; white-space: pre-wrap; }
.answer :deep(li > p) { margin: 8px 0; }
.answer :deep(li.task) { list-style: none; }
.answer :deep(li.task > input) { margin: 0 .5em 0 -1.45em; vertical-align: -.1em; }
.answer :deep(pre), .answer :deep(code), .answer :deep(.code-block) { background: var(--lab-bg-code); font-family: var(--lab-mono); border-radius: var(--lab-radius); }
.answer :deep(pre) { overflow: auto; padding: 14px 16px; font-size: var(--el-font-size-base); line-height: 1.6; }
.answer :deep(code) { padding: 2px 5px; font-size: .875em; border-radius: 6px; }
.answer :deep(a) { color: var(--lab-link); text-decoration: none; }
.answer :deep(a:hover) { text-decoration: underline; }
.answer :deep(.file-ref) { font-family: var(--lab-mono); font-size: .875em; padding: 2px 5px; border-radius: 6px; background: var(--lab-bg-code); }
.answer :deep(.open-file) { background: none; border: 0; padding: 0; color: var(--lab-selected-fg); font: inherit;
  cursor: pointer; max-width: 100%; overflow-wrap: anywhere; text-align: start; }
.answer :deep(.open-file:hover) { text-decoration: underline; }
.answer :deep(.code-block) { margin: 16px 0; border-radius: var(--lab-radius-lg); overflow: hidden; }
.answer :deep(.code-block pre) { margin: 0; padding-top: 0; }
.answer :deep(.code-head) { display: flex; align-items: center; justify-content: space-between; padding: 6px 6px 0 16px; font-family: var(--lab-font); font-size: var(--lab-caption); color: var(--lab-text-3); }
/* Each colour keeps at least 4.5:1 on the code background. */
.answer :deep(.code-block .comment) { color: var(--lab-text-3); font-style: italic; }
.answer :deep(.code-block .string) { color: var(--el-color-success); }
.answer :deep(.code-block .number) { color: var(--el-color-warning); }
.answer :deep(.code-block .keyword) { color: var(--lab-reasoning); }
.answer :deep(.table-scroll) { max-width: 100%; overflow-x: auto; margin: 16px 0; }
.answer :deep(table) { border-collapse: collapse; width: 100%; font-size: var(--el-font-size-base); font-variant-numeric: tabular-nums; }
.answer :deep(th), .answer :deep(td) { text-align: left; vertical-align: top; border-bottom: 1px solid var(--el-border-color-extra-light);
  line-height: 1.55; padding: 12px 10px; min-width: 4.5em; }
.answer :deep(th) { font-weight: 600; white-space: nowrap; padding-block: 8px; border-bottom-color: var(--el-border-color); }
.answer :deep(:is(th, td):first-child) { padding-left: 0; }
.answer :deep(:is(th, td):last-child) { padding-right: 0; }
@media (max-width: 768px) {
  .answer :deep(h3.major) { font-size: 1.3em; margin-top: 28px; }
  .answer :deep(:is(th, td)) { padding-inline: 6px; }
}
</style>
