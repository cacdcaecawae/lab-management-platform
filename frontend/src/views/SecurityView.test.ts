import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import type { Me } from '@/api/types'
import { authApi, type AccountSecurity } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import SecurityView from './SecurityView.vue'

const initial: AccountSecurity = {
  email: 'owner@example.test', verified: false, mail_enabled: false, alerts: false, device_verification: false,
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

it('sends the password only at the start, verifies old then new, and refreshes the profile after confirmation', async () => {
  const { wrapper, click, auth } = await show({ ...initial, mail_enabled: true })
  const step = vi.spyOn(authApi, 'emailStep').mockResolvedValueOnce({ step: 'old' })
    .mockResolvedValueOnce({ step: 'new' }).mockResolvedValueOnce(undefined)
  await click('更换邮箱')
  expect(wrapper.text()).toContain('验证码会先发到原邮箱')
  expect(wrapper.text()).not.toContain('已停用')
  const email = 'new@example.test'
  await wrapper.get('input[type=email]').setValue(email)
  await wrapper.get('input[type=password]').setValue('current')
  await click('发送验证码')
  expect(wrapper.text()).toContain('原邮箱验证码')
  expect(wrapper.find('input[type=password]').exists()).toBe(false)
  await wrapper.get('input[autocomplete=one-time-code]').setValue('012345')
  await click('验证并发送至新邮箱')
  expect(wrapper.text()).toContain('新邮箱验证码')
  expect(auth.user?.email).toBe(initial.email)
  vi.mocked(authApi.security).mockResolvedValueOnce({ ...initial, email, verified: true })
  await wrapper.get('input[autocomplete=one-time-code]').setValue('456789')
  await click('确认更换邮箱')
  expect(step.mock.calls).toEqual([
    [{ email, step: 'start', password: 'current' }], [{ email, step: 'old', code: '012345' }], [{ email, step: 'new', code: '456789' }],
  ])
  expect(auth.user?.email).toBe(email)
  wrapper.unmount()
})

it('keeps the current browser signed in and distinguishes one remote session from all others', async () => {
  const device = { name: 'Chrome', signed_in_at: null, active: true, trusted_until: null }
  const { wrapper, click } = await show({ ...initial, devices: [
    { ...device, current: true, id: 'here', trusted_until: '2026-12-31T00:00:00Z' },
    { ...device, current: false, id: 'there' },
  ] })
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  const revoke = vi.spyOn(authApi, 'revoke').mockResolvedValue(undefined)
  const forget = vi.spyOn(authApi, 'forgetBrowser').mockResolvedValue(undefined)
  await click('取消信任')
  expect(forget).toHaveBeenCalledOnce()
  expect(revoke).not.toHaveBeenCalled()
  await click('退出登录')
  await click('退出其他所有设备')
  expect(revoke.mock.calls).toEqual([['there'], [undefined]])
  wrapper.unmount()
})
