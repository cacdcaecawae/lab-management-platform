<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import FullCalendar from '@fullcalendar/vue3'
import dayGridPlugin from '@fullcalendar/daygrid'
import timeGridPlugin from '@fullcalendar/timegrid'
import interactionPlugin from '@fullcalendar/interaction'
import zhCnLocale from '@fullcalendar/core/locales/zh-cn'
import type { CalendarOptions, DatesSetArg, EventInput, EventSourceFuncArg } from '@fullcalendar/core'
import { ArrowLeft, ArrowRight, Plus } from '@element-plus/icons-vue'
import { bookingsApi, equipmentApi } from '../api'
import { bookingFilters, listQuery } from '../bookingScope'
import BookingDevicePicker from '../components/BookingDevicePicker.vue'
import { projectsApi } from '@/modules/projects/api'
import { ApiError } from '@/api/client'
import type { Booking, Condition } from '@/api/types'
import { useOptions } from '@/composables/useOptions'
import { useAuthStore } from '@/stores/auth'
import { BOOKING_KIND_LABELS, CONDITION_LABELS, STATUS, formatPeriod, formatTime } from '@/utils/format'
import { showError, useFieldErrors } from '@/utils/errors'
import BookingFormDialog from '../components/BookingFormDialog.vue'
import BookingList from '../components/BookingList.vue'
import FormDialog from '@/components/FormDialog.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import PhotoPicker from '@/components/PhotoPicker.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const calendar = ref<InstanceType<typeof FullCalendar>>()
const equipment = useOptions(() => equipmentApi.list({ page_size: 100 }))
const projects = useOptions(() => projectsApi.list({ status: 'active', page_size: 100 }), () => auth.showModule('projects'))

// Each device keeps one colour (by its place in the list). Its bookings use it: solid for one's own, tinted for others.
const PALETTE = Array.from({ length: 8 }, (_, i) => `var(--lab-device-${i + 1})`)
const colors = computed(() => new Map(equipment.value.map((e, i) => [e.id, PALETTE[i % PALETTE.length]])))
const colorOf = (id: number) => colors.value.get(id) ?? PALETTE[0]
const tint = (color: string) => `color-mix(in srgb, ${color} 16%, var(--lab-bg-card))`

// A linked device goes straight into both queries, even while the directory is loading.
// Keep a multi-selection local to the calendar: the list accepts a single equipment id.
const listing = computed(() => route.query.view === 'list')
const scope = computed(() => bookingFilters(route.query))
const projectName = computed(() => projects.value.find((p) => p.id === scope.value.project)?.name)
const multi = ref<number[] | null>(null)
watch(() => scope.value.equipment, () => {
  if (listing.value) multi.value = null
})
const shown = computed<number[]>({
  get: () => scope.value.equipment ? [scope.value.equipment] : multi.value ?? equipment.value.map((e) => e.id),
  set(ids) {
    multi.value = ids.length === 1 || ids.length === equipment.value.length ? null : ids
    void router.replace({ query: { ...route.query, equipment: ids.length === 1 ? ids[0] : undefined } })
  },
})
const only = computed(() => shown.value.length === 1 ? equipment.value.find((e) => e.id === shown.value[0]) : undefined)
const mineOnly = computed<1 | ''>({
  get: () => scope.value.mine,
  set: (mine) => { void router.replace({ query: { ...route.query, mine: mine || undefined } }) },
})
watch([() => scope.value.equipment, multi, mineOnly, listing], () => {
  if (!listing.value) api()?.refetchEvents()
})
// A phone opens on the working day, with 08:00 below the sticky header. Do not scroll a linked list.
if (window.matchMedia('(max-width: 768px)').matches && !listing.value) {
  watch(equipment, () => nextTick(() => {
    if (!listing.value) document.querySelector('.calendar .fc-timegrid-slot[data-time="08:00:00"]')?.scrollIntoView({ block: 'start' })
  }), { once: true })
}

// The API accepts a start up to 5 minutes in the past (form-filling time); the calendar only offers future slots.
const GRACE_MS = 5 * 60_000
const narrow = window.matchMedia('(max-width: 768px)').matches

function eventColors(booking: Booking) {
  const color = colorOf(booking.equipment.id)
  if (booking.kind === 'maintenance') return { borderColor: color }
  return {
    borderColor: color,
    backgroundColor: booking.user.id === auth.user?.id ? color : tint(color),
  }
}

// Bookings can arrive before the directory. Repaint existing events without touching the route or fetching again.
watch(equipment, () => {
  const cal = api()
  if (!cal) return
  cal.batchRendering(() => {
    for (const event of cal.getEvents()) {
      const booking = event.extendedProps.booking as Booking | undefined
      if (!booking) continue
      const { borderColor, backgroundColor } = eventColors(booking)
      if (event.borderColor !== borderColor) event.setProp('borderColor', borderColor)
      if (backgroundColor && event.backgroundColor !== backgroundColor) event.setProp('backgroundColor', backgroundColor)
    }
  })
}, { flush: 'post' })

async function fetchEvents(info: EventSourceFuncArg): Promise<EventInput[]> {
  if (listing.value || (!scope.value.equipment && multi.value?.length === 0)) return []
  try {
    const query = { from: info.start.toISOString(), to: info.end.toISOString(), equipment: scope.value.equipment, mine: mineOnly.value }
    const selected = multi.value && !scope.value.equipment ? new Set(multi.value) : null
    const list = await bookingsApi.list(query)
    return list
      .filter((b) => !selected || selected.has(b.equipment.id))
      .map((b) => {
        const own = b.user.id === auth.user?.id
        const maint = b.kind === 'maintenance'
        return {
          id: String(b.id),
          title: `${b.equipment.code} ${maint ? '维护' : b.user.name}`,
          start: b.start_at,
          end: b.end_at,
          classNames: [maint ? 'ev-maint' : own ? 'ev-mine' : 'ev-other'],
          ...eventColors(b),
          textColor: maint ? undefined : own ? 'var(--el-color-white)' : 'var(--lab-text)',
          extendedProps: { booking: b },
        }
      })
  } catch (e) {
    showError(e)
    return []
  }
}

// The calendar's own header is off: the page toolbar drives it, and the side panel's month jumps to a date.
const VIEWS = { dayGridMonth: '月', timeGridWeek: '周', timeGridDay: '日' } as const
const UNIT: Record<string, string> = { dayGridMonth: '月', timeGridWeek: '周', timeGridDay: '天' }
const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
const view = ref<string>(narrow ? 'timeGridDay' : 'timeGridWeek')
// 列表 (also ?view=list from the workbench) hides the calendar but keeps it, so switching back keeps its week.
const list = ref<InstanceType<typeof BookingList>>()
const refresh = () => (listing.value ? list.value?.load() : api()?.refetchEvents())
let previousList = bookingFilters({})
async function switchView(v: string) {
  const { mine, equipment } = scope.value
  if (v === 'list') {
    await router.replace({ query: listQuery({ ...previousList, mine, equipment }) })
    return
  }
  if (listing.value) {
    previousList = scope.value
    await router.replace({ query: { mine: mine || undefined, equipment: equipment || undefined } })
    await nextTick()
  }
  if (v === view.value) api()?.updateSize()
  else api()?.changeView(v)
}
const title = ref('')
const day = ref(new Date())
const api = () => calendar.value?.getApi()
function onDatesSet(info: DatesSetArg) {
  title.value = info.view.title
  view.value = info.view.type
  day.value = info.view.calendar.getDate()
}
const jump = (d: unknown) => d instanceof Date && api()?.gotoDate(d)

const options: CalendarOptions = {
  plugins: [dayGridPlugin, timeGridPlugin, interactionPlugin],
  locale: zhCnLocale,
  initialView: view.value,
  headerToolbar: false,
  firstDay: 1,
  height: 'auto', // the whole day on the page, no scroll box inside the card
  allDaySlot: false,
  slotDuration: '01:00:00',
  snapDuration: '00:30:00',
  nowIndicator: true,
  navLinks: true, // a day number or column header opens that day
  navLinkDayClick: 'timeGridDay',
  selectable: true,
  selectMirror: true,
  selectAllow: (span) => span.start.getTime() >= Date.now() - GRACE_MS,
  select: (info) => openCreate(info.start, info.end),
  eventClick: (info) => (detail.value = info.event.extendedProps.booking as Booking),
  events: fetchEvents,
  datesSet: onDatesSet,
  slotLabelFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
  eventTimeFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
  eventDisplay: 'block', // coloured bars in the month view too, not dots
  views: {
    dayGridMonth: { selectable: false, dayMaxEvents: 3, dayHeaderFormat: { weekday: 'short' } },
    timeGrid: {
      dayHeaderContent: (arg) => ({
        html: `<span class="dow">${WEEKDAYS[arg.date.getDay()]}</span><span class="dom">${arg.date.getMonth() + 1}/${arg.date.getDate()}</span>`,
      }),
    },
  },
}

// ---- new booking ----
const creating = ref(false)
const initial = ref({ equipmentId: null as number | null, start: null as Date | null, end: null as Date | null })
function openCreate(start: Date | null = null, end: Date | null = null) {
  initial.value = { equipmentId: only.value?.id ?? null, start, end }
  creating.value = true
}
function onSaved() {
  ElMessage.success('预约成功')
  api()?.unselect()
  refresh() // the list or the calendar, whichever is shown
}

// ---- booking detail: cancel / usage report ----
const detail = ref<Booking | null>(null)
watch(detail, (current, previous) => {
  if (!current && previous && route.query.booking === String(previous.id)) {
    void router.replace({ query: { ...route.query, booking: undefined } })
  }
})
const detailOpen = computed({ get: () => !!detail.value, set: (v) => !v && (detail.value = null) })
const booking = computed(() => detail.value?.cancelled_at ? null : detail.value)
const now = ref(Date.now())
watch(booking, (b, _, onCleanup) => {
  if (!b) return
  const start = Date.parse(b.start_at)
  const end = Date.parse(b.end_at)
  let timer: number
  function tick() {
    now.value = Date.now()
    const delay = (now.value < start ? start : end) - now.value
    // A future booking may be farther away than the browser's maximum timeout.
    if (delay > 0) timer = window.setTimeout(tick, Math.min(delay, 2_147_483_647))
  }
  tick()
  onCleanup(() => window.clearTimeout(timer))
})
const mine = computed(() => booking.value?.user.id === auth.user?.id)
const started = computed(() => !!booking.value && Date.parse(booking.value.start_at) <= now.value)
const canCancel = computed(() => !!booking.value && !booking.value.report && (auth.isManager || (mine.value && !started.value)))
const canReport = computed(() => !!booking.value && mine.value && booking.value.kind === 'use' && started.value && !booking.value.report)
// Under way (started, not over): the booker or a manager can end it now and free the rest of the time.
const canEnd = computed(() => {
  const b = booking.value
  return !!b && b.kind === 'use' && !b.planned_end_at && started.value && Date.parse(b.end_at) > now.value && (mine.value || auth.isManager)
})

const reportForm = reactive({ condition: 'normal' as Condition, description: '', photo: null as File | null })
const reportErrors = useFieldErrors(['condition', 'description', 'photo'])
const reportPhotoBusy = ref(false)
const busy = ref(false)
watch(detail, (b) => {
  reportPhotoBusy.value = false
  Object.assign(reportForm, { condition: 'normal', description: '', photo: null })
  reportErrors.clear()
  if (!b && route.query.booking) {
    // closed: the same link opens it again
    const { booking: _, ...query } = route.query
    void router.replace({ query })
  }
})
// Links from the workbench and notices: /bookings?booking=<id> opens that booking on its week, also when this page is
// already open (the view is reused).
watch(
  () => route.query.booking,
  (id, _, onCleanup) => {
    if (typeof id !== 'string' || !id) return
    let active = true
    const previous = detail.value
    onCleanup(() => { active = false })
    bookingsApi.get(Number(id)).then((b) => {
      if (!active || detail.value !== previous) return
      detail.value = b
      api()?.gotoDate(b.start_at)
    }, (e) => { if (active && detail.value === previous) showError(e) })
  },
  { immediate: true },
)

async function cancel() {
  const b = detail.value
  if (!b) return
  try {
    await ElMessageBox.confirm(`取消 ${b.equipment.code} ${formatPeriod(b.start_at, b.end_at)} 的预约？`, '取消预约', {
      confirmButtonText: '取消预约',
      cancelButtonText: '不取消',
      type: 'warning',
    })
  } catch {
    return
  }
  busy.value = true
  try {
    await bookingsApi.cancel(b.id)
    ElMessage.success('预约已取消')
    detail.value = null
    refresh()
  } catch (e) {
    showError(e)
  } finally {
    busy.value = false
  }
}

async function endNow() {
  const b = detail.value
  if (!b) return
  try {
    await ElMessageBox.confirm(`现在结束 ${b.equipment.code} 的这次使用？之后的时间别人可以预约。`, '提前结束', {
      confirmButtonText: '提前结束',
      cancelButtonText: '不结束',
      type: 'warning',
    })
  } catch {
    return
  }
  busy.value = true
  try {
    detail.value = await bookingsApi.endNow(b.id)
    ElMessage.success('已提前结束，之后的时间已经空出来')
    refresh()
  } catch (e) {
    showError(e)
  } finally {
    busy.value = false
  }
}

async function submitReport() {
  const b = detail.value
  if (!b || reportPhotoBusy.value) return
  reportErrors.clear()
  busy.value = true
  try {
    detail.value = await bookingsApi.report(b.id, { ...reportForm })
    ElMessage.success(reportForm.condition === 'abnormal' ? '已登记异常，设备转为待检查，管理员会收到提醒' : '已登记')
    refresh()
  } catch (e) {
    if (e instanceof ApiError && e.body.code === 'insufficient_storage' && reportForm.photo) {
      ElMessage.error('服务器磁盘剩余空间不足，移除照片后仍可登记使用结果')
    } else reportErrors.handle(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="booking-page" :class="{ listing }">
    <el-card class="card main">
      <PageToolbar>
        <template v-if="!listing">
        <el-button-group>
          <el-button :icon="ArrowLeft" :aria-label="`上一${UNIT[view]}`" @click="api()?.prev()" />
          <el-button :icon="ArrowRight" :aria-label="`下一${UNIT[view]}`" @click="api()?.next()" />
        </el-button-group>
        <el-button @click="api()?.today()">今天</el-button>
        <span class="cal-title">{{ title }}</span>
        </template>
        <!-- stays in the card on a phone (the top bar only fits 新建预约); right-aligned on desktop beside it -->
        <el-radio-group class="view-switch" :model-value="listing ? 'list' : view" aria-label="视图" @change="(v) => switchView(String(v))">
          <el-radio-button v-for="(label, key) in VIEWS" :key="key" :value="key">{{ label }}</el-radio-button>
          <el-radio-button value="list">列表</el-radio-button>
        </el-radio-group>
        <template #actions>
          <el-button type="primary" :icon="Plus" @click="openCreate()">新建预约</el-button>
        </template>
      </PageToolbar>
      <el-alert
        v-if="only && only.status !== 'available'"
        :title="`${only.code} 当前为“${STATUS[only.status].label}”，暂不能预约使用`"
        type="warning"
        :closable="false"
        class="status-alert"
      />
      <p v-if="listing && multi" class="muted">列表仅筛选单台设备，日历保留多选</p>
      <BookingList v-if="listing" ref="list" :equipment="equipment" :project-name="projectName" @open="(b) => (detail = b)" />
      <FullCalendar v-show="!listing" ref="calendar" class="calendar" :options="options" />
    </el-card>

    <el-card v-if="!listing" class="card side">
      <el-date-picker-panel class="mini" :model-value="day" :border="false" @update:model-value="jump" />
      <BookingDevicePicker v-model="shown" v-model:mine="mineOnly" :equipment="equipment" :color-of="colorOf" />
    </el-card>
  </div>

  <BookingFormDialog v-model="creating" :equipment="equipment" :projects="projects" :initial="initial" @saved="onSaved" />

  <FormDialog
    v-model="detailOpen"
    title="预约详情"
    confirm-text="登记"
    cancel-text="关闭"
    :readonly="!canReport"
    :loading="busy"
    :disabled="reportPhotoBusy"
    @submit="submitReport"
  >
    <template #before>
      <el-descriptions v-if="detail" :column="1" border>
        <el-descriptions-item label="设备">
          <RouterLink :to="{ name: 'equipment-detail', params: { id: detail.equipment.id } }">
            <span class="code">{{ detail.equipment.code }}</span> {{ detail.equipment.name }}
          </RouterLink>
        </el-descriptions-item>
        <el-descriptions-item label="时间">
          {{ formatPeriod(detail.start_at, detail.end_at) }}
          <span v-if="detail.planned_end_at" class="muted">（提前结束，原定到 {{ formatTime(detail.planned_end_at).slice(11) }}）</span>
        </el-descriptions-item>
        <el-descriptions-item v-if="detail.cancelled_at" label="状态">已取消 · {{ formatTime(detail.cancelled_at) }}</el-descriptions-item>
        <el-descriptions-item label="预约人">{{ detail.user.name }}</el-descriptions-item>
        <el-descriptions-item label="类型">{{ BOOKING_KIND_LABELS[detail.kind] }}</el-descriptions-item>
        <el-descriptions-item label="项目">{{ detail.project?.name }}</el-descriptions-item>
        <el-descriptions-item label="用途">{{ detail.purpose }}</el-descriptions-item>
        <el-descriptions-item v-if="detail.report" label="使用后状况">
          <div class="actions">
            <el-tag class="status-tag" :type="detail.report.condition === 'abnormal' ? 'danger' : 'success'" disable-transitions>
              {{ CONDITION_LABELS[detail.report.condition] }}
            </el-tag>
            <span>{{ detail.report.description }}</span>
            <el-image
              v-if="detail.report.photo_url"
              class="report-thumb"
              :src="detail.report.photo_url"
              :preview-src-list="[detail.report.photo_url]"
              preview-teleported
              fit="cover"
              alt="使用照片"
            />
          </div>
        </el-descriptions-item>
      </el-descriptions>
    </template>
    <div v-if="canReport" class="report-form">
      <el-form-item label="登记使用结果" :error="reportErrors.fe('condition')">
        <el-radio-group v-model="reportForm.condition">
          <el-radio value="normal">正常</el-radio>
          <el-radio value="abnormal">异常</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="说明" :error="reportErrors.fe('description')" :required="reportForm.condition === 'abnormal'">
        <el-input v-model="reportForm.description" type="textarea" :autosize="{ minRows: 2 }" placeholder="异常现象，如探头线接触不良" />
      </el-form-item>
      <el-form-item label="照片（可选，方便下一个人找设备）" :error="reportErrors.fe('photo')">
        <PhotoPicker v-if="detailOpen" v-model="reportForm.photo" v-model:processing="reportPhotoBusy" :disabled="busy" />
      </el-form-item>
      <el-alert v-for="msg in reportErrors.others.value" :key="msg" :title="msg" type="error" :closable="false" />
    </div>
    <template #extra>
      <el-button v-if="canEnd" :loading="busy" @click="endNow">提前结束</el-button>
      <el-button v-if="canCancel" type="danger" plain :loading="busy" @click="cancel">取消预约</el-button>
    </template>
  </FormDialog>
</template>

<style scoped>
.booking-page {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 16px;
  align-items: start;
}
.booking-page.listing {
  grid-template-columns: minmax(0, 1fr); /* the list has no side card */
}
.booking-page > .card {
  margin-top: 0;
}
/* el-card and its body clip / scroll overflow, which would keep the calendar's day headers from sticking under the top bar */
.main,
.main :deep(.el-card__body) {
  overflow: visible;
}
.side {
  position: sticky;
  top: 56px;
}
.side :deep(.el-card__body) {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 16px 16px;
}
/* Element Plus gives the month panel a fixed 322px; let it fit the side column */
.mini,
.mini :deep(.el-picker-panel__body-wrapper),
.mini :deep(.el-picker-panel__body),
.mini :deep(.el-picker-panel__content),
.mini :deep(.el-date-table) {
  width: 100%;
  min-width: 0;
  margin: 0;
}
.mini.el-picker-panel {
  background: none; /* on the card, not a layer over it */
}
.mini :deep(.el-date-table td) {
  width: auto;
}
.cal-title {
  margin-left: 8px;
  font-size: var(--lab-heading);
  font-weight: 600;
}
.view-switch {
  margin-left: auto;
}
@media (max-width: 768px) {
  .view-switch {
    margin-left: 0;
  }
  /* scrolled to 08:00 (script): stop under the top bar (52px) and the sticky day header (53px) */
  .calendar :deep(.fc-timegrid-slot) {
    scroll-margin-top: 106px;
  }
}
.status-alert {
  margin-bottom: 12px;
}
.report-form {
  margin-top: 20px;
}
.calendar {
  --fc-border-color: var(--lab-border);
  --fc-today-bg-color: color-mix(in srgb, var(--lab-selected-bg) 48%, var(--lab-bg-card));
  --fc-now-indicator-color: var(--el-color-danger);
  --fc-highlight-color: color-mix(in srgb, var(--el-color-primary) 10%, transparent);
  --fc-neutral-bg-color: var(--lab-bg-subtle);
  --fc-page-bg-color: var(--lab-bg-card);
  font-size: var(--lab-caption);
}
.calendar :deep(a) {
  color: inherit;
  text-decoration: none;
}
.calendar :deep(.fc-col-header-cell) {
  padding: 6px 0;
  font-weight: 500;
  color: var(--lab-text-3);
  background: var(--lab-bg-subtle);
}
.calendar :deep(.fc-col-header-cell.fc-day-today) {
  background: var(--lab-selected-bg);
  color: var(--lab-selected-fg);
}
.calendar :deep(.dow),
.calendar :deep(.dom) {
  display: block;
  line-height: 1.3;
}
.calendar :deep(.dom) {
  font-size: var(--lab-subhead);
  font-weight: 600;
  color: var(--lab-text);
}
.calendar :deep(.fc-day-today .dom) {
  color: var(--el-color-primary);
}
/* Headers stay visible under the top bar while the page scrolls. */
.calendar :deep(.fc-scrollgrid-section-header.fc-scrollgrid-section-sticky > *) {
  top: 52px;
}
.calendar :deep(.fc-timegrid-slot) {
  height: 32px;
}
.calendar :deep(.fc-timegrid-slot-label) {
  color: var(--lab-text-3);
  vertical-align: top;
}
.calendar :deep(.fc-daygrid-day-number) {
  padding: 6px 8px;
  color: var(--lab-text-2);
}
.calendar :deep(.fc-event) {
  cursor: pointer;
  border-radius: var(--lab-radius-sm);
  border-width: 0 0 0 3px;
  padding: 1px 4px;
}
.calendar :deep(.fc-timegrid-event) {
  padding: 3px;
  font-size: var(--lab-caption);
  line-height: 1.35;
}
.calendar :deep(.fc-timegrid-event .fc-event-title) { word-break: keep-all; overflow-wrap: anywhere; }
.calendar :deep(.fc-timegrid-event-harness) { container: reservation / inline-size; }
/* No room for both: which device and who comes first, the hours are on the axis. */
.calendar :deep(.fc-timegrid-event-short) { font-size: var(--el-font-size-extra-small); }
.calendar :deep(.fc-timegrid-event-short .fc-event-time) { display: none; }
@container reservation (max-width: 76px) {
  .calendar :deep(.fc-timegrid-event) { padding: 2px 1px; border-left-width: 2px; font-size: var(--el-font-size-extra-small); }
  .calendar :deep(.fc-timegrid-event .fc-event-time) { display: none; }
}
.calendar :deep(.fc-event-time) {
  font-variant-numeric: tabular-nums;
  font-weight: 500;
}
.calendar :deep(.fc-event:hover) { box-shadow: var(--lab-shadow-thumb); }
.calendar :deep(.fc-event:focus-visible) { outline: 2px solid var(--lab-selected-fg); }
.calendar :deep(.ev-mine) {
  border-width: 0;
}
.calendar :deep(.ev-maint) {
  background: repeating-linear-gradient(135deg, var(--el-color-warning-light-9) 0 6px, var(--el-color-warning-light-8) 6px 12px);
}
.calendar :deep(.ev-maint .fc-event-main) {
  color: var(--el-color-warning);
}
@media (max-width: 1100px) {
  .booking-page {
    grid-template-columns: minmax(0, 1fr);
  }
  .side {
    position: static;
    order: -1;
  }
  .mini {
    display: none;
  }
}
.report-thumb {
  width: 48px;
  height: 48px;
  border-radius: var(--el-border-radius-small);
  border: 1px solid var(--lab-border);
  cursor: zoom-in;
}
</style>
