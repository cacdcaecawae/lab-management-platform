import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { systemApi, type ModelCheck } from '../api'
import AIModelCheck from './AIModelCheck.vue'

const model = 'codex/gpt-6.3-astra'
const row = (patch: Partial<ModelCheck> = {}): ModelCheck => ({
  id: 1, account: 'codex/a', model, started_at: '2026-12-22T15:43:00Z', answered: 3, status: 'done', error: '',
  verdict: 'diff', top: [['gpt-5.6-luna', 99], ['gpt-6-luna', 1]], ...patch,
})
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); document.body.innerHTML = '' })

async function open(checks: ModelCheck[]) {
  vi.spyOn(systemApi, 'modelChecks').mockResolvedValue({
    configured: true, revision: 4, library: '2026-12-22T03:47:45Z', checks,
    accounts: [
      { id: 'codex/a', name: 'someone.long3146@example.com', on: false, models: [model, 'codex/gpt-6-luna'] },
      { id: 'codex/b', name: 'b1022@example.com', on: true, models: [model] },
    ],
  })
  const page = mount(AIModelCheck, { global: { plugins: [ElementPlus] }, attachTo: document.body })
  await flushPromises()
  const button = (card: string) => page.findAll('.account').find(c => c.text().includes(card))!.get('.el-button--primary')
  return { page, button }
}

it('shows the tested model beside what it looks like, and switched-off accounts', async () => {
  const { page } = await open([row()])
  const [second, first] = page.findAll('.account').map(c => c.text())
  for (const text of ['账号 ···3146', '已停用', '不一致', '测试模型', 'gpt-5.6-luna', '99%']) expect(first).toContain(text)
  expect(second).toContain('使用中')
  expect(second).toContain('未核验')
  page.unmount()
})

it('asks first, sends one request, then follows it to the result', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const { page, button } = await open([])
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
    .mockResolvedValue('confirm' as Awaited<ReturnType<typeof ElMessageBox.confirm>>)
  const start = vi.spyOn(systemApi, 'startModelCheck').mockResolvedValue({ checks: [row({ status: 'running', verdict: '', answered: 0, top: [] })] })
  const progress = vi.spyOn(systemApi, 'modelCheckProgress')
    .mockResolvedValueOnce({ checks: [row({ status: 'running', verdict: '', answered: 2, top: [] })] })
    .mockResolvedValue({ checks: [row({ verdict: 'same', top: [['gpt-6.3-astra', 96]] })] })
  await button('3146').trigger('click')
  await flushPromises()
  expect(start).not.toHaveBeenCalled()
  await button('3146').trigger('click')
  await flushPromises()
  expect(confirm.mock.calls[1]![0]).toBe('用账号 ···3146 测试 gpt-6.3-astra，提问 3 次，消耗该账号的额度。')
  expect(start).toHaveBeenCalledExactlyOnceWith({ revision: 4, account: 'codex/a', model, confirm: true })
  expect(button('1022').attributes('disabled')).toBeDefined()
  await vi.advanceTimersByTimeAsync(2000)
  expect(page.text()).toContain('已回答 2 / 3')
  await vi.advanceTimersByTimeAsync(2000)
  await flushPromises()
  expect(document.querySelector('.el-dialog')!.textContent).toContain('一致')
  await vi.advanceTimersByTimeAsync(10000)
  expect(progress).toHaveBeenCalledTimes(2)
  page.unmount()
})

it('lists every earlier check with its percentage, and a click shows its details', async () => {
  const { page } = await open([
    row({ id: 3, verdict: 'same', top: [['gpt-6.3-astra', 96]] }), row({ id: 2, model: 'codex/gpt-6-luna' }),
    row({ id: 1, status: 'failed', verdict: '', error: 'flagged', top: [] }),
  ])
  await page.findAll('.account').find(c => c.text().includes('3146'))!.get('.trail').trigger('click')
  await flushPromises()
  const rows = [...document.querySelectorAll<HTMLButtonElement>('.log > button')]
  const pressed = () => rows.map(r => r.getAttribute('aria-pressed'))
  expect(rows.map(r => r.textContent!.match(/\d+%/)?.[0])).toEqual(['96%', '99%', undefined])
  expect(rows[2]!.disabled).toBe(true)
  expect(pressed()).toEqual(['true', 'false', 'false'])
  rows[1]!.click()
  await flushPromises()
  expect(document.querySelector('.hero')!.textContent).toContain('不一致')
  expect(document.querySelector('.hero')!.textContent).toContain('gpt-6-luna')
  expect(document.querySelector('.candidate')!.textContent).toContain('gpt-5.6-luna')
  expect(pressed()).toEqual(['false', 'true', 'false'])
  page.unmount()
})

it('says why a check did not finish and hides the section where it is not set up', async () => {
  const { page } = await open([row({ status: 'failed', verdict: '', error: 'flagged', top: [] })])
  expect(page.text()).toContain('提问被 OpenAI 拒绝')
  expect(page.text()).toContain('未完成')
  page.unmount()
  vi.spyOn(systemApi, 'modelChecks').mockResolvedValue({ configured: false })
  const empty = mount(AIModelCheck, { global: { plugins: [ElementPlus] } })
  await flushPromises()
  expect(empty.find('section').exists()).toBe(false)
  empty.unmount()
})
