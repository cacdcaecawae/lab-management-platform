<script setup lang="ts">
import { computed, inject, reactive, ref, watch } from 'vue'
import { routeLocationKey, routerKey } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowDown } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import { consumablesApi } from '@/modules/inventory/api'
import { purchasesApi } from '@/modules/procurement/api'
import { projectsApi } from '@/modules/projects/api'
import type { Consumable, ConsumableWrite, PurchaseRef, StockTxn, TxnKind } from '@/api/types'
import { useOptions } from '@/composables/useOptions'
import { usePagedList } from '@/composables/usePagedList'
import { useLiveSearch } from '@/composables/useLiveSearch'
import { useRemoteOptions } from '@/composables/useRemoteOptions'
import { suggest, useSuggestions } from '@/api/suggestions'
import { useAuthStore } from '@/stores/auth'
import { TXN_KIND_LABELS, formatTime, labDate } from '@/utils/format'
import { showError, useFieldErrors } from '@/utils/errors'
import { confirmSkippedLinks } from '@/utils/confirmLinks'
import PageToolbar from '@/components/PageToolbar.vue'
import FormDialog from '@/components/FormDialog.vue'
import IconButton from '@/components/IconButton.vue'
import StockLedger from '../components/StockLedger.vue'
import { Printer } from '@element-plus/icons-vue'

const auth = useAuthStore()
const route = inject(routeLocationKey, undefined)
const router = inject(routerKey, undefined)
const routeItem = () => typeof route?.query.item === 'string' ? route.query.item : ''
const routeLow = (): 1 | '' => (route?.query.low === '1' ? 1 : '')
const routeExpiry = () => route?.query.expiring_within === '30' ? 30 : ''
const filters = reactive({ item: routeItem(), search: '', category: '', location: '', low: routeLow(), expiring_within: routeExpiry() })
watch(routeLow, (low) => { filters.low = low })
watch(routeExpiry, (days) => { filters.expiring_within = days })
const today = labDate()
const expiry = (d: string) => {
  const remaining = (Date.parse(d) - Date.parse(today)) / 86_400_000
  if (remaining < 0) return { type: 'danger', note: '已过期' } as const
  if (remaining <= 30) return { type: 'warning', note: remaining ? `${remaining} 天后到期` : '今天到期' } as const
  return { type: 'info', note: '' } as const
}
const keyword = useLiveSearch(filters)
// 耗材 / 流水 (?tab=ledger; ?project= from a project's 资产 filters the ledger)
const tab = ref(route?.query.tab === 'ledger' ? 'ledger' : 'items')
const ledgerProject = auth.showModule('projects') && Number(route?.query.project) || ''
watch(tab, (t) => void router?.replace({
  query: {
    tab: t === 'ledger' ? 'ledger' : undefined,
    project: route?.query.project,
    purchase: route?.query.purchase,
  },
}))
// Labels (managers): tick rows, print; each label's code opens 领用 of that consumable (?item=&scan=1).
const selected = ref<number[]>([])
const printSelected = () => router?.push({ name: 'labels', query: { type: 'consumable', ids: selected.value.join(',') } })
let scanning = route?.query.scan === '1' && !!routeItem()
const categories = useSuggestions('consumable.category')
const locations = useSuggestions('consumable.location')
watch(routeItem, (item) => { filters.item = item })
function showAll() {
  if (!route || !router) return
  const query = { ...route.query }
  delete query.item
  return router.replace({ query, hash: route.hash })
}
const { items, count, page, pageSize, loading, load, sort } = usePagedList(consumablesApi.list, filters)
const projects = useOptions(() => projectsApi.list({ status: 'active', page_size: 100 }), () => auth.showModule('projects'))
// Stock-in (managers only) may name the arrived purchase request it came from.
const arrived = useRemoteOptions<PurchaseRef & { purpose: string }>((search) =>
  purchasesApi.list({ status: 'arrived', search, page_size: 20 }), () => auth.isManager && auth.showModule('purchases'),
)

// ---- item create / edit (managers) ----
const blankItem: ConsumableWrite = { name: '', spec: '', unit: '个', category: '', location: '', safety_stock: 0, notes: '' }
const itemForm = reactive<ConsumableWrite>({ ...blankItem })
const itemErrors = useFieldErrors(Object.keys(blankItem))
const editing = ref<Consumable | null>(null)
const itemOpen = ref(false)
const saving = ref(false)
let dialogSeq = 0 // A late response belongs to the opening that submitted it, even for the same item.

function openItem(c: Consumable | null) {
  dialogSeq++
  editing.value = c
  Object.assign(itemForm, blankItem, c && { name: c.name, spec: c.spec, unit: c.unit, category: c.category, location: c.location, safety_stock: c.safety_stock, notes: c.notes })
  itemErrors.clear()
  itemOpen.value = true
}

async function saveItem() {
  if (saving.value) return
  const item = editing.value
  const seq = dialogSeq
  saving.value = true
  try {
    if (item) {
      const keys = Object.keys(blankItem) as (keyof ConsumableWrite)[]
      const changes = Object.fromEntries(keys.filter(k => itemForm[k] !== item[k]).map(k => [k, itemForm[k]]))
      await consumablesApi.update(item.id, changes)
    } else await consumablesApi.create({ ...itemForm })
    if (seq === dialogSeq) itemOpen.value = false
    load()
  } catch (e) {
    if (seq === dialogSeq) itemErrors.handle(e)
    else showError(e)
  } finally {
    saving.value = false
  }
}

// Separate operation: mode changes are revision-checked, not metadata edits.
const batchTarget = ref<Consumable | null>(null)
const batchModeOpen = ref(false)
const openingBatch = reactive({ batch_no: '', expires_on: '' })
const batchModeError = ref('')
const enablingBatchMode = computed(() => !batchTarget.value?.tracks_batches)
function openBatchMode(c: Consumable) {
  dialogSeq++
  batchTarget.value = c
  Object.assign(openingBatch, { batch_no: '', expires_on: '' })
  batchModeError.value = ''
  batchModeOpen.value = true
}

async function saveBatchMode() {
  const item = batchTarget.value
  if (!item || saving.value) return
  const seq = dialogSeq
  saving.value = true
  batchModeError.value = ''
  try {
    const opening_batch = enablingBatchMode.value && item.stock > 0 ? {
      batch_no: openingBatch.batch_no, expires_on: openingBatch.expires_on || undefined,
    } : undefined
    await consumablesApi.setBatchMode(item.id, {
      tracks_batches: enablingBatchMode.value, stock_version_seen: item.stock_version, opening_batch,
    })
    ElMessage.success('已更新批次管理方式')
    if (seq === dialogSeq) batchModeOpen.value = false
    load()
  } catch (e) {
    if (e instanceof ApiError && e.body.code === 'stale_stock') {
      if (seq === dialogSeq) batchModeOpen.value = false
      ElMessage.warning('库存流水已变化，请重新核对批次管理方式')
      load()
    } else if (seq === dialogSeq) batchModeError.value = e instanceof ApiError ? e.message : '批次管理设置失败'
    else showError(e)
  } finally {
    saving.value = false
  }
}

// ---- stock transactions ----
const txnTarget = ref<Consumable | null>(null)
const txnOpen = ref(false)
const txnForm = reactive({
  kind: 'out' as TxnKind, quantity: 1, counted: 0 as number | null, batch_id: null as number | null, batch_no: '', expires_on: '', project_id: null as number | null, purchase_id: null as number | null, note: '',
})
const txnErrors = useFieldErrors(['kind', 'quantity', 'stock_version_seen', 'batch_id', 'batch_no', 'expires_on', 'project_id', 'purchase_id', 'note'])
// Stocktaking: enter what is on the shelf; the API takes the difference from the book stock.
const batchOptions = computed(() => (txnTarget.value?.batches ?? []).filter(b => txnForm.kind !== 'out' || b.can_issue))
const bookStock = computed(() => txnTarget.value?.tracks_batches
  ? batchOptions.value.find(b => b.id === txnForm.batch_id)?.stock
  : txnTarget.value?.stock)
const diff = computed(() => bookStock.value === undefined || txnForm.counted == null ? 0 : txnForm.counted - bookStock.value)
function resetCounted() {
  txnForm.counted = bookStock.value ?? 0
}

// 发起采购 on a low-stock row: a new purchase request with this consumable as its first line, enough to reach twice
// the safety stock.
const orderMore = (c: Consumable) =>
  router?.push({ name: 'purchase-new', query: { name: c.name, spec: c.spec, quantity: Math.max(1, c.safety_stock * 2 - c.stock) } })
// 入库到耗材: both the banner and the form use the verified request, even beyond the first page of options.
const purchase = computed(() => auth.isManager && auth.showModule('purchases') ? route?.query.purchase : undefined)
const stockFor = ref<(PurchaseRef & { purpose: string }) | null>(null)
const purchaseError = ref('')
const retry = ref(0)
watch([purchase, retry], async ([source], _, onCleanup) => {
  stockFor.value = null
  purchaseError.value = ''
  if (!source) return
  const id = Number(source)
  if (typeof source !== 'string' || !/^\d+$/.test(source) || !Number.isSafeInteger(id) || id < 1) {
    purchaseError.value = '采购链接无效'
    return
  }
  let active = true
  onCleanup(() => { active = false })
  try {
    const order = await purchasesApi.get(id)
    if (!active) return
    if (order.status !== 'arrived') {
      purchaseError.value = '这笔采购尚未到货'
      return
    }
    stockFor.value = { id: order.id, code: order.code, purpose: order.purpose }
  } catch (e) {
    if (active) purchaseError.value = e instanceof ApiError && e.status === 404 ? '采购申请不存在或无权查看' : '暂时无法核对采购申请'
  }
}, { immediate: true })

function endStockIn() {
  void router?.replace({ query: { ...route?.query, purchase: undefined, code: undefined }, hash: route?.hash })
}

// A scanned label: once the item is on the page, open 领用 (quantity 1). A manager may switch it to 入库.
const scanned = ref(false)
watch(txnOpen, (open) => open || (scanned.value = false)) // the 领用 / 入库 switch is for that scan only
watch(items, (list) => {
  if (!scanning || list.length !== 1) return
  scanning = false
  scanned.value = true
  openTxn(list[0]!, 'out')
})

function openTxn(c: Consumable, kind: TxnKind) {
  if (kind === 'in' && purchase.value && !stockFor.value) return
  dialogSeq++
  txnTarget.value = c
  Object.assign(txnForm, {
    kind, quantity: 1, batch_id: null, batch_no: '', expires_on: '', project_id: null, purchase_id: null, note: '',
  })
  if (c.tracks_batches && kind === 'out') txnForm.batch_id = batchOptions.value[0]?.id ?? null
  if (kind === 'in' && stockFor.value) txnForm.purchase_id = stockFor.value.id
  resetCounted()
  txnErrors.clear()
  txnOpen.value = true
}

async function saveTxn() {
  const c = txnTarget.value
  if (!c || saving.value || !auth.showModule('consumables')) return
  const seq = dialogSeq
  const { kind } = txnForm
  saving.value = true
  try {
    const quantity = kind === 'adjust' ? diff.value : txnForm.quantity
    const purchase_id = kind === 'in' && auth.showModule('purchases') ? txnForm.purchase_id ?? null : null
    const project_id = auth.showModule('projects') ? txnForm.project_id ?? null : null
    const lost = txnForm.purchase_id && !purchase_id ? '采购申请' : txnForm.project_id && !project_id ? '项目' : ''
    if (lost && !await confirmSkippedLinks(lost, '登记')) return
    if (seq !== dialogSeq || !txnOpen.value || !auth.showModule('consumables')) return
    const stock_version_seen = kind === 'adjust' ? c.stock_version : undefined
    const batch = !c.tracks_batches ? {} : kind === 'in'
      ? { batch_no: txnForm.batch_no, expires_on: txnForm.expires_on || undefined }
      : { batch_id: txnForm.batch_id ?? undefined }
    await consumablesApi.addTxn(c.id, { ...batch, stock_version_seen, kind, quantity, project_id, purchase_id, note: txnForm.note })
    ElMessage.success(`已登记${TXN_KIND_LABELS[kind]}`)
    if (seq === dialogSeq) txnOpen.value = false
    load()
  } catch (e) {
    if (e instanceof ApiError && e.status === 409 && e.body.code === 'stale_stock') {
      // Never rebase and retry the old difference onto a new ledger.
      if (seq === dialogSeq) txnOpen.value = false
      ElMessage.warning('库存流水已变化，请重新打开盘点并核对实际数量')
      load()
    } else if (seq === dialogSeq) txnErrors.handle(e)
    else showError(e)
  } finally {
    saving.value = false
  }
}

// ---- transaction history ----
const historyOf = ref<Consumable | null>(null)
const historyOpen = computed({ get: () => !!historyOf.value, set: (v) => !v && (historyOf.value = null) })
const txns = ref<StockTxn[]>([])
const txnPage = ref(1)
const hasMore = ref(false)

let txnSeq = 0
async function loadTxns(c: Consumable, reset: boolean) {
  const mine = ++txnSeq // another item's drawer, or 加载更多 clicked again: an earlier answer is stale
  const page = reset ? 1 : txnPage.value + 1
  try {
    const res = await consumablesApi.txns(c.id, { page })
    if (mine !== txnSeq) return
    txnPage.value = page
    txns.value = reset ? res.results : [...txns.value, ...res.results]
    hasMore.value = !!res.next
  } catch (e) {
    if (mine === txnSeq) showError(e)
  }
}

// Stocking an order swaps 入库 and 退回 between the row and 更多.
function more(c: Consumable, command: string) {
  if (command === 'edit') openItem(c)
  else if (command === 'batches') openBatchMode(c)
  else if (command === 'history') openHistory(c)
  else openTxn(c, command as TxnKind)
}

function openHistory(c: Consumable) {
  historyOf.value = c
  txns.value = []
  hasMore.value = false
  loadTxns(c, true)
}

const signed = (n: number) => (n > 0 ? `+${n}` : String(n))
</script>

<template>
  <el-card class="card">
    <el-tabs v-model="tab">
      <el-tab-pane label="耗材" name="items" />
      <el-tab-pane label="流水" name="ledger" />
    </el-tabs>
    <StockLedger v-if="tab === 'ledger'" :project="ledgerProject" />
    <template v-else>
    <el-alert v-if="purchase" class="notice" :type="purchaseError ? 'warning' : 'info'" :closable="false">
      <template #title>
        <span v-if="stockFor">为 {{ stockFor.code }} 入库。点耗材旁的“入库”，可连续登记多种耗材。</span>
        <span v-else>{{ purchaseError || '正在核对采购申请…' }}</span>
        <el-button v-if="purchaseError" link type="primary" @click="retry++">重试</el-button>
        <el-button link type="primary" @click="endStockIn">结束关联</el-button>
      </template>
    </el-alert>
    <PageToolbar>
      <el-button v-if="filters.item" @click="showAll">显示全部</el-button>
      <el-input v-model="keyword" placeholder="搜索名称、规格、分类、位置" clearable @change="filters.search = keyword" />
      <el-select v-model="filters.category" aria-label="分类" placeholder="全部分类" clearable filterable remote :remote-method="categories.search">
        <el-option v-for="v in categories.values.value" :key="v" :label="v" :value="v" />
      </el-select>
      <el-select v-model="filters.location" aria-label="存放位置" placeholder="全部位置" clearable filterable remote :remote-method="locations.search">
        <el-option v-for="v in locations.values.value" :key="v" :label="v" :value="v" />
      </el-select>
      <el-checkbox v-model="filters.low" :true-value="1" false-value="">只看低于安全库存</el-checkbox>
      <el-checkbox v-model="filters.expiring_within" :true-value="30" false-value="">30 天内到期（含已过期）</el-checkbox>
      <template #actions>
        <IconButton v-if="auth.isManager" :icon="Printer" label="打印标签" :disabled="loading || !selected.length" @click="printSelected" />
        <el-button v-if="auth.isManager" type="primary" @click="openItem(null)">新建耗材</el-button>
      </template>
    </PageToolbar>
    <el-table
      empty-text="暂无耗材"
      v-loading="loading"
      :data="items"
      @sort-change="sort"
      @selection-change="(rows: Consumable[]) => (selected = rows.map((r) => r.id))"
    >
      <el-table-column v-if="auth.isManager" type="selection" width="44" />
      <el-table-column prop="name" label="名称" sortable="custom" min-width="130" />
      <el-table-column prop="spec" label="规格" min-width="100" />
      <el-table-column label="库存" prop="stock" sortable="custom" min-width="130">
        <template #default="{ row }">
          <span class="stock" :class="{ low: row.low }">{{ row.stock }} {{ row.unit }}</span>
          <el-tag v-if="row.low" class="status-tag low-tag" type="danger" disable-transitions>不足</el-tag>
          <el-button v-if="row.low && auth.showModule('purchases')" link type="primary" @click="orderMore(row as Consumable)">发起采购</el-button>
        </template>
      </el-table-column>
      <el-table-column label="最近到期" prop="nearest_expiry_on" sortable="custom" min-width="120">
        <template #default="{ row }">
          <el-tag v-if="row.nearest_expiry" class="status-tag" :type="expiry(row.nearest_expiry).type" disable-transitions>
            {{ row.nearest_expiry }}<template v-if="expiry(row.nearest_expiry).note"> · {{ expiry(row.nearest_expiry).note }}</template>
          </el-tag>
          <span v-else>{{ row.tracks_batches ? '—' : '未按批次' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="安全库存" min-width="80">
        <template #default="{ row }">{{ row.safety_stock }}</template>
      </el-table-column>
      <el-table-column prop="location" label="存放位置" min-width="110" />
      <el-table-column label="操作" min-width="170" fixed="right">
        <template #default="{ row }">
          <el-button v-if="purchase" link type="primary" :disabled="!stockFor" @click="openTxn(row as Consumable, 'in')">入库</el-button>
          <el-button link type="primary" @click="openTxn(row as Consumable, 'out')">领用</el-button>
          <el-button v-if="!purchase" link type="primary" @click="openTxn(row as Consumable, 'return')">退回</el-button>
          <el-dropdown v-if="auth.isManager" trigger="click" class="row-more" @command="(c: string) => more(row as Consumable, c)">
            <el-button link type="primary">更多<el-icon class="el-icon--right"><ArrowDown /></el-icon></el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-if="purchase" command="return">退回</el-dropdown-item>
                <el-dropdown-item v-else command="in">入库</el-dropdown-item>
                <el-dropdown-item command="adjust">盘点</el-dropdown-item>
                <el-dropdown-item command="batches">批次管理</el-dropdown-item>
                <el-dropdown-item command="edit">编辑</el-dropdown-item>
                <el-dropdown-item command="history" divided>流水</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <!-- everyone else has three actions, so 流水 stays a plain link -->
          <el-button v-else link type="primary" @click="openHistory(row as Consumable)">流水</el-button>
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
    </template>
  </el-card>

  <FormDialog v-model="itemOpen" :title="editing ? '编辑耗材' : '新建耗材'" :loading="saving" @submit="saveItem">
    <div class="form-grid">
      <el-form-item class="span-2" label="名称" :error="itemErrors.fe('name')" required><el-input v-model="itemForm.name" /></el-form-item>
      <el-form-item label="规格" :error="itemErrors.fe('spec')"><el-input v-model="itemForm.spec" placeholder="如 1 m、250 mL" /></el-form-item>
      <el-form-item label="单位" :error="itemErrors.fe('unit')" required><el-autocomplete v-model="itemForm.unit" :fetch-suggestions="suggest('consumable.unit')" /></el-form-item>
      <el-form-item label="分类" :error="itemErrors.fe('category')"><el-autocomplete v-model="itemForm.category" :fetch-suggestions="suggest('consumable.category')" placeholder="如 耦合剂、线缆" /></el-form-item>
      <el-form-item label="安全库存" :error="itemErrors.fe('safety_stock')">
        <el-input-number v-model="itemForm.safety_stock" :min="0" controls-position="right" />
      </el-form-item>
      <el-form-item label="存放位置" :error="itemErrors.fe('location')"><el-autocomplete v-model="itemForm.location" :fetch-suggestions="suggest('consumable.location')" /></el-form-item>
    </div>
    <el-form-item label="备注" :error="itemErrors.fe('notes')">
      <el-input v-model="itemForm.notes" type="textarea" :autosize="{ minRows: 2 }" />
    </el-form-item>
    <el-alert v-for="msg in itemErrors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
  </FormDialog>

  <FormDialog v-model="batchModeOpen" title="批次管理" size="sm" confirm-text="确认切换" :loading="saving" @submit="saveBatchMode">
    <p v-if="batchTarget">{{ batchTarget.name }}：{{ enablingBatchMode ? '开启批次管理' : '关闭批次管理' }}</p>
    <p v-if="!enablingBatchMode">只有各批次库存均为 0 才可关闭，历史流水不会删除。</p>
    <template v-else-if="batchTarget && batchTarget.stock > 0">
      <p>现有库存 {{ batchTarget.stock }} {{ batchTarget.unit }} 将全部分配到此批次，总数不变。</p>
      <el-form-item label="期初批号" required><el-input v-model="openingBatch.batch_no" maxlength="50" /></el-form-item>
      <el-form-item label="期初批次有效期"><el-date-picker v-model="openingBatch.expires_on" type="date" value-format="YYYY-MM-DD" placeholder="可不填" /></el-form-item>
    </template>
    <el-alert v-if="batchModeError" type="error" :title="batchModeError" :closable="false" />
  </FormDialog>

  <FormDialog
    v-model="txnOpen"
    :title="`${TXN_KIND_LABELS[txnForm.kind]}：${txnTarget?.name} ${txnTarget?.spec}`"
    size="sm"
    confirm-text="登记"
    :loading="saving"
    :disabled="(txnForm.kind === 'adjust' && diff === 0) || (txnTarget?.tracks_batches && txnForm.kind !== 'in' && !txnForm.batch_id)"
    @submit="saveTxn"
  >
    <template v-if="txnTarget">
      <el-radio-group
        v-if="scanned && auth.isManager"
        :model-value="txnForm.kind"
        class="scan-kind"
        aria-label="登记什么"
        @change="(k) => openTxn(txnTarget!, k as TxnKind)"
      >
        <el-radio-button value="out">领用</el-radio-button>
        <el-radio-button value="in" :disabled="!!purchase && !stockFor">入库</el-radio-button>
      </el-radio-group>
      <p class="book">总账 {{ txnTarget.stock }} {{ txnTarget.unit }}<template v-if="txnTarget.tracks_batches && bookStock !== undefined">，该批次 {{ bookStock }} {{ txnTarget.unit }}</template></p>
      <template v-if="txnTarget.tracks_batches">
        <template v-if="txnForm.kind === 'in'">
          <el-form-item label="批号" :error="txnErrors.fe('batch_no')" required><el-input v-model="txnForm.batch_no" maxlength="50" /></el-form-item>
          <el-form-item label="有效期至" :error="txnErrors.fe('expires_on')"><el-date-picker v-model="txnForm.expires_on" type="date" value-format="YYYY-MM-DD" placeholder="可不填" /></el-form-item>
        </template>
        <el-form-item v-else label="批次" :error="txnErrors.fe('batch_id')" required>
          <el-select v-model="txnForm.batch_id" placeholder="选择批次" @change="resetCounted">
            <el-option v-for="b in batchOptions" :key="b.id" :value="b.id" :label="`${b.batch_no} · 库存 ${b.stock} · ${b.expires_on || '无有效期'}`" />
          </el-select>
          <span v-if="!batchOptions.length">没有可选批次{{ txnForm.kind === 'out' ? '，过期批次不可领用' : '' }}</span>
        </el-form-item>
      </template>
      <el-form-item v-if="txnForm.kind === 'adjust'" label="盘点实际数量" :error="txnErrors.fe('quantity')" required>
        <el-input-number v-model="txnForm.counted" :min="0" controls-position="right" />
        <span v-if="txnForm.counted != null" class="diff">差额 {{ signed(diff) }}</span>
      </el-form-item>
      <el-form-item v-else :label="`数量（${txnTarget.unit}）`" :error="txnErrors.fe('quantity')" required>
        <el-input-number v-model="txnForm.quantity" :min="1" controls-position="right" />
      </el-form-item>
      <el-form-item v-if="auth.showModule('projects') && (txnForm.kind === 'out' || txnForm.kind === 'return')" label="项目" :error="txnErrors.fe('project_id')">
        <el-select v-model="txnForm.project_id" filterable clearable placeholder="可不选">
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="auth.showModule('purchases') && txnForm.kind === 'in'" label="采购申请（已到货）" :error="txnErrors.fe('purchase_id')">
        <el-select v-model="txnForm.purchase_id" filterable remote :remote-method="arrived.search" :loading="arrived.loading.value" clearable placeholder="可不选，可搜编号、用途">
          <el-option v-for="p in arrived.options([txnForm.purchase_id, stockFor])" :key="p.id" :label="`${p.code} ${p.purpose}`" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="备注" :error="txnErrors.fe('note')">
        <el-input v-model="txnForm.note" maxlength="200" />
      </el-form-item>
      <el-alert v-for="msg in txnErrors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    </template>
  </FormDialog>

  <el-drawer v-model="historyOpen" :title="`出入库流水：${historyOf?.name} ${historyOf?.spec}`" size="min(640px, 100vw)">
    <el-table :data="txns" empty-text="暂无流水">
      <el-table-column label="时间" min-width="130">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="类型" min-width="80">
        <template #default="{ row }">{{ TXN_KIND_LABELS[row.kind] }}</template>
      </el-table-column>
      <el-table-column label="批号" min-width="95">
        <template #default="{ row }">{{ row.batch?.batch_no || '—' }}</template>
      </el-table-column>
      <el-table-column label="数量" min-width="70" align="right">
        <template #default="{ row }"><span class="mono">{{ signed(row.quantity) }}</span></template>
      </el-table-column>
      <el-table-column label="经手人" min-width="80">
        <template #default="{ row }">{{ row.handler.name }}</template>
      </el-table-column>
      <el-table-column label="项目" min-width="100">
        <template #default="{ row }">{{ row.project?.name }}</template>
      </el-table-column>
      <el-table-column label="采购申请" min-width="110">
        <template #default="{ row }"><span class="code">{{ row.purchase?.code }}</span></template>
      </el-table-column>
      <el-table-column prop="note" label="备注" min-width="120" show-overflow-tooltip />
    </el-table>
    <el-button v-if="hasMore && historyOf" link type="primary" class="more" @click="loadTxns(historyOf, false)">加载更多</el-button>
  </el-drawer>
</template>

<style scoped>
.row-more {
  margin-left: 12px;
  vertical-align: middle;
}
.stock {
  font-variant-numeric: tabular-nums;
  font-weight: 500;
}
.stock.low {
  color: var(--el-color-danger);
}
.low-tag {
  margin-left: 8px;
}
.notice {
  margin-bottom: 12px;
}
.scan-kind {
  margin-bottom: 12px;
}
.book {
  margin: 0 0 16px;
  color: var(--el-text-color-secondary);
}
.diff {
  margin-left: 12px;
  font-variant-numeric: tabular-nums;
}
.more {
  margin-top: 12px;
}
</style>
