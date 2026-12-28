<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { RouteLocationRaw } from 'vue-router'
import { ArrowRight, Calendar, Finished, Plus } from '@element-plus/icons-vue'
import { dashboardApi } from '@/modules/workbench/api'
import type { Dashboard } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { formatMoney, formatPeriod, labDate, toDateStr } from '@/utils/format'
import { showError } from '@/utils/errors'
import StatusTag from '@/components/StatusTag.vue'
import PhaseLine, { type WeekDay } from '../components/PhaseLine.vue'

const auth = useAuthStore()
const data = ref<Dashboard | null>(null)
const loading = ref(false)
const now = new Date()
const localToday = toDateStr(now)
const todayStr = labDate(now)
const pastDue = (item: { due_date: string | null }) => !!item.due_date && item.due_date < todayStr
const today = now.toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' })

watch(() => auth.user?.modules, async (_, __, onCleanup) => {
  data.value = null
  loading.value = auth.showModule('workbench')
  if (!loading.value) return
  let active = true
  onCleanup(() => { active = false })
  try {
    const next = await dashboardApi.get()
    if (active) data.value = next
  } catch (e) {
    if (active) showError(e)
  } finally {
    if (active) loading.value = false
  }
}, { immediate: true })

// One line: a link on the left; on the right a hint, a status tag or a red tag. lead: a time in front (the schedule).
interface Row { key: string | number; to: RouteLocationRaw; code?: string; text: string; lead?: string; hint?: string; late?: boolean; status?: string; danger?: string }
// One kind of thing to do. to: the matching filtered list; count: the real total (the API sends at most 20 rows).
interface Kind {
  type: string
  count: number
  lowerBound?: boolean
  to: RouteLocationRaw
  alert?: boolean
  rows?: Row[]
  names?: string[] // e.g. who has not handed in this week's report, on one line
  hint?: string
  action?: { label: string; to: RouteLocationRaw } // nothing to list, one thing to do
}
const me = String(auth.user?.id ?? '')
// A previous server may still cap its preview at 20 without sending a total.
function counted(rows: readonly unknown[] | undefined, total?: number) {
  return { count: total ?? rows?.length ?? 0, lowerBound: total == null && rows?.length === 20 }
}
const total = (k: Kind) => k.lowerBound ? `至少 ${k.count}` : String(k.count)

// A week's report goes by its Saturday, as on the reports pages.
function reportDay(week: string) {
  const d = new Date(`${week}T12:00:00`)
  d.setDate(d.getDate() + 5)
  return `${d.getMonth() + 1}月${d.getDate()}日`
}

// The workbench answers "what needs me now" (DESIGN.md).
const kinds = computed<Kind[]>(() => {
  const d = data.value
  if (!d) return []
  const s: Kind[] = []
  if (d.supervisor) {
    const sv = d.supervisor
    s.push(
      {
        type: '待审批采购', ...counted(sv.purchases_to_review, sv.purchases_to_review_count), to: { name: 'purchase-reviews' }, alert: true,
        rows: sv.purchases_to_review.map((p) => ({
          key: p.id, to: { name: 'purchase-detail', params: { id: p.id }, query: { from: 'reviews' } },
          code: p.code, text: `${p.owner.name} · ${p.purpose}`, hint: `¥ ${formatMoney(p.total)}`,
        })),
      },
      {
        type: '未看周报', ...counted(sv.pending_reviews, sv.pending_reviews_count), to: { name: 'reports' }, alert: true,
        rows: sv.pending_reviews.map((r) => ({
          key: r.id, to: { name: 'report-edit', params: { id: r.id } }, text: `${r.owner.name} · ${reportDay(r.week_start)}`,
        })),
      },
      {
        type: '未交周报', ...counted(sv.missing_reports, sv.missing_reports_count), to: { name: 'reports', query: { week: sv.week_start } },
        names: sv.missing_reports.map((u) => u.name), hint: reportDay(sv.week_start),
      },
    )
  }
  const my = d.my
  s.push({
    type: '采购被退回', ...counted(my.returned_purchases, my.returned_purchases_count), to: { name: 'purchases', query: { mine: '1', returned: '1' } }, alert: true,
    rows: my.returned_purchases.map((p) => ({ key: p.id, to: { name: 'purchase-detail', params: { id: p.id } }, code: p.code, text: p.purpose, hint: '去修改' })),
  })
  if (my.report_owed) s.push({ type: '本周周报', count: 1, to: { name: 'reports' }, alert: true, action: { label: '交本周周报', to: { name: 'reports' } } })
  s.push(
    {
      type: '待登记使用', ...counted(my.unreported_bookings, my.unreported_bookings_count), to: { name: 'bookings', query: { view: 'list', pending: '1' } },
      rows: my.unreported_bookings.map((b) => ({
        key: b.id, to: { name: 'bookings', query: { booking: b.id } }, code: b.equipment.code, text: formatPeriod(b.start_at, b.end_at), hint: '去登记',
      })),
    },
    {
      type: '实验未提交', ...counted(my.draft_experiments, my.draft_experiments_count), to: { name: 'experiments', query: { status: 'draft', owner: me } },
      rows: my.draft_experiments.map((x) => ({ key: x.id, to: { name: 'experiment-edit', params: { id: x.id } }, code: x.code, text: x.title, status: x.status })),
    },
    {
      type: '处理未提交', ...counted(my.draft_runs, my.draft_runs_count), to: { name: 'runs', query: { status: 'draft', owner: me } },
      rows: (my.draft_runs ?? []).map((x) => ({ key: x.id, to: { name: 'run-edit', params: { id: x.id } }, code: x.code, text: x.title, status: 'draft' })),
    },
    {
      type: '采购草稿', ...counted(my.draft_purchases, my.draft_purchases_count), to: { name: 'purchases', query: { status: 'draft', mine: '1', returned: '0' } },
      rows: (my.draft_purchases ?? []).map((p) => ({ key: p.id, to: { name: 'purchase-detail', params: { id: p.id } }, code: p.code, text: p.purpose, hint: '去提交' })),
    },
    {
      type: '报销缺发票', ...counted(my.reimbursements_without_invoice, my.reimbursements_without_invoice_count), to: { name: 'reimbursements', query: { status: 'pending', no_invoice: '1', owner: me } },
      rows: (my.reimbursements_without_invoice ?? []).map((r) => ({
        key: r.id, to: { name: 'reimbursements', query: { item: r.id } }, code: r.code, text: r.description || `¥ ${formatMoney(r.amount)}`, hint: '上传发票',
      })),
    },
    {
      type: '行动项', ...counted(my.action_items, my.action_items_count), to: { name: 'meetings', query: { tab: 'actions', owner: me } }, alert: my.action_items.some((a) => a.due_date && a.due_date < todayStr),
      rows: my.action_items.map((a) => {
        const late = pastDue(a)
        return {
          key: a.id, to: { name: 'meeting-detail', params: { id: a.meeting.id } }, text: a.content,
          hint: a.due_date ? `${a.due_date} 截止${late ? '，已逾期' : ''}` : `${a.meeting.date} 组会`, late,
        }
      }),
    },
    {
      type: '任务', ...counted(my.tasks, my.tasks_count), to: { name: 'projects' },
      rows: (my.tasks ?? []).map((t) => ({
        key: t.id, to: { name: 'project-detail', params: { id: t.project.id }, query: { tab: 'tasks' } }, text: t.title,
        hint: t.due_date ? `${t.project.name} · ${t.due_date}${pastDue(t) ? '，已逾期' : ''}` : t.project.name,
        late: pastDue(t),
      })),
      alert: my.tasks?.some(pastDue),
    },
  )
  if (d.manager) {
    const m = d.manager
    s.push(
      {
        type: '待审核注册', ...counted(m.pending_signups, m.pending_signups_count), to: { name: 'members' }, alert: true,
        names: (m.pending_signups ?? []).map((u) => u.name), hint: '在成员页审核',
      },
      {
        type: '待采购', ...counted(m.to_purchase, m.to_purchase_count), to: { name: 'purchases', query: { status: 'approved' } },
        rows: (m.to_purchase ?? []).map((p) => ({ key: p.id, to: { name: 'purchase-detail', params: { id: p.id } }, code: p.code, text: `${p.owner.name} · ${p.purpose}`, hint: '已批准' })),
      },
      {
        type: '待到货', ...counted(m.to_receive, m.to_receive_count), to: { name: 'purchases', query: { status: 'purchased' } },
        rows: (m.to_receive ?? []).map((p) => ({ key: p.id, to: { name: 'purchase-detail', params: { id: p.id } }, code: p.code, text: `${p.owner.name} · ${p.purpose}`, hint: '已采购' })),
      },
      {
        type: '逾期未还', count: m.overdue_loans_count, to: { name: 'specimens', query: { overdue: '1' } }, alert: true,
        rows: m.overdue_loans.map((l) => ({
          key: l.loan_id, to: { name: 'specimen-detail', params: { id: l.specimen.id } }, code: l.specimen.code, text: l.specimen.name,
          hint: `${l.borrower.name} · 到期 ${l.due_date}`,
        })),
      },
      {
        type: '设备待检查', ...counted(m.equipment_to_check, m.equipment_to_check_count), to: { name: 'equipment', query: { status: 'needs_check' } }, alert: true,
        rows: m.equipment_to_check.map((e) => ({ key: e.id, to: { name: 'equipment-detail', params: { id: e.id } }, code: e.code, text: e.name })),
      },
      {
        type: '校准到期', count: m.calibration_due_count, to: { name: 'equipment', query: { calibration_within: '30' } },
        rows: m.calibration_due.map((e) => ({
          key: e.id, to: { name: 'equipment-detail', params: { id: e.id } }, code: e.code, text: e.name,
          hint: `${e.calibration_due} ${e.calibration_due < todayStr ? '已过期' : '到期'}`,
          late: e.calibration_due < todayStr,
        })),
      },
      {
        type: '库存不足', ...counted(m.low_stock, m.low_stock_count), to: { name: 'consumables', query: { low: '1' } },
        rows: m.low_stock.map((c) => ({ key: c.id, to: { name: 'consumables', query: { low: '1' } }, text: `${c.name} ${c.spec}`, hint: `剩 ${c.stock} ${c.unit} / 安全库存 ${c.safety_stock}` })),
      },
      {
        type: '批次到期', ...counted(m.expiring_batches, m.expiring_batches_count), to: { name: 'consumables', query: { expiring_within: '30' } },
        rows: (m.expiring_batches ?? []).map((b) => ({
          key: b.id, to: { name: 'consumables', query: { expiring_within: '30' } }, text: `${b.consumable__name} · ${b.batch_no}`,
          hint: `${b.expires_on} ${b.expires_on < todayStr ? '已过期' : '到期'} · 库存 ${b.stock}`,
          late: b.expires_on < todayStr,
        })),
      },
    )
  }
  return s.filter((k) => k.count > 0)
})

// Flat to-do list: red kinds first, then the order above; at most SHOW rows of a kind, then a link to the whole filtered list.
const SHOW = 5
// more: the "全部 N 条" line (no type in front); link: blue, the line is something to do rather than an item
type Line = Row & { type: string; alert?: boolean; more?: boolean; link?: boolean }
const lines = computed<Line[]>(() =>
  [...kinds.value.filter((k) => k.alert), ...kinds.value.filter((k) => !k.alert)].flatMap((k): Line[] => {
    const head = { type: k.type, alert: k.alert }
    if (k.action) return [{ ...head, key: k.type, to: k.action.to, text: k.action.label, link: true }]
    if (k.names) {
      const names = k.names.slice(0, 3).join('、')
      const text = `${total(k)} 人 · ${names}${k.count > 3 ? '等' : ''}`
      return [{ ...head, key: k.type, to: k.to, text, hint: k.hint }]
    }
    const rows = k.rows ?? []
    const shown: Line[] = rows.slice(0, SHOW).map((r) => ({ ...head, ...r, key: `${k.type}-${r.key}` }))
    if (k.count > shown.length) {
      const text = k.lowerBound ? `查看全部（${total(k)} 条）` : `全部 ${k.count} 条`
      shown.push({ ...head, key: `${k.type}-more`, to: k.to, text, more: true, link: true })
    }
    return shown
  }),
)

// The schedule: bookings by day, each day with a tear-off date on the left; then this week's report and borrowed
// specimens. Empty parts are left out.
interface Day { key: string; month: string; day: number; weekday: string; today: boolean; rows: Row[] }
const days = computed<Day[]>(() => {
  const out: Day[] = []
  for (const b of data.value?.my.upcoming_bookings ?? []) {
    const p = formatPeriod(b.start_at, b.end_at) // "2026-11-23 09:00 – 11:00"
    const key = p.slice(0, 10)
    let d = out.find((x) => x.key === key)
    if (!d) {
      const date = new Date(`${key}T00:00:00`)
      d = { key, month: `${date.getMonth() + 1}月`, day: date.getDate(), weekday: date.toLocaleDateString('zh-CN', { weekday: 'short' }), today: key === localToday, rows: [] }
      out.push(d)
    }
    d.rows.push({ key: b.id, to: { name: 'bookings', query: { booking: b.id } }, code: b.equipment.code, text: b.equipment.name, hint: p.slice(11) })
  }
  return out
})
const others = computed(() => {
  const my = data.value?.my
  if (!my) return []
  const groups: { title: string; rows: Row[] }[] = []
  if (my.current_week_report) {
    const r = my.current_week_report
    groups.push({ title: '本周周报', rows: [{ key: r.id, to: { name: 'report-edit', params: { id: r.id } }, text: reportDay(r.week_start), status: r.status }] })
  }
  const late = data.value?.overdue_tasks ?? 0
  if (late) {
    groups.push({ title: '项目', rows: [{ key: 'overdue-tasks', to: { name: 'projects', query: { overdue: '1' } }, text: `组里有 ${late} 个任务已逾期`, danger: '已逾期' }] })
  }
  if (my.borrowed_specimens_count) {
    const rows: Row[] = my.borrowed_specimens.map((l) => ({
      key: l.loan_id, to: { name: 'specimen-detail', params: { id: l.specimen.id } }, code: l.specimen.code, text: l.specimen.name,
      hint: l.due_date ? `到期 ${l.due_date}` : '未设到期日', danger: l.overdue ? '已逾期' : undefined,
    }))
    if (my.borrowed_specimens_count > rows.length) {
      rows.push({ key: 'more', to: { name: 'specimens', query: { mine: '1' } }, text: `全部 ${my.borrowed_specimens_count} 件` })
    }
    groups.push({ title: '我借的试件', rows })
  }
  return groups
})

// The next seven days, with how much of one's own is booked or due on each.
const week = computed<WeekDay[]>(() => {
  const my = data.value?.my
  if (!my) return []
  const dates = [
    ...my.upcoming_bookings.map((b) => formatPeriod(b.start_at, b.end_at).slice(0, 10)),
    ...[...my.action_items, ...(my.tasks ?? []), ...my.borrowed_specimens].map((x) => x.due_date),
  ]
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + i), key = toDateStr(d)
    return { key, label: i ? d.toLocaleDateString('zh-CN', { weekday: 'short' }) : '今天', count: dates.filter((x) => x === key).length }
  })
})

// One line under the greeting; a kind listing names (未交周报) counts once.
const summary = computed(() => {
  const todo = kinds.value.reduce((n, k) => n + (k.names ? 1 : k.count), 0)
  const prefix = kinds.value.some((k) => !k.names && k.lowerBound) ? '至少 ' : ''
  const my = data.value?.my
  const booked = counted(my?.upcoming_bookings, my?.upcoming_bookings_count)
  const appointments = booked.count ? `近期预约 ${booked.lowerBound ? '至少 ' : ''}${booked.count} 个` : ''
  return [todo ? `待办 ${prefix}${todo} 项` : '暂无待办', appointments].filter(Boolean).join(' · ')
})

// Width of the right column: drag the gap between the cards, or focus it and use ←/→; double-click resets.
// Kept per browser. Above half the row it is capped by CSS (min(…, 50%)), so a wide setting cannot squeeze the list.
const SIDE_KEY = 'lab.workbench.side'
const SIDE_DEFAULT = 400
const clampSide = (w: number) => Math.round(Math.min(720, Math.max(300, w)))
const side = ref(clampSide(Number(localStorage.getItem(SIDE_KEY)) || SIDE_DEFAULT))
const setSide = (w: number) => localStorage.setItem(SIDE_KEY, String((side.value = clampSide(w))))
function drag(e: PointerEvent) {
  const bar = e.currentTarget as HTMLElement
  const row = bar.parentElement!.getBoundingClientRect()
  bar.setPointerCapture(e.pointerId)
  // follow the pointer only as far as the CSS cap (half the row) lets the column grow
  const move = (m: PointerEvent) => (side.value = clampSide(Math.min(row.right - m.clientX - 8, row.width / 2)))
  const up = () => {
    bar.removeEventListener('pointermove', move)
    bar.removeEventListener('pointerup', up)
    setSide(side.value)
  }
  bar.addEventListener('pointermove', move)
  bar.addEventListener('pointerup', up)
}
</script>

<template>
  <el-empty v-if="!auth.showModule('workbench')" description="暂未开放功能" />
  <div v-else v-loading="loading" class="wb">
    <header class="wb-head">
      <div class="greeting">
        <p class="date-line">{{ today }}</p>
        <h1 class="hello">你好，{{ auth.user?.name || auth.user?.username }}</h1>
        <p v-if="data" class="sub muted">{{ summary }}</p>
        <p v-if="localToday !== todayStr" class="sub muted">截止日期按北京时间（{{ todayStr }}）</p>
        <el-button v-if="!auth.isAdvisor && auth.showModule('experiments')" type="primary" :icon="Plus" @click="$router.push({ name: 'experiment-new' })">新建实验记录</el-button>
      </div>
      <PhaseLine v-if="data" :days="week" />
    </header>

    <!-- Left: things only you can move forward. Right: what is already booked or borrowed, to keep in mind. -->
    <div v-if="data" class="wb-cols" :style="{ '--side': `${side}px` }">
      <el-card class="card todos">
        <template #header><h2><el-icon><Finished /></el-icon>待办事项</h2></template>
        <ul v-if="lines.length" class="rows">
          <li v-for="r in lines" :key="r.key">
            <RouterLink :to="r.to" class="row" :class="{ more: r.more }">
              <el-tag v-if="!r.more" class="kind" :type="r.alert ? 'danger' : 'info'" disable-transitions>{{ r.type }}</el-tag>
              <span class="main">
                <span class="title" :class="{ link: r.link }">{{ r.text }}</span>
                <span v-if="r.code || r.hint" class="meta">
                  <span v-if="r.code" class="detail code">{{ r.code }}</span>
                  <span v-if="r.hint" class="detail hint" :class="{ late: r.late }">{{ r.hint }}</span>
                </span>
              </span>
              <StatusTag v-if="r.status" :status="r.status" />
              <el-icon class="chev" aria-hidden="true"><ArrowRight /></el-icon>
            </RouterLink>
          </li>
        </ul>
        <p v-else class="quiet muted">暂无待办</p>
      </el-card>

      <div
        class="splitter"
        role="separator"
        aria-orientation="vertical"
        aria-label="拖动调整两栏宽度"
        :aria-valuenow="side"
        aria-valuemin="300"
        aria-valuemax="720"
        tabindex="0"
        @pointerdown="drag"
        @dblclick="setSide(SIDE_DEFAULT)"
        @keydown.left.prevent="setSide(side + 24)"
        @keydown.right.prevent="setSide(side - 24)"
      />

      <el-card class="card schedule">
        <template #header><h2><el-icon><Calendar /></el-icon>近期安排</h2></template>
        <div v-for="d in days" :key="d.key" class="day">
          <div class="date" :class="{ today: d.today }">
            <span>{{ d.today ? '今天' : d.month }}</span>
            <b>{{ d.day }}</b>
            <span>{{ d.weekday }}</span>
          </div>
          <ul class="rows">
            <li v-for="r in d.rows" :key="r.key">
              <RouterLink :to="r.to" class="row">
                <span class="main">
                  <span class="title">{{ r.text }}</span>
                  <span class="detail">{{ r.hint }} · <span class="code">{{ r.code }}</span></span>
                </span>
              </RouterLink>
            </li>
          </ul>
        </div>
        <p v-if="data?.my.upcoming_bookings_count && data.my.upcoming_bookings_count > data.my.upcoming_bookings.length" class="quiet muted">
          仅显示最近 {{ data.my.upcoming_bookings.length }} 个预约
        </p>
        <section v-for="g in others" :key="g.title" class="group">
          <h3 class="group-title">{{ g.title }}</h3>
          <ul class="rows">
            <li v-for="r in g.rows" :key="r.key">
              <RouterLink :to="r.to" class="row">
                <span class="main">
                  <span class="title" :class="{ link: r.key === 'more' }"><span v-if="r.code" class="code">{{ r.code }}</span> {{ r.text }}</span>
                  <span v-if="r.hint" class="detail">{{ r.hint }}</span>
                </span>
                <StatusTag v-if="r.status" :status="r.status" />
                <el-tag v-if="r.danger" class="status-tag" type="danger" disable-transitions>{{ r.danger }}</el-tag>
              </RouterLink>
            </li>
          </ul>
        </section>
        <p v-if="!days.length && !others.length" class="quiet muted">暂无安排</p>
      </el-card>
    </div>
  </div>
</template>

<style scoped>
.wb {
  min-height: 200px;
}
.wb-head {
  display: grid;
  grid-template-columns: minmax(340px, 2fr) minmax(0, 3fr);
  align-items: center;
  gap: 24px;
  padding: 20px 24px;
  margin-bottom: 16px;
  border-radius: var(--lab-radius-lg);
  box-shadow: var(--lab-shadow-card);
  background:
    radial-gradient(ellipse at 52% 110%, color-mix(in srgb, var(--lab-spectrum-start) 9%, transparent), transparent 53%),
    radial-gradient(ellipse at 95% 0%, color-mix(in srgb, var(--lab-spectrum-end) 10%, transparent), transparent 54%),
    var(--lab-bg-card);
}
.greeting { min-width: 0; overflow-wrap: anywhere; }
.date-line {
  margin: 0 0 3px;
  font-size: var(--lab-caption);
  color: var(--lab-text-3);
}
.greeting .el-button { margin-top: 14px; }
.hello {
  margin: 0;
  font-size: var(--lab-stat);
  font-weight: 600;
  letter-spacing: -.025em;
}
.sub { margin: 6px 0 0; }
.wb-cols {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 16px min(var(--side), 50%);
  row-gap: 16px;
  align-items: start;
}
/* The gap between the cards is the handle: a short bar shows on hover, focus or while dragging. */
.splitter {
  align-self: stretch;
  position: relative;
  cursor: col-resize;
  touch-action: none;
  outline: none;
}
.splitter::after {
  content: '';
  position: absolute;
  top: 24px;
  left: 6px;
  width: 4px;
  height: 48px;
  border-radius: 999px;
  background: transparent;
}
.splitter:hover::after,
.splitter:focus-visible::after,
.splitter:active::after {
  background: var(--el-color-primary-light-5);
}
.wb-cols > .card {
  margin-top: 0;
}
h2 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0;
  font-size: var(--lab-heading);
  font-weight: 600;
}
h2 .el-icon {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: var(--lab-selected-bg);
  color: var(--lab-selected-fg);
  font-size: var(--lab-heading);
}
.schedule h2 .el-icon {
  color: var(--lab-mod-reporting);
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.wb-cols :deep(.el-card__header) { border: none; padding-bottom: 10px; }
.wb-cols :deep(.el-card__body) { padding-top: 0; }
.rows {
  margin: 0 -10px;
  padding: 0;
  list-style: none;
}
.row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 9px 10px;
  min-height: 32px;
  border-radius: var(--lab-radius);
  color: var(--lab-text);
}
.todos { container-type: inline-size; }
.todos li + li { border-top: 1px solid var(--lab-border); }
.todos .rows { margin: 0; }
.todos .row { margin-inline: -10px; }
.row:hover, .row:focus-visible {
  background: var(--lab-bg-subtle);
  text-decoration: none;
}
.kind {
  flex: none;
  width: 86px;
  justify-content: center;
}
.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.title {
  overflow-wrap: anywhere;
  font-weight: 500;
}
.title.link {
  color: var(--lab-link);
}
.row.more .main {
  padding-left: 100px;
}
.detail {
  overflow-wrap: anywhere;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
}
.main .code { white-space: normal; }
.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px 10px;
}
/* The user can resize the two panels independently of the viewport. */
@container (min-width: 570px) {
  .meta { display: contents; }
  .todos .main {
    display: grid;
    align-items: center;
    grid-template-columns: minmax(0, 1fr) fit-content(42%);
    column-gap: 12px;
  }
  .todos .title, .todos .code { grid-column: 1; }
  .todos .hint {
    grid-column: 2;
    grid-row: 1 / 3;
    text-align: right;
  }
}
.detail.late {
  color: var(--el-color-danger);
}
.chev {
  flex: none;
  color: var(--lab-text-3);
  opacity: .65;
}
.row:hover .chev { color: var(--lab-link); opacity: 1; }
.day {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-block: 10px;
}
.day + .day {
  border-top: 1px solid var(--lab-border);
}
.day .rows {
  flex: 1;
  min-width: 0;
  margin-left: 0;
}
.date {
  flex: none;
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 48px;
  padding: 5px 0;
  border-radius: var(--lab-radius);
  background: var(--lab-bg-subtle);
  line-height: 1.2;
}
.date span {
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
}
.date b {
  font-size: var(--lab-title);
  font-weight: 600;
}
.date.today {
  background: var(--el-color-primary);
  color: var(--el-color-white);
}
.date.today span {
  color: inherit;
}
.group {
  margin-top: 16px;
}
.group-title {
  margin: 0 0 2px;
  color: var(--lab-text-3);
  font-size: var(--lab-caption);
  font-weight: 500;
}
.quiet { margin: 0; }
@media (max-width: 1000px) {
  .wb-cols {
    grid-template-columns: minmax(0, 1fr);
  }
  .splitter {
    display: none;
  }
}
@media (max-width: 768px) {
  .wb-head {
    grid-template-columns: minmax(0, 1fr);
    padding: 16px;
    gap: 12px;
  }
  .hello { font-size: var(--lab-title); }
  .date-line { grid-column: 1; margin: 0; }
  .greeting {
    display: grid;
    grid-template-columns: 1fr auto;
    align-items: center;
    gap: 6px 8px;
  }
  .greeting .el-button {
    grid-column: 2;
    grid-row: 1 / 3;
    margin: 0;
    padding-inline: 10px;
  }
  .sub {
    grid-column: 1 / -1;
    margin: 0;
  }
  .row { gap: 10px; }
  .kind {
    width: auto;
  }
  .row.more .main {
    padding-left: 0;
  }
}
@media (max-width: 360px) {
  .greeting { display: flex; flex-direction: column; align-items: flex-start; }
}
</style>
