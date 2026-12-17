import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { expect, it, vi } from 'vitest'
import AchievementsView from '@/modules/achievements/views/AchievementsView.vue'
import ConsumablesView from '@/modules/inventory/views/ConsumablesView.vue'
import ExperimentsView from '@/modules/research/views/ExperimentsView.vue'
import RunsView from '@/modules/research/views/RunsView.vue'

const api = vi.hoisted(() => ({ achievements: vi.fn(), consumables: vi.fn(), other: vi.fn() }))
vi.mock('@/modules/achievements/api', () => ({ achievementsApi: { list: api.achievements, exportUrl: () => '#' } }))
vi.mock('@/modules/inventory/api', () => ({ consumablesApi: { list: api.consumables, ledger: api.consumables, ledgerExportUrl: () => '#' } }))
vi.mock('@/modules/research/api', () => ({ experimentsApi: { list: api.other }, runsApi: { list: api.other } }))
vi.mock('@/modules/members/api', () => ({ membersApi: { list: api.other } }))
vi.mock('@/modules/projects/api', () => ({ projectsApi: { list: api.other } }))
vi.mock('@/modules/procurement/api', () => ({ purchasesApi: { list: api.other } }))
const projects = ref(true)
const purchases = ref(true)
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({
  showModule: (key: string) => key === 'projects' ? projects.value : key !== 'purchases' || purchases.value,
  user: { id: 1 }, isManager: false,
}) }))

it('shows the low-stock purchase action only while purchasing is open', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/consumables', component: ConsumablesView }] })
  await router.push('/consumables')
  api.other.mockResolvedValue({ results: [], count: 0 })
  api.consumables.mockResolvedValue({ results: [{ id: 1, name: '线缆', stock: 0, low: true, safety_stock: 5 }], count: 1 })
  purchases.value = false
  const view = mount(ConsumablesView, { global: { plugins: [router, ElementPlus], stubs: { HistoryDrawer: true } } })
  try {
    await flushPromises()
    expect(view.text()).toContain('不足')
    expect(view.text()).not.toContain('发起采购')
    purchases.value = true
    await flushPromises()
    expect(view.text()).toContain('发起采购')
  } finally { view.unmount(); purchases.value = true }
})

it.each([
  ['/experiments', ExperimentsView, api.other], ['/runs', RunsView, api.other], ['/consumables', ConsumablesView, api.consumables],
] as const)('drops the hidden project filter at %s when projects close', async (path, component, list) => {
  const page = { results: [], count: 0, next: null, previous: null }
  api.other.mockClear().mockResolvedValue(page)
  api.consumables.mockClear().mockResolvedValue(page)
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path, component }] })
  await router.push(`${path}?project=17&tab=ledger`)
  const view = mount(component, { global: { plugins: [router, ElementPlus], stubs: { HistoryDrawer: true } } })
  try {
    await flushPromises()
    expect(list.mock.calls.some(([query]) => query.project === 17)).toBe(true)
    list.mockClear()
    projects.value = false
    await flushPromises()
    expect(list.mock.lastCall?.[0].project).toBe('')
  } finally { view.unmount(); projects.value = true }
})

it.each([
  ['/achievements', AchievementsView, api.achievements],
  ['/consumables', ConsumablesView, api.consumables],
] as const)('can target the same search result again after showing all at %s', async (path, component, fetch) => {
  const page = { results: [], count: 0, next: null, previous: null }
  api.other.mockResolvedValue(page)
  fetch.mockClear().mockResolvedValue(page)
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path, component }] })
  const target = `${path}?item=17&other=keep#position`
  await router.push(target)
  const view = mount(component, { global: { plugins: [router, ElementPlus], stubs: { HistoryDrawer: true } } })
  try {
    await flushPromises()
    expect(fetch.mock.lastCall?.[0].item).toBe('17')
    const button = view.findAll('button').find(b => b.text() === '显示全部')!
    await button.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe(`${path}?other=keep#position`)
    expect(fetch.mock.lastCall?.[0].item).toBe('')
    await router.push(target)
    await flushPromises()
    expect(fetch.mock.lastCall?.[0].item).toBe('17')
  } finally {
    view.unmount()
  }
})
