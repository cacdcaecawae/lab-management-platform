<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Lock, Pointer, Unlock, CircleCheck } from '@element-plus/icons-vue'
import type { Access, AccessMenu } from './handoff'
import { Check } from './icons'

const props = defineProps<{ menu: AccessMenu; selected?: Access; disabled: boolean }>()
const emit = defineEmits<{ choose: [value: Access] }>()
const trigger = ref<HTMLButtonElement>()
const panel = ref<HTMLElement>()
watch(panel, el => el?.focus({ preventScroll: true }))
const rows = {
  ask: { icon: Pointer, name: '请求批准', hint: '需要额外权限时，由你决定。' },
  review: { icon: CircleCheck, name: '帮我批准', hint: '由 AI 审核可自动处理的请求。' },
  full: { icon: Unlock, name: '完全访问', hint: '允许访问电脑上的文件和网络。' },
  read: { icon: Lock, name: '只读', hint: '仅查看，不自动修改文件。' },
}
const current = computed(() => props.selected ?? props.menu.current)
const selected = computed(() => current.value === 'unknown' || current.value === 'custom' ? null : rows[current.value])
const label = computed(() => selected.value?.name ?? (current.value === 'custom' ? '自定义' : '沿用本机'))
const help = computed(() => {
  if (props.menu.reason === 'consent') return '请在电脑助手里手动开启远程连接，确认允许调整权限。'
  if (props.menu.reason === 'unavailable') return '暂时无法核对本机权限，请刷新对话。'
  if (props.menu.reason === 'sandbox') return '工作区写入需要先在这台电脑上配置 Windows 沙箱。'
  if (!props.menu.options.some(value => value !== current.value)) return '本机策略不允许调整权限。'
  return ''
})
</script>

<template>
  <el-popover trigger="click" role="dialog" placement="top-start" :width="'min(286px, calc(100vw - 24px))'"
    :disabled="disabled" :show-arrow="false" :persistent="false" :trigger-keys="[]"
    :popper-style="{ borderRadius: '18px', padding: '8px', boxShadow: 'var(--lab-composer-shadow)' }">
    <template #reference>
      <button ref="trigger" class="access" type="button" :class="{ full: current === 'full' }" :disabled="disabled"
        :aria-label="'对话权限 · ' + label" :title="label">
        <el-icon class="mark"><component :is="selected?.icon ?? Lock" /></el-icon><span>{{ label }}</span>
      </button>
    </template>
    <template #default="{ hide }">
      <div ref="panel" tabindex="-1" class="options" @keydown.esc.stop.prevent="hide(); trigger?.focus()">
        <div class="label">对话权限</div>
        <template v-for="(row, key) in rows" :key="key">
          <button v-if="menu.options.includes(key) && (key !== 'read' || current !== 'read' || help)"
            type="button" :class="{ full: key === 'full', restore: key === 'read' }" :aria-pressed="current === key"
            @click="hide(); if (current !== key) emit('choose', key)">
            <el-icon><component :is="row.icon" /></el-icon>
            <span>{{ row.name }}<small v-if="key !== 'read'">{{ row.hint }}</small></span>
            <el-icon v-if="current === key"><Check /></el-icon>
          </button>
        </template>
        <div v-if="help" class="label">{{ help }}</div>
      </div>
    </template>
  </el-popover>
</template>

<style scoped>
button { display: flex; align-items: center; color: var(--lab-text); font: inherit; gap: 10px; border: 0; border-radius: var(--lab-radius);
  padding: 8px 10px; cursor: pointer; text-align: left; background: transparent; }
button:disabled { cursor: default; }
button:not(:disabled):hover { background: var(--lab-bg-hover); }
.access { gap: 6px; white-space: nowrap; padding: 5px 8px; color: var(--lab-text-2); border-radius: var(--lab-radius); font-size: var(--lab-chat-tool); }
button.access.full { color: var(--el-color-warning); }
.mark { display: none; }
.el-icon { font-size: var(--lab-heading); }
.options { max-height: 70dvh; overflow-y: auto; }
.options button { width: 100%; }
.options span { flex: 1; }
.label, small { display: block; font-size: var(--lab-caption); color: var(--lab-text-2); line-height: 1.5; }
.label { padding: 4px 10px 8px; }
small { margin-top: 3px; }
button[aria-pressed=true] { color: var(--lab-selected-fg); background: var(--lab-selected-bg); }
button.full { color: var(--el-color-danger); }
button.full[aria-pressed=true] { background: var(--el-color-danger-light-9); }
.restore { padding-block: 10px; }
@media (max-width: 375px) {
  .access:not(.full) span { display: none; }
  .access:not(.full) .mark { display: inline-flex; }
}
</style>
