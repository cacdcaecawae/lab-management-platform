// 新建 / 编辑账号: the 身份 offered goes with the 基础角色, as the server checks it (User.ROLE_OF_IDENTITY).
import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElFormItem, ElOption, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import type { Account } from '@/api/types'
import FormDialog from '@/components/FormDialog.vue'
import SystemAccounts from './SystemAccounts.vue'

const api = vi.hoisted(() => ({ accounts: vi.fn(), groups: vi.fn(), updateAccount: vi.fn(), disableTwoFactor: vi.fn() }))
vi.mock('@/modules/system/api', () => ({ systemApi: api }))

it('offers the identities of the base role, and drops one the role cannot have', async () => {
  // saved before the rule: a student whose identity is 教师
  const old = {
    id: 7, username: 't_old', name: '旧账号', role: 'student', is_manager: false, is_approver: false, identity: 'teacher',
    enrollment_year: null, member_status: 'active', tags: [], group: null, email: '', phone: '', wechat: '',
    research_direction: '', is_active: true, must_change_password: false, pending: false, last_login: null,
    two_factor_enabled: false, is_staff: false,
  } as Account
  api.accounts.mockResolvedValue({ count: 1, next: null, previous: null, results: [old] })
  api.groups.mockResolvedValue({ count: 0, next: null, previous: null, results: [] })
  const wrapper = mount(SystemAccounts, { global: { plugins: [ElementPlus, createPinia()] }, attachTo: document.body })
  await flushPromises()
  const click = async (text: string) => {
    await wrapper.findAll('button').find((b) => b.text() === text)!.trigger('click')
    await flushPromises()
  }
  const field = (label: string) => wrapper.findAllComponents(ElFormItem).find((i) => i.props('label') === label)!
  const offered = () => field('身份').findAllComponents(ElOption).map((o) => o.props('label'))
  const pick = async (label: string, value: string) => {
    field(label).getComponent(ElSelect).vm.$emit('update:modelValue', value)
    await flushPromises()
  }

  await click('新建账号')
  expect(offered()).toEqual(['博士后', '博士生', '硕士生', '本科生', '科研助理']) // a student: no 教师
  await pick('身份', 'phd')
  await pick('基础角色', 'advisor')
  expect(offered()).toEqual(['教师', '博士后', '科研助理'])
  expect(field('身份').getComponent(ElSelect).props('modelValue')).toBe('') // 博士生 went with the old role
  await pick('身份', 'postdoc')
  await pick('基础角色', 'student')
  expect(field('身份').getComponent(ElSelect).props('modelValue')).toBe('postdoc') // either role can have it
  await pick('基础角色', 'other')
  expect(field('身份')).toBeUndefined()
  await pick('基础角色', 'student')
  expect(field('身份').getComponent(ElSelect).props('modelValue')).toBe('') // 其他 has none

  await click('编辑')
  expect(field('身份').getComponent(ElSelect).props('modelValue')).toBe('')
  // Keep clearing the invalid identity, without overwriting other edits made since opening.
  await field('研究方向').get('input').setValue('传热学')
  wrapper.findAllComponents(FormDialog)[0]!.vm.$emit('submit')
  await flushPromises()
  expect(api.updateAccount).toHaveBeenCalledWith(7, { identity: '', research_direction: '传热学' })
  wrapper.unmount()
})

it('requires an identity check and the operator password before disabling an authenticator', async () => {
  const account = { id: 7, name: '张老师', username: 'adv', role: 'advisor', two_factor_enabled: true, member_status: 'active' }
  api.accounts.mockResolvedValue({ count: 1, results: [account] })
  api.groups.mockResolvedValue({ count: 0, results: [] })
  const wrapper = mount(SystemAccounts, { global: { plugins: [ElementPlus, createPinia()] }, attachTo: document.body })
  await flushPromises()
  await wrapper.get('button[aria-label="关闭张老师的二次验证"]').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('我已核实 张老师（adv）的身份')
  const confirm = wrapper.findAll('button').find(b => b.text() === '确认关闭')!
  await wrapper.get('input[type=password]').setValue('mine')
  expect(confirm.attributes('disabled')).toBeDefined()
  await wrapper.get('input[type=checkbox]').setValue(true)
  await confirm.trigger('click')
  await flushPromises()
  expect(api.disableTwoFactor).toHaveBeenCalledWith(7, { identity_checked: true, password: 'mine' })
  wrapper.unmount()
})
