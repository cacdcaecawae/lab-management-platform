import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import type { Me } from '@/api/types'
import { skillsApi, type Skill, type SkillRow } from '@/api/agent'
import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import SkillsView from './SkillsView.vue'

const row: SkillRow = { id: 3, name: 'phase-weekly-ppt', description: '写周报 PPT', version: 2, files: 1, updated_at: '2026-12-29T09:00:00+08:00', author: '张老师' }
const skill: Skill = { ...row, text: '# 步骤', files: [{ name: 'make.py', size: 10 }], versions: [
  { number: 2, description: '写周报 PPT', created_at: row.updated_at, author: '张老师' }, { number: 1, description: '旧', created_at: row.updated_at, author: '李管理' }] }

let page: VueWrapper
const text = () => document.body.textContent ?? ''
async function click(label: string, last = false) {
  const found = [...document.querySelectorAll('button')].filter((b) => (b.getAttribute('aria-label') ?? b.textContent?.trim()) === label)
  ;(last ? found.at(-1) : found[0])!.click()
  await flushPromises()
}
async function show(user: Partial<Me>) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/skills', component: SkillsView }, { path: '/security', name: 'security', component: SkillsView }] })
  await router.push('/skills')
  const pinia = createPinia()
  useAuthStore(pinia).user = { username: 'x', name: '甲', email: '', modules: ['agent'], ...user } as Me
  page = mount(SkillsView, { global: { plugins: [router, pinia, ElementPlus] }, attachTo: document.body })
  await flushPromises()
}
beforeEach(() => {
  vi.spyOn(skillsApi, 'list').mockResolvedValue([row])
  vi.spyOn(skillsApi, 'get').mockResolvedValue(skill)
})
afterEach(() => {
  page.unmount()
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

it.each([{ role: 'student' }, { role: 'advisor', is_supervisor: true }] as Partial<Me>[])('lets $role read a skill and copy how to ask for it, not change it', async (reader) => {
  const copy = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText: copy } })
  await show(reader)
  expect(page.text()).toContain('第 2 版 · 张老师')
  await click('复制用法')
  expect(copy).toHaveBeenCalledWith('用课题组的 phase-weekly-ppt，帮我')
  page.get<HTMLButtonElement>('button.open').element.click()
  await flushPromises()
  expect(text()).toContain('步骤')
  expect(text()).toContain('make.py')
  const buttons = [...document.querySelectorAll('button')].map((b) => b.textContent?.trim())
  for (const label of ['发布', '更新', '删除', '恢复']) expect(buttons).not.toContain(label)
  vi.unstubAllGlobals()
})

it('publishes a chosen folder and shows a refused field where it belongs', async () => {
  await show({ role: 'student', is_manager: true })
  await click('发布')
  expect(document.querySelector('textarea')).toBeNull() // a package fills the form; nothing to write before it
  const input = document.querySelector<HTMLInputElement>('input[type=file]')!
  const picked = ['ppt/SKILL.md', 'ppt/make.py'].map((path) => Object.defineProperty(
    new File([path.endsWith('md') ? '---\nname: weekly-ppt\ndescription: 写周报\n---\n第一步' : 'print(1)'], path.split('/')[1]!), 'webkitRelativePath', { value: path }))
  Object.defineProperty(input, 'files', { value: picked })
  input.dispatchEvent(new Event('change'))
  await vi.waitFor(() => expect(text()).toContain('其他文件 1 个'))
  const create = vi.spyOn(skillsApi, 'create').mockRejectedValueOnce(new ApiError(409, { code: 'name_taken', message: '组里已有同名 skill' })).mockResolvedValue(skill)
  await click('发布', true)
  expect(create.mock.lastCall![0]).toMatchObject({ name: 'phase-weekly-ppt', description: '写周报', text: '第一步' })
  expect(create.mock.lastCall![0].file).toBeInstanceOf(Blob)
  await vi.waitFor(() => expect(document.querySelector('.el-form-item__error')?.textContent ?? '').toContain('同名'))
  await click('发布', true)
  expect(document.querySelector('input[type=file]')).toBeNull()
  expect(text()).toContain('使用中') // the published one is shown
})

it('opens the form for writing one by hand', async () => {
  await show({ role: 'student', is_manager: true })
  await click('发布')
  await click('没有现成的，直接写')
  expect(document.querySelectorAll('textarea')).toHaveLength(2)
})

it('changes only the text without sending the files again, brings a version back and deletes', async () => {
  await show({ role: 'student', is_manager: true, is_supervisor: true })
  page.get<HTMLButtonElement>('button.open').element.click()
  await flushPromises()
  await click('更新')
  const update = vi.spyOn(skillsApi, 'update').mockResolvedValue({ ...skill, version: 3 })
  await click('发布', true)
  expect(update).toHaveBeenCalledWith(3, { description: '写周报 PPT', text: '# 步骤', file: undefined }, undefined)
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  const restore = vi.spyOn(skillsApi, 'restore').mockResolvedValue(skill)
  await click('恢复')
  expect(restore).toHaveBeenCalledWith(3, 1, undefined)
  const remove = vi.spyOn(skillsApi, 'remove').mockResolvedValue(undefined)
  await click('删除')
  expect(remove).toHaveBeenCalledWith(3, undefined)
})
