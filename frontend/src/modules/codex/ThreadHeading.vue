<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight, Copy } from './icons'
import IconButton from '@/components/IconButton.vue'
import { copyText } from '@/utils/clipboard'
import { phone } from '@/layouts/phone'
import type { Task, Turn } from './handoff'

const props = defineProps<{ title: string; where: string; device?: string; task?: Task; turns: Turn[]; connecting?: string }>()
const emit = defineEmits<{ jump: [index: number] }>()
const open = ref(false)
const questions = computed(() => props.turns.flatMap(turn => turn.items.filter(i => i.role === 'user')))
</script>

<template>
  <div class="heading">
    <h2>
      <button :title="title" :disabled="!task && !questions.length" aria-label="对话信息" :aria-description="title" @click="open = true">
        <span>{{ title }}</span><ChevronDown v-if="task || questions.length" aria-hidden="true" />
      </button>
    </h2>
    <!-- As ChatGPT: the title alone. What the task is doing shows in the conversation. -->
    <div v-if="connecting || (phone && where)" class="subtitle">
      <span v-if="connecting" class="status-tag" role="status">{{ connecting }}</span>
      <span v-else>{{ where }}</span>
    </div>
    <el-dialog v-if="open" :model-value="true" append-to-body align-center width="min(440px, calc(100% - 28px))"
      :title="title" @close="open = false">
      <template v-if="task">
        <span class="label">{{ [device, where].filter((name, i, all) => name && all.indexOf(name) === i).join(' · ') }}</span>
        <div class="directory">
          <code>{{ task.cwd }}</code>
          <IconButton :icon="Copy" label="复制路径" @click="copyText(task.cwd)" />
        </div>
      </template>
      <template v-if="questions.length">
        <span class="label">定位提问</span>
        <div class="questions">
          <button v-for="(q, i) in questions" :key="i" type="button" @click="open = false; emit('jump', i)">
            <small>{{ i + 1 }}</small><span>{{ q.text }}</span><ChevronRight aria-hidden="true" />
          </button>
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
.subtitle span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.label { display: block; font-size: var(--lab-caption); color: var(--lab-text-3); }
.questions { overflow-y: auto; max-height: 50dvh; margin: 6px -8px 0; }
.questions button { padding: 12px; gap: 14px; text-align: left; width: 100%; border-radius: var(--lab-radius); }
.questions span { flex: 1; }
.questions button:hover, .directory { background: var(--lab-bg); }
.questions small { color: var(--lab-text-3); font-size: var(--lab-caption); }
.directory { display: flex; align-items: center; gap: 8px; border-radius: var(--lab-radius); padding: 6px 6px 6px 12px; margin: 6px 0 18px; }
code { font: var(--lab-caption)/1.6 var(--lab-mono); overflow-wrap: anywhere; flex: 1; }
@media (max-width: 768px) {
  .heading { display: block; }
  h2 button { margin-inline: auto; }
  h2 svg { display: none; }
  .subtitle { justify-content: center; }
}
</style>
