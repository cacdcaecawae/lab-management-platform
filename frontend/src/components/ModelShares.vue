<script setup lang="ts">
import { computed } from 'vue'
import { PieChart } from '@element-plus/icons-vue'
import { formatTokens, modelColor, modelLabel } from '@/utils/format'
import type { ModelUse } from './usageActivity'

const props = defineProps<{ models: ModelUse[] | null; names: Map<string, string> }>()
const all = computed(() => props.models ?? [])
const total = computed(() => all.value.reduce((sum, m) => sum + m.tokens, 0))
// Five rows at most, as tall as the squares beside them. The smallest models share the last one.
const shares = computed(() => {
  const used = all.value.filter(m => m.tokens).sort((a, b) => b.tokens - a.tokens)
  const small = used.length > 5 ? used.splice(4) : []
  const label = (model: string) => modelLabel(model, props.names, all.value.map(m => m.model))
  const rows = used.map(m => ({ tokens: m.tokens, tint: modelColor(m.model), name: label(m.model), title: m.model }))
  if (small.length) rows.push({ tokens: small.reduce((sum, m) => sum + m.tokens, 0), tint: 'var(--lab-text-3)',
    name: `其他 ${small.length} 个模型`, title: small.map(m => label(m.model)).join('、') })
  let start = 0
  return rows.map(m => {
    const pct = m.tokens / total.value * 100
    // Adjacent models can share a hue. Keep a thin divider even for small slices.
    const edge = start + (pct < 100 ? Math.min(.6, pct / 4) : 0)
    const stop = `var(--lab-bg-card) ${start}% ${edge}%, ${m.tint} ${edge}% ${start + pct}%`
    start += pct
    return { ...m, pct, stop }
  })
})
</script>

<template>
  <section>
    <h2><el-icon class="usage-icon small" style="--usage-color: var(--lab-chart-4)" aria-hidden="true"><PieChart /></el-icon>模型占比 <small>近 30 天</small></h2>
    <el-empty v-if="!shares.length" :image-size="56" :description="models ? '近 30 天没有使用' : '模型占比暂不可用'" />
    <div v-else class="shares">
      <div class="ring" :style="{ background: 'conic-gradient(' + shares.map(s => s.stop).join() + ')' }" aria-hidden="true">
        <div><small>合计</small><b>{{ formatTokens(total) }}</b></div>
      </div>
      <ul>
        <li v-for="m in shares" :key="m.name">
          <i :style="{ background: m.tint }" />
          <span :title="m.title">{{ m.name }}</span>
          <small>{{ formatTokens(m.tokens) }}</small>
          <b>{{ m.pct < 1 ? '<1' : Math.round(m.pct) }}%</b>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
section { container-type: inline-size; display: flex; flex-direction: column; height: 100%; font-variant-numeric: tabular-nums; }
h2 { display: flex; align-items: center; gap: 8px; min-height: 32px; margin: 0 0 12px; font-size: var(--lab-heading); }
small { font-size: var(--lab-caption); color: var(--lab-text-3); font-weight: normal; }
.shares { display: flex; align-items: center; gap: 20px; flex: 1; }
.ring, .ring div { display: grid; place-items: center; border-radius: 50%; flex: none; }
.ring { width: 128px; height: 128px; }
.ring div { width: 76%; height: 76%; background: var(--lab-bg-card); align-content: center; gap: 2px; }
ul { flex: 1; min-width: 0; list-style: none; margin: 0; padding: 0; }
li { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto 40px; align-items: center; gap: 10px; padding: 7px 0; font-size: var(--lab-caption); }
li i { width: 10px; height: 10px; border-radius: 50%; }
li span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
li b { text-align: right; }
/* The name matters more than its Token count. */
@container (max-width: 350px) { li small { display: none; } li { grid-template-columns: 10px minmax(0, 1fr) 40px; } }
@media (max-width: 480px) { .shares { gap: 18px; } .ring { width: 108px; height: 108px; } }
@media (max-width: 360px) { .shares { gap: 14px; } .ring { width: 84px; height: 84px; } .ring small { display: none; } li { grid-template-columns: 8px minmax(0, 1fr) 34px; gap: 6px; } li i { width: 8px; height: 8px; } }
</style>
