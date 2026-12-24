import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { consumablesApi } from '../api'
import FormDialog from '@/components/FormDialog.vue'
import type { Consumable, Me } from '@/api/types'
import { reactive } from 'vue'
import { routeLocationKey, routerKey } from 'vue-router'
import ConsumablesView from './ConsumablesView.vue'

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); document.body.innerHTML = '' })

it('sends the displayed ledger version and reloads without retrying a stale stocktake', async () => {
  const item: Consumable = { id: 1, name: '线缆', spec: '', unit: '根', category: '', location: '', safety_stock: 0,
    stock: 10, stock_version: 7, low: false, notes: '', created_at: '', updated_at: '' }
  const calls: { url: string; body?: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    calls.push({ url, body: init.body ? JSON.parse(init.body as string) : undefined })
    if (url === '/api/consumables/1/txns/') return Promise.resolve(new Response(JSON.stringify({
      code: 'stale_stock', message: 'changed',
    }), { status: 409 }))
    const isItems = url.startsWith('/api/consumables/?')
    return Promise.resolve(new Response(JSON.stringify({ count: isItems ? 1 : 0, next: null,
      previous: null, results: isItems ? [item] : [] }), { status: 200 }))
  }))
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 1, name: '管理员', role: 'student', is_manager: true, is_supervisor: true } as Me
  const wrapper = mount(ConsumablesView, { global: { plugins: [ElementPlus, pinia] }, attachTo: document.body })
  await flushPromises()
  // 盘点 sits in the row's "更多" menu
  await wrapper.findAll('button').filter((b) => b.text() === '更多').at(-1)!.trigger('click')
  await flushPromises()
  ;(Array.from(document.querySelectorAll('.el-dropdown-menu__item')).find((i) => i.textContent?.trim() === '盘点') as HTMLElement).click()
  await flushPromises()
  const input = document.querySelector('.el-dialog input[role="spinbutton"]') as HTMLInputElement
  const submit = Array.from(document.querySelectorAll('.el-dialog button')).find((b) => b.textContent?.trim() === '登记') as HTMLButtonElement
  async function count(value: string) {
    input.value = value
    input.dispatchEvent(new Event('input', { bubbles: true }))
    input.dispatchEvent(new Event('change', { bubbles: true }))
    await flushPromises()
  }
  await count('')
  expect(submit.disabled).toBe(true)
  expect(document.querySelector('.el-dialog')?.textContent).not.toContain('差额 -10')
  await count('0')
  expect(submit.disabled).toBe(false)
  expect(document.querySelector('.el-dialog')?.textContent).toContain('差额 -10')
  await count('8')
  expect(submit.disabled).toBe(false)
  submit.click()
  await flushPromises()
  const writes = calls.filter((c) => c.url === '/api/consumables/1/txns/')
  expect(writes).toHaveLength(1)
  expect(writes[0]!.body).toEqual(expect.objectContaining({ kind: 'adjust', quantity: -2, stock_version_seen: 7 }))
  expect(calls.filter((c) => c.url.startsWith('/api/consumables/?'))).toHaveLength(2)
  expect(document.body.textContent).toContain('请重新打开盘点并核对实际数量')
  wrapper.unmount()
})

it('opens 领用 of a scanned label once the item is on the page, and a manager can switch it to 入库', async () => {
  const item: Consumable = { id: 4, name: '耦合剂', spec: '', unit: '瓶', category: '', location: '', safety_stock: 0,
    stock: 3, stock_version: 1, low: false, notes: '', created_at: '', updated_at: '' }
  vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(new Response(JSON.stringify(
    url.startsWith('/api/consumables/?') ? { count: 1, next: null, previous: null, results: [item] } : url.startsWith('/api/suggestions/') ? [] : { count: 0, next: null, previous: null, results: [] },
  ), { status: 200 }))))
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 1, name: '管理员', role: 'student', is_manager: true, is_supervisor: true } as Me
  const route = { query: { item: '4', scan: '1' }, hash: '' }
  const wrapper = mount(ConsumablesView, {
    global: { plugins: [ElementPlus, pinia], provide: { [routeLocationKey as symbol]: route } },
    attachTo: document.body,
  })
  await flushPromises()
  expect(document.querySelector('.el-dialog')?.textContent).toContain('领用：耦合剂')
  ;(Array.from(document.querySelectorAll('.el-dialog .el-radio-button')).find((b) => b.textContent?.trim() === '入库') as HTMLElement)
    .querySelector('input')!.click()
  await flushPromises()
  expect(document.querySelector('.el-dialog')?.textContent).toContain('入库：耦合剂')
  wrapper.unmount()
})

function purchaseLink(manager: boolean, detail: (url: string) => Promise<Response>) {
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (/^\/api\/purchases\/\d+\/$/.test(url)) return detail(url)
    const results = url.startsWith('/api/consumables/?') ? [{ id: 1, name: '耦合剂', stock: 0, unit: '瓶', safety_stock: 0 }] : []
    return Promise.resolve(Response.json(url.startsWith('/api/suggestions/') ? [] : { count: results.length, results, next: null }))
  }))
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 1, role: 'student', is_manager: manager } as Me
  const route = reactive({ query: { purchase: '3', code: '错误编号' } })
  const router = { replace: vi.fn(({ query }) => { route.query = query }) }
  const wrapper = mount(ConsumablesView, {
    global: { plugins: [ElementPlus, pinia], provide: { [routeLocationKey as symbol]: route, [routerKey as symbol]: router } },
    attachTo: document.body,
  })
  const button = (name: string) => wrapper.findAll('button').find(b => b.text() === name)
  return { wrapper, router, button, auth: useAuthStore(pinia) }
}

it('does not send the old stock threshold when only the note was edited', async () => {
  const { wrapper, button } = purchaseLink(true, async () => Response.json({ id: 3, code: 'PR-03', status: 'arrived' }))
  await flushPromises()
  await button('更多')!.trigger('click')
  await flushPromises()
  const option = Array.from(document.querySelectorAll<HTMLElement>('.el-dropdown-menu__item')).find(el => el.textContent?.trim() === '编辑')
  option!.click()
  await flushPromises()
  await wrapper.get('.el-dialog textarea').setValue('补充备注')
  await button('保存')!.trigger('click')
  await flushPromises()
  const writes = vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === 'PATCH')
  expect(writes).toHaveLength(1)
  expect(JSON.parse(writes[0][1]!.body as string)).toEqual({ notes: '补充备注' })
  wrapper.unmount()
})

it('reports the posted stock action and keeps the next dialog open', async () => {
  const { wrapper, button } = purchaseLink(true, async () => Response.json({ id: 3, code: 'PR-03', status: 'arrived' }))
  await flushPromises()
  let finish!: (value: Response) => void
  const done = vi.spyOn(ElMessage, 'success')
  await button('入库')!.trigger('click')
  await flushPromises()
  vi.mocked(fetch).mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve }))
  await button('登记')!.trigger('click')
  await flushPromises()
  await button('取消')!.trigger('click')
  await flushPromises()
  await button('领用')!.trigger('click')
  await flushPromises()
  finish(Response.json({}, { status: 201 }))
  await flushPromises()
  expect(done).toHaveBeenCalledWith('已登记入库')
  expect(wrapper.findAllComponents(FormDialog).find(d => d.props('confirmText') === '登记')?.props('modelValue')).toBe(true)
  expect(document.querySelector('.el-dialog')?.textContent).toContain('领用：耦合剂')
  wrapper.unmount()
})

it('does not offer the previous page cursor while reopening the transaction history', async () => {
  const { wrapper, button } = purchaseLink(false, vi.fn())
  await flushPromises()
  vi.spyOn(consumablesApi, 'txns')
    .mockResolvedValueOnce({ count: 21, results: [], next: 'page-2', previous: null })
    .mockImplementationOnce(() => new Promise(() => {}))
  await button('流水')!.trigger('click')
  await flushPromises()
  expect(button('加载更多')).toBeDefined()
  await wrapper.get('.el-drawer__close-btn').trigger('click')
  await flushPromises()
  await button('流水')!.trigger('click')
  await flushPromises()
  expect(button('加载更多')).toBeUndefined()
  wrapper.unmount()
})

it('pins the verified order even when it is missing from the recent arrivals', async () => {
  const detail = vi.fn(async () => Response.json({ id: 3, code: 'PR-03', purpose: '补货', status: 'arrived' }))
  const { wrapper, button } = purchaseLink(true, detail)
  await flushPromises()
  expect(detail).toHaveBeenCalledWith('/api/purchases/3/')
  expect(wrapper.text()).toContain('为 PR-03 入库')
  expect(wrapper.text()).not.toContain('错误编号')
  await button('入库')!.trigger('click')
  await flushPromises()
  expect(document.querySelector('.el-dialog .el-select')?.textContent).toContain('PR-03 补货')
  wrapper.unmount()
})

it('keeps the verified arrival until the manager agrees to post an unlinked receipt', async () => {
  const { auth, button, wrapper } = purchaseLink(true, async () => Response.json({ id: 3, code: 'PR-03', status: 'arrived' }))
  await flushPromises()
  await button('入库')!.trigger('click')
  auth.user!.modules = ['inventory']
  await flushPromises()
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValueOnce('confirm' as never)
  const posted = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/txns/'))
  await button('登记')!.trigger('click')
  await flushPromises()
  expect(confirm.mock.calls[0][0]).toContain('采购')
  expect(posted()).toHaveLength(0)
  await button('登记')!.trigger('click')
  await flushPromises()
  expect(posted()).toHaveLength(1)
  expect(JSON.parse(posted()[0][1]!.body as string)).toMatchObject({ kind: 'in', purchase_id: null })
  wrapper.unmount()
})

it('blocks stock-in until arrival and ignores a slow retry after ending the link', async () => {
  let finish!: (response: Response) => void
  const detail = vi.fn().mockResolvedValueOnce(Response.json({ status: 'draft' }))
    .mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve }))
  const { wrapper, router, button } = purchaseLink(true, detail)
  await flushPromises()
  expect(wrapper.text()).toContain('尚未到货')
  expect(button('入库')!.element.disabled).toBe(true)
  await button('重试')!.trigger('click')
  expect(wrapper.text()).toContain('正在核对')
  expect(button('入库')!.element.disabled).toBe(true)
  await button('结束关联')!.trigger('click')
  expect(router.replace).toHaveBeenCalledWith(expect.objectContaining({ query: { purchase: undefined, code: undefined } }))
  finish(Response.json({ id: 3, code: 'PR-03', status: 'arrived' }))
  await flushPromises()
  expect(wrapper.text()).not.toContain('PR-03')
  expect(button('入库')).toBeUndefined()
  expect(button('退回')).toBeDefined()
  wrapper.unmount()
})

it('does not request the linked purchase for a student', async () => {
  const detail = vi.fn()
  const { wrapper, button } = purchaseLink(false, detail)
  await flushPromises()
  expect(detail).not.toHaveBeenCalled()
  expect(button('入库')).toBeUndefined()
  expect(button('退回')).toBeDefined()
  wrapper.unmount()
})
