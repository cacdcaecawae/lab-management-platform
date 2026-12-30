<script setup lang="ts">
import { computed, inject, reactive, ref, useTemplateRef, watch } from 'vue'
import { routeLocationKey } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ApiError } from '@/api/client'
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
import { phone } from '@/layouts/phone'
import PageToolbar from '@/components/PageToolbar.vue'
import FormDialog from '@/components/FormDialog.vue'
import { Clock, Download, Plus, Search, Setting } from '@element-plus/icons-vue'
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
const { items, count, page, pageSize, loading, load: loadRecords, sort } = usePagedList(reimbursementsApi.list, filters)
const statsReload = ref(0)
function load() {
  if (tab.value === 'stats') statsReload.value++
  return loadRecords()
}

const dates = computed({
  get: () => (filters.from && filters.to ? [filters.from, filters.to] : null),
  set: (range: string[] | null) => Object.assign(filters, { from: range?.[0] ?? '', to: range?.[1] ?? '' }),
})

// All funds for filtering (a stopped one still has records); the form offers active ones only.
const funds = useOptions(() => fundsApi.list({ page_size: 100 }))
const members = auth.isFinance ? useOptions(() => membersApi.options({ page_size: 100 })) : ref([])
const invoiceSection = ref<HTMLElement>()
function addInvoice(row: Reimbursement) {
  openDialog(row)
  requestAnimationFrame(() => invoiceSection.value?.scrollIntoView?.({ block: 'start' }))
}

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
const dialogGen = ref(0)
const pendingPurchase = ref<ReturnType<typeof purchasesApi.get>>()

function openDialog(r: Reimbursement | null) {
  dialogGen.value++
  pendingPurchase.value = undefined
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
  const request = id ? purchasesApi.get(id) : undefined
  pendingPurchase.value = request
  if (!request) return
  try {
    const p = await request
    if (pendingPurchase.value !== request || saving.value || form.purchase_id !== id) return
    linked.value = p
    const values: Partial<FormState> = { fund_id: p.fund?.id ?? null, amount: Number(p.total), description: p.purpose.slice(0, 200) }
    for (const key of ['fund_id', 'amount', 'description'] as const) {
      if (form[key] !== opened[key] && form[key] !== filled[key]) continue // the person changed it
      Object.assign(form, { [key]: values[key] })
      Object.assign(filled, { [key]: values[key] })
    }
  } catch (e) {
    if (pendingPurchase.value === request) showError(e)
  } finally {
    if (pendingPurchase.value === request) pendingPurchase.value = undefined
  }
}

// ?item=<id> (the site search, a notification) opens that record, also when this page is already open. Injected, not
// useRoute(): the page also mounts alone.
watch(() => route?.query.item, async (item, _, onCleanup) => {
  const id = Number(item)
  if (!id) return
  let expectedDialog: number | undefined = dialogGen.value
  onCleanup(() => { expectedDialog = undefined })
  try {
    const record = await reimbursementsApi.get(id)
    if (expectedDialog === dialogGen.value) openDialog(record)
  } catch (e) {
    if (expectedDialog === dialogGen.value) showError(e)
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
const selectable = (r: Reimbursement) => writer(r) && (r.status === 'pending' || (auth.isManager && r.status === 'submitted'))
const toHandIn = computed(() => picked.value.filter((r) => r.status === 'pending'))
const toPay = computed(() => picked.value.filter((r) => r.status === 'submitted'))

async function batch(status: 'submitted' | 'paid') {
  if (batching.value || loading.value) return
  const submit = status === 'submitted'
  // A refresh during confirmation must never substitute a new selection or version.
  const rows = submit ? toHandIn.value : toPay.value
  if (!rows.length) return
  const what = submit ? '交财务' : '标为已到账'
  const action = submit ? '交财务' : '到账'
  const total = rows.reduce((sum, r) => sum + Math.round(Number(r.amount) * 100), 0) / 100
  const missing = submit ? rows.filter((r) => !hasInvoice(r)).length : 0
  const note = missing ? `其中 ${missing} 笔缺发票，不能交财务。` : ''
  const consequence = submit ? '交财务后不能修改金额等信息。' : '请核对款项都已收到。'
  const message = `确认将${rows.length === picked.value.length ? '选中的' : '其中的'} ${rows.length} 笔报销${what}？合计 ¥ ${formatMoney(total)}。${note}${consequence}`
  batching.value = true
  try {
    await ElMessageBox.confirm(message, submit ? '批量交财务' : '批量确认到账', { type: 'warning', confirmButtonText: `确认${action}` })
    const { done, failed } = await reimbursementsApi.batchAdvance(rows, status)
    if (failed.length) {
      await ElMessageBox.alert(failed.map((f) => `${f.code || `#${f.id}`}：${f.reason}`).join('\n'), `${done.length} 笔已${action}，${failed.length} 笔未处理`, {
        confirmButtonText: '知道了',
      }).catch(() => undefined)
    } else ElMessage.success(`${done.length} 笔已${action}`)
    await load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') showError(e)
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
  if (saving.value) return
  const gen = dialogGen.value
  saving.value = true
  try {
    const isNew = !current.value
    const data = body()
    const saved = isNew
      ? await reimbursementsApi.create(data as ReimbursementWrite)
      : Object.keys(data).length
        ? await reimbursementsApi.update(current.value!, data)
        : current.value!
    load()
    if (gen !== dialogGen.value || !dialogOpen.value) {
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
    if (gen === dialogGen.value) errors.handle(e)
    else showError(e)
    if (e instanceof ApiError && e.body.code === 'stale') load()
  } finally {
    saving.value = false
  }
}

async function refreshCurrent() {
  if (!current.value) return
  const gen = dialogGen.value
  try {
    const fresh = await reimbursementsApi.get(current.value.id)
    // The form still shows the original fields. Keep their version even if someone else just edited the bill.
    if (gen === dialogGen.value && current.value) current.value.attachments = fresh.attachments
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
async function advance(r: Reimbursement, to: ReimbursementStatus, message: string, fromDialog = false) {
  if (saving.value || batching.value) return
  const gen = dialogGen.value
  const amount = fromDialog ? form.amount : r.amount
  try {
    await ElMessageBox.confirm(`${r.owner.name} · ¥ ${formatMoney(amount)}。${message}`, `报销 ${r.code}`, { type: 'warning' })
  } catch {
    return
  }
  if (fromDialog && (gen !== dialogGen.value || !dialogOpen.value)) return
  saving.value = true
  try {
    let seen = r
    if (fromDialog) {
      const data = body()
      if (Object.keys(data).length) {
        seen = await reimbursementsApi.update(r, data)
        if (gen !== dialogGen.value || !dialogOpen.value) return
        current.value = seen
        opened = { ...form }
      }
    }
    const saved = await reimbursementsApi.advance(seen, to)
    if (gen === dialogGen.value && current.value?.id === r.id) current.value = saved
    ElMessage.success(`已改为“${REIMBURSEMENT_STATUS[saved.status].label}”`)
  } catch (e) {
    if (fromDialog && gen === dialogGen.value && e instanceof ApiError && e.body.errors && !e.body.errors.attachments) errors.handle(e)
    else showActionError(e)
  } finally {
    saving.value = false
    load()
  }
}

async function remove(r: Reimbursement) {
  if (saving.value) return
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

const statsFailed = ref(false)
watch([tab, statsQuery, statsReload], async ([activeTab, query], _, onCleanup) => {
  if (activeTab !== 'stats') return
  let currentQuery = true
  onCleanup(() => { currentQuery = false })
  stats.value = null
  statsFailed.value = false
  statsLoading.value = true
  try {
    const result = await reimbursementsApi.stats(query)
    if (currentQuery) stats.value = result
  } catch (e) {
    if (!currentQuery) return
    statsFailed.value = true
    showError(e)
  } finally {
    if (currentQuery) statsLoading.value = false
  }
})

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
    const { value } = await ElMessageBox.prompt('每周一提醒已交财务但未到账的报销，留空停发。', '财务邮箱', {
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
      <el-input v-model="keyword" :prefix-icon="Search" placeholder="搜索编号、说明、报销人" clearable @change="filters.search = keyword" />
      <el-select v-model="filters.status" placeholder="全部状态" clearable aria-label="状态">
        <el-option v-for="(s, k) in REIMBURSEMENT_STATUS" :key="k" :label="s.label" :value="k" />
      </el-select>
      <el-select v-model="filters.category" placeholder="全部类别" clearable aria-label="类别">
        <el-option v-for="(label, k) in CATEGORY_LABELS" :key="k" :label="label" :value="k" />
      </el-select>
      <el-date-picker v-model="filters.month" type="month" value-format="YYYY-MM" placeholder="全部月份" class="month" />
      <el-date-picker v-model="dates" type="daterange" :single-panel="phone" value-format="YYYY-MM-DD" start-placeholder="发生日期从" end-placeholder="到" />
      <el-select v-model="filters.fund" placeholder="全部经费" clearable filterable aria-label="经费来源">
        <el-option v-for="f in funds" :key="f.id" :label="`${f.code} ${f.name}`" :value="f.id" />
      </el-select>
      <el-select v-if="auth.isFinance" v-model="filters.owner" placeholder="全部人员" clearable filterable aria-label="人员">
        <el-option v-for="m in members" :key="m.id" :label="m.name" :value="m.id" />
      </el-select>
      <el-checkbox v-model="filters.no_invoice" :true-value="1" false-value="">缺发票</el-checkbox>
      <template #actions>
        <span v-if="tab === 'records' && !loading && count" class="list-total">共 {{ count }} 笔报销</span>
        <el-button type="primary" :icon="Plus" @click="openDialog(null)">登记报销</el-button>
      </template>
    </PageToolbar>

    <el-tabs v-model="tab">
      <el-tab-pane label="报销记录" name="records">
        <div v-if="picked.length && !loading" class="state">
          <span>已选 {{ picked.length }} 笔</span>
          <el-button v-if="toHandIn.length" :disabled="loading || batching" @click="batch('submitted')">
            交财务{{ toPay.length ? `（${toHandIn.length} 笔）` : '' }}
          </el-button>
          <el-button v-if="auth.isManager && toPay.length" :disabled="loading || batching" @click="batch('paid')">
            标到账{{ toHandIn.length ? `（${toPay.length} 笔）` : '' }}
          </el-button>
        </div>
        <el-table
          v-loading="loading"
          :data="items"
          empty-text="暂无报销记录"
          @sort-change="sort"
          @selection-change="(rows: Reimbursement[]) => (picked = rows)"
        >
          <el-table-column v-if="items.some(selectable)" type="selection" width="40" :selectable="selectable" />
          <el-table-column :label="auth.isFinance ? '编号 / 报销人' : '编号'" min-width="132">
            <template #default="{ row }">
              <el-button link type="primary" class="code" @click="openDialog(row as Reimbursement)">{{ row.code }}</el-button>
              <div v-if="auth.isFinance" class="secondary">{{ row.owner.name }}</div>
            </template>
          </el-table-column>
          <el-table-column label="金额（元）" prop="amount" sortable="custom" min-width="120" align="right">
            <template #default="{ row }"><span class="amount">{{ formatMoney(row.amount) }}</span></template>
          </el-table-column>
          <el-table-column prop="occurred_on" label="发生日期" sortable="custom" min-width="114" />
          <el-table-column label="经费 / 类别" min-width="130">
            <template #default="{ row }">
              <div>{{ row.fund.code }}</div>
              <div class="secondary">{{ CATEGORY_LABELS[row.category] }}</div>
            </template>
          </el-table-column>
          <el-table-column label="状态" min-width="110">
            <template #default="{ row }"><StatusTag :status="row.status" :map="REIMBURSEMENT_STATUS" /></template>
          </el-table-column>
          <el-table-column label="发票" min-width="72">
            <template #default="{ row }">
              <span v-if="hasInvoice(row as Reimbursement)">已上传</span>
              <span v-else class="missing">未上传</span>
            </template>
          </el-table-column>
          <el-table-column prop="description" label="说明" min-width="102" show-overflow-tooltip />
          <el-table-column label="操作" class-name="bill-actions" width="144" fixed="right">
            <template #default="{ row }">
              <template v-if="writer(row as Reimbursement) && NEXT[row.status]">
                <el-button v-if="row.status === 'pending' && !hasInvoice(row as Reimbursement)" link type="primary" @click="addInvoice(row as Reimbursement)">
                  补发票
                </el-button>
                <el-button v-else link type="primary" :disabled="saving || batching" @click="advance(row as Reimbursement, NEXT[row.status].to, NEXT[row.status].confirm)">
                  {{ NEXT[row.status].label }}
                </el-button>
              </template>
              <el-button
                v-if="auth.isManager && row.status === 'submitted'"
                :disabled="saving || batching"
                link
                type="primary"
                @click="advance(row as Reimbursement, 'pending', '退回“待提交”后可以修改金额等信息，修改历史里会留下记录。')"
              >
                退回
              </el-button>
              <IconButton :icon="Clock" label="修改历史" @click="historyOf = row as Reimbursement" />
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
        <el-table
          v-loading="statsLoading" :data="stats?.rows ?? []" :show-summary="!!stats" :summary-method="summary"
          :empty-text="statsLoading ? '正在读取统计' : '没有符合条件的报销'"
        >
          <template v-if="statsFailed" #empty>
            统计加载失败
            <el-button link type="primary" @click="statsReload++">重试</el-button>
          </template>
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
    :loading="saving" :disabled="filesBusy || !!pendingPurchase" :before-close="closeAfterFiles" @submit="save"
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
          title="已交财务，修改需管理员退回至「待提交」"
        />
      </template>
    </template>
    <div class="form-grid" :inert="saving">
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
    <el-form-item label="说明" :error="errors.fe('description')" :inert="saving">
      <el-input v-model="form.description" maxlength="200" placeholder="如 耦合剂 3 瓶、会议差旅" />
    </el-form-item>
    <el-alert v-for="msg in errors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    <template #after>
      <div v-if="current" :key="dialogGen">
        <div ref="invoiceSection" class="section-title">发票和附件</div>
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
      </div>
    </template>
    <template #extra>
      <el-button v-if="current && editable" type="danger" text :disabled="filesBusy" @click="remove(current)">删除报销</el-button>
    </template>
    <template #actions>
      <!-- not blue: one main button per dialog (DESIGN.md), and that is 保存 -->
      <el-button
        v-if="current && writer(current) && current.status === 'pending'"
        :disabled="!hasInvoice(current) || saving || filesBusy || !!pendingPurchase"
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
@media (min-width: 769px) {
  :deep(td.bill-actions .cell) {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  :deep(td.bill-actions .el-button + .el-button) {
    margin-left: 0;
  }
}
.amount {
  font-variant-numeric: tabular-nums;
}
.secondary {
  color: var(--lab-text-3);
  font-size: var(--el-font-size-small);
  line-height: 1.5;
}
.missing {
  color: var(--el-color-danger);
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
