<script setup lang="ts">
import { onMounted, ref } from 'vue'

// The edge of the conversation: drag it, or focus it and use the arrow keys, to give the pane beside it more room.
// A double click returns to the usual width. The conversation itself never gets narrower than it can be read.
const props = defineProps<{ label: string; side: 'left' | 'right'; pane: () => HTMLElement; min: number; max: number }>()
const width = defineModel<number>() // unset: the usual width
const edge = ref<HTMLElement>()
const now = ref(0)
const towards = props.side === 'left' ? 1 : -1

function set(to: number) {
  const room = props.pane().offsetWidth + edge.value!.parentElement!.clientWidth - 352
  width.value = now.value = Math.round(Math.max(props.min, Math.min(props.max, room, to)))
}
function drag(event: PointerEvent) {
  if (event.button) return
  const el = edge.value!, from = props.pane().offsetWidth, start = event.clientX
  el.setPointerCapture(event.pointerId)
  const move = (e: PointerEvent) => set(from + (e.clientX - start) * towards)
  el.addEventListener('pointermove', move)
  el.addEventListener('lostpointercapture', () => el.removeEventListener('pointermove', move), { once: true })
}
const measure = () => { now.value = props.pane().offsetWidth }
const step = (by: number) => set(props.pane().offsetWidth + by * towards)
onMounted(measure)
</script>

<template>
  <div ref="edge" class="edge" :class="side" role="separator" aria-orientation="vertical" tabindex="0" :aria-label="label"
    :aria-valuenow="now" :aria-valuemin="min" :aria-valuemax="max" @focus="measure" @mousedown.prevent @pointerdown="drag"
    @dblclick="width = undefined" @keydown.left.prevent="step(-24)" @keydown.right.prevent="step(24)" />
</template>

<style scoped>
/* Wider than it looks, and mostly outside the conversation, whose scrollbar is right beside it. */
.edge { position: absolute; inset-block: 0; width: 10px; z-index: 2; cursor: col-resize; touch-action: none; outline: none; }
.left { left: -4px; }
.right { right: -8px; }
.edge::after { content: ''; position: absolute; inset-block: 0; width: 1px; opacity: 0;
  background: linear-gradient(transparent, color-mix(in srgb, var(--lab-text) 40%, transparent), transparent); }
.left::after { left: 3px; }
.right::after { right: 7px; }
.edge:is(:hover, :active, :focus-visible)::after { opacity: 1; }
.edge:focus-visible::after { width: 2px; background: var(--el-color-primary); }
@media (prefers-reduced-motion: no-preference) { .edge::after { transition: opacity .12s ease .06s; } }
</style>
