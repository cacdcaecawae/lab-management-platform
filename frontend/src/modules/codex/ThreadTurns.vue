<script setup lang="ts">
import { computed, reactive } from 'vue'
import { ArrowRight, ArrowUp, ChatLineSquare, CopyDocument, Document } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import { copyText } from '@/utils/clipboard'
import AnswerText from '@/components/AnswerText.vue'
import { formatTime } from '@/utils/format'
import { parseDelimitedRows } from '@/utils/preview'
import FileCard from './FileCard.vue'
import type { ThreadFile, Turn } from './handoff'

const props = defineProps<{ turns: Turn[]; live?: boolean; canQuote?: boolean }>()
defineEmits<{ preview: [file: ThreadFile]; quote: [text: string] }>()
type Block = Turn['items'][number] & { steps?: Turn['items']; rows?: string[][]; file?: string; attachment?: ThreadFile }
const expanded = reactive(new Set<string>())
const today = formatTime(new Date().toISOString()).slice(0, 10)

// Avoid building thousands of table cells for collapsed files on each streamed update.
function toggle(key: string, event: Event) {
  if ((event.currentTarget as HTMLDetailsElement).open) expanded.add(key)
  else expanded.delete(key)
}

function csvRows(text: string) {
  // Strip only an explicit addition hunk. Leading plus signs can be part of the data.
  const csv = text.replace(/^\uFEFF/, '')
  const hunk = /^(?:--- [^\n]*\n)?(?:\+\+\+ [^\n]*\n)?@@ -0,0 \+1(?:,\d+)? @@[^\n]*\n/
  const rows = parseDelimitedRows(hunk.test(csv) ? csv.replace(hunk, '').replace(/^\+/gm, '') : csv, ',')
  // Outside the usual preview dimensions, preserve all content as text.
  if (rows.length && rows.length <= 200 && rows.every(row => row.length <= 20)) return rows
}

const statuses = { inProgress: '进行中', completed: '已完成', failed: '失败', declined: '已拒绝' }
function outcome(step: Block) {
  const ms = step.durationMs
  return [step.status && statuses[step.status], step.exitCode == null ? '' : '退出码 ' + step.exitCode,
    ms == null ? '' : ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(1) + ' s'].filter(Boolean).join(' · ')
}
function back(event: MouseEvent) {
  const turn = (event.currentTarget as HTMLElement).closest('.turn')
  turn?.querySelector('.question')?.scrollIntoView({ block: 'start' })
}

const timeline = computed(() => props.turns.map(turn => {
  const blocks: Block[] = []
  const embedded = new Set<string>()
  for (const item of turn.items) {
    if (item.role === 'step') {
      const previous = blocks.at(-1)?.steps
      if (previous) previous.push(item)
      else blocks.push({ ...item, steps: [item] })
    } else if (item.role === 'csv') {
      const file = turn.id + '/' + blocks.length
      blocks.push({ ...item, file, rows: expanded.has(file) ? csvRows(item.text) : undefined })
    } else if (item.role === 'attachment') {
      const attachment = turn.files?.find(file => file.id === item.ref)
      if (attachment) {
        if (embedded.has(attachment.id)) continue
        embedded.add(attachment.id)
      }
      blocks.push({ ...item, attachment })
    } else if (item.role === 'assistant' && item.text.includes(':codex-file-citation{') && !/^\s*(?:\x60{3}|~~~)/m.test(item.text)) {
      // Older helpers never offered a file handle for these lines. Do not infer one from a basename.
      const text = item.text.replace(/^:codex-file-citation\{path="([^"\n]+)" purpose="output"\}[ \t]*$/gm,
        (_, path: string) => (path.split(/[\\/]/).at(-1) || '文件') + '（请更新电脑助手后预览）')
      blocks.push({ ...item, text })
    } else blocks.push(item)
  }
  const date = new Date(turn.at)
  const time = turn.at && Number.isFinite(date.getTime()) ? formatTime(date.toISOString()) : ''
  const reply = blocks.filter(i => i.role === 'assistant' || i.role === 'attachment').map(i => i.text).join('\n\n')
  return { id: turn.id, time, blocks, reply, files: turn.files, extra: turn.files?.filter(f => !embedded.has(f.id)) }
}).filter(turn => turn.blocks.length))
</script>

<template>
  <article v-for="(turn, index) in timeline" :key="turn.id" class="turn">
    <div v-if="turn.time && turn.time.slice(0, 10) !== (timeline[index - 1]?.time.slice(0, 10) ?? today)" class="date">
      {{ turn.time }}
    </div>
    <template v-for="(block, i) in turn.blocks" :key="i">
      <p v-if="block.role === 'user'" class="question" dir="auto">{{ block.text }}</p>
      <template v-else>
        <details v-if="block.steps" class="steps">
          <summary>{{ block.steps.length }} 项操作<ArrowRight aria-hidden="true" /></summary>
          <ol>
            <li v-for="(step, j) in block.steps" :key="j">
              <span>{{ step.text }}</span>
              <span :class="{ failed: step.status === 'failed' }">{{ outcome(step) }}</span>
            </li>
          </ol>
        </details>
        <FileCard v-else-if="block.attachment" :file="block.attachment" class="inline-result"
          @click="$emit('preview', block.attachment)" />
        <div v-else-if="block.role === 'attachment'" class="pending-file">
          <Document aria-hidden="true" /><span>{{ block.text }}<small>{{ block.note || '请在电脑上查看此文件' }}</small></span>
        </div>
        <details v-else-if="block.file" class="report" @toggle="toggle(block.file, $event)">
          <summary>
            <span class="file-icon"><Document aria-hidden="true" /></span>
            <span class="file-link">
              <strong>{{ block.name || 'CSV' }}</strong>
              <span>{{ block.rows ? '生成时 · ' + block.rows.length + ' 行' : '查看生成时的内容' }}</span>
            </span>
            <ArrowRight aria-hidden="true" />
          </summary>
          <div v-if="block.rows" class="sheet" tabindex="0" role="region" :aria-label="block.name || 'CSV'">
            <table>
              <tbody>
                <tr v-for="(row, j) in block.rows" :key="j">
                  <td v-for="(cell, k) in row" :key="k">{{ cell }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <pre v-else-if="expanded.has(block.file)">{{ block.text }}</pre>
        </details>
        <AnswerText v-else-if="block.role === 'assistant'" dir="auto" role="group" aria-label="Codex" :text="block.text"
          :files="turn.files" @preview="$emit('preview', $event)"
          :live="live && index === timeline.length - 1 && i === turn.blocks.length - 1" />
      </template>
    </template>
    <div v-if="turn.extra?.length" class="cards">
      <FileCard v-for="file in turn.extra" :key="file.id" :file="file" @click="$emit('preview', file)" />
    </div>
    <div v-if="turn.reply && (!live || index !== timeline.length - 1)" class="answer-actions">
      <IconButton :icon="CopyDocument" label="复制回答" @click="copyText(turn.reply)" />
      <IconButton v-if="canQuote" :icon="ChatLineSquare" label="引用回答" @click="$emit('quote', turn.reply)" />
      <IconButton v-if="turn.blocks.some(b => b.role === 'user')" :icon="ArrowUp" label="回到提问" @click="back" />
    </div>
  </article>
</template>

<style scoped>
.turn {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px;
  color: var(--lab-text); font-size: var(--lab-heading); line-height: 1.7; overflow-wrap: anywhere;
}
.turn + .turn { margin-top: 24px; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(228px, 100%), 1fr)); gap: 10px; }
.cards > :only-child, .inline-result { max-width: 380px; }
.pending-file { display: flex; align-items: center; gap: 12px; font-size: var(--el-font-size-base); }
.pending-file svg { width: 20px; flex: none; }
.pending-file small { display: block; font-size: var(--lab-caption); color: var(--lab-text-3); }
.date, .steps, .report { font-size: var(--lab-caption); color: var(--lab-text-3); }
.date { text-align: center; }
p, pre, td { margin: 0; white-space: pre-wrap; }
.answer-actions { display: flex; gap: 2px; margin: -4px 0 0 -6px; }
.question { scroll-margin-block-start: 12px; justify-self: end; max-width: 85%; padding: 8px 16px; border-radius: 18px; background: var(--lab-bg); }
.question:not(:first-child), .question + * { margin-top: 8px; }
summary { display: flex; align-items: center; gap: 8px; cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary > svg { width: 1em; flex: none; }
details[open] > summary > svg { transform: rotate(90deg); }
.steps summary { width: fit-content; gap: 4px; padding: 4px 2px; }
.steps summary:hover { color: var(--lab-text); }
.steps ol { margin: 6px 0 4px 7px; padding-left: 12px; border-left: 2px solid var(--lab-border); list-style: none; }
.steps li { display: flex; flex-wrap: wrap; gap: 0 14px; margin-block: 6px; }
.steps li span:first-child { color: var(--lab-text-2); }
.failed { color: var(--el-color-danger); }
.report { border: 1px solid var(--lab-border); border-radius: var(--lab-radius-lg); }
.report:not([open]) { width: min(380px, 100%); }
.report summary { gap: 12px; padding: 12px; }
.file-icon {
  display: grid; place-items: center; width: 40px; height: 40px; flex: none;
  background: var(--lab-selected-bg); color: var(--lab-selected-fg); border-radius: 12px;
}
.file-icon svg { width: 20px; }
.file-link { flex: 1; display: grid; min-width: 0; }
.file-link strong { color: var(--lab-text); }
.sheet, pre { max-height: 40dvh; overflow: auto; margin: 0 12px 12px; color: var(--lab-text-2); }
pre { font-family: var(--lab-mono); }
table { width: 100%; border-collapse: collapse; }
td { padding: 8px; text-align: start; border-top: 1px solid var(--lab-border); min-width: 80px; vertical-align: top; }
@media (max-width: 768px) {
  .turn { gap: 10px; }
  .question { max-width: 90%; padding: 8px 14px; }
  .steps summary { min-height: 40px; }
}
</style>
