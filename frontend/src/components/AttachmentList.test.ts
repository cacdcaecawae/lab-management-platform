import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessage, ElSelect } from 'element-plus'
import { ApiError } from '@/api/client'
import AttachmentList from './AttachmentList.vue'

vi.mock('@/composables/useUnsavedGuard', () => ({ useUnsavedGuard: vi.fn() }))
afterEach(() => vi.restoreAllMocks())

function batch() {
  let finish!: () => void
  const first = new Promise<void>((resolve) => { finish = resolve })
  const upload = vi.fn().mockReturnValueOnce(first).mockResolvedValue(undefined)
  const wrapper = mount(AttachmentList, {
    global: { plugins: [ElementPlus] },
    props: { attachments: [], upload, defaultKind: 'invoice', remove: vi.fn(), canDelete: () => false },
  })
  const input = wrapper.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { value: [new File([], 'a.pdf'), new File([], 'b.pdf')] })
  return { wrapper, upload, input, finish }
}

it('uses the uploader and kind at selection time even if the parent replaces them mid-batch', async () => {
  const { wrapper, input, upload, finish } = batch()
  await input.trigger('change')
  expect(wrapper.text()).toContain('正在上传 1 / 2')
  expect(wrapper.getComponent(ElSelect).props('disabled')).toBe(true)
  const replacement = vi.fn()
  await wrapper.setProps({ upload: replacement })
  wrapper.getComponent(ElSelect).vm.$emit('update:modelValue', 'other')
  finish()
  await flushPromises()
  expect(upload.mock.calls.map(([file, kind]) => [file.name, kind])).toEqual([['a.pdf', 'invoice'], ['b.pdf', 'invoice']])
  expect(replacement).not.toHaveBeenCalled()
  expect(wrapper.emitted('changed')).toHaveLength(1)
  expect(wrapper.getComponent(ElSelect).props('disabled')).toBe(false)
  wrapper.unmount()
})

it('does not start another file or refresh the next view after leaving', async () => {
  const { wrapper, input, upload, finish } = batch()
  await input.trigger('change')
  wrapper.unmount()
  finish()
  await flushPromises()
  expect(upload).toHaveBeenCalledTimes(1)
  expect(wrapper.emitted('changed')).toBeUndefined()
})

it('reports a rejected file, continues the batch and releases the controls', async () => {
  const { wrapper, input, upload } = batch()
  const message = vi.spyOn(ElMessage, 'error')
  upload.mockReset().mockRejectedValueOnce(new ApiError(400, {
    code: 'invalid', message: '附件无效', errors: { file: ['文件类型不支持'] },
  })).mockResolvedValue(undefined)
  await input.trigger('change')
  await flushPromises()
  expect(message).toHaveBeenCalledWith('a.pdf：文件类型不支持')
  expect(upload).toHaveBeenCalledTimes(2)
  expect(wrapper.emitted('changed')).toHaveLength(1)
  expect((input.element as HTMLInputElement).disabled).toBe(false)
  wrapper.unmount()
})

it('starts no upload or deletion while the page holds it for a submit', async () => {
  const upload = vi.fn()
  const photo = { id: 1, name: '现场.jpg', size: 3, uploaded_by: { id: 1, name: '学生甲' }, url: '/api/experiment-photos/1/file/', created_at: '2026-12-15T10:00:00+08:00' }
  const wrapper = mount(AttachmentList, {
    global: { plugins: [ElementPlus] },
    props: { attachments: [photo], upload, remove: vi.fn(), canDelete: () => true, withKinds: false, hold: true },
  })
  const disabled = (text: string) => wrapper.findAll('button').find((b) => b.text() === text)!.attributes('disabled')
  expect([disabled('上传附件'), disabled('删除')]).toEqual(['', ''])
  // a picker opened before the submit began returns its files now: they are not sent to a record being submitted
  const input = wrapper.get('input[type=file]').element as HTMLInputElement
  Object.defineProperty(input, 'files', { value: [new File([], 'late.jpg')] })
  input.dispatchEvent(new Event('change'))
  await flushPromises()
  expect(upload).not.toHaveBeenCalled()
  await wrapper.setProps({ hold: false })
  expect([disabled('上传附件'), disabled('删除')]).toEqual([undefined, undefined])
  wrapper.unmount()
})
