<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, Refresh } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import type { GatewayModel } from './api'

const props = defineProps<{ models: GatewayModel[]; model: string; disabled: boolean }>()
const effort = defineModel<string>('effort', { required: true })
const emit = defineEmits<{ select: [id: string]; reload: [] }>()
const names: Record<string, string> = { none: 'None', minimal: 'Minimal', low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra High', max: 'Max' }
const current = computed(() => props.models.find(item => item.id === props.model))
const levels = computed(() => current.value?.efforts ?? [])
const accent = computed(() => ({ '--ratio': levels.value.length > 1 ? levels.value.indexOf(effort.value) / (levels.value.length - 1) : 0 }))
const panel = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()

// On a phone the panel is wider than the room right of the button: keep it 12px off the screen edge.
const edge = { modifiers: [{ name: 'preventOverflow', options: { padding: 12 } }] }

const focusChosen = () => panel.value?.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus()
function escape(hide: () => void) {
  hide()
  trigger.value?.focus()
}
</script>

<template>
  <el-popover trigger="click" role="dialog" placement="top-start" width="min(340px, calc(100vw - 24px))"
              :disabled="disabled" :show-arrow="false" :persistent="false" :trigger-keys="[]" :popper-options="edge"
              :popper-style="{ borderRadius: '20px', boxShadow: 'var(--lab-composer-shadow)' }"
              @after-enter="focusChosen">
    <template #reference>
      <button ref="trigger" class="model-button" type="button" :disabled="disabled" :style="accent"
              aria-label="选择模型和思考深度" :aria-description="[current?.name, names[effort]].join(' ')">
        <svg class="spark" viewBox="0 0 20 20" aria-hidden="true"><path d="M8 2Q8.6 9.4 16 10Q8.6 10.6 8 18Q7.4 10.6 0 10Q7.4 9.4 8 2M15 0Q15.4 3.6 19 4Q15.4 4.4 15 8Q14.6 4.4 11 4Q14.6 3.6 15 0"/></svg>
        <span>{{ current?.name }}</span><strong v-if="names[effort]">{{ names[effort] }}</strong>
      </button>
    </template>
    <template #default="{ hide }">
      <div ref="panel" class="options" @keydown.esc.stop.prevent="escape(hide)">
        <header>
          <span>模型</span>
          <IconButton :icon="Refresh" label="刷新模型" @click="hide(); emit('reload')" />
        </header>
        <div class="models" role="group" aria-label="模型">
          <button v-for="item in models" :key="item.id" type="button" :aria-pressed="item.id === model"
                  :title="item.id" @click="item.id !== model && emit('select', item.id)">
            <span>{{ item.name }}<small v-if="models.some(m => m.name === item.name && m.id !== item.id)">{{ item.id }}</small></span>
            <el-icon v-if="item.id === model"><Check /></el-icon>
          </button>
        </div>
        <template v-if="levels.length > 1">
          <header><span>思考深度</span></header>
          <el-radio-group v-model="effort" class="levels" aria-label="思考深度">
            <el-radio-button v-for="level in levels" :key="level" :value="level">{{ names[level] }}</el-radio-button>
          </el-radio-group>
        </template>
      </div>
    </template>
  </el-popover>
</template>

<style scoped>
.model-button, .models button {
  border: 0;
  border-radius: 20px;
  color: var(--lab-text);
  background: var(--lab-bg);
  font: inherit;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 8px 12px;
}
.model-button { min-width: 0; white-space: nowrap; }
.model-button:hover { background: var(--lab-bg-hover); }
.model-button span { overflow: hidden; text-overflow: ellipsis; }
.model-button strong {
  color: var(--lab-reasoning);
  color: color-mix(in srgb, var(--lab-selected-fg), var(--lab-reasoning) calc(var(--ratio) * 100%));
}
.spark { width: 16px; height: 16px; fill: currentColor; flex-shrink: 0; }
header { display: flex; align-items: center; justify-content: space-between; min-height: 32px; padding-left: 12px; color: var(--lab-text-3); font-size: var(--lab-caption); }
header + .levels { margin: 4px 0; }
.models { max-height: min(36dvh, 320px); overflow-y: auto; margin-bottom: 8px; }
.models button { width: 100%; justify-content: space-between; text-align: left; background: transparent; border-radius: var(--lab-radius); overflow-wrap: anywhere; }
.models button:hover { background: var(--lab-bg); }
.models button[aria-pressed="true"] { background: var(--lab-selected-bg); color: var(--lab-selected-fg); }
.models small { display: block; font-size: var(--lab-caption); }
/* Up to seven levels share one row; the rare longer list wraps instead of overflowing a phone. */
.levels { display: flex; flex-wrap: wrap; border-radius: 18px !important; }
.levels .el-radio-button { flex: 1 1 auto; }
.levels :deep(.el-radio-button__inner) { width: 100%; padding: 8px 4px; font-size: var(--lab-caption); }
@media (max-width: 768px) {
  .model-button { padding: 8px; font-size: var(--lab-caption); }
}
@media (max-width: 360px) {
  .spark { display: none; }
}
</style>
