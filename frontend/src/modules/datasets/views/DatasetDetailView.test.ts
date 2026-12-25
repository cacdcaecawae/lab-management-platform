import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { datasetsApi } from '../api'
import DatasetDetailView from './DatasetDetailView.vue'

afterEach(() => vi.restoreAllMocks())

it('offers the ZIP for the selected version only if that version has files', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/datasets/:id', component: DatasetDetailView }],
  })
  await router.push('/datasets/1?version=empty')
  const owner = { id: 1, name: '学生甲' }
  const date = '2026-12-21T08:00:00+08:00'
  vi.spyOn(datasetsApi, 'get').mockResolvedValue({
    id: 1, code: 'D1', name: '数据', owner, project: null, kind: 'raw', description: '', file_count: 1,
    total_size: 1, version: 'current', created_at: date, updated_at: date,
  })
  vi.spyOn(datasetsApi, 'references').mockResolvedValue({ experiments: [], runs: [], reports: [] })
  const files = vi.spyOn(datasetsApi, 'files').mockImplementation(async (_, version) => version === 'empty' ? [] : [{
    id: 1, dataset_id: 1, name: 'later.csv', size: 1, sha256: 'a'.repeat(64),
    uploaded_by: owner, uploaded_at: date, download_url: '/api/files/1/download/',
  }])
  const page = mount(DatasetDetailView, { global: { plugins: [createPinia(), router, ElementPlus] } })
  await flushPromises()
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
