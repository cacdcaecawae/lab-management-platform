<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Refresh, Search, Setting } from '@element-plus/icons-vue'
import AIHealthCard from '@/components/AIHealthCard.vue'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import { useAuthStore } from '@/stores/auth'
import { errorMessage } from '@/utils/errors'
import { codex, type Overview } from '@/modules/codex/api'
import { assistant, type WebUsage } from '../api'
import GroupOverview from '../GroupOverview.vue'
import TrafficPanel from '../TrafficPanel.vue'
import MemberKeys from '../MemberKeys.vue'
import GroupModels from '../GroupModels.vue'
import WebAccess from '../WebAccess.vue'

const auth = useAuthStore()
const unified = computed(() => !!auth.user?.ai_unified)
const hasWeb = computed(() => auth.showModule('ai'))
const hasKeys = computed(() => auth.showModule('codex') || (unified.value && hasWeb.value))
const route = useRoute()
const router = useRouter()
const tab = computed({
  get() {
    const target = route.query.tab
    if (target === 'keys' && hasKeys.value) return 'keys'
    if (target === 'web' && hasWeb.value && !unified.value) return 'web'
    return target === 'health' ? 'health' : 'traffic'
  },
  set: (value: string) => void router.replace({ query: { ...route.query, tab: value === 'traffic' ? undefined : value } }),
})
const modelOpen = computed({
  get: () => unified.value && route.query.tab === 'models',
  set: (open: boolean) => { tab.value = open ? 'models' : 'traffic' },
})
const dashboard = computed(() => unified.value && tab.value === 'traffic')
const status = ref('all')
const source = ref(hasKeys.value ? 'local' : 'web')
const showTable = computed(() => !dashboard.value && tab.value !== 'health')
const local = computed(() => tab.value === 'keys' || (tab.value === 'traffic' && source.value === 'local'))
const month = ref('')
const period = ref<'today' | 'month' | 'total'>('month')
const search = ref('')
const failures = ref<Record<number, string>>({})
const loading = ref(false)
const failure = ref('')
const reload = ref(0)
const web = ref<WebUsage>()
const keys = ref<Overview>()
const filtered = (row: { name: string }) => row.name.toLowerCase().includes(search.value.trim().toLowerCase())

const memberRows = computed(() => (keys.value?.members ?? []).filter(row =>
  filtered(row) && (status.value === 'all' || row.enabled === (status.value === 'on'))))
watch(tab, () => { status.value = 'all'; search.value = ''; failures.value = {} })
watch(unified, () => { source.value = hasKeys.value ? 'local' : 'web' })
watch([hasWeb, hasKeys], ([w, k]) => {
  if (!w || !k) source.value = k ? 'local' : 'web'
})
watch([tab, local, hasWeb, hasKeys, month, reload, unified], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  const signal = controller.signal
  failure.value = ''
  web.value = undefined
  keys.value = undefined
  loading.value = showTable.value && (local.value ? hasKeys.value : hasWeb.value)
  if (!loading.value) return
  try {
    if (local.value) {
      const data = await codex.overview(signal)
      if (!signal.aborted) keys.value = data
    } else {
      const data = await assistant.usage(tab.value === 'traffic' ? month.value : '', signal)
      if (!signal.aborted) web.value = data
    }
  } catch (err) {
    if (!signal.aborted) failure.value = errorMessage(err)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <el-card class="ai-admin" shadow="never">
    <div class="admin-head">
      <el-tabs v-model="tab">
        <el-tab-pane :label="unified ? '总览' : 'AI 流量'" name="traffic" />
        <el-tab-pane v-if="hasKeys" label="成员密钥" name="keys" />
        <el-tab-pane v-if="hasWeb && !unified" label="网页权限" name="web" />
        <el-tab-pane label="健康" name="health" />
      </el-tabs>
      <div v-if="dashboard" class="admin-tools">
        <IconButton label="刷新总览" :icon="Refresh" @click="reload++" />
        <IconButton label="本组模型权限" :icon="Setting" @click="modelOpen = true" />
      </div>
    </div>
    <GroupModels v-if="modelOpen" v-model="modelOpen" @saved="reload++" />
    <GroupOverview v-if="dashboard" :reload="reload" />
    <AIHealthCard v-else-if="tab === 'health'" :read="assistant.health" />
    <PageToolbar v-else :foldable="tab === 'keys'">
      <template v-if="tab === 'traffic'">
        <el-radio-group v-if="hasWeb && hasKeys && !unified" v-model="source" aria-label="流量来源">
          <el-radio-button value="local">本地 Codex</el-radio-button>
          <el-radio-button value="web">网页对话</el-radio-button>
        </el-radio-group>
        <el-radio-group v-if="local" v-model="period" aria-label="统计范围">
          <el-radio-button value="today">今日</el-radio-button>
          <el-radio-button value="month">本月</el-radio-button>
          <el-radio-button value="total">累计</el-radio-button>
        </el-radio-group>
        <el-date-picker v-else :model-value="web?.month || month" type="month" format="YYYY 年 M 月"
          value-format="YYYY-MM" :clearable="false" aria-label="用量月份" @update:model-value="month = $event" />
      </template>
      <el-input v-else v-model="search" :prefix-icon="Search" placeholder="搜索成员" aria-label="搜索成员" clearable />
      <el-select v-if="tab === 'keys'" v-model="status" aria-label="成员状态" class="status">
        <el-option label="全部状态" value="all" />
        <el-option label="已启用" value="on" />
        <el-option label="未启用" value="off" />
      </el-select>
      <template #actions><IconButton label="刷新数据" :icon="Refresh" :disabled="loading" @click="reload++" /></template>
    </PageToolbar>
    <div v-if="showTable" v-loading="loading" class="content">
      <el-alert v-if="failure" type="error" :closable="false" :title="failure">
        <el-button link type="primary" @click="reload++">重试</el-button>
      </el-alert>
      <el-alert v-if="keys && !keys.available" type="warning" :closable="false" title="网关连接失败，用量暂不可用" />
      <TrafficPanel v-if="tab === 'traffic' && (web || keys)" :web="web" :local="keys" :period="period"
        :unified="unified" @manage="tab = local || unified ? 'keys' : 'web'" />
      <MemberKeys v-if="tab === 'keys' && keys" v-model:failures="failures" :unified="unified" :rows="memberRows" @saved="reload++" />
      <WebAccess v-if="tab === 'web' && web" :rows="web.members.filter(m => m.id && filtered(m))" @saved="reload++" />
    </div>
  </el-card>
</template>

<style scoped>
.admin-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.admin-head .el-tabs { min-width: 0; }
.admin-tools { display: flex; }
.status { width: 140px; }
.content { min-height: 164px; font-variant-numeric: tabular-nums; }
.content > .el-alert { margin: 12px 0; }
@media (max-width: 480px) {
  .ai-admin :deep(.el-tabs--top > .el-tabs__header .el-tabs__item) { padding-inline: 8px !important; }
}
</style>

<style>
.ai-admin .members { width: 100%; border-collapse: collapse; color: var(--lab-text); }
.ai-admin .members :is(td, th) { text-align: left; padding: 12px; border-bottom: 1px solid var(--lab-border); }
.ai-admin .members thead { background: var(--lab-bg-subtle); color: var(--lab-text-2); font-size: var(--lab-caption); }
.ai-admin .members tbody th { max-width: 200px; overflow-wrap: anywhere; font-weight: 500; }
.ai-admin .members tbody tr:hover { background: var(--lab-bg); }
.ai-admin .members .meter { width: 26%; }
.ai-admin .members .mobile { display: none; }
.ai-admin .members .action { width: 80px; text-align: right; }
.ai-admin .members .switch { width: 64px; }
@media (max-width: 960px) {
  .ai-admin .members, .ai-admin .members tbody { display: block; }
  .ai-admin .members thead { display: none; }
  .ai-admin .members tr { display: grid; gap: 12px 8px; align-items: center; padding: 16px 0; border-top: 1px solid var(--lab-border); }
  .ai-admin .members :is(td, th) { width: auto; padding: 0; border: none; overflow-wrap: anywhere; }
  .ai-admin .members .mobile { display: inline; }
  .ai-admin .members tbody th { font-weight: 600; }
  .ai-admin .members tbody tr:hover { background: transparent; }
  .ai-admin .members :is(.action, .switch, .meter) { width: auto; }
  .ai-admin .keys tr, .ai-admin .web tr { grid-template-columns: 1fr auto auto; }
  .ai-admin .members .switch { grid-row: 1; grid-column: 3; justify-self: end; }
  .ai-admin .keys .inactive :is(.meter, .period, .reset, .action) { display: none; }
  .ai-admin .keys .meter { grid-column: 1 / 3; }
  .ai-admin .keys .reset { grid-column: 1 / 3; }
  .ai-admin .keys .period, .ai-admin .web .completed { text-align: right; }
  .ai-admin .ledger tr { grid-template-columns: 1fr 1fr; }
  .ai-admin .ledger .calls { text-align: right; }
  .ai-admin .ledger .calls .el-progress { margin-left: auto; }
  .ai-admin .ledger td:nth-child(even) { text-align: right; }
}
</style>
