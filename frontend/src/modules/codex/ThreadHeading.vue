<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight, Copy } from './icons'
import IconButton from '@/components/IconButton.vue'
import { copyText } from '@/utils/clipboard'
import { states, type Task, type Turn } from './handoff'

const props = defineProps<{ title: string; where: string; device?: string; task?: Task; turns: Turn[]; connecting?: string }>()
const emit = defineEmits<{ jump: [index: number] }>()
const dialog = ref<'questions' | 'path'>()
const questions = computed(() => props.turns.flatMap(turn => turn.items.filter(i => i.role === 'user')))
const state = computed(() => props.task?.state)
const waiting = computed(() => ['command', 'file', 'attention'].includes(state.value || ''))
</script>

<template>
  <div class="heading">
    <h2>
      <button :title="title" :disabled="!questions.length" aria-label="定位提问" :aria-description="title" @click="dialog = 'questions'">
        <span>{{ title }}</span><ChevronDown v-if="questions.length" aria-hidden="true" />
      </button>
    </h2>
    <div v-if="where || connecting || state" class="subtitle">
      <button v-if="where" aria-label="查看工作目录" :disabled="!task" :title="task?.cwd" @click="dialog = 'path'">
        <span>{{ where }}</span><ChevronDown v-if="task" aria-hidden="true" />
      </button>
      <span v-if="state && state !== 'done'" class="status-tag" role="status"
        :class="{ waiting, running: state === 'running', failed: state === 'failed' }">{{ states[state] }}</span>
      <span v-else-if="connecting" class="status-tag" role="status">{{ connecting }}</span>
    </div>
    <el-dialog v-if="dialog" :model-value="true" append-to-body align-center width="min(440px, calc(100% - 28px))"
      :title="dialog === 'questions' ? '定位提问' : '工作目录'" @close="dialog = undefined">
      <div v-if="dialog === 'questions'" class="questions">
        <button v-for="(q, i) in questions" :key="i" type="button"
          @click="dialog = undefined; emit('jump', i)">
          <small>{{ i + 1 }}</small><span>{{ q.text }}</span><ChevronRight aria-hidden="true" />
        </button>
      </div>
      <template v-else-if="task">
        <strong>{{ device }}</strong>
        <div class="directory">
          <code>{{ task.cwd }}</code>
          <IconButton :icon="Copy" label="复制路径" @click="copyText(task.cwd)" />
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.heading { flex: 1; min-width: 0; display: flex; align-items: center; gap: 14px; }
h2 { margin: 0; min-width: 0; font-size: var(--lab-heading); font-weight: 600; }
button, .subtitle { display: flex; align-items: center; gap: 6px; }
button { background: transparent; padding: 0; font: inherit; border: none; color: inherit; cursor: pointer;
  min-width: 0; max-width: 100%; line-height: 1.5; }
button:disabled { cursor: default; }
button:not(:disabled):hover { color: var(--lab-selected-fg); }
button span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
button { gap: 4px; }
button svg { flex: none; width: 1.1em; color: var(--lab-text-3); }
.subtitle { min-width: 0; color: var(--lab-text-3); font-size: var(--lab-caption); gap: 10px; }
.status-tag { flex: none; }
.waiting { color: var(--el-color-warning); }
.running { color: var(--lab-selected-fg); }
.failed { color: var(--el-color-danger); }
.questions { overflow-y: auto; max-height: 60dvh; }
.questions button { padding: 12px; gap: 14px; text-align: left; width: 100%; border-radius: var(--lab-radius); }
.questions span { flex: 1; }
.questions button:hover, .directory { background: var(--lab-bg); }
.questions small { color: var(--lab-text-3); font-size: var(--lab-caption); }
.directory { display: flex; align-items: center; gap: 8px; border-radius: var(--lab-radius); padding: 10px; margin-top: 10px; }
code { font: var(--lab-caption)/1.6 var(--lab-mono); overflow-wrap: anywhere; flex: 1; }
@media (max-width: 768px) {
  .heading { display: block; }
  h2 button { margin-inline: auto; }
  h2 svg { display: none; }
  .subtitle { justify-content: center; }
}
</style>
