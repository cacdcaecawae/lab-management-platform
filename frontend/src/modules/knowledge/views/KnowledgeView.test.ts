import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { reactive } from 'vue'
import { beforeEach, expect, it, vi } from 'vitest'
import type { DocDetail, DocVersion } from '@/api/types'
import KnowledgeView from './KnowledgeView.vue'

const { get, update, addVersion, remove } = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn(), addVersion: vi.fn(), remove: vi.fn() }))
const list = () => Promise.resolve({ results: [], count: 0, next: null, previous: null })
vi.mock('../api', () => ({ docsApi: { get, update, addVersion, remove, list: () => list() } }))
vi.mock('@/modules/equipment/api', () => ({ equipmentApi: { list: () => list() } }))
const modules = reactive({ equipment: true })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ showModule: (name: string) => name !== 'equipment' || modules.equipment, user: { id: 1 }, isManager: true }) }))
const route = reactive({ query: {} as { doc?: string } })
vi.mock('vue-router', () => ({
  onBeforeRouteLeave: vi.fn(), onBeforeRouteUpdate: vi.fn(),
  useRoute: () => route,
  useRouter: () => ({ replace: async ({ query }: { query: typeof route.query }) => { route.query = query } }),
}))

beforeEach(() => {
  route.query = {}
  modules.equipment = true
  vi.resetAllMocks()
})

function mountKnowledge() {
  return mount(KnowledgeView, { attachTo: document.body, global: { plugins: [ElementPlus], stubs: { HistoryDrawer: true } } })
}
function title() {
  return document.body.querySelector('.el-dialog__title')?.textContent
}
function press(text: string) {
  const button = [...document.body.querySelectorAll('.el-dialog button')].find(b => b.textContent?.trim() === text)
  expect(button, text).toBeTruthy()
  ;(button as HTMLButtonElement).click()
}
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: Error) => void
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

function doc(id: number): DocDetail {
  return { id, title: `文档 ${id}`, equipment: null, category: 'manual', tags: [], description: '',
    author: { id: 1, name: '学生甲' }, created_at: '', updated_at: '', versions: [], latest: null }
}

it('opens the newest URL-selected document and closes it when the parameter is removed', async () => {
  const pending: Record<number, (doc: DocDetail) => void> = {}
  get.mockImplementation((id: number) => new Promise(resolve => { pending[id] = resolve }))
  const wrapper = mountKnowledge()
  try {
    route.query.doc = '1'
    await flushPromises()
    route.query.doc = '2'
    await flushPromises()
    pending[2](doc(2))
    await flushPromises()
    pending[1](doc(1))
    await flushPromises()
    expect(document.body.querySelector('.el-dialog__title')?.textContent).toBe('文档 2')
    route.query.doc = '3'
    await flushPromises()
    delete route.query.doc
    await flushPromises()
    pending[3](doc(3))
    await flushPromises()
    expect(wrapper.findComponent({ name: 'ElDialog' }).props('modelValue')).toBe(false)
    expect(document.body.querySelector('.el-dialog__title')?.textContent).not.toBe('文档 3')
  } finally {
    wrapper.unmount()
  }
})


it('hides the previous doc during and after a failed route-selected lookup', async () => {
  const b = deferred<DocDetail>()
  get.mockImplementation((id: number) => id === 1 ? Promise.resolve(doc(1)) : b.promise)
  route.query.doc = '1'
  const wrapper = mountKnowledge()
  try {
    await flushPromises()
    expect(title()).toBe('文档 1')
    route.query.doc = '2'
    await flushPromises()
    expect(wrapper.findComponent({ name: 'ElDialog' }).props('modelValue')).toBe(false)
    expect(wrapper.text()).toContain('正在加载文档')
    b.reject(new Error('not found'))
    await flushPromises()
    expect(wrapper.findComponent({ name: 'ElDialog' }).props('modelValue')).toBe(false)
    expect(wrapper.text()).not.toContain('正在加载文档')
    expect(title()).not.toBe('文档 1')
  } finally { wrapper.unmount() }
})

function editDescription(text: string) {
  const field = document.querySelector<HTMLTextAreaElement>('.el-dialog textarea')!
  field.value = text
  field.dispatchEvent(new Event('input', { bubbles: true }))
  return field
}

function uploadFile() {
  const picker = document.querySelector<HTMLInputElement>('.el-dialog input[type=file]')!
  Object.defineProperty(picker, 'files', { value: [new File(['fixture'], 'one.txt')], configurable: true })
  picker.dispatchEvent(new Event('change', { bubbles: true }))
}

function version(number: number): DocVersion {
  return { id: number, number, name: `file-${number}.txt`, size: 7, sha256: 'abc', note: '', url: '', created_at: '', uploaded_by: doc(1).author }
}

it.each(['save', 'upload'])('never applies a delayed %s to the newly selected doc', async action => {
  const saving = deferred<DocDetail>()
  const upload = deferred<DocVersion>()
  get.mockImplementation((id: number) => Promise.resolve(doc(id)))
  update.mockReturnValue(saving.promise)
  addVersion.mockReturnValue(upload.promise)
  route.query.doc = '1'
  const wrapper = mountKnowledge()
  try {
    await flushPromises()
    editDescription('原文档')
    await flushPromises()
    if (action === 'save') {
      press('保存')
      expect(update.mock.calls[0]?.[0]).toBe(1)
      uploadFile()
      expect(addVersion).not.toHaveBeenCalled()
    } else {
      uploadFile()
      expect(addVersion.mock.calls[0]?.[0]).toBe(1)
      press('保存')
      expect(update).not.toHaveBeenCalled()
    }
    route.query.doc = '2'
    await flushPromises()
    expect(title()).toBe('文档 2')
    saving.resolve({ ...doc(1), title: '旧响应' })
    upload.resolve(version(1))
    await flushPromises()
    expect(title()).toBe('文档 2')
    expect(document.body.textContent).not.toContain('file-1.txt')
    expect(get.mock.calls.map(([id]) => id)).toEqual([1, 2])
  } finally { wrapper.unmount() }
})

it('keeps the unsaved text while uploading and retrieves intervening versions without resetting the form', async () => {
  get.mockResolvedValueOnce(doc(1)).mockResolvedValueOnce({
    ...doc(1), latest: version(3), versions: [version(3), version(2), version(1)],
  })
  addVersion.mockResolvedValueOnce(version(1)).mockResolvedValueOnce(version(3))
  route.query.doc = '1'
  const wrapper = mountKnowledge()
  try {
    await flushPromises()
    const field = editDescription('准备修改的说明')
    uploadFile()
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(1)
    expect(field.value).toBe('准备修改的说明')
    expect(document.body.textContent).toContain('file-1.txt')
    uploadFile()
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(2)
    expect(field.value).toBe('准备修改的说明')
    for (const n of [1, 2, 3]) expect(document.body.textContent).toContain(`file-${n}.txt`)
    expect(update).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})

it('preserves the device when equipment closes after an unsaved clear', async () => {
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel').mockResolvedValueOnce('confirm' as never)
  const original = { ...doc(1), equipment: { id: 7, code: 'E', name: '仪器', status: 'available' } }
  get.mockResolvedValue(original)
  update.mockResolvedValue({ ...original, description: '补充说明' })
  route.query.doc = '1'
  const wrapper = mountKnowledge()
  try {
    await flushPromises()
    const devices = wrapper.findAllComponents({ name: 'ElSelect' }).find(s => s.props('modelValue') === 7)
    devices!.vm.$emit('update:modelValue', null)
    editDescription('补充说明')
    modules.equipment = false
    await flushPromises()
    press('保存')
    await flushPromises()
    expect(confirm.mock.calls[0][0]).toContain('设备功能已关闭')
    expect(update).not.toHaveBeenCalled()
    press('保存')
    await flushPromises()
    expect(update).toHaveBeenCalledWith(1, { description: '补充说明' })
    await flushPromises()
    modules.equipment = true
    await flushPromises()
    expect(wrapper.findAllComponents({ name: 'ElSelect' }).some(s => s.props('modelValue') === 7)).toBe(true)
  } finally { confirm.mockRestore(); wrapper.unmount() }
})

it('patches only the edited field and keeps later typing when the response arrives', async () => {
  const saving = deferred<DocDetail>()
  get.mockResolvedValue(doc(1))
  update.mockReturnValue(saving.promise)
  route.query.doc = '1'
  const wrapper = mountKnowledge()
  try {
    await flushPromises()
    editDescription('第一稿')
    await flushPromises()
    press('保存')
    expect(update).toHaveBeenCalledWith(1, { description: '第一稿' })
    await flushPromises()
    const field = editDescription('第二稿')
    expect(field.disabled).toBe(false)
    saving.resolve({ ...doc(1), title: '管理员的新标题', description: '第一稿' })
    await flushPromises()
    expect(field.value).toBe('第二稿')
    expect(title()).toBe('管理员的新标题')
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
      .mockResolvedValueOnce('confirm' as unknown as Awaited<ReturnType<typeof ElMessageBox.confirm>>)
    try {
      press('取消')
      await flushPromises()
      expect(confirm).toHaveBeenCalledOnce()
      expect(field.value).toBe('第二稿')
      expect(route.query.doc).toBe('1')
      press('取消')
      await flushPromises()
      expect(route.query.doc).toBeUndefined()
    } finally { confirm.mockRestore() }
  } finally { wrapper.unmount() }
})

it('keeps the next dialog open when a prior delete completes and clears the URL on manual close', async () => {
  const deleting = deferred<void>()
  get.mockImplementation((id: number) => Promise.resolve(doc(id)))
  remove.mockReturnValue(deleting.promise)
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as unknown as Awaited<ReturnType<typeof ElMessageBox.confirm>>)
  route.query.doc = '1'
  const wrapper = mountKnowledge()
  try {
    await flushPromises()
    press('删除文档')
    await flushPromises()
    expect(remove).toHaveBeenCalledWith(1)
    route.query.doc = '2'
    await flushPromises()
    deleting.resolve()
    await flushPromises()
    expect(title()).toBe('文档 2')
    press('取消')
    await flushPromises()
    expect(route.query.doc).toBeUndefined()
    route.query.doc = '2'
    await flushPromises()
    expect(title()).toBe('文档 2')
  } finally { confirm.mockRestore(); wrapper.unmount() }
})
