<script setup lang="ts">
import { computed } from 'vue'
import { Odometer } from '@element-plus/icons-vue'
import { formatTime } from '@/utils/format'
import type { PoolAccount } from './api'

const props = defineProps<{ accounts: PoolAccount[] | null; asOf: string }>()
const windows = [{ field: 'short', title: '5 小时' }, { field: 'week', title: '7 天' }] as const
const states = { ready: '可用', spent: '等待重置', stale: '待更新', off: '已停用', unknown: '暂无读数' }
const enabled = computed(() => props.accounts?.filter(row => row.state === 'ready').length ?? 0)
const percent = (v: number) => +v.toFixed(1) + '%'
function remaining(when: string | null) {
  if (!when) return ''
  const mins = Math.ceil((Date.parse(when) - Date.parse(props.asOf)) / 60000)
  if (mins <= 0) return '待更新'
  if (mins >= 1440) return Math.floor(mins / 1440) + ' 天 ' + Math.floor(mins / 60 % 24) + ' 小时后重置'
  return (mins >= 60 ? Math.floor(mins / 60) + ' 小时 ' : '') + mins % 60 + ' 分钟后重置'
}
</script>

<template>
  <section class="pool">
    <div class="title">
      <h2><el-icon class="usage-icon small" style="--usage-color: var(--lab-chart-2)" aria-hidden="true"><Odometer /></el-icon>账号池 <small v-if="accounts?.length">{{ accounts.length }} 个账号<span v-if="enabled"> · {{ enabled }} 个额度可用</span></small></h2>
      <small>读取于 {{ formatTime(asOf).slice(-5) }}</small>
    </div>
    <el-empty v-if="!accounts?.length" :image-size="56" :description="accounts ? '暂无匹配的账号' : '账号额度暂不可用'" />
    <div v-else class="accounts">
      <div v-for="(row, i) in accounts" :key="i" class="account">
        <div class="name"><strong>账号 {{ String(i+1).padStart(2, '0') }}</strong><small>{{ row.plan }}</small></div>
        <div class="windows">
          <div v-for="w in windows" :key="w.field" class="reading">
            <span>{{ w.title }}</span>
            <el-popover v-if="row[w.field]" trigger="click" :width="230" placement="top">
              <template #reference>
                <button type="button" :aria-label="'账号 ' + (i+1) + ' ' + w.title + '已用 ' + percent(row[w.field]!.used) + '，查看重置时间'">
                  <span class="bar">
                    <span :style="{width: percent(row[w.field]!.used)}" />
                    <i v-if="row[w.field]!.elapsed != null" :style="{left: percent(row[w.field]!.elapsed!)}" />
                  </span>
                  <b>已用 {{ percent(row[w.field]!.used) }}</b>
                  <small>{{ remaining(row[w.field]!.reset) }}</small>
                </button>
              </template>
              <div>剩余 {{ percent(100 - row[w.field]!.used) }}</div>
              <div v-if="row[w.field]!.elapsed != null">本期时间已过 {{ percent(row[w.field]!.elapsed!) }}</div>
              <div v-if="row[w.field]!.reset">重置于 {{ formatTime(row[w.field]!.reset) }}</div>
              <div v-if="row.read_at">采集于 {{ formatTime(row.read_at) }}</div>
            </el-popover>
            <span v-else class="empty">—</span>
          </div>
        </div>
        <el-tag class="status-tag" :type="row.state === 'ready' ? 'success' : ['stale', 'spent'].includes(row.state) ? 'warning' : 'info'">
          {{ states[row.state] }}
        </el-tag>
      </div>
    </div>
  </section>
</template>

<style scoped>
.pool { padding: 20px 0; }
.title, .account, .reading, .windows { display: flex; align-items: center; gap: 12px; }
.title { justify-content: space-between; margin-bottom: 12px; }
h2 { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; font-size: var(--lab-heading); margin: 0; }
small, .empty { font-size: var(--lab-caption); font-weight: normal; color: var(--lab-text-3); }
.accounts { padding: 0 16px; border: 1px solid var(--lab-border); border-radius: var(--lab-radius-lg); }
.account { justify-content: space-between; padding: 16px 0; }
.account + .account { border-top: 1px solid var(--lab-border); }
.name { display: grid; gap: 4px; width: 16%; overflow-wrap: anywhere; }
.windows { flex: 1; gap: 28px; }
.reading { flex: 1; gap: 8px; font-size: var(--lab-caption); align-items: baseline; }
.reading > span { white-space: nowrap; }
button {
  display: grid; flex: 1; padding: 0; border: none; background: none; color: inherit; font: inherit; cursor: pointer;
  grid-template-columns: minmax(64px,1fr) auto; align-items: center; gap: 4px 12px; text-align: left;
}
button small { grid-column: 1 / -1; }
.bar { height: 6px; border-radius: 8px; position: relative; background: var(--lab-bg-hover); }
.bar span { display: block; background: var(--lab-text-3); border-radius: 8px; height: 100%; }
.bar i { position: absolute; width: 2px; top: -4px; height: 14px; background: var(--lab-text); box-shadow: 0 0 0 1px var(--lab-bg-card); }
.empty { flex: 1; }
@container (max-width: 720px) {
  .account { display: grid; grid-template-columns: 1fr auto; }
  .name { display: flex; align-items: baseline; gap: 12px; width: auto; }
  .windows { grid-area: 2 / 1 / 3 / 3; display: grid; gap: 12px; }
  .reading > span:first-child { min-width: 44px; }
  .accounts { padding-inline: 12px; }
}
</style>
