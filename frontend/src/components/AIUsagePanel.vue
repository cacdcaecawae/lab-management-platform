<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Refresh, Search } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import { errorMessage } from '@/utils/errors'
import { aiUsage, type Overview } from '@/api/aiUsage'
import AIUsageOverview from './AIUsageOverview.vue'
import AIMemberKeys, { type BatchFailures } from './AIMemberKeys.vue'

const props = defineProps<{ groups?: { id: string; name: string }[]; loadNames?: () => Promise<Map<string, string>> }>()
const emit = defineEmits<{ refreshGroups: [] }>()
const groupId = ref('')
const groupNames = computed(() => new Map(props.groups?.map(g => [g.id, g.name])))
const route = useRoute()
const router = useRouter()
const tab = computed(() => {
  const target = route.query.tab
  if (target === 'keys' || target === 'health' || (props.groups && target === 'settings')) return target
  return 'traffic'
})
async function changeTab(value: string | number) {
  if (tab.value === value) return true
  return !await router.replace({ query: { ...route.query, tab: value === 'traffic' ? undefined : value } })
}
const status = ref('all')
const search = ref('')
const failures = ref<BatchFailures>({})
const loading = ref(false)
const failure = ref('')
const reload = ref(0)
function refresh() {
  if (props.groups) emit('refreshGroups')
  reload.value++
}
const keys = ref<Overview>()
const memberRows = computed(() => (keys.value?.members ?? []).filter(row =>
  (!groupId.value || row.group_id === groupId.value) && row.name.toLowerCase().includes(search.value.trim().toLowerCase())
  && (status.value === 'all' || row.enabled === (status.value === 'on'))))
watch([tab, groupId], () => { status.value = 'all'; search.value = ''; failures.value = {} })
watch([tab, reload], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  const signal = controller.signal
  failure.value = ''
  keys.value = undefined
  loading.value = tab.value === 'keys'
  if (!loading.value) return
  try {
    const data = await aiUsage.overview(signal, !!props.groups)
    if (!signal.aborted) keys.value = data
  } catch (err) {
    if (!signal.aborted) failure.value = errorMessage(err)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <div class="ai-admin">
    <div class="admin-head">
      <el-tabs :model-value="tab" :before-leave="changeTab">
        <el-tab-pane label="总览" name="traffic" />
        <el-tab-pane :label="groups ? '成员管理' : '成员密钥'" name="keys" />
        <el-tab-pane :label="groups ? '服务健康' : '健康'" name="health" />
        <el-tab-pane v-if="groups" label="连接设置" name="settings" />
      </el-tabs>
      <div v-if="tab === 'traffic' || (groups && tab === 'keys')" class="admin-tools">
        <el-select v-if="groups" v-model="groupId" filterable aria-label="课题组" class="group-filter"
          placeholder="全部课题组" :empty-values="[null, undefined]">
          <el-option label="全部课题组" value="" />
          <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
        </el-select>
        <IconButton :label="tab === 'traffic' ? '刷新总览' : '刷新数据'" :icon="Refresh" :loading="loading" @click="refresh" />
      </div>
    </div>
    <el-card v-if="tab !== 'traffic'" shadow="never">
      <slot v-if="tab === 'settings'" name="settings" />
      <slot v-else-if="tab === 'health'" name="health" />
      <PageToolbar v-else-if="tab === 'keys'">
        <el-input v-model="search" :prefix-icon="Search" placeholder="搜索成员" aria-label="搜索成员" clearable />
        <el-select v-model="status" aria-label="成员状态" class="status">
          <el-option label="全部状态" value="all" />
          <el-option label="已启用" value="on" />
          <el-option label="未启用" value="off" />
        </el-select>
        <template v-if="!groups" #actions><IconButton label="刷新数据" :icon="Refresh" :loading="loading" @click="reload++" /></template>
      </PageToolbar>
      <div v-if="tab === 'keys'" v-loading="loading" class="content">
        <el-alert v-if="failure" type="error" :closable="false" :title="failure">
          <el-button link type="primary" @click="reload++">重试</el-button>
        </el-alert>
        <el-alert v-if="keys && !keys.available" type="warning" :closable="false" title="网关连接失败，用量暂不可用" />
        <AIMemberKeys v-if="keys" :key="groupId" v-model:failures="failures" :rows="memberRows"
          :group-names="groups && groupNames" @saved="reload++" />
      </div>
    </el-card>
    <AIUsageOverview v-if="tab === 'traffic'" v-model:group-id="groupId" :groups="groups" :reload="reload" :load-names="loadNames" />
  </div>
</template>

<style scoped>
.ai-admin { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.admin-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.admin-head .el-tabs { min-width: 0; }
.admin-tools { display: flex; gap: 8px; align-items: center; }
.group-filter { width: 200px; }
.admin-head :deep(.el-tabs__header) { margin-bottom: 0; }
.status { width: 140px; }
.content { min-height: 164px; font-variant-numeric: tabular-nums; container-type: inline-size; }
.content > .el-alert { margin: 12px 0; }
@media (max-width: 740px) {
  .admin-head:has(.group-filter) { flex-direction: column; align-items: stretch; }
  .group-filter { flex: 1; }
}
@media (max-width: 480px) {
  .ai-admin :deep(.el-tabs--top > .el-tabs__header .el-tabs__item) { padding-inline: 8px !important; }
}
</style>

<style>
/* fixed: enabling a member fills in the quota and the reset time without moving the columns */
.ai-admin .members { width: 100%; border-collapse: collapse; table-layout: fixed; color: var(--lab-text); }
.ai-admin .members :is(td, th) { text-align: left; padding: 12px; border-bottom: 1px solid var(--lab-border); }
.ai-admin .members thead th { font-size: var(--lab-caption); font-weight: 600; border-bottom-color: var(--el-border-color); }
.ai-admin .members tbody th { max-width: 200px; overflow-wrap: anywhere; font-weight: 500; }
.ai-admin .members tbody tr:hover { background: var(--lab-bg); }
.ai-admin .members .mobile { display: none; }
.ai-admin .members .action { text-align: right; }
.ai-admin .members thead .state { width: 128px; }
.ai-admin .members thead .period { width: 60px; }
.ai-admin .members thead .reset { width: 152px; }
.ai-admin .members thead :is(.switch, .action) { width: 56px; }
@container (min-width: 881px) and (max-width: 1100px) {
  .ai-admin .site-keys :is(td, th) { padding-inline: 8px; }
  .ai-admin .site-keys thead .state { width: 100px; }
  .ai-admin .site-keys thead .spend { width: 88px; }
  .ai-admin .site-keys thead :is(.period, .switch, .action) { width: 48px; }
}
@container (max-width: 880px) {
  .ai-admin .members, .ai-admin .members tbody { display: block; }
  .ai-admin .members thead { display: none; }
  .ai-admin .members tr { display: grid; gap: 12px 8px; align-items: center; padding: 16px 0; border-top: 1px solid var(--lab-border); }
  .ai-admin .members :is(td, th) { width: auto; padding: 0; border: none; overflow-wrap: anywhere; }
  .ai-admin .members .mobile { display: inline; }
  .ai-admin .members tbody th { font-weight: 600; }
  .ai-admin .members tbody tr:hover { background: transparent; }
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
