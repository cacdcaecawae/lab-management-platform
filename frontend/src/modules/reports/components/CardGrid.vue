<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import type { WeeklyReport } from '@/api/types'
import MissedCard from './MissedCard.vue'
import PackageCard from './PackageCard.vue'

// Two full rows of large cards, the rest on demand. least: the narrowest a card may get.
// missed: weeks without a report. Each has its place among the others as a blank card that takes the package itself.
const props = defineProps<{ reports: WeeklyReport[]; missed?: string[]; by: 'person' | 'week'; least: number }>()
const emit = defineEmits<{ saved: [report: WeeklyReport] }>()
const cards = computed(() => {
  const found: { week: string; report?: WeeklyReport }[] = props.reports.map((report) => ({ week: report.week_start, report }))
  if (!props.missed?.length) return found
  return found.concat(props.missed.map((week) => ({ week }))).sort((a, b) => b.week.localeCompare(a.week))
})
const GAP = 20
const all = ref(false)
const width = ref(0)
const grid = useTemplateRef<HTMLElement>('grid')
const watcher = new ResizeObserver(([entry]) => { width.value = entry!.contentRect.width })
onMounted(() => watcher.observe(grid.value!))
onBeforeUnmount(() => watcher.disconnect())
const columns = computed(() => Math.max(1, Math.floor((width.value + GAP) / (props.least + GAP))))
const limit = computed(() => all.value ? Infinity : columns.value === 1 ? 6 : columns.value * 2)
</script>

<template>
  <div ref="grid" class="cards" :style="{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }">
    <!-- hidden, not removed: a blank card may be taking a package while the window gets narrower -->
    <template v-for="(c, i) in cards" :key="c.report?.id ?? c.week">
      <PackageCard v-if="c.report" v-show="i < limit" :report="c.report" :by="by" />
      <MissedCard v-else v-show="i < limit" :week="c.week" @saved="emit('saved', $event)" />
    </template>
  </div>
  <el-button v-if="limit < cards.length" class="more" @click="all = true">显示其余 {{ cards.length - limit }} {{ missed?.length ? '周' : '份' }}</el-button>
</template>

<style scoped>
.cards {
  display: grid;
  gap: 20px;
}
.more {
  display: block;
  margin: 20px auto 0;
}
@media (max-width: 768px) {
  .cards {
    gap: 18px;
    padding: 16px;
    border-radius: var(--lab-radius-lg);
    background: var(--lab-bg-card);
    box-shadow: var(--lab-shadow-card);
  }
}
</style>
