import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus, { ElMessage, ElMessageBox, ElUpload } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import type { Me, Owed, Reporter, ReportPackage, WeeklyReport } from '@/api/types'
import { openedTabs } from '@/layouts/nav'
import { useAuthStore } from '@/stores/auth'
import { reportsApi } from '../api'
import { reminded, remember } from '../week'
import ReportsView from './ReportsView.vue'
import ReportView from './ReportView.vue'

// Friday 25 December 2026: 本周 is the week of 2026-12-21, the last due one that of 2026-12-14.
const student = { id: 2, name: '张三', role: 'student' } as Me
const advisor = { id: 1, name: '王老师', role: 'advisor', is_supervisor: true } as Me
const pack = (id: number, patch: Partial<ReportPackage> = {}): ReportPackage => ({
  id, name: '张三_20261219_成像.zip', size: 2048, uploaded_at: '2026-12-19T04:00:00Z', kept_until: '2027-01-03', available: true,
  direction: '成像', topics: ['标定'], ppt: 'a.pptx', pages: 2, preview: 'ready', notes: [], ...patch,
})
const report = (id: number, week_start: string, patch: Partial<WeeklyReport> = {}): WeeklyReport => ({
  id, week_start, owner: { id: 2, name: '张三' }, status: 'submitted', submitted_at: `${week_start}T04:00:00Z`, package: pack(id * 10),
  feedback: [], goals: '', done: '', findings: '', next_plan: '', experiments: [], datasets: [], runs: [], files: [],
  created_at: '', updated_at: '', ...patch,
})
const owed = (patch: Partial<Owed> = {}): Owed => ({ required: true, weeks: [], template: '', ...patch })
const people: Reporter[] = [
  { id: 2, name: '张三', role: 'student', identity: 'phd', required: true },
  { id: 3, name: '李四', role: 'student', identity: 'master', required: true },
  { id: 4, name: '访客', role: 'other', identity: '', required: false },
]

type Watcher = (entries: { isIntersecting: boolean; time: number }[]) => void
let watchers: Watcher[] = []
const reachTheEnd = () => watchers.forEach((f) => f([{ isIntersecting: true, time: 0 }]))
let page: VueWrapper | undefined
beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-25T04:00:00Z'), toFake: ['Date'] })
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('IntersectionObserver', class {
    f: Watcher
    constructor(f: Watcher) { this.f = f }
    observe() { watchers.push(this.f) }
    unobserve() {}
    disconnect() { watchers = watchers.filter((w) => w !== this.f) }
  })
  Element.prototype.scrollIntoView = () => {}
  vi.spyOn(reportsApi, 'reporters').mockResolvedValue(people)
  vi.spyOn(reportsApi, 'owed').mockResolvedValue(owed())
})
afterEach(() => {
  page?.unmount()
  page = undefined
  reminded.value = ''
  remember([], {})
  openedTabs().length = 0
  ElMessage.closeAll()
  document.body.innerHTML = ''
  watchers = []
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function open(user: Me, path = '/reports') {
  const pinia = createPinia()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/reports', name: 'reports', component: ReportsView }, { path: '/reports/:id', name: 'report-edit', component: ReportView }],
  })
  useAuthStore(pinia).user = user
  await router.push(path)
  // as the layout does: another address is another page
  page = mount({ template: '<RouterView v-slot="{ Component, route }"><component :is="Component" :key="route.path" /></RouterView>' },
    { global: { plugins: [ElementPlus, pinia, router] }, attachTo: document.body })
  await flushPromises()
  return { page, router }
}
const button = (text: string) => page!.findAll('button').find((b) => b.text().includes(text))!
const file = (name: string) => ({ name, raw: new File(['x'], name) })
const choose = (upload: VueWrapper, name: string) => (upload.props() as { onChange: (f: unknown) => void }).onChange(file(name))

it('hands in this week by the name of the file, and a missed week in its own card', async () => {
  vi.spyOn(reportsApi, 'all').mockResolvedValue([report(5, '2026-12-07')])
  vi.mocked(reportsApi.owed).mockResolvedValue(owed({ weeks: ['2026-12-14'], template: '周报模板.pptx' }))
  const handIn = vi.spyOn(reportsApi, 'handIn').mockImplementation(async (week) => report(9, week))
  await open(student)
  expect(page!.text()).toContain('12月26日（周六）截止')
  expect(page!.text()).toContain('还有 1 天')
  expect(page!.get('a[href="/api/reports/template/"]').text()).toBe('下载周报模板')
  expect(page!.text()).not.toContain('更换模板') // an advisor's or a manager's
  const [now, missed] = page!.findAllComponents(ElUpload)
  expect(missed!.text()).toContain('12月19日')
  expect(missed!.text()).toContain('未提交')

  vi.mocked(reportsApi.all).mockResolvedValue([report(9, '2026-12-14'), report(5, '2026-12-07')])
  choose(missed!, '张三_20261225_成像.zip') // today's date, still the week of the card
  await flushPromises()
  expect(handIn.mock.calls.at(-1)![0]).toBe('2026-12-14')
  expect(page!.text()).not.toContain('未提交')

  choose(now!, '说明.docx')
  await flushPromises()
  expect(button('提交')).toBeUndefined()
  choose(now!, '张三_20261212_成像.7z') // an earlier Saturday's, handed in before
  await flushPromises()
  await button('替换').trigger('click')
  await flushPromises()
  expect(handIn).toHaveBeenLastCalledWith('2026-12-07', expect.objectContaining({ name: '张三_20261212_成像.7z' }), expect.any(Function), expect.any(AbortSignal))
})

it('says why a package was refused, and keeps the card open for another one', async () => {
  vi.spyOn(reportsApi, 'all').mockResolvedValue([])
  vi.mocked(reportsApi.owed).mockResolvedValue(owed({ weeks: ['2026-12-14'] }))
  vi.spyOn(reportsApi, 'handIn').mockRejectedValue(
    new ApiError(400, { code: 'validation_error', message: '提交的数据有误', errors: { file: ['压缩包有密码，请去掉密码再交'] } }))
  await open(student)
  choose(page!.findAllComponents(ElUpload)[1]!, '张三_20261219_成像.7z')
  await flushPromises()
  expect(document.body.textContent).toContain('压缩包有密码，请去掉密码再交')
  expect(page!.text()).toContain('未提交')
})

it('stops an upload when it is cancelled and when the student leaves the page', async () => {
  vi.spyOn(reportsApi, 'all').mockResolvedValue([])
  const signals: AbortSignal[] = []
  vi.spyOn(reportsApi, 'handIn').mockImplementation((_week, _file, progress, signal) => new Promise((_, reject) => {
    signals.push(signal!)
    progress!(40)
    signal!.addEventListener('abort', () => reject(new ApiError(0, { code: 'aborted', message: '上传已取消' })))
  }))
  const { router } = await open(student)
  const send = async () => {
    choose(page!.findComponent(ElUpload), '张三_20261226_成像.zip')
    await flushPromises()
    await button('提交').trigger('click')
    await flushPromises()
  }
  await send()
  await button('取消').trigger('click')
  await flushPromises()
  expect(signals[0]!.aborted).toBe(true)
  expect(document.body.textContent).not.toContain('上传已取消')
  await button('重选').trigger('click')
  await send()
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  vi.spyOn(reportsApi, 'get').mockResolvedValue(report(5, '2026-12-07'))
  await router.push('/reports/5')
  await flushPromises()
  expect(signals[1]!.aborted).toBe(true)
})

it('shows the advisor what is left, who is missing and the weeks with a late one', async () => {
  const digest = vi.spyOn(reportsApi, 'digest').mockResolvedValue({
    week_start: '2026-12-14', missing: [{ id: 3, name: '李四' }], unread: [{ week_start: '2026-12-14', count: 1 }, { week_start: '2026-11-30', count: 2 }],
    reports: [report(5, '2026-12-14'), report(6, '2026-12-14', { owner: { id: 4, name: '访客' }, status: 'reviewed' })],
  })
  const { router } = await open(advisor)
  expect(digest.mock.calls[0]![0]).toBe('2026-12-14') // turns over on Saturday, not on Monday
  expect(page!.get('h1').text()).toBe('还有 1 份没看')
  expect(page!.get('.legend').text().replace(/\s/g, '')).toBe('已阅1未看1未交12人要交')
  const remind = vi.spyOn(reportsApi, 'remindMissing').mockResolvedValue({ reminded: 1, already: 0 })
  await button('提醒这 1 人').trigger('click')
  await flushPromises()
  expect(remind).toHaveBeenCalledWith('2026-12-14')
  expect(button('已提醒').attributes('disabled')).toBeDefined()

  digest.mockResolvedValue({ week_start: '2026-11-30', missing: [], unread: [], reports: [] })
  await router.push('/reports?week=2026-11-30')
  await flushPromises()
  expect(digest.mock.calls.at(-1)![0]).toBe('2026-11-30')
  digest.mockResolvedValue({ week_start: '2026-12-14', missing: [], unread: [{ week_start: '2026-11-30', count: 2 }], reports: [report(6, '2026-12-14', { status: 'reviewed' })] })
  await router.push('/reports')
  await flushPromises()
  expect(page!.get('h1').text()).toBe('都看完了')
  await button('12月5日还有 2 份').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query.week).toBe('2026-11-30')

  vi.spyOn(reportsApi, 'all').mockResolvedValue([])
  vi.mocked(reportsApi.owed).mockResolvedValue(owed({ weeks: ['2026-12-14'] }))
  await router.push('/reports?member=3')
  await flushPromises()
  expect(reportsApi.owed).toHaveBeenLastCalledWith(3)
  expect(page!.get('.missing').text()).toContain('12月19日')
})

it('saves only who was changed in the settings', async () => {
  vi.spyOn(reportsApi, 'digest').mockResolvedValue({ week_start: '2026-12-14', missing: [], unread: [], reports: [] })
  const save = vi.spyOn(reportsApi, 'setReporters').mockResolvedValue(people)
  await open(advisor)
  await button('2 人要交').trigger('click')
  await flushPromises()
  const dialog = document.querySelector('.el-dialog')!
  expect(dialog.textContent).toContain('上传周报模板')
  const tick = (name: string) => [...dialog.querySelectorAll<HTMLElement>('.people .el-checkbox')].find((c) => c.textContent === name)!.querySelector('input')!.click()
  tick('李四')
  tick('访客')
  await flushPromises()
  ;[...dialog.querySelectorAll('button')].find((b) => b.textContent!.includes('保存'))!.click()
  await flushPromises()
  expect(save).toHaveBeenCalledWith([{ id: 3, required: false }, { id: 4, required: true }])
})

it('goes through the unread list in one tab and marks what was seen', async () => {
  const list = [report(5, '2026-12-14'), report(6, '2026-12-14', { owner: { id: 3, name: '李四' } })]
  remember([list], { member: '2' })
  vi.spyOn(reportsApi, 'get').mockImplementation(async (id) => ({ ...list.find((r) => r.id === id)! }))
  const read = vi.spyOn(reportsApi, 'markRead').mockImplementation(async (id) => report(id, '2026-12-14'))
  const comment = vi.spyOn(reportsApi, 'feedback').mockResolvedValue(report(5, '2026-12-14', { status: 'reviewed' }))
  vi.spyOn(reportsApi, 'all').mockResolvedValue([list[0]!])
  const { router } = await open(advisor, '/reports/5')
  expect(page!.get('.place').text()).toBe('1 / 2')
  expect(page!.findAll('figure')).toHaveLength(2)

  // A comment not sent yet: 留下 leaves the report unread.
  await page!.get('textarea').setValue('加上误差条')
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
  await button('下一位 李四').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/reports/5')
  expect(read).not.toHaveBeenCalled()
  await button('发送').trigger('click')
  await flushPromises()
  expect(comment).toHaveBeenCalledWith(5, '加上误差条', 50)

  await button('下一位 李四').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/reports/6')
  expect(confirm).toHaveBeenCalledTimes(1)
  reachTheEnd()
  await flushPromises()
  expect(read).toHaveBeenLastCalledWith(6, 60)
  await button('看完了，返回').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.fullPath).toBe('/reports?member=2')
  expect(reportsApi.all).toHaveBeenCalledWith(2)
})

it('marks a report without slides by going on, by a download and at the end', async () => {
  const list = [5, 6, 7].map((id) => report(id, '2026-12-14', { package: pack(id * 10, { preview: 'failed', pages: 0 }) }))
  remember([list], {})
  vi.spyOn(reportsApi, 'get').mockImplementation(async (id) => ({ ...list.find((r) => r.id === id)! }))
  const read = vi.spyOn(reportsApi, 'markRead').mockImplementation(async (id) => report(id, '2026-12-14'))
  vi.spyOn(reportsApi, 'digest').mockResolvedValue({ week_start: '2026-12-14', missing: [], unread: [], reports: [] })
  await open(advisor, '/reports/5')
  expect(read).not.toHaveBeenCalled()
  await button('下一份').trigger('click')
  await flushPromises()
  expect(read.mock.calls).toEqual([[5, 50]])
  await page!.get('a[href="/api/report-packages/60/package/"]').trigger('click')
  expect(read.mock.calls.at(-1)).toEqual([6, 60])
  await button('下一份').trigger('click')
  await flushPromises()
  await button('看完了，返回').trigger('click')
  await flushPromises()
  expect(read.mock.calls).toEqual([[5, 50], [6, 60], [7, 70]])
})

it('lists the folders with and without one around them', async () => {
  const files = ['01_周报/a.pptx', '02_数据/raw/x.csv', 'README.md'].map((name) => ({ name, size: 1 }))
  const get = vi.spyOn(reportsApi, 'get').mockResolvedValue(report(5, '2026-12-14', { package: pack(50, { files }) }))
  const folders = () => page!.findAll('summary').map((s) => s.text()).filter(Boolean)
  await open(advisor, '/reports/5')
  expect(folders()).toEqual(['01_周报1', '02_数据1'])
  page!.unmount()
  get.mockResolvedValue(report(5, '2026-12-14', { package: pack(50, { files: files.map((f) => ({ ...f, name: `20261219_15W_张三/${f.name}` })) }) }))
  await open(advisor, '/reports/5')
  expect(folders()).toEqual(['01_周报1', '02_数据1'])
  expect(page!.text()).toContain('raw/x.csv')
})

it('shows the new package when the student replaced it under the reader', async () => {
  const get = vi.spyOn(reportsApi, 'get').mockResolvedValueOnce(report(5, '2026-12-14')).mockResolvedValue(report(5, '2026-12-14', { package: pack(51, { name: '新的.zip' }) }))
  vi.spyOn(reportsApi, 'markRead').mockRejectedValue(new ApiError(409, { code: 'replaced', message: '' }))
  await open(advisor, '/reports/5')
  reachTheEnd()
  await flushPromises()
  expect(get).toHaveBeenCalledTimes(2)
  expect(page!.text()).toContain('新的.zip')
  expect(page!.text()).toContain('未看')
  expect(document.body.textContent).toContain('张三刚替换了压缩包')

  // the same while a comment was being written
  ElMessage.closeAll()
  vi.spyOn(reportsApi, 'feedback').mockResolvedValue(report(5, '2026-12-14', { package: pack(52, { name: '更新的.zip' }) }))
  await page!.get('textarea').setValue('加上误差条')
  await button('发送').trigger('click')
  await flushPromises()
  expect(reportsApi.feedback).toHaveBeenCalledWith(5, '加上误差条', 51)
  expect(get).toHaveBeenCalledTimes(3)
})

it('keeps the new download when a preview poll arrives after a replacement', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const old = report(5, '2026-12-14', { package: pack(50, { preview: 'waiting' }) })
  const fresh = report(5, old.week_start, { package: pack(51) })
  let finish!: (value: WeeklyReport) => void
  const poll = new Promise<WeeklyReport>((resolve) => { finish = resolve })
  const get = vi.spyOn(reportsApi, 'get').mockResolvedValueOnce(old).mockReturnValueOnce(poll).mockResolvedValue(fresh)
  vi.spyOn(reportsApi, 'handIn').mockResolvedValue(fresh)
  await open(student, '/reports/5')
  await vi.advanceTimersByTimeAsync(3000)
  choose(page!.findComponent(ElUpload), '新的.zip')
  await flushPromises()
  const link = () => page!.get('a[href$="/package/"]').attributes('href')
  expect(link()).toBe('/api/report-packages/51/package/')
  finish(old)
  await flushPromises()
  expect(link()).toBe('/api/report-packages/51/package/')
  await vi.advanceTimersByTimeAsync(3000)
  expect(get).toHaveBeenCalledTimes(2)
})

it('shows the picture on the week page once it is made', async () => {
  vi.useFakeTimers({ now: new Date('2026-12-25T04:00:00Z'), toFake: ['Date', 'setTimeout', 'clearTimeout'] })
  const week = (preview: 'waiting' | 'ready') => ({ week_start: '2026-12-14', missing: [], unread: [], reports: [report(5, '2026-12-14', { package: pack(50, { preview }) })] })
  const digest = vi.spyOn(reportsApi, 'digest').mockResolvedValueOnce(week('waiting')).mockResolvedValue(week('ready'))
  await open(advisor)
  expect(page!.find('img[src="/api/report-packages/50/pages/0/"]').exists()).toBe(false)
  await vi.advanceTimersByTimeAsync(3000)
  await flushPromises()
  expect(page!.find('img[src="/api/report-packages/50/pages/0/"]').exists()).toBe(true)
  await vi.advanceTimersByTimeAsync(9000)
  expect(digest).toHaveBeenCalledTimes(2)
})

it('offers another try when the student\'s page could not be read', async () => {
  const all = vi.spyOn(reportsApi, 'all').mockRejectedValueOnce(new ApiError(0, { code: 'network_error', message: '网络错误' })).mockResolvedValue([])
  await open(student)
  expect(page!.text()).toContain('周报加载失败')
  await button('重试').trigger('click')
  await flushPromises()
  expect(all).toHaveBeenCalledTimes(2)
  expect(page!.text()).toContain('把周报压缩包拖到这里')
})

it('never marks a report read for its owner', async () => {
  vi.spyOn(reportsApi, 'get').mockResolvedValue(report(5, '2026-12-14'))
  const read = vi.spyOn(reportsApi, 'markRead')
  await open(student, '/reports/5')
  reachTheEnd()
  await flushPromises()
  expect(read).not.toHaveBeenCalled()
  expect(page!.find('textarea').exists()).toBe(false)
  expect(page!.text()).toContain('替换')
})
