<script setup lang="ts">
import { h, type VNode } from 'vue'
import { CopyDocument, Document, Picture } from '@element-plus/icons-vue'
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
const stop = '\\s<>"\'`，。、；：！？（）【】《》「」“”()'
const paren = '\\([^' + stop + ']*\\)'
// Neither a price followed by prose (e.g. $20，公式为$x$) nor a shell variable ($HOME/$USER) opens a formula; a unit may follow one ($E$GPa).
const math = /(?<!\\)\\\(.+?\\\)|(?<![\\$])\$(?![\s$]|[A-Z_]{2,}[^$\n]*\$[A-Z_]{2,}(?![A-Za-z_])|\d[\d.,]*(?:[，。、；：！？\u3400-\u9fff]|\|\$|\s+\|\s|\/[\u3400-\u9fff]))(?:[^\\$\n]|\\.)+?(?<!\s)\$(?![\d$])/.source
const span = /```(?:[^`]|`(?!``))+```|``(?:[^`]|`(?!`))+``|`[^`]+`/.source
const verbatim = new RegExp('(' + span + '|' + math + ')')
const bold = /\*\*\*(?![\s*])[^*]+(?<!\s)\*\*\*|\*\*(?![\s*])(?:[^*`]|`[^`]*`|\*(?!\*))+(?<!\s)\*\*/.source
// *a* and _a_ need a word edge outside and none inside: 2 * 3 * 4, snake_case_name and 报告_v2_最终.docx stay as they are.
const slanted = /(?<![\w*])\*(?![\s*])(?:[^*\n`]|`[^`\n]*`|\*\*[^*\n]+\*\*)+(?<!\s)\*(?![\w*])|(?<![\p{L}\p{N}_])_(?![\s_])[^_\n]+(?<!\s)_(?![\p{L}\p{N}_])/u.source
const named = /!?\[(?:\\.|\[[^[\]]*\]|[^[\]\\])*\]\((?:<[^>\n]+>|(?:[^\s()]|\([^\s()]*\))+)(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\)/.source
// A backslash before a mark shows the mark, but C:\work\_build is a path.
const escaped = /\\[*_#`~<>$!|+-](?<!\\[\p{L}\p{N}]\S*..|\b[A-Za-z]:..)|(?<=\d)\\\.|\\(?=\n)/u.source
const token = new RegExp('(' + [span, math, bold, /~~(?:[^~\n]|~(?!~))+~~/.source, slanted, named, /<https?:\/\/[^\s<>]+>|<[bB][rR]\s*\/?>|&(?:#\d+|#[xX][\dA-Fa-f]+|[A-Za-z][A-Za-z\d]*);/.source,
  'https?://(?:[^' + stop + ']|' + paren + ')*(?:[^' + stop + '.,;:!?]|' + paren + ')', escaped].join('|') + ')', 'gu')
const entity = (text: string) => new DOMParser().parseFromString(text, 'text/html').body.textContent ?? text
const link = (href: string, text: string | (string | VNode)[]) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text)
// within: inside a link, where another link cannot stand.
const inline = (line: string, within = false): (string | VNode)[] => line.split(token).map((piece, index) => {
  if (index % 2 === 0) return piece
  if (piece.startsWith('\\(') || piece.startsWith('$')) return h(AnswerFormula, { raw: piece })
  if (piece.startsWith('`')) return h('code', piece.replace(/^(`+)( ?)([\s\S]*)\2\1$/, '$3'))
  if (piece.startsWith('\\')) return piece.slice(1)
  if (piece.startsWith('&')) return entity(piece)
  if (/^<br/i.test(piece)) return h('br')
  if (piece.startsWith('***')) return h('strong', [h('em', inline(piece.slice(3, -3), within))])
  if (piece.startsWith('**')) return h('strong', inline(piece.slice(2, -2), within))
  if (piece.startsWith('~~')) return h('del', inline(piece.slice(2, -2), within))
  if (/^[*_]/.test(piece)) return h('em', inline(piece.slice(1, -1), within))
  const target = piece.match(/^!?\[([\s\S]*)\]\(<?(.+?)>?(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\)$/)
  if (!target) {
    const address = piece.replace(/^<|>$/g, '')
    return within ? address : link(address, address)
  }
  const [, title, href] = target as unknown as [string, string, string]
  // A picture used as the name of a link is there by its own name.
  const text = title.trim() ? inline(title.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/\\([[\]])/g, '$1'), true) : [href.split(/[\\/]/).at(-1)!]
  if (within) return h('span', text)
  if (/^https?:\/\//.test(href)) return link(href.replace(/&(?:#\w+|[A-Za-z]\w*);/g, entity), text)
  const file = source.files?.find(f => f.refs?.includes(href))
  if (!file) return h('span', { class: 'file-ref', title: href }, text)
  return h('button', { type: 'button', class: 'open-file', title: file.name, onClick: () => emit('preview', file) },
    [h(/\.(?:png|jpe?g|gif|webp|bmp|svg)$/i.test(file.name) ? Picture : Document, { 'aria-hidden': 'true' }), ...text])
})
// The line the model is still writing: close its open ** or ` and drop a half-typed marker, so `为 **52` shows
// bold 52 instead of the raw stars. Finished lines render as written.
const paired = new RegExp(span + '|' + bold, 'g')
function settle(line: string) {
  const done = [...line.matchAll(paired)].at(-1)
  const cut = Math.max(done ? done.index + done[0].length : 0, line.lastIndexOf('\n') + 1)
  const tail = line.slice(cut).replace(/[*`]+$/, '')
  const open = tail.match(/\*\*|`/)
  if (!open) return line.slice(0, cut) + tail
  const inner = tail.slice(open.index! + open[0].length)
  return line.slice(0, cut) + tail.slice(0, open.index) + (inner ? open[0] + inner + open[0] : '')
}
function cells(line: string) {
  const result = ['']
  // Code and TeX own their bars and escapes, including \| for a norm and \\ between matrix rows. In code \| is a bar.
  for (const [i, part] of line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(verbatim).entries()) {
    if (i % 2) result[result.length - 1] += part.startsWith('`') ? part.replaceAll('\\|', '|') : part
    else for (const token of part.match(/\\[|\\]|[^\\|]+|./g) ?? []) {
      if (token === '|') result.push('')
      else result[result.length - 1] += token.startsWith('\\') && token.length === 2 ? token.slice(1) : token
    }
  }
  return result.map(cell => cell.trim())
}
const code = (language: string, text: string) => h('div', { class: 'code-block' }, [
  h('div', { class: 'code-head' }, [
    h('span', language),
    h(IconButton, { icon: CopyDocument, label: '复制代码', onClick: () => copyText(text) }),
  ]),
  h('pre', { tabindex: 0 }, highlight(text, language).map(token => token.kind ? h('span', { class: token.kind }, token.text) : token.text)),
])

const listItem = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/
const quoted = /^ {0,3}>(?![=\d])[ \t]?/ // not >50 dB
const fenced = /^\s*(`{3,}(?=[^`]*$)|~{3,})(.*)$/
const ruled = /^ {0,3}(?:(?:- *){3,}|(?:\* *){3,}|(?:_ *){3,})$/
const underlined = /^ {0,3}(?:={3,}|-{3,})\s*$/
const divider = /^\s*\|?(?:\s*:?-+:?\s*\|)+(?:\s*:?-+:?)?\s*$/
// The lines that end a paragraph without a blank one. A year at the start of a line is no list.
const starts = [/^ {0,3}#{1,6}\s/, /^\s*(?:[-*+]|\d{1,3}[.)])\s/, /^\s*(?:\||\\\[|\$\$)/, quoted, fenced, ruled, underlined]
const plain = (line?: string) => !!line?.trim() && !starts.some(start => start.test(line))
const indent = (line: string) => line.match(/^\s*/)![0].replaceAll('\t', '    ').length
const outdent = (lines: string[], by: number) => lines.map(line => {
  let at = 0, width = 0
  while (width < by && /\s/.test(line[at] ?? '')) width += line[at++] === '\t' ? 4 : 1
  return ' '.repeat(Math.max(0, width - by)) + line.slice(at) // tabs further in stay: a Makefile needs them
}).join('\n')

// Where the content of a list item starts: at its least indented line. Only code in a fence may stand further left.
const inset = (lines: string[], base: number) => Math.min(...lines.filter(l => l.trim()).map(indent).filter(n => n >= base + 2))

// A line at the margin that only continues the item above it: more items follow without a blank line.
function carried(lines: string[], i: number) {
  if (!lines[i - 1]!.trim() || !plain(lines[i])) return false
  while (plain(lines[i])) i++
  return listItem.test(lines[i] ?? '')
}
// The lines under a list item: indented further, blank ones between them, and a whole fenced block.
function under(lines: string[], from: number, base: number, first: string) {
  let end = from, fence = first.match(fenced)?.[1] ?? ''
  for (let i = from; i < lines.length; i++) {
    const line = lines[i]!, mark = line.match(fenced)?.[1]
    if (!fence && line.trim() && indent(line) < base + 2 && !carried(lines, i)) break
    if (mark && !fence) fence = mark
    else if (mark?.startsWith(fence)) fence = ''
    if (line.trim()) end = i + 1
  }
  return end
}

const blocks = (props: { value: string; live?: boolean; depth?: number }): VNode[] => {
  const depth = (props.depth ?? 0) + 1, nests = depth < 20 // no more than a page can hold
  const lines = props.value.split(/\r?\n/)
  const nodes: VNode[] = []
  const heading = (level: number, text: string) => nodes.push(h('h3', { 'data-level': level }, inline(text)))
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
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
    const fence = line.match(fenced)
    if (fence) {
      const begin = ++i
      while (i < lines.length) {
        const close = lines[i].trim()
        if (close.startsWith(fence[1]) && /^(`+|~+)$/.test(close)) break
        i++
      }
      nodes.push(code(fence[2].trim().split(/\s/)[0], outdent(lines.slice(begin, i), indent(line))))
    } else if (line.includes('|') && divider.test(lines[i + 1] ?? '')) {
      const align = cells(lines[++i]!).map(mark => /^:-+:$/.test(mark) ? 'center' : /-:$/.test(mark) ? 'right' : undefined)
      const row = (s: string, tag: string) => h('tr', cells(s).map((c, n) => h(tag, { style: { textAlign: align[n] } }, inline(c))))
      const rows: VNode[] = []
      while (lines[i + 1]?.includes('|')) {
        const next = lines[++i]!
        // The row still arriving waits for its closing bar.
        if (props.live && i === lines.length - 1 && /^\s*\|/.test(next) && !/\|\s*$/.test(next)) break
        rows.push(row(next, 'td'))
      }
      nodes.push(h('div', { class: 'table-scroll', tabindex: 0 }, h('table', [h('thead', [row(line, 'th')]), h('tbody', rows)])))
    } else if (props.live && /^\s*\|/.test(line) && lines.slice(i).every(l => /^\s*\|/.test(l))) {
      break // a table header or row still arriving
    } else if (nests && quoted.test(line)) {
      // A bare > is an empty line of the quote. What it holds is laid out like the answer itself.
      const inner: string[] = []
      while (quoted.test(lines[i] ?? '') || (plain(inner.at(-1)) && plain(lines[i]))) inner.push(lines[i++].replace(quoted, ''))
      nodes.push(h('blockquote', blocks({ value: inner.join('\n'), live: props.live && i === lines.length, depth })))
      i--
    } else if (ruled.test(line)) {
      nodes.push(h('hr'))
    } else if (nests && listItem.test(line)) {
      // Items with one kind of mark form one list, with a blank line between them or not. What is indented belongs to its item.
      const kind = line.match(listItem)![2]!.at(-1), base = indent(line)
      const items: VNode[] = []
      let digits = 1
      for (let next = i; next < lines.length; next++) {
        if (!lines[next]!.trim()) continue
        const item = lines[next]!.match(listItem)
        if (!item || item[2]!.at(-1) !== kind || ruled.test(lines[next]!)) break
        const task = item[3]!.match(/^\[([ xX])\]\s+(.*)$/), text = task ? task[2]! : item[3]!
        const end = under(lines, next + 1, base, text), inner = lines.slice(next + 1, end)
        const content = blocks({ value: inner.length ? text + '\n' + outdent(inner, inset(inner, base)) : text, live: props.live && end === lines.length, depth })
        // Its first paragraph stands beside the mark.
        const own = content[0]?.type === 'p' ? content.shift()!.children as VNode[] : []
        items.push(h('li', { class: task && 'task' }, [
          task && h('input', { type: 'checkbox', disabled: true, checked: task[1] !== ' ', 'aria-label': task[1] === ' ' ? '未完成' : '已完成' }),
          ...own, ...content,
        ]))
        digits = Math.max(digits, item[2]!.length - 1)
        i = next = end - 1
      }
      nodes.push(/\d/.test(line.match(listItem)![2]!) ? h('ol', { start: parseInt(line), style: { '--digits': digits } }, items) : h('ul', items))
    } else if (/^ {0,3}#{1,6}\s/.test(line)) {
      const text = line.trim().replace(/^#+\s+|\s+#+$/g, '')
      heading(line.trim().match(/^#+/)![0].length, props.live && i === lines.length - 1 ? settle(text) : text)
    } else if (line.trim()) {
      let text = line
      while (plain(lines[i + 1]) && !divider.test(lines[i + 2] ?? '')) text += '\n' + lines[++i]
      if (underlined.test(lines[i + 1] ?? '')) heading(lines[++i]!.includes('=') ? 1 : 2, text)
      else nodes.push(h('p', inline(props.live && i === lines.length - 1 ? settle(text) : text)))
    }
  }
  return nodes
}
</script>

<template>
  <div class="answer"><component :is="blocks" :value="text" :live="live" /></div>
</template>

<style scoped>
.answer { --line: color-mix(in srgb, var(--lab-text) 12%, transparent); line-height: 1.625; overflow-wrap: anywhere; min-width: 0; }
.answer :deep(.pending-formula) { height: 3em; background: var(--lab-bg-subtle); border-radius: var(--lab-radius); }
.answer :deep(p) { margin: 8px 0 4px; white-space: pre-wrap; text-wrap: pretty; }
.answer :deep(p + p) { margin: 16px 0; }
.answer :deep(h3) { margin: 0; font-size: 1em; font-weight: 600; line-height: 1.625; }
.answer :deep(h3[data-level="1"]) { margin: 16px 0 8px; font-size: 1.5em; line-height: 1.334; }
.answer :deep(h3[data-level="2"]) { margin: 16px 0 4px; font-size: 1.25em; line-height: 1.4; }
.answer :deep(h3[data-level="3"]) { margin: 16px 0 4px; font-size: 1.125em; line-height: 1.556; }
.answer :deep(h3[data-level="4"]) { margin-top: 16px; line-height: 1.5; }
.answer :deep(h3:is([data-level="1"], [data-level="2"], [data-level="3"]) + p) { margin-top: 0; }
.answer :deep(strong) { font-weight: 600; }
.answer :deep(hr) { border: 0; border-top: 1px solid var(--line); margin: 28px 0; }
.answer :deep(blockquote) { position: relative; margin: 0 0 8px; padding: 8px 0 8px 24px; }
.answer :deep(blockquote)::after { content: ''; position: absolute; inset-block: 8px; left: 0; width: 4px; border-radius: 2px; background: var(--line); }
.answer :deep(blockquote > p) { margin: 0; }
.answer :deep(:is(ul, ol)) { margin: 0; padding-left: 26px; }
.answer :deep(ol) { padding-left: max(26px, (var(--digits) + 2) * 1ch); }
.answer :deep(li) { padding-left: 6px; white-space: pre-wrap; }
.answer :deep(li)::marker { font-weight: 600; }
.answer :deep(li > p) { margin: 16px 0 0; }
.answer :deep(li > :is(ul, ol) + p) { margin-top: 8px; }
.answer :deep(li > :is(.code-block, .table-scroll)) { margin: 8px 0; }
.answer :deep(li.task) { list-style: none; padding-left: 20px; margin-left: -26px; }
.answer :deep(li.task > input) { width: 14px; height: 14px; margin: 0 6px 0 -20px; vertical-align: -.1em; }
/* Doubled to outrank the margins above. */
.answer :deep(> *:first-child:first-child) { margin-top: 0; }
.answer :deep(> *:last-child:last-child) { margin-bottom: 0; }
.answer :deep(pre), .answer :deep(.code-block) { background: var(--lab-bg-code); font-family: var(--lab-mono); border-radius: var(--lab-radius); }
.answer :deep(pre) { overflow: auto; padding: 14px 16px; font-size: var(--el-font-size-base); line-height: 1.6; }
.answer :deep(code) { padding: 1px 6px; font-family: var(--lab-mono); font-size: .92em; border-radius: var(--lab-radius-sm);
  background: color-mix(in srgb, var(--lab-text) 8%, transparent); box-decoration-break: clone; -webkit-box-decoration-break: clone; }
.answer :deep(a) { color: var(--lab-link); font-weight: 500; text-decoration: none; }
.answer :deep(.file-ref) { font-family: var(--lab-mono); font-size: .875em; padding: 2px 5px; border-radius: var(--lab-radius-sm); background: var(--lab-bg-code); }
.answer :deep(.open-file) { background: none; border: 0; padding: 0; color: var(--lab-link); font: inherit; font-weight: 500;
  cursor: pointer; max-width: 100%; overflow-wrap: anywhere; text-align: start; }
.answer :deep(.open-file > svg) { width: 1em; height: 1em; margin-right: 3px; vertical-align: -.14em; }
.answer :deep(:is(a, .open-file):hover) { text-decoration: underline dashed .5px; text-underline-offset: 2px; }
.answer :deep(.code-block) { margin: 20px 0; border-radius: var(--lab-radius-lg); overflow: hidden; }
.answer :deep(.code-block pre) { margin: 0; padding-top: 0; }
.answer :deep(.code-head) { display: flex; align-items: center; justify-content: space-between; padding: 6px 6px 0 16px; font-family: var(--lab-font); font-size: var(--lab-caption); color: var(--lab-text-3); }
/* Each colour keeps at least 4.5:1 on the code background. */
.answer :deep(.code-block .comment) { color: var(--lab-text-3); font-style: italic; }
.answer :deep(.code-block .string) { color: var(--el-color-success); }
.answer :deep(.code-block .number) { color: var(--el-color-warning); }
.answer :deep(.code-block .keyword) { color: var(--lab-reasoning); }
.answer :deep(.table-scroll) { max-width: 100%; overflow-x: auto; margin: 16px 0 8px; }
.answer :deep(table) { border-spacing: 0; width: 100%; font-size: var(--el-font-size-base); font-variant-numeric: tabular-nums; }
.answer :deep(:is(th, td)) { text-align: left; vertical-align: top; padding: 10px 12px; min-width: 5em; border-bottom: 1px solid var(--lab-border); }
.answer :deep(th) { font-size: var(--lab-caption); font-weight: 500; color: var(--lab-text-2); background: var(--lab-bg-subtle); padding-block: 8px; white-space: nowrap; border: 0; }
.answer :deep(th:first-child) { border-radius: var(--lab-radius) 0 0 var(--lab-radius); }
.answer :deep(th:last-child) { border-radius: 0 var(--lab-radius) var(--lab-radius) 0; }
.answer :deep(th:only-child) { border-radius: var(--lab-radius); }
.answer :deep(tr:last-child > td) { border-bottom: 0; }
.answer :deep(:is(th, td):last-child) { padding-right: 0; }
@media (max-width: 768px) {
  .answer :deep(:is(th, td)) { padding-inline: 8px; min-width: 4.5em; }
}
</style>
