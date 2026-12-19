<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Refresh } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import type { GatewayModel } from './api'

const props = defineProps<{ models: GatewayModel[]; model: string; disabled: boolean }>()
const effort = defineModel<string>('effort', { required: true })
const emit = defineEmits<{ select: [id: string]; reload: [] }>()
const names: Record<string, string> = { none: 'None', minimal: 'Minimal', low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra High', max: 'Max' }
const current = computed(() => props.models.find(item => item.id === props.model))
const levels = computed(() => current.value?.efforts ?? [])
const index = computed(() => levels.value.indexOf(effort.value))
const ratio = (at: number) => (levels.value.length > 1 ? at / (levels.value.length - 1) : 0)
const accent = computed(() => ({ '--ratio': ratio(index.value) }))
const panel = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()

// The thumb follows the pointer between levels while dragging and glides to the nearest level on release.
const position = ref(0)
const pressed = ref(false)
const dragging = ref(false)
watch(index, at => { if (!pressed.value) position.value = at }, { immediate: true })
function slide(value: number) {
  position.value = value
  effort.value = levels.value[Math.round(value)]!
}
function release() {
  pressed.value = dragging.value = false
  position.value = index.value
}
const moves: Record<string, (at: number) => number> = {
  ArrowLeft: at => at - 1, ArrowDown: at => at - 1, PageDown: at => at - 1,
  ArrowRight: at => at + 1, ArrowUp: at => at + 1, PageUp: at => at + 1,
  Home: () => 0, End: () => levels.value.length - 1,
}
function step(event: KeyboardEvent) {
  const move = moves[event.key]
  if (!move) return
  event.preventDefault()
  effort.value = levels.value[Math.min(Math.max(move(index.value), 0), levels.value.length - 1)]!
}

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
          <header class="depth" :style="accent"><span>思考深度</span><strong aria-hidden="true">{{ names[effort] }}</strong></header>
          <div class="track" :class="{ pressed, dragging }" :style="{ '--ratio': ratio(position) }">
            <span v-for="(level, at) in levels" :key="level" class="stop" :class="{ lit: at <= position }" :style="{ '--at': ratio(at) }" />
            <span class="thumb" />
            <input type="range" min="0" :max="levels.length - 1" step="any" :value="position"
                   aria-label="思考深度" :aria-valuetext="names[effort]"
                   @input="slide(($event.target as HTMLInputElement).valueAsNumber)" @change="release" @keydown="step"
                   @pointerdown="pressed = true" @pointermove="dragging = pressed" @pointerup="release" @pointercancel="release" />
          </div>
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
.model-button strong, .depth strong {
  color: var(--lab-reasoning);
  color: color-mix(in srgb, var(--lab-selected-fg), var(--lab-reasoning) calc(var(--ratio) * 100%));
  transition: color 0.28s;
}
.spark { width: 16px; height: 16px; fill: currentColor; flex-shrink: 0; }
header { display: flex; align-items: center; justify-content: space-between; min-height: 32px; padding-left: 12px; color: var(--lab-text-3); font-size: var(--lab-caption); }
header.depth { padding-right: 12px; }
.depth strong { font-size: var(--lab-heading); }
.models { max-height: min(36dvh, 320px); overflow-y: auto; margin-bottom: 8px; }
.models button { width: 100%; justify-content: space-between; text-align: left; background: transparent; border-radius: var(--lab-radius); overflow-wrap: anywhere; }
.models button:hover { background: var(--lab-bg); }
.models button[aria-pressed="true"] { background: var(--lab-selected-bg); color: var(--lab-selected-fg); }
.models small { display: block; font-size: var(--lab-caption); }

/* Blue-violet pill that ends under the thumb; one dot per level. The native range on top takes pointer and keys. */
.track {
  --size: 28px;
  --glide: 0.28s cubic-bezier(0.22, 1, 0.36, 1);
  position: relative;
  height: var(--size);
  margin: 4px 12px 12px;
  border-radius: var(--size);
  background: var(--lab-bg);
}
.track::before {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: calc(var(--size) + (100% - var(--size)) * var(--ratio));
  border-radius: inherit;
  background: var(--lab-reasoning-dots) 2px 4px / 31px 19px, var(--lab-reasoning-dots) 8px 9px / 17px 13px,
              var(--lab-reasoning-dots) 10px 3px / 41px 23px, var(--lab-reasoning-track);
  transition: width var(--glide);
}
.stop {
  position: absolute;
  top: 50%;
  left: calc(var(--size) / 2 + (100% - var(--size)) * var(--at));
  width: 4px;
  height: 4px;
  margin: -2px;
  border-radius: 50%;
  background: var(--lab-text-3);
  opacity: 0.4;
  transition: background-color 0.2s, opacity 0.2s;
}
.stop.lit { background: var(--lab-bg-card); opacity: 1; }
.thumb {
  position: absolute;
  top: 0;
  left: calc((100% - var(--size)) * var(--ratio));
  box-sizing: border-box;
  width: var(--size);
  height: var(--size);
  border: 1px solid var(--lab-border);
  border-radius: 50%;
  background: var(--lab-bg-card);
  box-shadow: var(--lab-shadow-card);
  transition: left var(--glide), transform 0.16s ease-out;
}
.track.dragging::before { transition: none; }
.track.dragging .thumb { transition: transform 0.16s ease-out; }
.track.pressed .thumb { transform: scale(1.12); }
.track:has(input:focus-visible) .thumb { outline: 2px solid var(--lab-selected-fg); outline-offset: 2px; }
input {
  position: absolute;
  inset: -8px 0;
  width: 100%;
  height: calc(100% + 16px);
  margin: 0;
  opacity: 0;
  cursor: pointer;
  appearance: none;
}
.track.dragging input { cursor: grabbing; }
/* Same thumb width as the drawn one, so the pointer maps to the same level. */
input::-webkit-slider-thumb { appearance: none; width: var(--size); height: var(--size); }
input::-moz-range-thumb { width: var(--size); height: var(--size); border: 0; }
@media (forced-colors: active) {
  .track::before, .track > span { display: none; }
  input { opacity: 1; appearance: auto; }
}
@media (max-width: 768px) {
  .model-button { padding: 8px; font-size: var(--lab-caption); }
}
@media (max-width: 360px) {
  .spark { display: none; }
}
</style>
