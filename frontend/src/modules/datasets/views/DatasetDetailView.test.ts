import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import type { Dataset, Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import FormDialog from '@/components/FormDialog.vue'
import { datasetsApi } from '../api'
import DatasetDetailView from './DatasetDetailView.vue'

afterEach(() => vi.restoreAllMocks())

async function show(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/datasets/:id', component: DatasetDetailView }],
  })
  await router.push(path)
  const owner = { id: 1, name: '学生甲' }
  const date = '2026-12-21T08:00:00+08:00'
  const dataset: Dataset = {
    id: 1, code: 'D1', name: '数据', owner, project: null, kind: 'raw', description: '', file_count: 1,
    total_size: 1, version: 'current', created_at: date, updated_at: date,
  }
  vi.spyOn(datasetsApi, 'get').mockResolvedValue(dataset)
  vi.spyOn(datasetsApi, 'references').mockResolvedValue({ experiments: [], runs: [], reports: [] })
  const files = vi.spyOn(datasetsApi, 'files').mockImplementation(async (_, version) => version === 'empty' ? [] : [{
    id: 1, dataset_id: 1, name: 'later.csv', size: 1, sha256: 'a'.repeat(64),
    uploaded_by: owner, uploaded_at: date, download_url: '/api/files/1/download/',
  }])
  const pinia = createPinia()
  useAuthStore(pinia).user = owner as Me
  const page = mount(DatasetDetailView, { global: { plugins: [pinia, router, ElementPlus] } })
  await flushPromises()
  return { page, router, files, dataset }
}

it('only submits changed fields and uses the saved description when reopening', async () => {
  const { page, dataset } = await show('/datasets/1')
  const update = vi.spyOn(datasetsApi, 'update').mockResolvedValue({ ...dataset, name: '新名称', description: '另一窗口的说明' })
  const form = page.getComponent(FormDialog)
  await page.get('[aria-label="编辑数据集"]').trigger('click')
  await flushPromises()
  await form.get('input').setValue('新名称')
  form.vm.$emit('submit')
  await flushPromises()
  expect(update).toHaveBeenCalledWith(1, { name: '新名称' })
  expect(page.get('pre').text()).toBe('另一窗口的说明')
  await page.get('[aria-label="编辑数据集"]').trigger('click')
  await flushPromises()
  await form.get('textarea').setValue('')
  form.vm.$emit('submit')
  await flushPromises()
  expect(update).toHaveBeenLastCalledWith(1, { description: '' })
  page.unmount()
})

it('offers the ZIP for the selected version only if that version has files', async () => {
  const { page, router, files } = await show('/datasets/1?version=empty')
  expect(page.text()).toContain('提交后新增')
  expect(page.find('a[href*="download-zip"]').exists()).toBe(false)
  expect(files).toHaveBeenCalledTimes(2)
  await router.push('/datasets/1?version=with-file')
  await flushPromises()
  expect(page.get('a[href*="download-zip"]').attributes('href')).toBe('/api/datasets/1/download-zip/?version=with-file')
  await router.push('/datasets/1')
  await flushPromises()
  expect(page.get('a[href*="download-zip"]').attributes('href')).toBe('/api/datasets/1/download-zip/')
  page.unmount()
})
