import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElFormItem, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import FormDialog from '@/components/FormDialog.vue'
import { membersApi } from '@/modules/members/api'
import { fundsApi } from '../api'
import FundsView from './FundsView.vue'

afterEach(() => vi.restoreAllMocks())

it('preserves a former owner when editing notes and sends null when cleared', async () => {
  const fund = {
    id: 7, code: 'F1', name: '来源', owner: { id: 2, name: '已离组' }, active: true, notes: '', created_at: '', updated_at: '',
  }
  vi.spyOn(membersApi, 'options').mockResolvedValue({ count: 0, results: [], next: null, previous: null })
  vi.spyOn(fundsApi, 'list').mockResolvedValue({ count: 1, results: [fund], next: null, previous: null })
  const update = vi.spyOn(fundsApi, 'update').mockResolvedValue(fund)
  const page = mount(FundsView, { global: { plugins: [createPinia(), ElementPlus] } })
  await flushPromises()
  const form = page.getComponent(FormDialog)
  const edit = async () => {
    await page.findAll('button').find(b => b.text() === '编辑')!.trigger('click')
    await flushPromises()
  }
  await edit()
  await form.get('textarea').setValue('验收')
  form.vm.$emit('submit')
  await flushPromises()
  expect(update).toHaveBeenCalledWith(7, { notes: '验收' })
  await edit()
  const owner = form.findAllComponents(ElFormItem).find(f => f.props('label') === '负责人')!
  owner.getComponent(ElSelect).vm.$emit('update:modelValue', undefined)
  form.vm.$emit('submit')
  await flushPromises()
  expect(update).toHaveBeenLastCalledWith(7, { owner_id: null })
  page.unmount()
})
