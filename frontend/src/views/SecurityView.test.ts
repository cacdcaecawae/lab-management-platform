import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import type { Me } from '@/api/types'
import { authApi, type AccountSecurity } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import SecurityView from './SecurityView.vue'

vi.mock('qrcode', () => ({ default: { toDataURL: vi.fn().mockResolvedValue('data:image/png;base64,qr') } }))

const initial: AccountSecurity = {
  email: 'owner@example.test', verified: false, mail_enabled: false, two_factor_enabled: false, recovery_codes_remaining: 0,
  devices: [], history: [], audit_enabled: false,
}

async function show(info: AccountSecurity) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/security', component: SecurityView }] })
  await router.push('/security')
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { username: 'student', email: '' } as Me
  vi.spyOn(authApi, 'security').mockResolvedValue(info)
  const wrapper = mount(SecurityView, { global: { plugins: [router, pinia, ElementPlus] }, attachTo: document.body })
  await flushPromises()
  async function click(text: string) {
    const button = wrapper.findAll('button').find((b) => b.text() === text)!
    await button.trigger('click')
    await flushPromises()
  }
  return { auth, wrapper, click }
}

afterEach(() => {
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

it('shows a legacy mailbox without an editable field while mail is off', async () => {
  const { wrapper } = await show(initial)
  expect(wrapper.text()).toContain('o***@example.test')
  expect(wrapper.text()).not.toContain(initial.email)
  expect(wrapper.text()).toContain('待验证')
  expect(wrapper.text()).toContain('邮件服务未开启')
  expect(wrapper.text()).toContain('本站未开启登录记录')
  expect(wrapper.text()).not.toContain('更换邮箱')
  wrapper.unmount()
})

it('only mails the new address and clears the email dot after verification', async () => {
  const { wrapper, click, auth } = await show({ ...initial, mail_enabled: true, two_factor_enabled: true })
  const step = vi.spyOn(authApi, 'emailStep').mockResolvedValueOnce({ step: 'new' }).mockResolvedValueOnce(undefined)
  expect(auth.user?.needs_email).toBe(true)
  await click('更换邮箱')
  const email = 'new@example.test'
  await wrapper.get('input[type=email]').setValue(email)
  await wrapper.get('input[type=password]').setValue('current')
  await wrapper.get('input[autocomplete=one-time-code]').setValue('012345')
  await click('发送验证码')
  expect(wrapper.text()).toContain('新邮箱验证码')
  expect(wrapper.find('input[type=password]').exists()).toBe(false)
  expect(wrapper.get<HTMLInputElement>('input[autocomplete=one-time-code]').element.value).toBe('')
  expect(auth.user?.email).toBe(initial.email)
  vi.mocked(authApi.security).mockResolvedValueOnce({ ...initial, email, mail_enabled: true, verified: true })
  await wrapper.get('input[autocomplete=one-time-code]').setValue('456789')
  await click('确认更换邮箱')
  expect(step.mock.calls).toEqual([
    [{ email, step: 'start', password: 'current', code: '012345' }], [{ email, step: 'new', code: '456789' }],
  ])
  expect(auth.user?.email).toBe(email)
  expect(auth.user?.needs_email).toBe(false)
  wrapper.unmount()
})

it('enrolls without mail and clears the QR and one-time list when done', async () => {
  const { wrapper, click, auth } = await show(initial)
  expect(auth.user?.needs_email).toBe(false)
  const setup = vi.spyOn(authApi, 'setupTwoFactor').mockResolvedValue({ secret: 'APPKEY', uri: 'otpauth://totp/Phase:s' })
  const codes = Array.from({ length: 10 }, (_, i) => 'BACKUP-' + i)
  const enable = vi.spyOn(authApi, 'recoveryCodes').mockResolvedValue({ recovery_codes: codes })
  await click('开启二次验证')
  await wrapper.get('input[type=password]').setValue('current')
  await click('下一步')
  expect(setup).toHaveBeenCalledWith('current')
  expect(wrapper.find('img[alt="二次验证绑定二维码"]').exists()).toBe(true)
  expect(wrapper.text()).toContain('APPKEY')
  expect(wrapper.find('input[type=password]').exists()).toBe(false)
  vi.mocked(authApi.security).mockResolvedValueOnce({ ...initial, two_factor_enabled: true, recovery_codes_remaining: 10 })
  await wrapper.get('input[autocomplete=one-time-code]').setValue('001122')
  await click('验证并开启')
  expect(enable).toHaveBeenCalledWith('enable', '001122')
  expect(wrapper.text()).toContain('恢复码只显示这一次。')
  expect(wrapper.text()).not.toContain('APPKEY')
  expect(wrapper.get('pre').text().split('\n')).toEqual(codes)
  await click('完成')
  expect(auth.user?.two_factor_enabled).toBe(true)
  expect(wrapper.text()).not.toContain('BACKUP-')
  expect(wrapper.text()).toContain('剩余 10 个恢复码')
  await click('关闭二次验证')
  const disable = vi.spyOn(authApi, 'disableTwoFactor').mockResolvedValue(undefined)
  await wrapper.get('input[type=password]').setValue('current')
  await click('使用恢复码')
  await wrapper.get('input[autocomplete=one-time-code]').setValue('BACKUP-1')
  await click('确认关闭')
  expect(disable).toHaveBeenCalledWith('current', 'BACKUP-1')
  expect(auth.user?.two_factor_enabled).toBe(false)
  wrapper.unmount()
})

it('keeps the current browser signed in and distinguishes one remote session from all others', async () => {
  const device = { name: 'Chrome', signed_in_at: null }
  const { wrapper, click } = await show({ ...initial, devices: [
    { ...device, current: true, id: 'here' },
    { ...device, current: false, id: 'there' },
  ] })
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  const revoke = vi.spyOn(authApi, 'revoke').mockResolvedValue(undefined)
  expect(wrapper.findAll('button').filter(b => b.text() === '退出登录')).toHaveLength(1)
  await click('退出登录')
  await click('退出其他所有设备')
  expect(revoke.mock.calls).toEqual([['there'], [undefined]])
  wrapper.unmount()
})
