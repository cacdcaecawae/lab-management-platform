import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { ApiError } from '@/api/client'
import type { Me, ProjectLog } from '@/api/types'
import { projectsApi } from '@/modules/projects/api'
import { useAuthStore } from '@/stores/auth'
import ProjectDetailView from './ProjectDetailView.vue'

const author = { id: 1, name: '学生甲' }
const log = (id: number): ProjectLog => ({ id, author, date: '2026-12-20', content: '进展' + id, created_at: '2026-12-20T03:00:00Z' })
const page = (id: number, next: string | null = null) => ({ results: [log(id)], next, previous: null, count: 2 })
const failure = new ApiError(503, { code: 'unavailable', message: '请重试' })

afterEach(() => {
  vi.restoreAllMocks()
  ElMessage.closeAll()
})

async function open() {
  vi.spyOn(projectsApi, 'get').mockResolvedValue({
    id: 3, name: '校准', leader: author, members: [], status: 'active', description: '', stage: '',
    latest_log: null, created_at: '', updated_at: '',
  })
  vi.spyOn(projectsApi, 'files').mockResolvedValue([])
  const logs = vi.spyOn(projectsApi, 'logs').mockResolvedValue(page(2, 'next'))
  const pinia = createPinia()
  useAuthStore(pinia).user = { ...author, modules: ['projects'] } as Me
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects/:id', name: 'project-detail', component: ProjectDetailView },
  ] })
  await router.push('/projects/3')
  const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router], stubs: { ProjectFormDialog: true } } })
  await flushPromises()
  const click = async (text: string) => {
    await wrapper.findAll('button').find(b => b.text() === text)!.trigger('click')
    await flushPromises()
  }
  return { wrapper, click, logs }
}

it('locks the submitted draft until the response and keeps it editable on failure', async () => {
  const { wrapper } = await open()
  let reject!: (e: Error) => void
  const post = vi.spyOn(projectsApi, 'addLog').mockReturnValue(new Promise((_, fail) => { reject = fail }))
  try {
    const field = wrapper.get<HTMLTextAreaElement>('.log-form textarea')
    await field.setValue('未提交的记录')
    await wrapper.get('.log-form').trigger('submit')
    await wrapper.get('.log-form').trigger('submit')
    expect(post).toHaveBeenCalledTimes(1)
    expect(field.element.disabled).toBe(true)
    reject(failure)
    await flushPromises()
    expect(field.element.disabled).toBe(false)
    expect(field.element.value).toBe('未提交的记录')
  } finally { wrapper.unmount() }
})

it('leaves the date set by another editor intact when only the text changed', async () => {
  const { wrapper, click } = await open()
  const patch = vi.spyOn(projectsApi, 'updateLog').mockResolvedValue({ ...log(2), content: '补测', date: '2026-12-25' })
  try {
    await wrapper.get('[aria-label="编辑进展"]').trigger('click')
    await flushPromises()
    await wrapper.get('.el-dialog textarea').setValue('补测')
    await click('保存')
    expect(patch).toHaveBeenCalledWith(2, { content: '补测' })
  } finally { wrapper.unmount() }
})

it('retries the failed page and appends its results once', async () => {
  const { wrapper, logs, click } = await open()
  try {
    logs.mockRejectedValueOnce(failure).mockResolvedValueOnce(page(1))
    await click('加载更多')
    await click('加载更多')
    expect(logs.mock.calls.map(([, q]) => q?.page)).toEqual([1, 2, 2])
    expect(wrapper.findAll('.el-timeline pre').map(row => row.text())).toEqual(['进展2', '进展1'])
  } finally { wrapper.unmount() }
})

it('keeps the pages already shown when a record is deleted', async () => {
  const { wrapper, logs, click } = await open()
  try {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
    vi.spyOn(projectsApi, 'removeLog').mockResolvedValue(undefined)
    logs.mockResolvedValueOnce(page(1, 'next')).mockResolvedValueOnce(page(0))
    await click('加载更多')
    await click('删除')
    expect(logs.mock.calls.map(([, q]) => q?.page)).toEqual([1, 2, 2])
    expect(wrapper.findAll('.el-timeline pre').map(row => row.text())).toEqual(['进展1', '进展0'])
  } finally { wrapper.unmount() }
})

it('fills the gap after deletion even if an older next page returns afterwards', async () => {
  const { wrapper, logs, click } = await open()
  try {
    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
    vi.spyOn(projectsApi, 'removeLog').mockResolvedValue(undefined)
    let finish!: (p: ReturnType<typeof page>) => void
    logs.mockReturnValueOnce(new Promise(resolve => { finish = resolve })).mockResolvedValueOnce(page(1))
    await click('加载更多')
    await click('删除')
    finish(page(1))
    await flushPromises()
    expect(logs.mock.calls.map(([, q]) => q?.page)).toEqual([1, 2, 1])
    expect(wrapper.findAll('.el-timeline pre').map(row => row.text())).toEqual(['进展1'])
  } finally { wrapper.unmount() }
})
