import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { DataFile } from '@/api/types'
import DataFilesPanel, { type DataFilesApi } from './DataFilesPanel.vue'

const file = (id: number, name: string, locked = false): DataFile => ({
  id, dataset_id: 5, name, size: 10, sha256: 'a'.repeat(64), uploaded_by: { id: 1, name: '学生甲' },
  uploaded_at: '2026-11-25T10:00:00+08:00', download_url: `/api/files/${id}/download/`, preview_url: `/api/files/${id}/preview/`,
  locked,
})

function fakeApi(listed: DataFile[], pinned: DataFile[] = listed) {
  return {
    files: vi.fn(async (_id: number, version?: string) => (version ? pinned : listed)),
    upload: vi.fn(async () => []),
    remove: vi.fn(async () => undefined),
    zipUrl: (id: number, version?: string) => `/api/datasets/${id}/download-zip/${version ? `?version=${version}` : ''}`,
  } satisfies DataFilesApi
}

async function render(props: Record<string, unknown>) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: { template: '<div />' } }] })
  await router.push('/')
  const wrapper = mount(DataFilesPanel, { props: props as never, global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  return wrapper
}

const buttons = (w: Awaited<ReturnType<typeof render>>, text: string) => w.findAll('button').filter((b) => b.text() === text)

describe('DataFilesPanel', () => {
  it('lets the owner delete only what no submitted record pins, and marks files added after the pin', async () => {
    const api = fakeApi([file(1, '01.csv', true), file(2, '02.csv')], [file(1, '01.csv', true)])
    const w = await render({ datasetId: 5, api, editable: true, version: 'f'.repeat(64) })
    expect(api.files).toHaveBeenCalledWith(5, 'f'.repeat(64))
    expect(w.text()).toContain('2 个文件')
    expect(buttons(w, '删除')).toHaveLength(1) // 02.csv only: 01.csv is pinned
    const rows = w.findAll('.el-table__body tr').map((r) => r.text())
    expect(rows.find((r) => r.includes('02.csv'))).toContain('提交后新增')
    expect(rows.find((r) => r.includes('01.csv'))).not.toContain('提交后新增')
    // the record's ZIP is the version it pinned; 02.csv came later, so everything is a second download
    expect(w.find(`a[href="/api/datasets/5/download-zip/?version=${'f'.repeat(64)}"]`).attributes('aria-label')).toBe('打包下载提交时的版本 ZIP')
    expect(w.find('a[href="/api/datasets/5/download-zip/"]').text()).toBe('全部文件 ZIP')
  })

  it('offers only the pinned ZIP while nothing was added since, and the plain ZIP for a draft', async () => {
    const pinned = await render({ datasetId: 5, api: fakeApi([file(1, '01.csv', true)]), editable: false, version: 'f'.repeat(64) })
    expect(pinned.findAll('a[href*="download-zip"]').map((a) => a.attributes('href'))).toEqual([`/api/datasets/5/download-zip/?version=${'f'.repeat(64)}`])
    const draft = await render({ datasetId: 5, api: fakeApi([file(1, '01.csv')]), editable: true })
    expect(draft.findAll('a[href*="download-zip"]').map((a) => a.attributes('href'))).toEqual(['/api/datasets/5/download-zip/'])
  })

  it('keeps an earlier failure until the same file goes up or the owner dismisses it', async () => {
    const api = fakeApi([])
    const offline = () => Promise.reject(new Error('offline'))
    api.upload.mockImplementationOnce(offline).mockImplementationOnce(async () => []).mockImplementationOnce(offline)
    const w = await render({ datasetId: 5, api, editable: true })
    const pick = async (name: string) => {
      const input = w.find('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File(['x'], name)], configurable: true })
      await input.trigger('change')
      await flushPromises()
    }
    await pick('a.csv') // fails
    await pick('b.csv') // goes up: a.csv is still missing, and the page must still ask before a submit
    expect(w.vm.failed).toBe(1)
    expect(w.text()).toContain('a.csv 上传失败')
    await pick('c.csv') // fails too
    expect(w.vm.failed).toBe(2)
    await pick('a.csv') // the retry goes up
    expect(w.vm.failed).toBe(1)
    expect(w.text()).not.toContain('a.csv 上传失败')
    await w.find('.el-alert__close-btn').trigger('click') // c.csv: dismissed by the owner
    expect(w.vm.failed).toBe(0)
  })

  it('shows a reader the files without upload or delete', async () => {
    const w = await render({ datasetId: 5, api: fakeApi([file(2, '02.csv')]), editable: false })
    expect(buttons(w, '上传文件')).toHaveLength(0)
    expect(buttons(w, '删除')).toHaveLength(0)
    expect(w.text()).toContain('02.csv')
  })

  it('saves a new record first, then uploads into its files', async () => {
    const api = fakeApi([])
    const prepare = vi.fn(async () => 9)
    const w = await render({ datasetId: null, api, editable: true, prepare })
    const input = w.find('input[type="file"]')
    const picked = new File(['t,amp'], 'wave.csv')
    Object.defineProperty(input.element, 'files', { value: [picked] })
    await input.trigger('change')
    await flushPromises()
    expect(prepare).toHaveBeenCalledOnce()
    expect(api.upload).toHaveBeenCalledWith(9, picked, expect.any(Function), undefined)
  })
})

it('is busy from the pick until the whole batch is up, and counts what failed', async () => {
  const api = fakeApi([])
  let failSecond!: () => void
  api.upload.mockResolvedValueOnce([]).mockImplementationOnce(() => new Promise<never[]>((_, reject) => {
    failSecond = () => reject(new Error('offline'))
  }))
  const w = await render({ datasetId: 5, api, editable: true })
  const input = w.find('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: [new File(['a'], 'a.csv'), new File(['b'], 'b.csv')] })
  await input.trigger('change')
  await flushPromises()
  expect(api.upload).toHaveBeenCalledTimes(2)
  expect(w.vm.busy).toBe(true) // the first file is in and the second still going: the page must not submit yet
  failSecond()
  await flushPromises()
  expect(w.vm.busy).toBe(false)
  expect(w.vm.failed).toBe(1)
})

it('starts no upload while the page holds it for a submit', async () => {
  const api = fakeApi([])
  const w = await render({ datasetId: 5, api, editable: true, hold: true })
  expect(w.findAll('button').find((b) => b.text() === '上传文件')!.attributes('disabled')).toBeDefined()
  const input = w.find('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: [new File(['x'], 'late.csv')] })
  await input.trigger('change')
  await flushPromises()
  expect(api.upload).not.toHaveBeenCalled()
})

it('drops a slower answer for a version no longer on screen', async () => {
  const both = [file(1, '01.csv'), file(2, '02.csv')]
  const api = fakeApi(both)
  let answerA!: (pinned: DataFile[]) => void
  api.files.mockImplementation((_id: number, version?: string) =>
    version === 'a'.repeat(64) ? new Promise<DataFile[]>((resolve) => { answerA = resolve }) : Promise.resolve(both))
  const w = await render({ datasetId: 5, api, editable: false, version: 'a'.repeat(64) })
  await w.setProps({ version: 'b'.repeat(64) }) // version b pinned both files
  await flushPromises()
  answerA([file(1, '01.csv')]) // version a, late: it pinned 01.csv only
  await flushPromises()
  // the rows, not the card's note (which names the tag): no file is marked as added after version b
  expect(w.findAll('.el-table__body tr').filter((row) => row.text().includes('提交后新增'))).toHaveLength(0)
  expect(w.findAll('.el-table__body tr').length).toBeGreaterThan(0)
})

it('starts no more files once the owner leaves during an upload', async () => {
  const api = fakeApi([])
  let finish!: () => void
  api.upload.mockImplementationOnce(() => new Promise<never[]>((resolve) => { finish = () => resolve([]) }))
  const w = await render({ datasetId: 5, api, editable: true })
  const input = w.get('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: [new File(['a'], '1.csv'), new File(['b'], '2.csv')] })
  await input.trigger('change')
  expect(api.upload).toHaveBeenCalledTimes(1)
  w.unmount()
  finish()
  await flushPromises()
  expect(api.upload).toHaveBeenCalledTimes(1)
  expect(api.files).toHaveBeenCalledTimes(1)
})

it('sends every file of a batch although an earlier failure is dismissed meanwhile', async () => {
  const api = fakeApi([])
  let finishFirst!: () => void
  api.upload
    .mockImplementationOnce(() => Promise.reject(new Error('offline'))) // old.csv: stays listed as failed
    .mockImplementationOnce(() => new Promise<never[]>((resolve) => { finishFirst = () => resolve([]) }))
  const w = await render({ datasetId: 5, api, editable: true })
  const pick = async (names: string[]) => {
    const input = w.find('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: names.map((name) => new File(['x'], name)), configurable: true })
    await input.trigger('change')
    await flushPromises()
  }
  await pick(['old.csv'])
  await pick(['1.csv', '2.csv', '3.csv']) // 1.csv is going up
  await w.find('.el-alert__close-btn').trigger('click') // the owner closes old.csv's failure: the list gets shorter
  finishFirst()
  await flushPromises()
  const sent = (api.upload.mock.calls as unknown as [number, File][]).map(([, uploaded]) => uploaded.name)
  expect(sent).toEqual(['old.csv', '1.csv', '2.csv', '3.csv']) // 3.csv used to be skipped, and the page let a submit through
  expect(w.vm.busy).toBe(false)
  expect(w.vm.failed).toBe(0)
})
