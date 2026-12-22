<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, Check, Refresh, RefreshLeft } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import type { GatewayModel } from '@/api/types'
import { effortNames as names } from '@/utils/format'

const props = defineProps<{ models: GatewayModel[]; model: string; disabled: boolean; indicatorLabel?: string }>()
const effort = defineModel<string>('effort', { required: true })
const emit = defineEmits<{ select: [id: string]; reload: [] }>()
const current = computed(() => props.models.find(item => item.id === props.model))
const levels = computed(() => current.value?.efforts ?? [])
const position = computed(() => levels.value.indexOf(effort.value))
const ratio = computed(() => (levels.value.length > 1 ? Math.max(position.value, 0) / (levels.value.length - 1) : 0))
const accent = computed(() => ({ '--ratio': ratio.value }))
const browsing = ref(false)
const panel = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const choices = computed(() => browsing.value || !levels.value.length)
// The panel focuses the slider when it opens; only someone on the keyboard needs to see that ring.
const keyed = ref(false)

// On a phone the panel is wider than the room right of the button: keep it 12px off the screen edge.
const edge = { modifiers: [{ name: 'preventOverflow', options: { padding: 12 } }] }

function focusOption() {
  const target = panel.value?.querySelector<HTMLElement>('input, .models [aria-pressed="true"]')
    ?? panel.value?.querySelector<HTMLElement>('.pick, .models button')
  target?.focus()
}
function choose(id: string) {
  if (id !== props.model) emit('select', id)
  browsing.value = false
}
function escape(hide: () => void) {
  if (browsing.value && levels.value.length) {
    browsing.value = false
    return
  }
  hide()
  trigger.value?.focus()
}

// Stars drift right inside the fill, faster at higher levels, each twinkling on its own phase; a quarter are
// soft glows. The canvas spans the whole track so the stars keep their shape while the fill grows.
const track = ref<HTMLElement>()
const canvas = ref<HTMLCanvasElement>()
let stopStars = () => {}
watch([track, canvas], ([box, sky]) => {
  stopStars()
  stopStars = box && sky && 'ResizeObserver' in window ? sparkle(box, sky) : () => {}
})
onBeforeUnmount(() => stopStars())

function sparkle(box: HTMLElement, sky: HTMLCanvasElement) {
  const ctx = sky.getContext('2d')
  if (!ctx) return () => {}
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches
  const tints = getComputedStyle(box).getPropertyValue('--lab-reasoning-stars').split(',').map(t => t.trim())
  const stars = Array.from({ length: 36 }, (_, i) => {
    const glow = i % 4 === 0
    return {
      glow, tint: tints[i % tints.length], x: 0, y: 4 + Math.random() * 22,
      r: glow ? 1.2 + Math.random() * 1.4 : 0.4 + Math.random() * 0.7,
      vx: glow ? 0.06 + Math.random() * 0.12 : 0.12 + Math.random() * 0.25, vy: (Math.random() - 0.5) * 0.06,
      phase: Math.random() * Math.PI * 2, twinkle: 0.015 + Math.random() * 0.04,
    }
  })
  let width = 0
  let height = 0
  let frame = 0
  let then = performance.now()
  const draw = (now: number) => {
    const steps = still ? 0 : Math.min((now - then) / (1000 / 60), 3) // the same speed on 60 Hz and 120 Hz screens
    then = now
    const boost = 0.7 + 1.4 * ratio.value
    ctx.clearRect(0, 0, width, height)
    for (const star of stars) {
      star.x += star.vx * boost * steps
      star.y += star.vy * steps
      star.phase += star.twinkle * steps
      if (star.x > width + 4) {
        star.x = -4
        star.y = 4 + Math.random() * (height - 8)
      }
      if (star.y < 3 || star.y > height - 3) star.vy *= -1
      const alpha = (Math.sin(star.phase) / 2 + 0.5) * (star.glow ? 0.55 : 0.95)
      const radius = star.glow ? star.r * 2.4 : star.r
      if (star.glow) {
        const light = ctx.createRadialGradient(star.x, star.y, 0, star.x, star.y, radius)
        light.addColorStop(0, `rgb(${star.tint} / ${alpha})`)
        light.addColorStop(1, `rgb(${star.tint} / 0)`)
        ctx.fillStyle = light
      } else ctx.fillStyle = `rgb(${star.tint} / ${alpha})`
      ctx.beginPath()
      ctx.arc(star.x, star.y, radius, 0, Math.PI * 2)
      ctx.fill()
    }
    if (!still) frame = requestAnimationFrame(draw)
  }
  const resize = new ResizeObserver(() => {
    const scale = devicePixelRatio || 1
    const first = !width // the popover lays the track out after it mounts: scatter the stars on the first real width
    width = box.clientWidth
    if (first) for (const star of stars) star.x = Math.random() * width
    height = box.clientHeight
    sky.style.width = `${width}px`
    sky.style.height = `${height}px`
    sky.width = Math.round(width * scale)
    sky.height = Math.round(height * scale)
    ctx.setTransform(scale, 0, 0, scale, 0, 0)
    if (still) draw(performance.now())
  })
  resize.observe(box)
  if (!still) frame = requestAnimationFrame(draw)
  return () => {
    cancelAnimationFrame(frame)
    resize.disconnect()
  }
}
</script>

<template>
  <el-popover trigger="click" role="dialog" placement="top-start" width="min(276px, calc(100vw - 24px))"
              :disabled="disabled" :show-arrow="false" :persistent="false" :trigger-keys="[]" :popper-options="edge"
              :popper-style="{ borderRadius: '20px', boxShadow: 'var(--lab-composer-shadow)' }"
              @before-enter="browsing = false" @after-enter="focusOption">
    <template #reference>
      <button ref="trigger" class="model-button" type="button" :disabled="disabled" :style="accent"
              @pointerdown="keyed = false" @keydown="keyed = true"
              aria-label="选择模型和思考深度" :aria-description="[current?.name, names[effort], indicatorLabel].filter(Boolean).join(' ')">
        <slot v-if="$slots.indicator" name="indicator" />
        <svg v-else class="spark" viewBox="0 0 20 20" aria-hidden="true"><path d="M8 2Q8.6 9.4 16 10Q8.6 10.6 8 18Q7.4 10.6 0 10Q7.4 9.4 8 2M15 0Q15.4 3.6 19 4Q15.4 4.4 15 8Q14.6 4.4 11 4Q14.6 3.6 15 0"/></svg>
        <slot name="summary">
          <span>{{ current?.name || '跟随电脑' }}</span><strong v-if="names[effort]">{{ names[effort] }}</strong>
        </slot>
      </button>
    </template>
    <template #default="{ hide }">
      <div ref="panel" class="options" :class="{ keyed }" :style="accent" @keydown.esc.stop.prevent="escape(hide)"
           @pointerdown="keyed = false" @keydown="keyed = true">
        <Transition :name="choices ? 'forward' : 'back'" mode="out-in" @after-enter="focusOption">
          <div v-if="choices" key="models">
            <header>
              <IconButton v-if="levels.length" :icon="ArrowLeft" label="返回思考深度" @click="browsing = false" />
              <slot v-else name="control" />
              <strong>选择模型</strong>
              <IconButton :icon="Refresh" label="刷新模型" @click="hide(); emit('reload')" />
            </header>
            <div class="models" role="group" aria-label="模型">
              <button v-for="item in models" :key="item.id" type="button" :aria-pressed="item.id === model"
                      :title="item.id" @click="choose(item.id)">
                <span>{{ item.name }}<small v-if="models.some(m => m.name === item.name && m.id !== item.id)">{{ item.id }}</small></span>
                <el-icon v-if="item.id === model"><Check /></el-icon>
              </button>
            </div>
          </div>
          <div v-else key="depth">
            <header>
              <slot v-if="$slots.control" name="control" />
              <svg v-else class="spark depth" viewBox="0 0 20 20" aria-hidden="true"><path d="M8 2Q8.6 9.4 16 10Q8.6 10.6 8 18Q7.4 10.6 0 10Q7.4 9.4 8 2M15 0Q15.4 3.6 19 4Q15.4 4.4 15 8Q14.6 4.4 11 4Q14.6 3.6 15 0"/></svg>
              <strong class="depth" aria-hidden="true">{{ names[effort] }}</strong>
              <IconButton v-if="levels.length > 1" :icon="RefreshLeft" label="恢复默认档位" @click="emit('select', model)" />
            </header>
            <button class="pick" type="button" aria-label="选择模型" @click="browsing = true">
              {{ current?.name }}<el-icon><ArrowRight /></el-icon>
            </button>
            <div v-if="levels.length > 1" ref="track" class="track">
              <span v-for="(level, at) in levels" :key="level" class="stop" :style="{ '--at': at / (levels.length - 1) }" />
              <div class="fill"><canvas ref="canvas" /></div>
              <input type="range" min="0" :max="levels.length - 1" step="1" :value="position"
                     aria-label="思考深度" :aria-valuetext="names[effort]"
                     @input="effort = levels[($event.target as HTMLInputElement).valueAsNumber]!" />
              <span class="thumb" />
            </div>
          </div>
        </Transition>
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
.model-button strong, .depth {
  color: var(--lab-reasoning);
  color: color-mix(in srgb, var(--lab-selected-fg), var(--lab-reasoning) calc(var(--ratio) * 100%));
  transition: color 0.26s;
}
.spark { width: 16px; height: 16px; fill: currentColor; flex-shrink: 0; }
header { display: grid; grid-template-columns: 32px 1fr 32px; align-items: center; text-align: center; }
header > .spark { justify-self: center; }
header strong { grid-column: 2; color: var(--lab-text); font-size: var(--lab-heading); }
.options button:not(.el-button) { background: transparent; border-radius: var(--lab-radius); overflow-wrap: anywhere; }
.options button:not(.el-button):hover { background: var(--lab-bg); }
.options .pick:not(.el-button) { margin: 0 auto; padding: 4px 8px; color: var(--lab-text-2); font-size: var(--lab-caption); }
.models { max-height: min(36dvh, 320px); overflow-y: auto; }
.models button { width: 100%; justify-content: space-between; text-align: left; }
.models button[aria-pressed="true"] { background: var(--lab-selected-bg); color: var(--lab-selected-fg); }
.models small { display: block; font-size: var(--lab-caption); }
.forward-enter-active, .forward-leave-active, .back-enter-active, .back-leave-active { transition: transform 0.12s ease-out, opacity 0.12s ease-out; }
.forward-enter-from, .back-leave-to { opacity: 0; transform: translateX(12px); }
.forward-leave-to, .back-enter-from { opacity: 0; transform: translateX(-12px); }

/* Track, level dots, the flowing fill with its stars, the thumb inset 3px at the fill's end; the native range
   on top takes pointer, touch and keys, and each level change glides. */
.track {
  --size: 30px;
  --glide: 0.26s cubic-bezier(0.22, 1, 0.36, 1);
  position: relative;
  height: var(--size);
  margin: 10px 4px 4px;
  border-radius: var(--size);
  background: var(--lab-bg);
  box-shadow: var(--lab-reasoning-groove);
  user-select: none;
}
.stop {
  position: absolute;
  top: 50%;
  left: calc(var(--size) / 2 + (100% - var(--size)) * var(--at));
  width: 3.5px;
  height: 3.5px;
  margin: -1.75px;
  border-radius: 50%;
  background: var(--lab-text-3);
  opacity: 0.35;
}
.fill {
  position: absolute;
  inset: 0 auto 0 0;
  width: calc(var(--size) + (100% - var(--size)) * var(--ratio));
  overflow: hidden;
  border-radius: inherit;
  background: var(--lab-reasoning-track) 0 50% / 200% 100%;
  box-shadow: var(--lab-reasoning-glow);
  animation: flow 6s ease-in-out infinite alternate;
  transition: width var(--glide);
}
@keyframes flow { to { background-position: 100% 50%; } }
canvas { position: absolute; top: 0; left: 0; display: block; }
input {
  position: absolute;
  z-index: 2;
  inset: -6px 0;
  width: 100%;
  height: calc(100% + 12px);
  margin: 0;
  opacity: 0;
  cursor: pointer;
  appearance: none;
}
/* The native thumb is as wide as the drawn one, so the pointer lands on the level it shows. */
input::-webkit-slider-thumb { appearance: none; width: 24px; height: 24px; }
input::-moz-range-thumb { width: 24px; height: 24px; border: 0; }
.thumb {
  position: absolute;
  z-index: 1;
  top: 3px;
  left: calc(3px + (100% - var(--size)) * var(--ratio));
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--lab-bg-card);
  box-shadow: var(--lab-reasoning-thumb);
  transition: left var(--glide), transform 0.15s ease;
}
input:active ~ .thumb { transform: scale(1.06); }
.keyed input:focus-visible ~ .thumb { outline: 2px solid var(--lab-selected-fg); outline-offset: 2px; }
@media (forced-colors: active) {
  .track > :not(input) { display: none; }
  input { opacity: 1; appearance: auto; }
}
@media (max-width: 768px) {
  .model-button { padding: 8px; font-size: var(--lab-caption); }
}
@media (max-width: 360px) {
  .spark { display: none; }
}
</style>
