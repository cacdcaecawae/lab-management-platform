<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ArrowLeft, ArrowRight, Check, Refresh, RefreshLeft } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import type { GatewayModel } from './api'

const props = defineProps<{ models: GatewayModel[]; model: string; disabled: boolean }>()
const effort = defineModel<string>('effort', { required: true })
const emit = defineEmits<{ select: [id: string]; reload: [] }>()
const names: Record<string, string> = { none: 'None', minimal: 'Minimal', low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra High', max: 'Max' }
const current = computed(() => props.models.find(item => item.id === props.model))
const levels = computed(() => current.value?.efforts ?? [])
const position = computed(() => levels.value.indexOf(effort.value))
const accent = computed(() => ({ '--ratio': levels.value.length > 1 ? position.value / (levels.value.length - 1) : 0 }))
const browsing = ref(false)
const panel = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const choices = computed(() => browsing.value || !levels.value.length)

function focusOption() {
  const target = panel.value?.querySelector<HTMLElement>('input, [aria-pressed="true"]') ?? panel.value?.querySelector<HTMLElement>('.pick')
  target?.focus()
}
function browse(value: boolean) {
  browsing.value = value
  void nextTick(focusOption)
}
function choose(id: string) {
  if (id !== props.model) emit('select', id)
  browse(false)
}
function escape(hide: () => void) {
  if (browsing.value && levels.value.length) return browse(false)
  hide()
  trigger.value?.focus()
}
</script>

<template>
  <el-popover trigger="click" role="dialog" placement="top-start" width="min(276px, calc(100vw - 24px))"
              :disabled="disabled" :show-arrow="false" :persistent="false" :trigger-keys="[]"
              :popper-style="{ borderRadius: '20px', boxShadow: 'var(--lab-composer-shadow)' }"
              @before-enter="browsing = false" @after-enter="focusOption">
    <template #reference>
      <button ref="trigger" class="model-button" type="button" :disabled="disabled" :style="accent" :data-list="choices"
              aria-label="选择模型和思考深度" :aria-description="[current?.name, names[effort]].join(' ')">
        <svg class="spark" viewBox="0 0 20 20" aria-hidden="true"><path d="M8 2Q8.6 9.4 16 10Q8.6 10.6 8 18Q7.4 10.6 0 10Q7.4 9.4 8 2M15 0Q15.4 3.6 19 4Q15.4 4.4 15 8Q14.6 4.4 11 4Q14.6 3.6 15 0"/></svg>
        <span>{{ current?.name }}</span><strong v-if="names[effort]">{{ names[effort] }}</strong>
      </button>
    </template>
    <template #default="{ hide }">
      <div ref="panel" class="options" :style="accent" @keydown.esc.stop.prevent="escape(hide)">
        <template v-if="choices">
          <header>
            <IconButton v-if="levels.length" :icon="ArrowLeft" label="返回思考深度" @click="browse(false)" />
            <strong>选择模型</strong>
            <IconButton :icon="Refresh" label="刷新模型" @click="hide(); emit('reload')" />
          </header>
          <div class="models">
            <button v-for="item in models" :key="item.id" type="button" :aria-pressed="item.id === model"
                    :title="item.id" @click="choose(item.id)">
              <span>{{ item.name }}<small v-if="models.some(m => m.name === item.name && m.id !== item.id)">{{ item.id }}</small></span>
              <el-icon v-if="item.id === model"><Check /></el-icon>
            </button>
          </div>
        </template>
        <template v-else>
          <header>
            <span class="depth" aria-hidden="true">✦</span>
            <strong class="depth" aria-live="polite">{{ names[effort] }}</strong>
            <IconButton v-if="levels.length > 1" :icon="RefreshLeft" label="恢复默认档位" @click="emit('select', model)" />
          </header>
          <button class="pick" type="button" aria-label="选择模型" @click="browse(true)">
            {{ current?.name }}<el-icon><ArrowRight /></el-icon>
          </button>
          <div v-if="levels.length > 1" class="track">
            <input type="range" min="0" :max="levels.length - 1" :value="position" aria-label="思考深度" :aria-valuetext="names[effort]"
                   @input="effort = levels[($event.target as HTMLInputElement).valueAsNumber]!" />
          </div>
        </template>
      </div>
    </template>
  </el-popover>
</template>

<style scoped>
.model-button, .options button:not(.el-button) {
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
.model-button strong, header .depth {
  color: var(--lab-reasoning);
  color: color-mix(in srgb, var(--lab-selected-fg), var(--lab-reasoning) calc(var(--ratio) * 100%));
}
.spark { width: 16px; height: 16px; fill: currentColor; flex-shrink: 0; }
header { display: grid; grid-template-columns: 32px 1fr 32px; align-items: center; text-align: center; }
header strong { grid-column: 2; color: var(--lab-text); font-size: var(--lab-heading); }
.options button:not(.el-button) { background: transparent; border-radius: var(--lab-radius); overflow-wrap: anywhere; }
.options button:not(.el-button):hover { background: var(--lab-bg); }
.options .pick:not(.el-button) { margin: 0 auto; color: var(--lab-text-2); }
.models { max-height: min(36dvh, 320px); overflow-y: auto; }
.models button { width: 100%; justify-content: space-between; text-align: left; }
.models button[aria-pressed="true"] { background: var(--lab-selected-bg); color: var(--lab-selected-fg); }
.models small { display: block; font-size: var(--lab-caption); }
.track {
  --size: 28px;
  position: relative;
  height: var(--size);
  background: var(--lab-bg);
  border-radius: 20px;
  margin: 4px 0;
}
.track::before {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: calc(var(--size) + (100% - var(--size)) * var(--ratio));
  border-radius: inherit;
  background: var(--lab-reasoning-dots) 2px 4px / 31px 19px, var(--lab-reasoning-dots) 8px 9px / 17px 13px,
              var(--lab-reasoning-dots) 10px 3px / 41px 23px, var(--lab-reasoning-track);
}
input { position: relative; width: 100%; height: 44px; top: -8px; margin: 0; cursor: ew-resize; border-radius: 24px; }
input:focus-visible { outline: 2px solid var(--lab-selected-fg); outline-offset: 2px; }
@media (forced-colors: none) {
  input { appearance: none; background: transparent; }
  input::-webkit-slider-thumb {
    appearance: none;
    width: var(--size);
    height: var(--size);
    border: 1px solid var(--lab-border);
    border-radius: 50%;
    background: var(--lab-bg-card);
    box-shadow: var(--lab-shadow-card);
  }
  input::-moz-range-thumb {
    box-sizing: border-box;
    width: var(--size);
    height: var(--size);
    border: 1px solid var(--lab-border);
    border-radius: 50%;
    background: var(--lab-bg-card);
    box-shadow: var(--lab-shadow-card);
  }
}
@media (max-width: 768px) {
  .model-button { padding: 8px; font-size: var(--lab-caption); }
}
@media (max-width: 360px) {
  .spark { display: none; }
}
</style>
