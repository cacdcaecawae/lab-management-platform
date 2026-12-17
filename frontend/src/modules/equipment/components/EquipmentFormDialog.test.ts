import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { createPinia } from 'pinia'
import { computed } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import type { Me } from '@/api/types'
import EquipmentFormDialog from './EquipmentFormDialog.vue'
import { moduleClosed } from '@/composables/useUnsavedGuard'
import type { Equipment } from '@/api/types'
import { ApiError } from '@/api/client'

const api = vi.hoisted(() => ({ update: vi.fn(), create: vi.fn() }))
vi.mock('../api', () => ({ equipmentApi: { update: api.update, create: api.create } }))
vi.mock('@/modules/members/api', () => ({ membersApi: { options: () => Promise.resolve({ results: [] }) } }))
vi.mock('@/modules/procurement/api', () => ({ purchasesApi: { list: () => Promise.resolve({ results: [] }) } }))

const global = { plugins: [ElementPlus, createPinia()] }

describe('EquipmentFormDialog', () => {
  // The custodian has left the group: not in the active-member options, still shown on the device.
  const device: Equipment = {
    id: 7, code: 'UT-001', name: '超声探伤仪', status: 'available', model: 'CTS-9009', category: '', location: 'A305',
    custodian: { id: 9, name: '已离组' }, in_use: false, purchase_date: null, calibration_due: '2027-03-01', notes: '',
    purchase: null, created_at: '', updated_at: '',
  }

  async function openEdit() {
    api.update.mockReset().mockResolvedValue(device)
    // Mounted closed, then opened: the dialog fills its form when it becomes visible.
    const wrapper = mount(EquipmentFormDialog, { props: { modelValue: false, equipment: device }, global })
    await wrapper.setProps({ modelValue: true })
    await flushPromises()
    const field = (label: string) =>
      wrapper.findAll('.el-form-item').find((f) => f.find('.el-form-item__label').text() === label)!.find('input, textarea')
    const save = () => wrapper.findAll('button').find((b) => b.text() === '保存')!.trigger('click')
    return { wrapper, field, save }
  }

  it('keeps the arrived purchase preset when dropping the hidden link is cancelled', async () => {
    const pinia = createPinia()
    const auth = useAuthStore(pinia)
    auth.user = { id: 1, modules: ['equipment', 'procurement'] } as Me
    const initial = { name: '仪器', purchase: { id: 4, code: 'PR-4' } }
    const wrapper = mount(EquipmentFormDialog, { props: { modelValue: true, initial }, global: { plugins: [ElementPlus, pinia] } })
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
    try {
      await flushPromises()
      auth.user!.modules = ['equipment']
      await flushPromises()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(confirm.mock.calls[0][0]).toContain('采购申请功能已关闭')
      expect(api.create).not.toHaveBeenCalled()
      auth.user!.modules = ['equipment', 'procurement']
      await flushPromises()
      expect(wrapper.text()).toContain('PR-4')
    } finally { confirm.mockRestore(); wrapper.unmount() }
  })

  it('offers to stay with a dirty device after closure and blocks saving', async () => {
    const pinia = createPinia()
    const auth = useAuthStore(pinia)
    auth.user = { id: 1, modules: ['equipment'] } as Me
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/device', component: EquipmentFormDialog, props: { modelValue: true, equipment: device } },
      { path: '/', component: { template: '<div />' } },
    ] })
    await router.push('/device')
    const wrapper = mount(RouterView, { global: {
      plugins: [ElementPlus, pinia, router], provide: { [moduleClosed]: computed(() => !auth.showModule('equipment')) },
    } })
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')
    try {
      await flushPromises()
      const input = wrapper.findAll('input').find(i => i.element.value === 'A305')!
      await input.setValue('B210')
      auth.user!.modules = []
      await router.replace('/')
      await flushPromises()
      expect(confirm).toHaveBeenCalledOnce()
      expect(router.currentRoute.value.path).toBe('/device')
      expect(input.element.value).toBe('B210')
      expect(wrapper.findAll('button').find(b => b.text() === '保存')!.attributes('disabled')).toBeDefined()
      confirm.mockResolvedValue('confirm' as never)
      await router.replace('/')
      expect(confirm).toHaveBeenCalledTimes(2)
      expect(router.currentRoute.value.path).toBe('/')
    } finally { confirm.mockRestore(); wrapper.unmount() }
  })

  it('sends only the changed fields: no status, no custodian (F1)', async () => {
    const { field, save } = await openEdit()
    await field('存放位置').setValue('B210')
    await save()
    await flushPromises()
    expect(api.update).toHaveBeenCalledWith(7, { location: 'B210' })
  })

  it('sends status when the manager changed it', async () => {
    const { wrapper, save } = await openEdit()
    await wrapper.findAll('.el-radio').find((r) => r.text() === '维修')!.find('input').setValue(true)
    await save()
    await flushPromises()
    expect(api.update).toHaveBeenCalledWith(7, { status: 'repair', status_seen: 'available' })
  })

  it('closes and asks the page to reload when the status moved since opening (R1)', async () => {
    const { wrapper, save } = await openEdit()
    api.update.mockRejectedValue(
      new ApiError(409, { code: 'stale_status', message: '设备状态已被改为“待检查”（你打开时是“可用”），请重新打开编辑框确认' }),
    )
    await wrapper.findAll('.el-radio').find((r) => r.text() === '维修')!.find('input').setValue(true)
    await save()
    await flushPromises()
    expect(wrapper.emitted('stale')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    expect(wrapper.emitted('saved')).toBeUndefined()
  })

  it('closes without a request when nothing changed', async () => {
    const { wrapper, save } = await openEdit()
    await save()
    await flushPromises()
    expect(api.update).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
  })

  it('opens the new device without asking about unsaved changes (EquipmentView navigates on saved)', async () => {
    const pinia = createPinia()
    useAuthStore(pinia).user = { id: 1, modules: ['equipment'] } as Me
    api.create.mockReset().mockResolvedValue({ ...device, id: 9 })
    const page = {
      components: { EquipmentFormDialog },
      data: () => ({ open: true }),
      template: `<EquipmentFormDialog v-model="open" @saved="d => $router.push('/equipment/' + d.id)" />`,
    }
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/equipment', component: page },
      { path: '/equipment/:id', component: { template: '<div />' } },
    ] })
    await router.push('/equipment')
    const confirm = vi.spyOn(ElMessageBox, 'confirm')
    const wrapper = mount(RouterView, { global: { plugins: [ElementPlus, pinia, router] }, attachTo: document.body })
    try {
      await flushPromises()
      const field = (label: string) =>
        wrapper.findAll('.el-form-item').find((f) => f.find('.el-form-item__label').text() === label)!.find('input')
      await field('设备编号').setValue('UT-009')
      await field('名称').setValue('新探头')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(api.create).toHaveBeenCalledOnce()
      expect(confirm).not.toHaveBeenCalled()
      expect(router.currentRoute.value.path).toBe('/equipment/9')
    } finally { confirm.mockRestore(); wrapper.unmount() }
  })
})
