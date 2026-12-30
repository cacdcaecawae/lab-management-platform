import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import ElementPlus, { ElSelect } from 'element-plus'
import { api } from '@/api/client'
import SystemSkills from './SystemSkills.vue'

const groups = [{ id: 4, name: '甲组' }, { id: 7, name: '乙组' }]
let page: VueWrapper
afterEach(() => {
  page.unmount()
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})
const show = async () => {
  page = mount(SystemSkills, { global: { plugins: [createPinia(), ElementPlus] }, attachTo: document.body })
  await flushPromises()
}
const click = async (label: string, last = false) => {
  const found = [...document.querySelectorAll('button')].filter((b) => b.textContent?.trim() === label)
  ;(last ? found.at(-1) : found[0])!.click()
  await flushPromises()
}

it("shows and changes the picked group's skills, never the last answer of another group", async () => {
  let slow!: (rows: unknown) => void
  const row = (name: string) => ({ id: 1, name, description: '', version: 1, files: 0, updated_at: '2026-12-30T09:00:00+08:00', author: '运维' })
  vi.spyOn(api, 'get').mockImplementation((url: string) => {
    if (url === '/api/system/groups/') return Promise.resolve({ results: groups, count: 2, next: null }) as never
    if (url === '/api/system/groups/4/skills/') return new Promise((done) => { slow = done }) as never
    return Promise.resolve([row('phase-b')]) as never
  })
  await show()
  page.getComponent(ElSelect).vm.$emit('update:modelValue', 7)
  await flushPromises()
  slow([row('phase-a')])
  await flushPromises()
  expect(page.text()).toContain('phase-b')
  expect(page.text()).not.toContain('phase-a')

  await click('发布')
  expect(document.querySelector('.el-dialog__title')?.textContent).toBe('发布 skill · 乙组')
  await click('没有现成的，直接写')
  for (const field of document.querySelectorAll<HTMLInputElement>('.el-dialog input:not([type=file]), .el-dialog textarea')) {
    field.value = 'x'
    field.dispatchEvent(new Event('input'))
  }
  await flushPromises()
  const post = vi.spyOn(api, 'post').mockResolvedValue({ ...row('phase-x'), text: '', files: [], versions: [] })
  await click('发布', true)
  expect(post.mock.lastCall![0]).toBe('/api/system/groups/7/skills/')
})

it('says so when the site has no group yet', async () => {
  vi.spyOn(api, 'get').mockResolvedValue({ results: [], count: 0, next: null })
  await show()
  expect(page.text()).toContain('暂无课题组')
})
