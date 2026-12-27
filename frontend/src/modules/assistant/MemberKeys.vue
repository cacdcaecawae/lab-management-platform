<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { CircleCheck, CircleClose, Clock, EditPen, RefreshRight } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ApiError } from '@/api/client'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import QuotaMeter from '@/components/QuotaMeter.vue'
import { codex, type Budget, type Grant } from '@/modules/codex/api'
import { errorMessage, showActionError, useFieldErrors } from '@/utils/errors'
import { formatTime, formatUSD } from '@/utils/format'
import { requestId } from '@/utils/requestId'

const props = defineProps<{ rows: Grant[] }>()
const emit = defineEmits<{ saved: [] }>()
const open = ref(false)
const busy = ref(false)
const member = ref<Grant>()
const period = ref<Budget['period']>('month')
const amount = ref('')
const edited = computed(() => period.value !== member.value?.quota?.period || Number(amount.value) !== member.value?.quota?.amount)
const invalid = computed(() => amount.value &&
  (!/^(?:\d{1,8}(?:\.\d{1,2})?|\.\d{1,2})$/.test(amount.value) || !Number(amount.value))
  ? '请输入 0.01 到 99999999.99 之间的金额，最多两位小数' : '')
const errors = useFieldErrors([])
export type BatchFailures = Record<number, { message: string; reselect: boolean }>
const failures = defineModel<BatchFailures>('failures', { required: true })
const selected = ref(new Set(props.rows.filter(r => failures.value[r.id]?.reselect).map(r => r.id)))
const eligible = (r: Grant) => r.enabled || (r.active && !r.operator_required && !r.missing)
const eligibleRows = computed(() => props.rows.filter(eligible))
const picked = computed(() => eligibleRows.value.filter(r => selected.value.has(r.id)))
const enabled = computed(() => picked.value.filter(r => r.enabled))
const disabled = computed(() => picked.value.filter(r => !r.enabled))
const editable = computed(() => enabled.value.filter(r => r.active && !r.operator_required && !r.missing))
const canReset = (r: Grant) => !!r.reset_window && !!r.quota
const resettable = computed(() => picked.value.filter(canReset))
watch(() => props.rows, () => { selected.value = new Set(picked.value.map(r => r.id)) })

const resetPending = '重置结果待核对，请联系运维，勿重复操作。'
const resetUnknown = '未收到重置结果，请刷新核对，勿重复操作。'
type Action = '批量启用' | '批量调整额度' | '批量停用' | '批量重置本期额度'
const batch = ref<{ action: Action; rows: Grant[]; skipped?: string[] }>()
const completed = ref(0)
let closed = false
onBeforeUnmount(() => { closed = true })

function start(action: Action, targets: Grant[]) {
  if (!targets.length || busy.value) return
  errors.clear()
  member.value = undefined
  const skipped = action === '批量重置本期额度'
    ? picked.value.filter(r => !canReset(r)).map(r => r.name) : undefined
  batch.value = { action, rows: targets, skipped }
  completed.value = 0
  amount.value = ''
  period.value = 'month'
  open.value = true
}

async function applyBatch(rows: Grant[], budget: Budget | null | 'reset') {
  busy.value = true
  const failed: BatchFailures = {}
  const batchId = requestId()
  const reset = budget === 'reset'
  // Keep each revision check and gateway sync independent, with one write in flight.
  for (const row of rows) {
    if (closed) return
    try {
      const result = reset ? await codex.resetBudget(row, batchId) : await codex.change(row, budget, false, batchId)
      if (!result.synced) failed[row.id] = {
        message: reset ? resetPending : '本站已暂停访问，网关待核对', reselect: !reset,
      }
    } catch (e) {
      // A lost response can hide a successful reset. Only preselect confirmed conflicts.
      failed[row.id] = {
        message: reset && !(e instanceof ApiError) ? resetUnknown : errorMessage(e),
        reselect: !reset || (e instanceof ApiError && e.status === 409),
      }
    }
    completed.value++
  }
  if (closed) return
  const count = Object.keys(failed).length
  if (count) ElMessage.warning(`已完成 ${rows.length - count} 人，${count} 人待核对`)
  else ElMessage.success(reset ? `已重置 ${rows.length} 人的本期额度` : `已更新 ${rows.length} 人`)
  failures.value = failed
  busy.value = false
  open.value = false
  emit('saved')
}

function status(row: Grant) {
  if (!row.active) return '账号停用'
  if (row.first_use === 'retry' && !row.missing) return '首次开通待确认'
  if (row.operator_required) return '待运维核对'
  if (row.missing) return '记录缺失'
  if (row.sync_pending) return '额度待同步'
  if (row.reset_pending) return '重置待核对'
  if (!row.quota?.amount) return row.quota ? '已停用' : '未开通'
  if (row.needs_refresh) return '待刷新'
  if (row.quota.used != null && row.quota.used >= row.quota.amount) return '已用完'
  return row.issued ? '已领密钥' : '已启用'
}
function edit(row: Grant) {
  if (busy.value) return
  errors.clear()
  batch.value = undefined
  member.value = row
  period.value = row.quota?.period ?? 'month'
  amount.value = row.quota?.amount ? String(row.quota.amount) : ''
  open.value = true
}

async function save(row: Grant, budget: Budget | null) {
  if (busy.value) return
  errors.clear()
  busy.value = true
  try {
    const recover = row.missing && !!budget
    if (!budget || recover) {
      const message = recover
        ? '将作废旧密钥，原用量不会计入新额度。请按本期剩余量设置，下期恢复正常上限。'
        : row.name + ' 将无法继续使用网页和本地 AI，个人密钥会失效。'
      if (!await ElMessageBox.confirm(message, recover ? '重建网关记录' : '停用成员 AI', {
        type: 'warning', confirmButtonText: recover ? '重建' : '停用', cancelButtonText: '取消',
      }).then(() => true, () => false)) return
    }
    const result = await codex.change(row, budget, recover)
    if (!result.synced) ElMessage.warning('本站已暂停访问，网关额度待核对。')
    else ElMessage.success(budget ? '已保存额度' : '已停用')
    delete failures.value[row.id]
    open.value = false
    emit('saved')
  } catch (e) {
    if (budget && e instanceof ApiError && e.body.errors) errors.handle(e)
    else showActionError(e)
    if (e instanceof ApiError && e.body.code === 'grant_changed') {
      open.value = false
      emit('saved')
    }
  } finally {
    busy.value = false
  }
}
async function resetBudget(row: Grant) {
  if (busy.value || edited.value || !row.reset_window || !row.quota) return
  const periodName = row.quota.since ? '上次重置后' : row.quota.period === 'week' ? '本周' : '本月'
  const message = `${row.name}${periodName}已用 ${formatUSD(row.reset_window.used)}。重置后可用 ${formatUSD(row.quota.amount)}，` +
    `之前的费用仍计入账单。下次自动重置时间为 ${formatTime(row.reset_window.end)}。`
  if (!await ElMessageBox.confirm(message, '重置本期额度', {
    type: 'warning', confirmButtonText: '确认重置', cancelButtonText: '取消',
  }).then(() => true, () => false) || closed || !open.value || busy.value) return
  busy.value = true
  try {
    const result = await codex.resetBudget(row)
    if (result.synced) {
      delete failures.value[row.id]
      ElMessage.success('已重置本期额度')
    } else ElMessage.warning(resetPending)
  } catch (e) {
    if (e instanceof ApiError) showActionError(e)
    else ElMessage.warning(resetUnknown)
  } finally {
    busy.value = false
  }
  open.value = false
  emit('saved')
}

function toggle(row: Grant) {
  if (row.enabled) void save(row, null)
  else edit(row)
  return false
}
function submit() {
  if (busy.value || closed || !open.value) return
  if (batch.value?.action === '批量重置本期额度') return void applyBatch(batch.value.rows, 'reset')
  if (batch.value?.action === '批量停用') return void applyBatch(batch.value.rows, null)
  if (!amount.value || invalid.value) return
  const budget = { period: period.value, amount: Number(amount.value) }
  if (batch.value) void applyBatch(batch.value.rows, budget)
  else if (member.value) void save(member.value, budget)
}
</script>

<template>
  <div v-if="rows.length" class="batch">
    <el-checkbox :model-value="!!picked.length && picked.length === eligibleRows.length" :disabled="busy || !eligibleRows.length"
      :indeterminate="!!picked.length && picked.length !== eligibleRows.length" aria-label="全选当前结果"
      @change="v => selected = new Set(v ? eligibleRows.map(r => r.id) : [])">
      {{ picked.length ? '已选 ' + picked.length + ' 人' : '全选' }}
    </el-checkbox>
    <div v-if="picked.length" class="batch-actions">
      <IconButton :icon="CircleCheck" label="批量启用" :disabled="busy || !disabled.length" @click="start('批量启用', disabled)" />
      <IconButton :icon="EditPen" label="批量调整额度" :disabled="busy || !editable.length" @click="start('批量调整额度', editable)" />
      <el-button aria-label="批量重置本期额度" :disabled="busy || !resettable.length"
        @click="start('批量重置本期额度', resettable)">重置本期额度</el-button>
      <IconButton :icon="CircleClose" label="批量停用" type="danger" :disabled="busy || !enabled.length" @click="start('批量停用', enabled)" />
    </div>
  </div>
  <table class="members keys" aria-label="成员密钥">
    <thead>
      <tr>
        <th>成员</th><th class="state">状态</th><th>本期已用 / 上限 (USD)</th><th class="period">周期</th>
        <th class="reset">下次重置</th><th class="switch">启用</th><th class="action">操作</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="row in rows" :key="row.id" :class="{ inactive: !row.enabled && !row.missing }">
        <th scope="row">
          <el-checkbox :model-value="selected.has(row.id)" :disabled="busy || !eligible(row)" :aria-label="'选择' + row.name"
            @change="v => v ? selected.add(row.id) : selected.delete(row.id)">{{ row.name }}</el-checkbox>
          <div v-if="failures[row.id]" class="failed" role="alert">{{ failures[row.id].message }}</div>
        </th>
        <td class="state">
          <el-tag class="status-tag" :type="row.operator_required || row.missing || row.sync_pending ? 'danger'
            : !row.enabled || !row.active ? 'info' : ['已启用', '已领密钥', '已领取'].includes(status(row)) ? 'success' : 'warning'">
            {{ status(row) }}
          </el-tag>
        </td>
        <td class="meter">
          <QuotaMeter v-if="row.quota?.amount" :quota="row.quota" />
          <span v-else>—</span>
        </td>
        <td class="period">
          <span v-if="row.quota?.amount" class="usage-chip" :class="row.quota.period">{{ row.quota.period === 'week' ? '每周' : '每月' }}</span>
          <span v-else>—</span>
        </td>
        <td class="reset">
          <span v-if="row.quota?.reset" class="refresh">
            <el-icon aria-hidden="true"><Clock /></el-icon>
            <span><span class="mobile">重置 </span>{{ formatTime(row.quota.reset) }}</span>
          </span>
          <span v-else>—</span>
        </td>
        <!-- one entry per action: the switch turns AI on (开通) and off, the button adjusts or rebuilds -->
        <td class="switch">
          <el-switch :model-value="row.enabled" :before-change="() => toggle(row)" :aria-label="row.name + ' AI'"
            :disabled="busy || ((!row.active || row.operator_required || row.missing) && !row.enabled)" />
        </td>
        <td class="action">
          <IconButton v-if="row.active && !row.operator_required && (row.enabled || row.missing)" :disabled="busy"
            :icon="row.missing ? RefreshRight : EditPen" :label="row.missing ? '重建' : '调整额度'" @click="edit(row)" />
        </td>
      </tr>
    </tbody>
  </table>
  <el-empty v-if="!rows.length" description="没有匹配的成员" />
  <FormDialog v-if="batch?.action === '批量重置本期额度'" v-model="open" :title="batch.action + ' · ' + batch.rows.length + ' 人'"
    :loading="busy" size="sm" confirm-text="确认重置" @submit="submit">
    <el-alert type="warning" :closable="false" title="已用额度将清零，之前的费用仍计入账单。每人的上限和自动重置时间不变。" />
    <el-progress v-if="busy" :percentage="Math.floor(completed * 100 / batch.rows.length)" aria-label="完成进度" />
    <div class="reset-review" role="region" aria-label="成员额度明细" tabindex="0">
      <ul class="reset-list" aria-label="将重置的成员">
        <li v-for="row in batch.rows" :key="row.id">
          <div><b>{{ row.name }}</b> <span class="usage-chip" :class="row.quota?.period">{{ row.quota?.period === 'week' ? '每周' : '每月' }}</span></div>
          <div>{{ row.quota?.since ? '上次重置后已用' : '已用' }} {{ formatUSD(row.reset_window?.used) }}，重置后可用 {{ formatUSD(row.quota?.amount) }}</div>
          <el-text type="info">下次自动重置 {{ formatTime(row.reset_window?.end) }}</el-text>
        </li>
      </ul>
      <el-text v-if="batch.skipped?.length" type="info">本次跳过 {{ batch.skipped.length }} 人（本期无消费或暂不可重置）<br>{{ batch.skipped.join('、') }}</el-text>
    </div>
  </FormDialog>
  <FormDialog v-else v-model="open" :title="batch ? batch.action + ' · ' + batch.rows.length + ' 人' : '成员额度 · ' + member?.name" :loading="busy" size="sm"
    :confirm-text="batch ? batch.action.slice(2) : member?.missing ? '重建' : member?.enabled ? '保存' : '开通'"
    :disabled="batch?.action !== '批量停用' && (!amount || !!invalid)" @submit="submit">
    <p v-if="batch" class="names">{{ batch.rows.map(r => r.name).join('、') }}</p>
    <el-progress v-if="batch && busy" :percentage="Math.floor(completed * 100 / batch.rows.length)" aria-label="完成进度" />
    <el-alert v-if="batch?.action === '批量停用'" type="warning" :closable="false"
      title="网页和本地 AI 将同时停用，个人密钥会失效。" />
    <el-alert v-if="member?.sync_pending" title="上次同步未确认，请核对后重新保存。" type="warning" :closable="false" />
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    <el-form-item v-if="batch?.action !== '批量停用'" :label="batch ? '每人额度（美元）' : '额度（美元）'" :error="invalid" required>
      <el-input v-model.trim="amount" :disabled="busy" inputmode="decimal" placeholder="输入金额">
        <template #prefix>$</template>
      </el-input>
    </el-form-item>
    <el-form-item v-if="batch?.action !== '批量停用'" label="重置周期">
      <el-radio-group v-model="period" aria-label="重置周期" :disabled="busy">
        <el-radio-button value="week">每周</el-radio-button>
        <el-radio-button value="month">每月</el-radio-button>
      </el-radio-group>
    </el-form-item>
    <el-alert v-if="member?.reset_pending" type="warning" :closable="false" title="上次重置结果待核对，请联系运维。" />
    <el-text v-else-if="member?.reset_window && edited" type="info">保存或撤销修改后，可重置本期额度。</el-text>
    <el-text v-else-if="member?.quota?.since" type="info">本期上次重置于 {{ formatTime(member.quota.since) }}</el-text>
    <template v-if="member?.reset_window" #extra>
      <el-button type="danger" link :disabled="busy || edited || !!invalid" @click="resetBudget(member)">重置本期额度</el-button>
    </template>
  </FormDialog>
</template>

<style scoped>
.batch { display: flex; align-items: center; gap: 8px; padding: 0 12px 8px; flex-wrap: wrap; }
.batch .el-checkbox { margin-right: auto; }
.batch-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.reset-review { overflow-wrap: anywhere; }
@media (min-width: 769px) {
  .reset-review { max-height: clamp(112px, 80vh - 200px, 50vh); overflow: auto; }
}
.reset-list { list-style: none; padding: 0; margin: 8px 0; }
.reset-list li { padding: 12px 0; line-height: 1.8; }
.reset-list li + li { border-top: 1px solid var(--lab-border); }
.keys .el-checkbox { max-width: 100%; height: auto; white-space: normal; color: inherit; }
.keys :deep(.el-checkbox__label) { min-width: 0; overflow-wrap: anywhere; }
.keys .status-tag.el-tag--info { color: var(--el-color-info-dark-2); }
.keys .meter { font-size: var(--lab-caption); color: var(--lab-text-2); }
.meter :deep(.quota b) { font-size: var(--el-font-size-base); color: var(--lab-text); }
.week { --usage-color: var(--lab-chart-3); }
.refresh { display: inline-flex; align-items: center; gap: 4px; font-size: var(--lab-caption); }
.refresh .el-icon { color: var(--lab-chart-3); }
.names { max-height: 20vh; overflow: auto; overflow-wrap: anywhere; }
.failed { color: var(--el-color-danger); font-size: var(--lab-caption); margin-top: 4px; }
@media (max-width: 900px) { .batch { padding-inline: 0; } }
</style>
