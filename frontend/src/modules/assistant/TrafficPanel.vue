<script setup lang="ts">
import { computed } from 'vue'
import { Connection, Coin, Finished, User } from '@element-plus/icons-vue'
import type { Overview } from '@/modules/codex/api'
import { formatUSD, labDate } from '@/utils/format'
import type { WebUsage } from './api'

const props = defineProps<{ web?: WebUsage; local?: Overview; period: 'today' | 'month' | 'total'; unified: boolean }>()
defineEmits<{ manage: [] }>()
const count = (value?: number | null) => value == null ? '—' : value.toLocaleString('zh-CN')
const rows = computed(() => {
  const data = props.web ? props.web.members.filter(m => m.usage).map(m => {
    const u = m.usage!
    return { name: m.name, calls: u.requests, web: u, cost: null, reset: null }
  }) : (props.local?.members ?? []).filter(m => m.usage?.[props.period].calls || (!m.usage && m.quota)).map(m => {
    const u = m.usage?.[props.period]
    return { name: m.name, calls: u?.calls, web: null, cost: u?.cost, reset: m.reset_at }
  })
  const rank = props.web ? 'calls' : 'cost'
  return data.sort((a, b) => (b[rank] ?? -1) - (a[rank] ?? -1))
})
const peak = computed(() => rows.value[0]?.[props.web ? 'calls' : 'cost'] ?? 0)
const stats = computed(() => {
  const data = rows.value
  const unknown = props.local?.available === false || data.some(r => r.calls == null)
  const sum = (field: 'calls' | 'cost') =>
    unknown || data.some(r => r[field] == null) ? null : data.reduce((n, r) => n + (r[field] ?? 0), 0)
  const calls = sum('calls')
  const completed = data.reduce((n, r) => n + (r.web?.completed ?? 0), 0)
  return [
    props.web ? { label: '完成率', icon: Finished, value: calls ? +(completed / calls * 100).toFixed(1) + '%' : '—' }
      : { label: '估算费用', icon: Coin, value: formatUSD(sum('cost')) },
    { label: '请求次数', icon: Connection, value: count(calls) },
    { label: '活跃成员', icon: User, value: unknown ? '—' : count(data.filter(r => r.calls).length) },
  ]
})
const dailyPeak = computed(() => Math.max(0, ...(props.web?.daily.map(d => d.requests) ?? [])))
const days = computed(() => {
  if (!props.web?.daily.length) return []
  const [y, m] = props.web.month.split('-').map(Number)
  const daily = new Map(props.web.daily.map(p => [p.day, p.requests]))
  const today = labDate()
  const length = today.startsWith(props.web.month) ? Math.max(Number(today.slice(-2)), ...daily.keys()) : new Date(y!, m!, 0).getDate()
  const step = Math.ceil(length / 6)
  return Array.from({ length }, (_, i) => {
    const day = i + 1
    const calls = daily.get(day) ?? 0
    return { day, label: i % step ? '' : day, title: m + ' 月 ' + day + ' 日 · ' + count(calls) + ' 次请求', height: calls / dailyPeak.value * 100 }
  })
})
</script>

<template>
  <div class="stats">
    <div v-for="item in stats" :key="item.label">
      <span><el-icon><component :is="item.icon" /></el-icon>{{ item.label }}</span>
      <strong>{{ item.value }}</strong>
    </div>
  </div>
  <section v-if="days.length" class="daily">
    <h2>每日请求<span>峰值 {{ count(dailyPeak) }} 次</span></h2>
    <div class="bars">
      <el-tooltip v-for="d in days" :key="d.day" :content="d.title" placement="top" :show-after="80">
        <div class="bar" :aria-label="d.title" role="img" :tabindex="d.height ? 0 : undefined">
          <div><i v-if="d.height" :style="{height:d.height+'%'}" /></div>
          <span>{{ d.label }}</span>
        </div>
      </el-tooltip>
    </div>
  </section>
  <template v-if="rows.length">
    <h2>成员用量</h2>
    <table class="members ledger" :class="web ? 'chat' : 'local'" aria-label="成员用量">
      <thead><tr>
        <th>成员</th><th>{{ web ? '请求次数' : '估算费用 (USD)' }}</th>
        <th>{{ web ? '已完成' : '请求次数' }}</th>
      </tr></thead>
      <tbody>
        <tr v-for="(r, i) in rows" :key="i">
          <th scope="row">{{ r.name }}<div v-if="r.reset">{{ new Date(r.reset).toLocaleDateString('zh-CN') }} 重建后</div></th>
          <td class="calls">
            <span v-if="r.web">{{ count(r.calls) }}<span class="mobile"> 次请求</span></span>
            <span v-else>{{ formatUSD(r.cost) }}</span>
            <el-progress v-if="peak" :percentage="(r.web ? r.calls! : r.cost ?? 0) / peak * 100"
              :show-text="false" :aria-label="web ? '相对最高请求次数' : '相对最高费用'" />
          </td>
          <td v-if="r.web"><span class="mobile">已完成 </span>{{ count(r.web.completed) }}</td>
          <td v-else>{{ count(r.calls) }}<span class="mobile"> 次请求</span></td>
        </tr>
      </tbody>
    </table>
  </template>
  <div v-else-if="local?.available !== false" class="empty">
    <h2>暂无请求记录</h2>
    <el-button type="primary" @click="$emit('manage')">{{ web && !unified ? '管理网页权限' : '管理成员密钥' }}</el-button>
  </div>
</template>

<style scoped>
.stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); padding: 20px 0; border-block: 1px solid var(--lab-border); }
.stats > div { display: grid; gap: 8px; padding-inline: 20px; border-left: 1px solid var(--lab-border); }
.stats > div:first-child { padding-left: 0; border: none; }
.stats span { display: flex; align-items: center; gap: 8px; }
.stats .el-icon { color: var(--lab-selected-fg); font-size: var(--el-font-size-large); }
.stats strong { font-size: var(--el-font-size-extra-large); overflow-wrap: anywhere; }
h2 { font-size: var(--el-font-size-large); margin: 20px 0 12px; }
h2 span { margin-left: 16px; font-size: var(--el-font-size-base); font-weight: 400; }
.daily { padding-bottom: 12px; border-bottom: 1px solid var(--lab-border); }
.bars { display: flex; align-items: end; }
.bar { flex: 1; min-width: 0; cursor: default; }
.bar > div { height: 112px; display: flex; align-items: end; justify-content: center; border-bottom: 1px solid var(--lab-border); }
.bar i { width: min(60%, 32px); min-height: 2px; border-radius: 4px 4px 0 0; background: var(--el-color-primary); }
.bar:hover i, .bar:focus i { background: var(--el-color-primary-dark-2); }
.bar span { display: block; height: 20px; text-align: center; margin-top: 8px; font-size: var(--lab-caption); }
.calls .el-progress { max-width: 176px; margin-top: 4px; }
.empty { text-align: center; padding-block: 24px; }
@media (max-width: 900px) {
  .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); row-gap: 20px; }
  .stats > div { padding-inline: 12px 0; }
  .stats > div:first-child { grid-column: 1 / -1; }
  .stats > div:not(:last-child) { padding-inline: 0 8px; border: none; }
}
</style>
