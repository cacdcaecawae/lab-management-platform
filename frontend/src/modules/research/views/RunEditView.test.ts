import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import type { DatasetBrief, Me, ProcessingRun } from '@/api/types'
import RunEditView from './RunEditView.vue'

afterEach(() => vi.unstubAllGlobals())

const brief = (id: number, kind: DatasetBrief['kind'], version: string, changed = false): DatasetBrief =>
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

it('links every version a submitted run pinned of an older experiment, not only its empty raw data', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const body = url === '/api/runs/5/' ? run : url.includes('/files/') ? [] : { count: 0, next: null, previous: null, results: [] }
    return new Response(JSON.stringify(body), { status: 200 })
  }))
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
  expect(wrapper.findAll('.cited a.mono').map((a) => [a.attributes('href'), a.text()])).toEqual([
    [`/dataset-detail/40?version=${'e'.repeat(64)}`, `@ ${'e'.repeat(12)}`],
    [`/dataset-detail/41?version=${'a'.repeat(64)}`, `DS-2026-0041 @ ${'a'.repeat(12)}`],
    [`/dataset-detail/42?version=${'b'.repeat(64)}`, `DS-2026-0042 @ ${'b'.repeat(12)}`],
  ])
  expect(wrapper.find('.cited').text()).toContain('提交后有新增') // 42 gained a file since the run was submitted
  wrapper.unmount()
})
