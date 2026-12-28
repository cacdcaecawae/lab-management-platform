import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { Dashboard, Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { toDateStr } from '@/utils/format'
import EquipmentView from '@/modules/equipment/views/EquipmentView.vue'
import SpecimensView from '@/modules/specimens/views/SpecimensView.vue'
import WorkbenchView from './WorkbenchView.vue'

afterEach(() => vi.unstubAllGlobals())

const loan = {
  loan_id: 42,
  specimen: { id: 7, code: 'S-7', name: '试件甲', status: 'available' as const },
  borrowed_at: '2026-11-18T12:00:00Z',
  due_date: '2026-11-19',
  overdue: true,
}
const base: Dashboard = {
  my: {
    borrowed_specimens: [loan], borrowed_specimens_count: 21,
    tasks: [], action_items: [], draft_experiments: [],
    current_week_report: null, report_owed: false, upcoming_bookings: [], unreported_bookings: [], returned_purchases: [],
    draft_runs: [], draft_purchases: [], reimbursements_without_invoice: [],
  },
  supervisor: null,
  manager: null,
}
const names = {
  workbench: '/', specimens: '/specimens', 'specimen-detail': '/specimens/:id',
  equipment: '/equipment', 'equipment-detail': '/equipment/:id',
  reports: '/reports', experiments: '/experiments', bookings: '/bookings', consumables: '/consumables',
  'project-detail': '/projects/:id',
  runs: '/runs', 'run-edit': '/runs/:id', purchases: '/purchases', 'purchase-detail': '/purchases/:id', members: '/members',
  reimbursements: '/reimbursements', projects: '/projects', meetings: '/meetings', 'purchase-reviews': '/purchases/reviews',
}

async function setup(path: string, data = base) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: Object.entries(names).map(([name, path]) => ({ name, path, component: { template: '<div />' } })),
  })
  await router.push(path)
  const fetch = vi.fn((url: string) => Promise.resolve(new Response(JSON.stringify(
    url === '/api/dashboard/' ? data : { results: [], count: 0, next: null, previous: null },
  ), { status: 200 })))
  vi.stubGlobal('fetch', fetch)
  const pinia = createPinia()
  return { fetch, router, pinia, global: { plugins: [ElementPlus, pinia, router] } }
}

it('clears loaded tiles and stops loading when no module is open', async () => {
  const { global, fetch, pinia } = await setup('/')
  const auth = useAuthStore(pinia)
  auth.user = { id: 2, role: 'student', modules: ['workbench', 'specimens'] } as Me
  const wrapper = mount(WorkbenchView, { global })
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('试件甲')
    auth.user.modules = []
    await flushPromises()
    expect(wrapper.text()).toContain('暂未开放功能')
    expect(wrapper.text()).not.toContain('试件甲')
    expect(wrapper.find('.el-loading-mask').exists()).toBe(false)
    expect(fetch).toHaveBeenCalledTimes(1)
  } finally { wrapper.unmount() }
})

it('marks the previous day overdue in Shanghai, including a task just past midnight', async () => {
  vi.useFakeTimers({ toFake: ['Date'] })
  try {
    vi.setSystemTime(new Date('2026-12-31T16:00:00Z'))
    const tasks = ['2026-12-31', '2027-01-01', null].map((due_date, id) => ({
      id, title: '测试任务', due_date, status: 'todo' as const, project: { id: 1, name: '新项目' },
    }))
    const { global } = await setup('/', { ...base, my: { ...base.my, tasks } })
    const wrapper = mount(WorkbenchView, { global })
    await flushPromises()
    const rows = wrapper.findAll('a[href="/projects/1?tab=tasks"]').map((link) => link.text())
    expect(rows).toHaveLength(3)
    expect(rows[0]).toContain('2026-12-31，已逾期')
    expect(rows[1]).toContain('2027-01-01')
    expect(rows.slice(1).join('')).not.toContain('已逾期')
    wrapper.unmount()
  } finally {
    vi.useRealTimers()
  }
})

it('shows actual totals and links each reminder to its matching filter', async () => {
  const { global } = await setup('/', {
    ...base,
    manager: {
      equipment_to_check: [], low_stock: [], pending_signups: [], to_purchase: [], to_receive: [],
      overdue_loans: [{ ...loan, borrower: { id: 1, name: '学生甲' } }], overdue_loans_count: 22,
      calibration_due: [{ id: 1, code: 'E-1', name: '设备甲', status: 'available', calibration_due: '2026-11-19' }],
      calibration_due_count: 23,
    },
  })
  const wrapper = mount(WorkbenchView, { global })
  await flushPromises()
  const tile = (href: string) => wrapper.get(`a[href="${href}"]`).text()
  expect(tile('/specimens?mine=1')).toContain('21')
  expect(tile('/specimens?overdue=1')).toContain('22')
  expect(tile('/equipment?calibration_within=30')).toContain('23')
  expect(wrapper.text()).toContain('已逾期')
  expect(wrapper.text()).toContain('学生甲')
  wrapper.unmount()
})

it.each([
  ['/specimens?mine=1', SpecimensView, '/api/specimens/', 'mine', '1'],
  ['/specimens?overdue=1', SpecimensView, '/api/specimens/', 'overdue', '1'],
  ['/equipment?calibration_within=30', EquipmentView, '/api/equipment/', 'calibration_within', '30'],
] as const)('initializes its filter from %s', async (path, view, endpoint, key, value) => {
  const { global, fetch, router } = await setup(path)
  const wrapper = mount(view, { global })
  await flushPromises()
  const url = new URL(fetch.mock.calls.find(([url]) => url.startsWith(endpoint))![0], 'https://example.test')
  expect(url.searchParams.get(key)).toBe(value)
  fetch.mockClear()
  await router.push(path.split('?')[0]!)
  await flushPromises()
  const clean = fetch.mock.calls.find(([url]) => url.startsWith(endpoint))
  expect(clean).toBeDefined()
  expect(new URL(clean![0], 'https://example.test').searchParams.has(key)).toBe(false)
  wrapper.unmount()
})

it('remembers the schedule column width set from the divider and resets it on double-click', async () => {
  localStorage.removeItem('lab.workbench.side')
  const { global } = await setup('/')
  const wrapper = mount(WorkbenchView, { global })
  await flushPromises()
  const bar = wrapper.get('[role="separator"]')
  expect(bar.attributes('aria-valuenow')).toBe('400')
  await bar.trigger('keydown', { key: 'ArrowLeft' })
  expect(bar.attributes('aria-valuenow')).toBe('424')
  expect(localStorage.getItem('lab.workbench.side')).toBe('424')
  for (let i = 0; i < 20; i++) await bar.trigger('keydown', { key: 'ArrowLeft' })
  expect(bar.attributes('aria-valuenow')).toBe('720')
  await bar.trigger('dblclick')
  expect(localStorage.getItem('lab.workbench.side')).toBe('400')
  wrapper.unmount()
})

it('reminds a student manager of the weekly report and links new kinds to their filtered lists', async () => {
  const purchase = { id: 4, code: 'PR-2026-0004', owner: { id: 2, name: '学生甲' }, purpose: '探头' }
  const { global } = await setup('/', {
    ...base,
    my: { ...base.my, report_owed: true, draft_runs: [{ id: 3, code: 'RUN-2026-0003', title: '成像', status: 'draft' }] },
    supervisor: { week_start: '2026-11-16', missing_reports: [{ id: 5, name: '学生乙' }], pending_reviews: [], purchases_to_review: [] },
    overdue_tasks: 2,
    manager: {
      equipment_to_check: [], low_stock: [], overdue_loans: [], overdue_loans_count: 0, calibration_due: [], calibration_due_count: 0,
      pending_signups: [{ id: 6, name: '新同学' }], to_purchase: [purchase], to_receive: [],
    },
  } as unknown as Dashboard)
  const pinia = global.plugins[1] as ReturnType<typeof createPinia>
  useAuthStore(pinia).user = { id: 2, name: '学生甲', role: 'student', is_manager: true, is_approver: false, is_supervisor: true } as Me
  const wrapper = mount(WorkbenchView, { global })
  await flushPromises()
  const hrefs = wrapper.findAll('a').map((a) => a.attributes('href'))
  expect(wrapper.text()).toContain('交本周周报')
  expect(hrefs).toContain('/reports?week=2026-11-16')
  expect(hrefs).toContain('/runs/3')
  expect(hrefs).toContain('/members')
  expect(hrefs).toContain('/purchases/4')
  expect(wrapper.text()).toContain('组里有 2 个任务已逾期')
  wrapper.unmount()
})

it.each([
  [20, '待办 20 项', '全部 20 条'],
  [23, '待办 23 项', '全部 23 条'],
  [undefined, '待办 至少 20 项', '查看全部（至少 20 条）'],
] as const)('shows the actual total when the server sends %s', async (count, summary, more) => {
  const equipment = Array.from({ length: 20 }, (_, id) => ({
    id, code: `E-${id}`, name: '测试仪器', status: 'needs_check' as const,
  }))
  const { global } = await setup('/', {
    ...base,
    manager: {
      equipment_to_check: equipment, equipment_to_check_count: count, low_stock: [],
      pending_signups: [], to_purchase: [], to_receive: [], overdue_loans: [], overdue_loans_count: 0,
      calibration_due: [], calibration_due_count: 0,
    },
  })
  const wrapper = mount(WorkbenchView, { global })
  await flushPromises()
  expect(wrapper.text()).toContain(summary)
  expect(wrapper.get('a[href="/equipment?status=needs_check"]').text()).toContain(more)
  expect(wrapper.findAll('a[href^="/equipment/"]')).toHaveLength(5)
  wrapper.unmount()
})

it('keeps the missing report list as one todo with a visible headcount', async () => {
  const people = Array.from({ length: 20 }, (_, id) => ({ id, name: `同学${id}` }))
  const bookings = people.map((user, id) => ({
    id, user, kind: 'use' as const, purpose: '', report: null, project: null, created_at: '', cancelled_at: null,
    equipment: { id, code: `E-${id}`, name: '测试仪器', status: 'available' as const },
    start_at: '2026-11-16T01:00:00Z', end_at: '2026-11-16T02:00:00Z', planned_end_at: null,
  }))
  const { global } = await setup('/', {
    ...base, my: { ...base.my, upcoming_bookings: bookings, upcoming_bookings_count: 24 },
    supervisor: {
      week_start: '2026-11-16', pending_reviews: [], purchases_to_review: [],
      missing_reports: people, missing_reports_count: 22,
    },
  })
  const wrapper = mount(WorkbenchView, { global })
  await flushPromises()
  expect(wrapper.text()).toContain('待办 1 项 · 近期预约 24 个')
  expect(wrapper.text()).toContain('仅显示最近 20 个预约')
  const names = wrapper.get('a[href="/reports?week=2026-11-16"]').text()
  expect(names).toContain('22 人 · 同学0、同学1、同学2等')
  expect(names).not.toContain('同学3')
  wrapper.unmount()
})

it('counts what is booked or due on each of the next seven days', async () => {
  const day = (n: number) => { const d = new Date(); d.setDate(d.getDate() + n); return toDateStr(d) }
  const task = (id: number, due_date: string) => ({ id, title: `任务 ${id}`, due_date, project: { id: 1, name: '项目甲' } })
  const my = { ...base.my, borrowed_specimens: [{ ...loan, due_date: day(0) }], tasks: [task(1, day(2)), task(2, day(2)), task(3, day(7)), task(4, day(-1))] }
  const { global, pinia } = await setup('/', { ...base, my } as Dashboard)
  useAuthStore(pinia).user = { id: 2, role: 'student', modules: ['workbench', 'specimens', 'projects'] } as Me
  const wrapper = mount(WorkbenchView, { global })
  try {
    await flushPromises()
    const week = wrapper.findAll('.phase-line li').map((d) => d.text())
    expect(week).toHaveLength(7)
    expect(week.map((d) => Number(/(\d+) 项/.exec(d)?.[1] ?? 0))).toEqual([1, 0, 2, 0, 0, 0, 0])
  } finally { wrapper.unmount() }
})
