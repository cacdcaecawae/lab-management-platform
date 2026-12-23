<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { phone } from '@/layouts/phone'
import PreviewZoom from './PreviewZoom.vue'
import { holder, useGestures, type Spot } from './zoom'

// A picture or a page of the given size, first shown whole (or, without a height, as wide as the box), never enlarged.
// pan: a mouse drags it. A document keeps the mouse for selecting text.
const props = defineProps<{ width: number; height?: number; pan?: boolean }>()
const margin = 12
const box = ref<HTMLElement>(), content = ref<HTMLElement>()
const hold = holder()
const room = ref({ width: 0, height: 0 })
const chosen = ref<number>() // unset: as large as fits, also after the box changes its size
const fit = computed(() => {
  const wide = (room.value.width - 2 * margin) / props.width
  return Math.max(.02, Math.min(1, wide, props.height ? (room.value.height - 2 * margin) / props.height : 1))
})
const scale = computed(() => chosen.value ?? fit.value)
const roomy = computed(() => scale.value * props.width > room.value.width || scale.value * (props.height ?? 0) > room.value.height)

async function zoom(to: number, at: Spot = { x: room.value.width / 2, y: room.value.height / 2 }) {
  const next = Math.max(Math.min(.1, fit.value), Math.min(5, to))
  await hold(box.value!, content.value!, at, () => {
    chosen.value = Math.abs(next / fit.value - 1) < .001 ? undefined : next
    return nextTick()
  })
}
useGestures(box, {
  zoom: (factor, at) => void zoom(scale.value * factor, at),
  move: (x, y) => box.value!.scrollBy(x, y),
  double: at => { if (props.pan || phone.value) void zoom(chosen.value ? fit.value : Math.max(1, fit.value * 2), at) },
})

function drag(event: PointerEvent) {
  if (!props.pan || event.pointerType !== 'mouse' || event.button) return
  const el = box.value!, from = { x: el.scrollLeft + event.clientX, y: el.scrollTop + event.clientY }
  el.setPointerCapture(event.pointerId)
  const move = (e: PointerEvent) => el.scrollTo(from.x - e.clientX, from.y - e.clientY)
  el.addEventListener('pointermove', move)
  el.addEventListener('lostpointercapture', () => el.removeEventListener('pointermove', move), { once: true })
}

let sized: ResizeObserver | undefined
function measure() { room.value = { width: box.value!.clientWidth, height: box.value!.clientHeight } }
onMounted(() => {
  measure()
  if (!('ResizeObserver' in window)) return
  sized = new ResizeObserver(measure)
  sized.observe(box.value!)
})
onBeforeUnmount(() => sized?.disconnect())
</script>

<template>
  <div class="zoom-box">
    <div ref="box" class="view" :class="{ pan: pan && roomy }" tabindex="0" @pointerdown="drag">
      <div ref="content" class="content" :class="{ long: !height }" :style="{ width: scale * width + 'px', height: height && scale * height + 'px' }"><slot :scale="scale" /></div>
    </div>
    <nav aria-label="缩放"><PreviewZoom :scale="scale" :fitted="chosen === undefined" @zoom="factor => zoom(scale * factor)" @fit="zoom(fit)" /></nav>
  </div>
</template>

<style scoped>
.zoom-box { display: flex; flex-direction: column; min-height: 0; }
/* Two fingers zoom the picture, not the site. */
.view { flex: 1; min-height: 0; display: flex; overflow: auto; overflow-anchor: none; overscroll-behavior: contain; touch-action: pan-x pan-y;
  background: var(--lab-bg); outline-offset: -2px; }
.pan { cursor: grab; }
.pan:active { cursor: grabbing; }
.view:has(.long) { scrollbar-gutter: stable; } /* or the width that fits would change with the scrollbar */
.content { flex: none; margin: auto; }
.long { margin: 12px auto; align-self: start; }
nav { display: flex; justify-content: center; padding: 4px; }
</style>
