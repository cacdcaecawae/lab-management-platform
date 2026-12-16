import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { datasetsApi } from '@/modules/datasets/api'
import type { DatasetBrief, Me, ProcessingRun } from '@/api/types'
import RunEditView from './RunEditView.vue'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const brief = (id: number, kind: DatasetBrief['kind'], version: string | null, changed = false): DatasetBrief =>
  ({ id, code: `DS-2026-${String(id).padStart(4, '0')}`, name: `数据 ${id}`, kind, version, changed })

// Cites an experiment from before records held their own files: its own raw data (40) is empty, the files are in the two
// datasets it linked then.
const run: ProcessingRun = {
  id: 5, code: 'RUN-2026-0005', project: { id: 2, name: '导波螺栓松动' }, owner: { id: 3, name: '学生乙' }, title: '包络提取',
  experiments: [{
    id: 7, code: 'EX-2026-0007', title: '预紧力 B 组', status: 'submitted', owner: { id: 3, name: '学生乙' },
    dataset_id: 40, version: 'e'.repeat(64), changed: false,
    datasets: [brief(41, 'raw', 'a'.repeat(64)), brief(42, 'raw', 'b'.repeat(64), true)],
  }],
  inputs: [], script_dataset: brief(50, 'script', 'c'.repeat(64)), script_repo: '', script_commit: '', script_path: '',
  method: 'Origin 平滑后取峰值', method_version: '', params: {}, environment: '', output_dataset: brief(51, 'result', 'd'.repeat(64)),
  conclusion: '峰值下降', status: 'submitted', submitted_at: '2026-12-15T10:00:00+08:00',
  created_at: '2026-12-15T09:00:00+08:00', updated_at: '2026-12-15T10:00:00+08:00',
}
// 学生甲's own draft, copied from RUN-2026-0004: both hold the script folder 50.
const copy: ProcessingRun = {
  ...run, owner: { id: 1, name: '学生甲' }, experiments: [], status: 'draft', submitted_at: null,
  script_dataset: brief(50, 'script', null), output_dataset: brief(51, 'result', null),
}
const source = { id: 4, code: 'RUN-2026-0004', title: '原记录', status: 'submitted', roles: ['script'] }
const script = {
  id: 90, dataset_id: 50, name: 'draft-only.py', size: 4, sha256: 'b'.repeat(64), uploaded_by: { id: 1, name: '学生甲' },
  uploaded_at: '2026-12-15T10:00:00+08:00', download_url: '/api/files/90/download/', preview_url: '/api/files/90/preview/', locked: false,
}

// respond(url): the body for a request, or a status to fail it with; undefined falls back to an empty page / list.
async function open(record: ProcessingRun, respond: (url: string) => unknown = () => undefined) {
  const fetchMock = vi.fn(async (url: string) => {
    const answer = url === '/api/runs/5/' ? record : await respond(url) // respond may hold a request back
    if (typeof answer === 'number') return new Response('oops', { status: answer })
    const nobody = { experiments: [], runs: [], reports: [] } // a folder no other record holds
    const body = answer ?? (url.includes('/files/') ? [] : url.includes('/references/') ? nobody : { count: 0, next: null, previous: null, results: [] })
    return new Response(JSON.stringify(body), { status: 200 })
  })
  vi.stubGlobal('fetch', fetchMock)
  const pinia = createPinia()
  const stub = { template: '<div />' }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      ...['runs', 'run-new', 'experiment-edit', 'dataset-detail'].map((name) => ({ path: `/${name}/:id?`, name, component: stub })),
      { path: '/r/:id', name: 'run-edit', component: RunEditView },
    ],
  })
  await router.push('/r/5')
  await router.isReady()
  useAuthStore(pinia).user = { id: 1, name: '学生甲', role: 'student' } as Me
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] } })
  await flushPromises()
  // what a click on a button asks before it acts (the confirm is cancelled, so nothing is deleted)
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValue('cancel')
  const asks = async (text: string) => {
    await wrapper.findAll('button').find((b) => b.text() === text)!.trigger('click')
    await flushPromises()
    return confirm.mock.lastCall![0]
  }
  return { wrapper, fetchMock, asks, router, confirm, auth: useAuthStore(pinia) }
}

it('checks the retained sharing audience before a draft save loses a project change', async () => {
  const { wrapper, fetchMock, asks, auth } = await open(copy)
  try {
    wrapper.findAllComponents({ name: 'ElSelect' }).find(s => s.props('modelValue') === 2)!.vm.$emit('update:modelValue', 9)
    auth.user!.modules = ['research']
    await flushPromises()
    fetchMock.mockClear()
    expect(await asks('保存草稿')).toContain('导波螺栓松动')
    expect(fetchMock).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})

it('links every version a submitted run pinned of an older experiment, not only its empty raw data', async () => {
  const { wrapper, fetchMock } = await open(run)
  expect(wrapper.findAll('.cited a.mono').map((a) => [a.attributes('href'), a.text()])).toEqual([
    [`/dataset-detail/40?version=${'e'.repeat(64)}`, `@ ${'e'.repeat(12)}`],
    [`/dataset-detail/41?version=${'a'.repeat(64)}`, `DS-2026-0041 @ ${'a'.repeat(12)}`],
    [`/dataset-detail/42?version=${'b'.repeat(64)}`, `DS-2026-0042 @ ${'b'.repeat(12)}`],
  ])
  expect(wrapper.find('.cited').text()).toContain('提交后有新增') // 42 gained a file since the run was submitted
  // a reader writes nothing here: who else holds the script folder is not asked
  expect(fetchMock.mock.calls.some(([url]) => url.includes('/references/'))).toBe(false)
  expect(wrapper.find('.shared').exists()).toBe(false)
  wrapper.unmount()
})

it('names the run sharing its script folder, on the page and before deleting a script or the run', async () => {
  const self = { id: 5, code: copy.code, title: copy.title, status: 'draft', roles: ['script'] }
  const { wrapper, asks, router } = await open(copy, (url) =>
    url === '/api/datasets/50/references/' ? { experiments: [], runs: [self, source], reports: [] }
      : url.startsWith('/api/datasets/50/files/') ? [script]
        : url === '/api/runs/4/' ? { ...copy, id: 4, code: source.code, title: source.title } : undefined)
  const shared = wrapper.get('.shared')
  expect(shared.text()).toBe('脚本文件与RUN-2026-0004 原记录共用') // spaced on screen by the row's gap
  expect(shared.get('a').attributes('href')).toBe('/r/4')
  // the file goes from the other run too; the run's deletion leaves the shared folder (the server keeps it)
  expect(await asks('删除')).toBe('删除文件“draft-only.py”？RUN-2026-0004 里也不再有它，删除后无法恢复。')
  expect(await asks('删除记录')).toBe('确定删除这条记录？它的结果文件会一起删除，无法恢复；脚本文件与 RUN-2026-0004 共用，会保留。')
  // following the link keeps the page and the folder: the other run now names this one, not itself
  await router.push('/r/4')
  await flushPromises()
  expect(wrapper.get('.shared').text()).toBe('脚本文件与RUN-2026-0005 包络提取共用')
  wrapper.unmount()
})

it('asks again who shares the scripts before promising to keep them or deleting one', async () => {
  let others = [source]
  const { wrapper, asks } = await open(copy, (url) =>
    url === '/api/datasets/50/references/' ? { experiments: [], runs: others, reports: [] }
      : url.startsWith('/api/datasets/50/files/') ? [script] : undefined)
  expect(wrapper.find('.shared').exists()).toBe(true)
  others = [] // the other run was deleted in another tab: the server now deletes the scripts with this run
  expect(await asks('删除记录')).toBe('确定删除这条记录？它的脚本和结果文件会一起删除，无法恢复。')
  expect(wrapper.find('.shared').exists()).toBe(false)
  others = [source] // a copy was saved in another tab: a script deleted here goes from it too
  expect(await asks('删除')).toBe('删除文件“draft-only.py”？RUN-2026-0004 里也不再有它，删除后无法恢复。')
  wrapper.unmount()
})

it.each(['leaves for another page', 'begins an upload'])('drops the delete question when the owner %s before it could be asked', async (meanwhile) => {
  const refs = { experiments: [], runs: [source], reports: [] }
  let answer: ((body: unknown) => void) | null = null
  let held = false
  const { wrapper, router, confirm } = await open(copy, (url) =>
    url !== '/api/datasets/50/references/' ? undefined
      : held ? new Promise((resolve) => { answer = resolve }) : refs)
  held = true // the lookup before the question is still out ...
  await wrapper.findAll('button').find((b) => b.text() === '删除记录')!.trigger('click')
  await flushPromises()
  if (meanwhile === 'leaves for another page') await router.push('/runs')
  else {
    vi.spyOn(datasetsApi, 'uploadFile').mockReturnValue(new Promise(() => {})) // ... and a script starts going up
    const input = wrapper.find('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: [new File(['x'], 'late.py')] })
    await input.trigger('change')
    await flushPromises()
  }
  answer!(refs)
  await flushPromises()
  expect(confirm).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('treats a result folder another record holds the same way (runs from before records held their own files)', async () => {
  const older = { id: 9, code: 'RUN-2026-0009', title: '旧记录', status: 'submitted', roles: ['output'] }
  const report = { id: 3, week_start: '2026-11-16', status: 'reviewed', owner: { id: 1, name: '学生甲' } }
  const result = { ...script, id: 91, dataset_id: 51, name: 'result.csv' }
  const { asks } = await open(copy, (url) =>
    url === '/api/datasets/51/references/' ? { experiments: [], runs: [older], reports: [report] }
      : url === '/api/datasets/50/references/' ? { experiments: [], runs: [source], reports: [] }
        : url.startsWith('/api/datasets/51/files/') ? [result] : undefined)
  expect(await asks('删除')).toBe('删除文件“result.csv”？RUN-2026-0009、周报 里也不再有它，删除后无法恢复。')
  // both folders are held elsewhere: the server deletes neither, and the question says so
  expect(await asks('删除记录')).toBe('确定删除这条记录？脚本文件与 RUN-2026-0004 共用，结果文件与 RUN-2026-0009、周报 共用，会保留。')
})

it('holds the submit while a script deletion finds out who else holds the folder', async () => {
  let answer: ((body: unknown) => void) | null = null
  let held = false
  const { wrapper, confirm } = await open(copy, (url) =>
    url === '/api/datasets/50/references/' && held ? new Promise((resolve) => { answer = resolve })
      : url.startsWith('/api/datasets/50/files/') ? [script] : undefined)
  const button = (text: string) => wrapper.findAll('button').find((b) => b.text() === text)!
  held = true
  await button('删除').trigger('click')
  await flushPromises()
  expect(button('提交').attributes('disabled')).toBe('') // as during an upload: a submit now would pin the file asked about
  await button('删除').trigger('click') // and one question at a time
  answer!({ experiments: [], runs: [], reports: [] })
  await flushPromises()
  expect(confirm).toHaveBeenCalledOnce()
  expect(button('提交').attributes('disabled')).toBeUndefined()
  wrapper.unmount()
})

it('takes no save or submit while the delete question is being prepared', async () => {
  let answer: ((body: unknown) => void) | null = null
  let held = false
  const nobody = { experiments: [], runs: [], reports: [] }
  const { wrapper, fetchMock, confirm } = await open(copy, (url) =>
    url === '/api/datasets/50/references/' && held ? new Promise((resolve) => { answer = resolve }) : undefined)
  const button = (text: string) => wrapper.findAll('button').find((b) => b.text() === text)!
  held = true
  await button('删除记录').trigger('click')
  await flushPromises()
  expect([button('提交').attributes('disabled'), button('保存草稿').attributes('disabled')]).toEqual(['', ''])
  await button('提交').trigger('click') // submitted now, the question would be about a locked record
  answer!(nobody)
  await flushPromises()
  expect(fetchMock.mock.calls.some(([url]) => url.includes('/submit/'))).toBe(false)
  expect(confirm).toHaveBeenCalledOnce()
  expect(button('提交').attributes('disabled')).toBeUndefined()
  wrapper.unmount()
})

it('says the plain thing for a run holding its scripts alone, and promises nothing when that is not known', async () => {
  const alone = await open(copy, (url) =>
    url === '/api/datasets/50/references/' ? { experiments: [], runs: [{ ...source, id: 5 }], reports: [] }
      : url.startsWith('/api/datasets/50/files/') ? [script] : undefined)
  expect(alone.wrapper.find('.shared').exists()).toBe(false)
  expect(await alone.asks('删除')).toBe('删除文件“draft-only.py”？删除后无法恢复。')
  expect(await alone.asks('删除记录')).toBe('确定删除这条记录？它的脚本和结果文件会一起删除，无法恢复。')
  alone.wrapper.unmount()
  const unknown = await open(copy, (url) =>
    url === '/api/datasets/50/references/' ? 500 : url.startsWith('/api/datasets/50/files/') ? [script] : undefined)
  expect(await unknown.asks('删除')).toBe('删除文件“draft-only.py”？如果有别的记录共用这个文件夹，那里也不再有它，删除后无法恢复。')
  expect(await unknown.asks('删除记录')).toBe('确定删除这条记录？只属于它的脚本和结果文件会一起删除，无法恢复。')
  unknown.wrapper.unmount()
})
