<script setup lang="ts">
import { computed } from 'vue'
import type { Question } from './handoff'

const props = defineProps<{ ask: Question; device?: string; disabled: boolean; max: number
  given: Record<string, { picked: string; typed: string }> }>()
const emit = defineEmits<{ answer: [answers: Record<string, string>]; refuse: [] }>()
// Own words replace a choice, a choice replaces own words: only one of them is ever filled.
const answers = computed(() => Object.fromEntries(props.ask.items.map(q => [q.id, props.given[q.id]!.typed.trim() || props.given[q.id]!.picked])))
// They travel in one message.
const size = computed(() => Object.values(answers.value).reduce((sum, a) => sum + a.length, 0))
const complete = computed(() => Object.values(answers.value).every(Boolean) && size.value <= props.max)
</script>

<template>
  <section class="ask" aria-label="Codex 的提问">
    <div class="head"><strong>{{ (ask.child ? '子任务 · ' : '') + ask.title }}</strong><span>{{ device }}</span></div>
    <p v-if="ask.text">{{ ask.text }}</p>
    <fieldset v-for="q in ask.items" :key="q.id" :disabled="disabled">
      <legend>{{ q.text || q.header }}</legend>
      <label v-for="o in q.options" :key="o.label" class="option" :class="{ picked: given[q.id]!.picked === o.label }">
        <input v-model="given[q.id]!.picked" type="radio" :name="ask.id + q.id" :value="o.label" @change="given[q.id]!.typed = ''" />
        <span>{{ o.label }}<small v-if="o.description">{{ o.description }}</small></span>
      </label>
      <el-input v-model="given[q.id]!.typed" type="textarea" @input="given[q.id]!.picked = ''" :autosize="{ minRows: 1, maxRows: 5 }"
        :aria-label="(q.header || q.text) + ' · 其他回答'" :placeholder="q.options.length ? '其他回答' : '输入回答'" />
    </fieldset>
    <div class="actions">
      <span v-if="size > max" class="over" role="status">{{ size }} / {{ max }}</span>
      <el-button :disabled="disabled" @click="emit('refuse')">{{ ask.items.length ? '跳过' : '拒绝' }}</el-button>
      <el-button v-if="ask.items.length" type="primary" :disabled="disabled || !complete" @click="emit('answer', answers)">回答</el-button>
    </div>
  </section>
</template>

<style scoped>
.ask { padding: 16px; border-radius: var(--lab-radius-lg); background: var(--lab-bg-subtle); display: grid; gap: 14px;
  grid-template-columns: minmax(0, 1fr); line-height: 1.6; overflow-wrap: anywhere; }
.head { display: flex; gap: 8px; justify-content: space-between; }
.head span { flex: none; max-width: 50%; font-size: var(--lab-caption); color: var(--lab-text-3); }
p { margin: 0; white-space: pre-wrap; }
fieldset { border: 0; margin: 0; padding: 0; min-width: 0; display: grid; gap: 8px; }
legend { padding: 0; margin-bottom: 8px; white-space: pre-wrap; }
.option { display: flex; gap: 10px; align-items: flex-start; padding: 9px 12px; cursor: pointer; min-height: 24px;
  border: 1px solid var(--lab-border); border-radius: var(--lab-radius); background: var(--lab-bg-card); }
.option.picked { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.option:has(:focus-visible) { outline: 2px solid var(--el-color-primary); outline-offset: 1px; }
.option input { margin: 5px 0 0; flex: none; accent-color: var(--el-color-primary); }
fieldset :deep(textarea) { resize: none; }
small { display: block; font-size: var(--lab-caption); color: var(--lab-text-3); }
.actions { display: flex; justify-content: flex-end; align-items: center; gap: 4px; }
.over { margin-right: auto; font-size: var(--lab-caption); color: var(--el-color-danger); }
@media (max-width: 768px) { .actions :deep(.el-button) { min-height: 40px; padding-inline: 20px; } }
</style>
