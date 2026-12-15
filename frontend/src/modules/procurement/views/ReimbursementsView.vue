<script setup lang="ts">
import { computed, inject, reactive, ref, useTemplateRef, watch } from 'vue'
import { routeLocationKey } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { membersApi } from '@/modules/members/api'
import { attachmentsApi, fundsApi, purchasesApi, reimbursementsApi } from '@/modules/procurement/api'
import type {
  FundBrief,
  PurchaseBrief,
  Reimbursement,
  ReimbursementCategory,
  ReimbursementStats,
  ReimbursementStatus,
  ReimbursementWrite,
  StatsBy,
} from '@/api/types'
import { useOptions } from '@/composables/useOptions'
import { usePagedList } from '@/composables/usePagedList'
import { useLiveSearch } from '@/composables/useLiveSearch'
import { useRemoteOptions } from '@/composables/useRemoteOptions'
import { useAuthStore } from '@/stores/auth'
import { CATEGORY_LABELS, REIMBURSEMENT_STATUS, formatMoney, formatTime, mergeById, toDateStr } from '@/utils/format'
import { showActionError, showError, useFieldErrors } from '@/utils/errors'
import StatusTag from '@/components/StatusTag.vue'
import HistoryDrawer from '@/components/HistoryDrawer.vue'
import AttachmentList from '@/components/AttachmentList.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import FormDialog from '@/components/FormDialog.vue'
import { Download, Setting } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

const auth = useAuthStore()
const tab = ref<'records' | 'stats'>('records')
// Shared by the list, the statistics and the export, so their totals agree.
// ?status= comes from the workbench (报销缺发票 → 待提交)
const route = inject(routeLocationKey, undefined)
const routeQuery = route?.query ?? {}
const filters = reactive({
  search: '', status: String(routeQuery.status ?? '') in REIMBURSEMENT_STATUS ? String(routeQuery.status) : '', category: '', month: '',
  from: '', to: '', fund: '' as number | '', owner: (Number(routeQuery.owner) || '') as number | '',
  no_invoice: (routeQuery.no_invoice === '1' ? 1 : '') as 1 | '',
})
const keyword = useLiveSearch(filters)
const { items, count, page, pageSize, loading, load, sort } = usePagedList(reimbursementsApi.list, filters)
const dates = computed({
  get: () => (filters.from && filters.to ? [filters.from, filters.to] : null),
  set: (range: string[] | null) => Object.assign(filters, { from: range?.[0] ?? '', to: range?.[1] ?? '' }),
})

// All funds for filtering (a stopped one still has records); the form offers active ones only.
const funds = useOptions(() => fundsApi.list({ page_size: 100 }))
const members = auth.isFinance ? useOptions(() => membersApi.list({ page_size: 100 })) : ref([])
const statusLabels = Object.fromEntries(Object.entries(REIMBURSEMENT_STATUS).map(([k, v]) => [k, v.label]))
const historyValues = { status: statusLabels, category: CATEGORY_LABELS }

const writer = (r: Reimbursement) => r.owner.id === auth.user?.id || auth.isManager
const hasInvoice = (r: Reimbursement) => r.attachments.some((a) => a.kind === 'invoice')

// ---- create / edit dialog ----
interface FormState {
  fund_id: number | null
  purchase_id: number | null
  category: ReimbursementCategory
  amount: number | null | undefined
  occurred_on: string
  description: string
}
const blank = (): FormState => ({ fund_id: null, purchase_id: null, category: 'consumable', amount: undefined, occurred_on: toDateStr(new Date()), description: '' })
const form = reactive<FormState>(blank())
let opened: FormState = blank()
const errors = useFieldErrors(Object.keys(blank()))
const current = ref<Reimbursement | null>(null)
const attachments = useTemplateRef<InstanceType<typeof AttachmentList>>('attachments')
const filesBusy = computed(() => !!attachments.value?.busy)
function closeAfterFiles(done: () => void) {
  if (filesBusy.value) ElMessage.warning('正在处理附件，请稍后再关闭')
  else done()
}
const dialogOpen = ref(false)
const saving = ref(false)
const editable = computed(() => !current.value || (current.value.status === 'pending' && writer(current.value)))
const fundOptions = computed(() =>
  mergeById<FundBrief>(funds.value, [current.value?.fund]).filter((f) => f.active || f.id === current.value?.fund.id),
)
// Only the reimbursing person's own purchase requests can be linked (also when a manager edits).
const purchaseOwner = () => current.value?.owner.id ?? auth.user?.id
const purchases = useRemoteOptions<PurchaseBrief>((search) => purchasesApi.list({ owner: purchaseOwner(), search, page_size: 20 }))
const linked = ref<PurchaseBrief | null>(null) // fetched to fill in: keeps its label though not among the latest 20
const purchaseOptions = computed(() =>
  purchases.options([form.purchase_id, current.value?.purchase, linked.value]).filter((p) => p.owner.id === purchaseOwner()),
)

// Opening another record makes answers for the one before stale: they must not land on this one.
let dialogGen = 0

function openDialog(r: Reimbursement | null) {
  dialogGen++
  for (const key of Object.keys(filled) as (keyof FormState)[]) delete filled[key]
  current.value = r
  Object.assign(form, blank(), r && {
    fund_id: r.fund.id, purchase_id: r.purchase?.id ?? null, category: r.category, amount: Number(r.amount),
    occurred_on: r.occurred_on, description: r.description,
  })
  opened = { ...form }
  errors.clear()
  dialogOpen.value = true
  purchases.search() // the person whose purchase requests may be linked may have changed
}

// Linking a purchase request fills in its fund, total and purpose, except a field the person already changed
// (it differs from what the form opened with and from what was filled in last time).
const filled: Partial<FormState> = {}
async function fillFromPurchase(id: number | null) {
  if (!id) return
  const gen = dialogGen
  try {
    const p = await purchasesApi.get(id)
    // a late answer: another record opened meanwhile, or another purchase picked; it must not touch this form
    if (gen !== dialogGen || form.purchase_id !== id) return
    linked.value = p
    const values: Partial<FormState> = { fund_id: p.fund?.id ?? null, amount: Number(p.total), description: p.purpose.slice(0, 200) }
    for (const key of ['fund_id', 'amount', 'description'] as const) {
      if (form[key] !== opened[key] && form[key] !== filled[key]) continue // the person changed it
      Object.assign(form, { [key]: values[key] })
      Object.assign(filled, { [key]: values[key] })
    }
  } catch (e) {
    if (gen === dialogGen) showError(e)
  }
}

// ?item=<id> (the site search, a notification) opens that record, also when this page is already open. Injected, not
// useRoute(): the page also mounts alone.
watch(() => route?.query.item, async (item, _, onCleanup) => {
  const id = Number(item)
  if (!id) return
  let expectedDialog: number | undefined = dialogGen
  onCleanup(() => { expectedDialog = undefined })
  try {
    const record = await reimbursementsApi.get(id)
    if (expectedDialog === dialogGen) openDialog(record)
  } catch (e) {
    if (expectedDialog === dialogGen) showError(e)
  }
}, { immediate: true })
// ?purchase=<id> (发起报销 on an arrived purchase request): a new one, linked and filled in
const routePurchase = Number(routeQuery.purchase) || 0
if (routePurchase) {
  openDialog(null)
  form.purchase_id = routePurchase
  void fillFromPurchase(routePurchase)
}

// Several at once (交财务 / 标到账): each goes on its own; the ones that cannot are listed with the reason.
const picked = ref<Reimbursement[]>([])
const batching = ref(false)
async function batch(status: 'submitted' | 'paid') {
  batching.value = true
  try {
    const { done, failed } = await reimbursementsApi.batchAdvance(picked.value.map((r) => r.id), status)
    const what = status === 'submitted' ? '交财务' : '标为已到账'
    if (failed.length) {
      await ElMessageBox.alert(failed.map((f) => `${f.code || `#${f.id}`}：${f.reason}`).join('\n'), `${done.length} 笔已${what}，${failed.length} 笔没有`, {
        confirmButtonText: '知道了',
      }).catch(() => undefined)
    } else ElMessage.success(`${done.length} 笔已${what}`)
    load()
  } catch (e) {
    showError(e)
  } finally {
    batching.value = false
  }
}

function body(): Partial<ReimbursementWrite> {
  const all: ReimbursementWrite = {
    fund_id: form.fund_id ?? null,
    purchase_id: form.purchase_id ?? null,
    category: form.category,
    amount: form.amount == null ? '' : form.amount.toFixed(2),
    occurred_on: form.occurred_on ?? '',
    description: form.description,
  }
  if (!current.value) return all
  // An edit sends only what changed: a fund stopped since must not block fixing the description.
  const was: Record<string, unknown> = { ...opened, amount: opened.amount == null ? '' : opened.amount.toFixed(2) }
  return Object.fromEntries(Object.entries(all).filter(([k, v]) => v !== (was[k] ?? null)))
}

async function save() {
  const gen = dialogGen
  saving.value = true
  try {
    const isNew = !current.value
    const data = body()
    const saved = isNew
      ? await reimbursementsApi.create(data as ReimbursementWrite)
      : Object.keys(data).length
        ? await reimbursementsApi.update(current.value!.id, data)
        : current.value!
    load()
    if (gen !== dialogGen || !dialogOpen.value) {
      ElMessage.success(isNew ? '已登记' : '已保存') // the dialog was closed or shows another record by now
    } else if (isNew) {
      // Stay open: the invoice is uploaded next, onto the record that now exists.
      openDialog(saved)
      ElMessage.success('已登记，请上传发票')
    } else {
      dialogOpen.value = false
      ElMessage.success('已保存')
    }
  } catch (e) {
    if (gen === dialogGen) errors.handle(e)
    else showError(e)
  } finally {
    saving.value = false
  }
}

async function refreshCurrent() {
  if (!current.value) return
  const gen = dialogGen
  try {
    const fresh = await reimbursementsApi.get(current.value.id)
    if (gen === dialogGen) current.value = fresh
  } catch (e) {
    showError(e)
  }
  load()
}

// ---- status ----
const NEXT: Record<string, { to: ReimbursementStatus; label: string; confirm: string }> = {
  pending: { to: 'submitted', label: '交财务', confirm: '确认已把发票交给财务？交财务后金额等信息不能再改。' },
  submitted: { to: 'paid', label: '已到账', confirm: '确认报销款已经到账？' },
}

// 交财务 in the dialog hands in what is on screen: edits not saved yet go first, as afterwards nothing can change.
async function saveEdits() {
  const data = body()
  if (!Object.keys(data).length) return true
  const gen = dialogGen
  try {
    await reimbursementsApi.update(current.value!.id, data)
    if (gen === dialogGen) opened = { ...form }
    return true
  } catch (e) {
    errors.handle(e)
    return false
  }
}

async function advance(r: Reimbursement, to: ReimbursementStatus, message: string, fromDialog = false) {
  try {
    await ElMessageBox.confirm(message, `报销 ${r.code}`, { type: 'warning' })
  } catch {
    return
  }
  if (fromDialog && !(await saveEdits())) return
  try {
    const saved = await reimbursementsApi.advance(r.id, to)
    if (current.value?.id === r.id) current.value = saved
    ElMessage.success(`已改为“${REIMBURSEMENT_STATUS[saved.status].label}”`)
    load()
  } catch (e) {
    showActionError(e) // e.g. 交财务前请先上传发票
  }
}

async function remove(r: Reimbursement) {
  try {
    await ElMessageBox.confirm(`删除报销 ${r.code}？`, '删除', { type: 'warning' })
    await reimbursementsApi.remove(r.id)
    dialogOpen.value = false
    load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') showError(e)
  }
}

// ---- history ----
const historyOf = ref<Reimbursement | null>(null)
const historyOpen = computed({ get: () => !!historyOf.value, set: (v) => !v && (historyOf.value = null) })

// ---- statistics (managers and advisors) ----
const BY_LABELS: Record<StatsBy, string> = { fund: '经费来源', category: '类别', owner: '人员', month: '月份' }
const by = ref<StatsBy>('category')
const stats = ref<ReimbursementStats | null>(null)
const statsLoading = ref(false)
const statsQuery = computed(() => ({ ...filters, by: by.value }))

async function loadStats() {
  statsLoading.value = true
  try {
    stats.value = await reimbursementsApi.stats(statsQuery.value)
  } catch (e) {
    showError(e)
  } finally {
    statsLoading.value = false
  }
}

watch([tab, statsQuery], () => tab.value === 'stats' && loadStats())

const summary = () => (stats.value ? [`合计`, String(stats.value.count), formatMoney(stats.value.total)] : [])

const reminding = ref(false)
async function remindFinance() {
  try {
    await ElMessageBox.confirm('给财务邮箱发一封邮件，列出已交财务、尚未到账的报销？', '发送财务提醒', { confirmButtonText: '发送' })
  } catch {
    return
  }
  reminding.value = true
  try {
    const { sent, to } = await reimbursementsApi.remindFinance()
    if (sent) ElMessage.success(`已发送给 ${to}，列出 ${sent} 笔已交财务、尚未到账的报销`)
    else ElMessage.info('没有已交财务、尚未到账的报销，没有发送')
  } catch (e) {
    showError(e)
  } finally {
    reminding.value = false
  }
}

// Managers know who the finance contact is; ops can also set it in 系统管理 → 课题组.
async function editFinanceEmail() {
  try {
    const { finance_email } = await reimbursementsApi.financeEmail()
    const { value } = await ElMessageBox.prompt('每周一收到“已交财务、尚未到账”的报销提醒；留空表示不发。', '财务邮箱', {
      inputValue: finance_email,
      inputPattern: /^\s*$|^\s*[^\s@]+@[^\s@]+\.[^\s@]+\s*$/,
      inputErrorMessage: '请输入有效的邮箱地址',
      confirmButtonText: '保存',
    })
    const saved = (await reimbursementsApi.setFinanceEmail((value ?? '').trim())).finance_email
    ElMessage.success(saved ? `财务邮箱已设为 ${saved}` : '已清空财务邮箱')
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') showActionError(e)
  }
}
</script>

<template>
  <el-card class="card">
    <PageToolbar>
      <el-input v-model="keyword" placeholder="搜索编号、说明、报销人" clearable @change="filters.search = keyword" />
      <el-select v-model="filters.status" placeholder="全部状态" clearable aria-label="状态">
        <el-option v-for="(s, k) in REIMBURSEMENT_STATUS" :key="k" :label="s.label" :value="k" />
      </el-select>
      <el-select v-model="filters.category" placeholder="全部类别" clearable aria-label="类别">
        <el-option v-for="(label, k) in CATEGORY_LABELS" :key="k" :label="label" :value="k" />
      </el-select>
      <el-date-picker v-model="filters.month" type="month" value-format="YYYY-MM" placeholder="全部月份" class="month" />
      <el-date-picker v-model="dates" type="daterange" value-format="YYYY-MM-DD" start-placeholder="发生日期从" end-placeholder="到" />
      <el-select v-model="filters.fund" placeholder="全部经费" clearable filterable aria-label="经费来源">
        <el-option v-for="f in funds" :key="f.id" :label="`${f.code} ${f.name}`" :value="f.id" />
      </el-select>
      <el-select v-if="auth.isFinance" v-model="filters.owner" placeholder="全部人员" clearable filterable aria-label="人员">
        <el-option v-for="m in members" :key="m.id" :label="m.name" :value="m.id" />
      </el-select>
      <el-checkbox v-model="filters.no_invoice" :true-value="1" false-value="">缺发票</el-checkbox>
      <template #actions>
        <el-button type="primary" @click="openDialog(null)">登记报销</el-button>
      </template>
    </PageToolbar>

    <el-tabs v-model="tab">
      <el-tab-pane label="报销记录" name="records">
        <div v-if="picked.length" class="state">
          <span>已选 {{ picked.length }} 笔</span>
          <el-button :loading="batching" @click="batch('submitted')">交财务</el-button>
          <el-button v-if="auth.isManager" :loading="batching" @click="batch('paid')">标到账</el-button>
        </div>
        <el-table
          v-loading="loading"
          :data="items"
          empty-text="暂无报销记录"
          @sort-change="sort"
          @selection-change="(rows: Reimbursement[]) => (picked = rows)"
        >
          <el-table-column type="selection" width="44" />
          <el-table-column label="编号" min-width="120">
            <template #default="{ row }">
              <el-button link type="primary" class="code" @click="openDialog(row as Reimbursement)">{{ row.code }}</el-button>
            </template>
          </el-table-column>
          <el-table-column v-if="auth.isFinance" label="报销人" min-width="80">
            <template #default="{ row }">{{ row.owner.name }}</template>
          </el-table-column>
          <el-table-column label="类别" min-width="80">
            <template #default="{ row }">{{ CATEGORY_LABELS[row.category] }}</template>
          </el-table-column>
          <el-table-column label="金额（元）" prop="amount" sortable="custom" min-width="120" align="right">
            <template #default="{ row }"><span class="amount">{{ formatMoney(row.amount) }}</span></template>
          </el-table-column>
          <el-table-column prop="occurred_on" label="发生日期" sortable="custom" min-width="110" />
          <el-table-column label="经费来源" min-width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.fund.code }}</template>
          </el-table-column>
          <el-table-column label="状态" min-width="100">
            <template #default="{ row }"><StatusTag :status="row.status" :map="REIMBURSEMENT_STATUS" /></template>
          </el-table-column>
          <el-table-column label="发票" min-width="80">
            <template #default="{ row }">
              <span v-if="hasInvoice(row as Reimbursement)">已上传</span>
              <span v-else class="missing">未上传</span>
            </template>
          </el-table-column>
          <el-table-column prop="description" label="说明" min-width="140" show-overflow-tooltip />
          <el-table-column label="操作" min-width="190" fixed="right">
            <template #default="{ row }">
              <template v-if="writer(row as Reimbursement) && NEXT[row.status]">
                <el-button link type="primary" @click="advance(row as Reimbursement, NEXT[row.status].to, NEXT[row.status].confirm)">
                  {{ NEXT[row.status].label }}
                </el-button>
              </template>
              <el-button
                v-if="auth.isManager && row.status === 'submitted'"
                link
                type="primary"
                @click="advance(row as Reimbursement, 'pending', '退回“待提交”后可以修改金额等信息，修改历史里会留下记录。')"
              >
                退回
              </el-button>
              <el-button link type="primary" @click="historyOf = row as Reimbursement">历史</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination
          v-model:current-page="page"
          class="pager"
          layout="total, prev, pager, next"
          :total="count"
          :page-size="pageSize"
          hide-on-single-page
        />
      </el-tab-pane>

      <el-tab-pane v-if="auth.isFinance" label="统计" name="stats">
        <PageToolbar>
          <el-radio-group v-model="by">
            <el-radio-button v-for="(label, k) in BY_LABELS" :key="k" :value="k">按{{ label }}</el-radio-button>
          </el-radio-group>
          <template #actions>
            <IconButton :icon="Download" label="导出 Excel" tag="a" :href="reimbursementsApi.exportUrl(statsQuery)" />
            <IconButton v-if="auth.isManager" :icon="Setting" label="财务邮箱" @click="editFinanceEmail" />
            <el-button v-if="auth.isManager" :loading="reminding" @click="remindFinance">发送财务提醒</el-button>
          </template>
        </PageToolbar>
        <el-table v-loading="statsLoading" :data="stats?.rows ?? []" show-summary :summary-method="summary" empty-text="没有符合条件的报销">
          <el-table-column prop="label" :label="BY_LABELS[by]" min-width="160" />
          <el-table-column prop="count" label="笔数" min-width="80" align="right" />
          <el-table-column label="金额（元）" min-width="120" align="right">
            <template #default="{ row }"><span class="amount">{{ formatMoney(row.total) }}</span></template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>
  </el-card>

  <FormDialog
    v-model="dialogOpen" :title="current ? `报销 ${current.code}` : '登记报销'" :readonly="!editable"
    :loading="saving" :disabled="filesBusy" :before-close="closeAfterFiles" @submit="save"
  >
    <template #before>
      <template v-if="current">
        <div class="state">
          <StatusTag :status="current.status" :map="REIMBURSEMENT_STATUS" />
          <span class="muted">{{ current.owner.name }}</span>
          <span v-if="current.submitted_at" class="muted">交财务 {{ formatTime(current.submitted_at) }}</span>
          <span v-if="current.paid_at" class="muted">到账 {{ formatTime(current.paid_at) }}</span>
        </div>
        <el-alert
          v-if="current.status !== 'pending'"
          type="info"
          :closable="false"
          class="notice"
          title="已交财务的报销不能修改；需要修改请管理员先退回“待提交”。"
        />
      </template>
    </template>
    <div class="form-grid">
      <el-form-item label="经费来源" :error="errors.fe('fund_id')" required class="span-2">
        <el-select v-model="form.fund_id" filterable placeholder="选择经费来源">
          <el-option v-for="f in fundOptions" :key="f.id" :label="`${f.code} ${f.name}`" :value="f.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="类别" :error="errors.fe('category')" required>
        <el-select v-model="form.category">
          <el-option v-for="(label, k) in CATEGORY_LABELS" :key="k" :label="label" :value="k" />
        </el-select>
      </el-form-item>
      <el-form-item label="金额（元）" :error="errors.fe('amount')" required>
        <el-input-number v-model="form.amount" :min="0.01" :precision="2" :step="0.01" :controls="false" class="amount-input" />
      </el-form-item>
      <el-form-item label="发生日期" :error="errors.fe('occurred_on')" required>
        <el-date-picker v-model="form.occurred_on" type="date" value-format="YYYY-MM-DD" />
      </el-form-item>
      <el-form-item label="关联采购申请" :error="errors.fe('purchase_id')">
        <el-select v-model="form.purchase_id" filterable remote @change="fillFromPurchase" :remote-method="purchases.search" :loading="purchases.loading.value" clearable placeholder="可不选，可搜编号、用途">
          <el-option v-for="p in purchaseOptions" :key="p.id" :label="`${p.code} ${p.purpose}`" :value="p.id" />
        </el-select>
      </el-form-item>
    </div>
    <el-form-item label="说明" :error="errors.fe('description')">
      <el-input v-model="form.description" maxlength="200" placeholder="如 耦合剂 3 瓶、会议差旅" />
    </el-form-item>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    <template #after>
      <template v-if="current">
        <div class="section-title">发票和附件</div>
        <AttachmentList
          :key="current.id"
          ref="attachments"
          :remove="attachmentsApi.remove"
          :attachments="current.attachments"
          default-kind="invoice"
          :upload="!saving && writer(current) && current.status === 'pending' ? reimbursementsApi.upload.bind(null, current.id) : undefined"
          :can-delete="(a) => !saving && current!.status === 'pending' && (a.uploaded_by.id === auth.user?.id || auth.isManager)"
          @changed="refreshCurrent"
        />
      </template>
    </template>
    <template #extra>
      <el-button v-if="current && editable" type="danger" text :disabled="filesBusy" @click="remove(current)">删除报销</el-button>
    </template>
    <template #actions>
      <!-- not blue: one main button per dialog (DESIGN.md), and that is 保存 -->
      <el-button
        v-if="current && writer(current) && current.status === 'pending'"
        :disabled="!hasInvoice(current) || saving || filesBusy"
        @click="advance(current, 'submitted', NEXT.pending.confirm, true)"
      >
        交财务
      </el-button>
    </template>
  </FormDialog>

  <!-- always mounted: the drawer loads when it opens, and historyOf is set by then -->
  <HistoryDrawer
    v-model="historyOpen"
    :load="() => reimbursementsApi.history(historyOf!.id)"
    :values="historyValues"
  />
</template>

<style scoped>
.amount {
  font-variant-numeric: tabular-nums;
}
.missing {
  color: var(--el-color-danger);
}
.muted {
  color: var(--el-text-color-secondary);
}
.month {
  width: 150px;
}
.state {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin-bottom: 12px;
}
.notice {
  margin-bottom: 12px;
}
.amount-input {
  width: 100%;
}
.amount-input :deep(input) {
  text-align: right;
}
.section-title {
  margin: 8px 0 4px;
  font-weight: 600;
}
.footer {
  display: flex;
  align-items: center;
  gap: 8px;
}
.footer .el-button + .el-button {
  margin-left: 0;
}
.grow {
  flex: 1;
}
@media (max-width: 768px) {
  .month {
    width: 100%;
  }
}
</style>
