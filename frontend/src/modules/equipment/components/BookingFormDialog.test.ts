import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { bookingsApi } from '../api'
import BookingFormDialog from './BookingFormDialog.vue'

it('lets the member wait for Projects to reopen before posting a booking', async () => {
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 2, modules: ['equipment', 'projects'] } as Me
  const create = vi.spyOn(bookingsApi, 'create').mockResolvedValue({} as never)
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
  const wrapper = mount(BookingFormDialog, {
    props: { modelValue: false, equipment: [], projects: [{ id: 3, name: '采集' }], initial: { equipmentId: 1, start: null, end: null } },
    global: { plugins: [ElementPlus, pinia] },
  })
  try {
    await wrapper.setProps({ modelValue: true })
    await flushPromises()
    wrapper.findAllComponents({ name: 'ElSelect' }).at(-1)!.vm.$emit('update:modelValue', 3)
    auth.user!.modules = ['equipment']
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(confirm).toHaveBeenCalledOnce()
    expect(create).not.toHaveBeenCalled()
    auth.user!.modules = ['equipment', 'projects']
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ equipment_id: 1, project_id: 3 }))
  } finally { vi.restoreAllMocks(); wrapper.unmount() }
})
