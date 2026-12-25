import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElFormItem, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import FormDialog from '@/components/FormDialog.vue'
import { membersApi } from '@/modules/members/api'
import { projectsApi } from '../api'
import ProjectFormDialog from './ProjectFormDialog.vue'

afterEach(() => vi.restoreAllMocks())

it('can update a stage with a former member, and still submits intentional removals', async () => {
  const leader = { id: 1, name: '负责人' }
  const project = {
    id: 7, name: '项目', leader, members: [leader, { id: 2, name: '已离组' }], stage: '', status: 'active' as const,
    description: '', latest_log: null, created_at: '', updated_at: '',
  }
  vi.spyOn(membersApi, 'options').mockResolvedValue({ count: 1, results: [leader], next: null, previous: null })
  const update = vi.spyOn(projectsApi, 'update').mockResolvedValue(project)
  const page = mount(ProjectFormDialog, {
    props: { project, modelValue: false }, global: { plugins: [createPinia(), ElementPlus] },
  })
  await page.setProps({ modelValue: true })
  await flushPromises()
  const form = page.getComponent(FormDialog)
  const field = (name: string) => page.findAllComponents(ElFormItem).find(f => f.props('label') === name)!
  await field('当前阶段').get('input').setValue('验收')
  form.vm.$emit('submit')
  await flushPromises()
  expect(update).toHaveBeenCalledWith(7, { stage: '验收' })
  await page.setProps({ modelValue: false })
  await page.setProps({ modelValue: true })
  await flushPromises()
  field('成员（负责人自动计入）').getComponent(ElSelect).vm.$emit('update:modelValue', [1])
  form.vm.$emit('submit')
  await flushPromises()
  expect(update).toHaveBeenLastCalledWith(7, { member_ids: [1] })
  page.unmount()
})
