import { afterEach, expect, it } from 'vitest'
import { h, nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElCheckbox, ElDatePicker, ElOption, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { Me } from '@/api/types'
import PageToolbar from '@/components/PageToolbar.vue'
import { useAuthStore } from '@/stores/auth'
import PhoneTabBar from './PhoneTabBar.vue'
import { labelTableCells, pageHeaders, phone, topBarOwner } from './phone'

afterEach(() => {
  phone.value = false
  pageHeaders.value = 0
  topBarOwner.value = null
  document.body.innerHTML = ''
})

it('names every table cell after its column and marks the empty ones', () => {
  document.body.innerHTML = `
    <div class="el-table">
      <div class="el-table__header-wrapper"><table><tr><th class="el-table__cell">编号</th><th class="el-table__cell">保管人</th><th class="el-table__cell">备注</th><th class="el-table__cell">图标</th></tr></table></div>
      <div class="el-table__body-wrapper"><table><tbody>
        <tr class="el-table__row"><td><a>UT-001</a></td><td>学生甲</td><td> </td><td><i class="el-icon"></i></td></tr>
      </tbody></table></div>
    </div>`
  labelTableCells(document)
  const cells = [...document.querySelectorAll('td')]
  expect(cells.map((c) => c.dataset.label)).toEqual(['编号', '保管人', '备注', '图标'])
  expect(cells.map((c) => c.hasAttribute('data-empty'))).toEqual([false, false, true, false])
  cells[2].textContent = '已校准' // the row was re-rendered with a value
  labelTableCells(document)
  expect(cells[2].hasAttribute('data-empty')).toBe(false)
})

it('puts Phase AI in the bottom bar after the start page for those who have it, five items at most', async () => {
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 1, role: 'student', group: { id: 1, name: '组' }, ai_mode: 'full' } as Me
  const routes = ['workbench', 'ai', 'ai-usage', 'notifications', 'bookings', 'reports', 'members']
    .map((name) => ({ path: '/' + name, name, component: { template: '<div />' } }))
  const router = createRouter({ history: createMemoryHistory(), routes })
  await router.push('/members')
  const bar = mount(PhoneTabBar, { global: { plugins: [ElementPlus, pinia, router] } })
  const items = () => bar.findAll('.item').map((i) => i.find('span').text())
  expect(items()).toEqual(['工作台', 'Phase AI', '预约', '通知', '菜单'])
  auth.user = { ...auth.user, ai_mode: 'off' }
  await nextTick()
  expect(items()).toEqual(['工作台', '预约', '通知', '菜单']) // without AI the bar is as before
  bar.unmount()
})

it.each([true, false])('moves only the first list toolbar actions to the top bar (phone %s)', async (mobile) => {
  document.body.innerHTML = '<div id="page-actions"></div><div id="app"></div>'
  phone.value = mobile
  const toolbar = (label: string) =>
    h(PageToolbar, null, { default: () => h('input'), actions: () => h('button', label) })
  mount({ render: () => [toolbar('新建设备'), toolbar('导出')] }, { attachTo: '#app', global: { plugins: [ElementPlus] } })
  await nextTick()
  expect(document.querySelector('#page-actions')!.textContent).toBe('新建设备')
  expect(document.querySelector('#app')!.textContent).toContain('导出') // a second toolbar keeps its own

  pageHeaders.value = 1 // a detail page: no top bar, the buttons stay in the card
  await nextTick()
  expect(document.querySelector('#page-actions')!.textContent).toBe('')
})

it.each(['el-dialog', 'el-drawer'])('keeps actions in a %s with no page toolbar', async (container) => {
  document.body.innerHTML = `<div id="page-actions"></div><div class="${container}"></div>`
  const wrapper = mount(PageToolbar, {
    attachTo: '.' + container,
    slots: { actions: () => h('button', '导出') },
    global: { plugins: [ElementPlus] },
  })
  await nextTick()
  expect(wrapper.text()).toContain('导出')
  expect(document.getElementById('page-actions')!.textContent).toBe('')
  wrapper.unmount()
})

it('describes the selected labels and dates when folded, never placeholders or the visible search text', async () => {
  phone.value = true
  const active = ref(true)
  const wrapper = mount(PageToolbar, {
    global: { plugins: [ElementPlus] },
    slots: {
      default: () => [
        h('input', { value: '输入内容' }),
        h(ElSelect, { modelValue: active.value ? 42 : '', placeholder: '全部设备' }, {
          default: () => h(ElOption, { label: '设备甲', value: 42 }),
        }),
        h(ElCheckbox, { modelValue: active.value }, () => '只看我的'),
        h('div', { class: 'filter-flags' }, [
          h(ElCheckbox, { modelValue: active.value }, () => '现在空闲'),
          h(ElCheckbox, { modelValue: false }, () => '校准到期'),
        ]),
        h(ElDatePicker, {
          type: 'daterange', valueFormat: 'YYYY-MM-DD', singlePanel: true,
          modelValue: active.value ? ['2026-11-28', '2026-12-02'] : null,
        }),
      ],
    },
  })
  await flushPromises()
  const text = '设备甲 · 只看我的 · 现在空闲 · 2026-11-28 至 2026-12-02'
  expect(wrapper.find('.filter-values').text()).toBe(text)
  expect(wrapper.find('.filters-toggle').attributes('aria-description')).toBe(text)
  await wrapper.find('.filters-toggle').trigger('click')
  expect(wrapper.find('.filter-values').exists()).toBe(false)
  active.value = false
  await flushPromises()
  await wrapper.find('.filters-toggle').trigger('click')
  await flushPromises()
  expect(wrapper.find('.filter-values').exists()).toBe(false)
  active.value = true
  await flushPromises()
  expect(wrapper.find('.filter-values').text()).toBe(text)
  phone.value = false
  await nextTick()
  expect(wrapper.find('.filters-toggle').exists()).toBe(false)
  wrapper.unmount()
})

it('folds the dropdown filters behind 筛选 on a phone, except single chips and non-foldable toolbars', async () => {
  document.body.innerHTML = '<div id="page-actions"></div><div id="app"></div>'
  phone.value = true
  const wrapper = mount(PageToolbar, {
    slots: { default: () => [h('input'), h('div', { class: 'el-select' })] },
    global: { plugins: [ElementPlus] },
    attachTo: '#app',
  })
  await nextTick()
  const toggle = wrapper.find('button[aria-label="筛选"]')
  expect(toggle.exists()).toBe(true)
  expect(wrapper.classes()).toContain('filters-foldable')
  await toggle.trigger('click')
  expect(wrapper.classes()).toContain('filters-open')
  wrapper.unmount()

  // nothing but dropdowns: the toggle is the whole row, so it says 筛选 in words
  const only = mount(PageToolbar, { slots: { default: () => h('div', { class: 'el-select' }) }, global: { plugins: [ElementPlus] } })
  await nextTick()
  expect(only.find('.filters-toggle.lonely').text()).toBe('筛选')
  only.unmount()

  // a single checkbox chip (e.g. 仅未读) stays directly visible instead of hiding behind 筛选
  const chip = mount(PageToolbar, { slots: { default: () => h('label', { class: 'el-checkbox' }, '仅未读') }, global: { plugins: [ElementPlus] } })
  await nextTick()
  expect(chip.find('.filters-toggle').exists()).toBe(false)
  expect(chip.classes()).not.toContain('filters-foldable')
  chip.unmount()

  // foldable=false keeps the control visible
  const noFold = mount(PageToolbar, {
    props: { foldable: false },
    slots: { default: () => [h('span', '周一日期'), h('div', { class: 'el-date-editor' })] },
    global: { plugins: [ElementPlus] },
  })
  await nextTick()
  expect(noFold.find('.filters-toggle').exists()).toBe(false)
  noFold.unmount()

  // actions-only toolbar collapses on phone once its buttons moved to the top bar
  const actionsOnly = mount(PageToolbar, {
    slots: { actions: () => h('button', '新建组会') },
    global: { plugins: [ElementPlus] },
    attachTo: '#app',
  })
  await nextTick()
  expect(actionsOnly.classes()).toContain('toolbar-empty')
  actionsOnly.unmount()
})
