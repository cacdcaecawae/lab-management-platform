import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ForgotPasswordView from './ForgotPasswordView.vue'
import { ApiError } from '@/api/client'
import { authApi } from '@/api/auth'

vi.mock('@/api/auth', () => ({
  authApi: { csrf: vi.fn(), forgotPassword: vi.fn(), resetCode: vi.fn(), resetPassword: vi.fn() },
}))

function show() {
  return mount(ForgotPasswordView, { global: { plugins: [ElementPlus], stubs: { RouterLink: { template: '<a><slot /></a>' } } } })
}

describe('ForgotPasswordView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(authApi.forgotPassword).mockResolvedValue({ available: true })
  })

  it('without the site mail there is no form', async () => {
    vi.mocked(authApi.forgotPassword).mockResolvedValue({ available: false })
    const wrapper = show()
    await flushPromises()
    expect(wrapper.text()).toContain('本站没有开启邮件')
    expect(wrapper.find('form').exists()).toBe(false)
    wrapper.unmount()
  })

  it('asks for a code with the number and a plausible address, then resets with it', async () => {
    vi.mocked(authApi.resetCode).mockResolvedValue(undefined)
    vi.mocked(authApi.resetPassword).mockResolvedValue(undefined)
    const wrapper = show()
    await flushPromises()
    const inputs = () => wrapper.findAll('input')
    const button = (text: string) => wrapper.findAll('button').find((b) => b.text() === text)
    await inputs()[1].setValue('a@example.edu')
    expect(button('发送验证码')!.attributes('disabled')).toBe('') // no number yet
    await inputs()[0].setValue('s_a')
    await inputs()[1].setValue('a@example')
    expect(button('发送验证码')!.attributes('disabled')).toBe('')
    await inputs()[1].setValue('a@example.edu')
    await button('发送验证码')!.trigger('click')
    await flushPromises()
    expect(authApi.resetCode).toHaveBeenCalledWith({ username: 's_a', email: 'a@example.edu' })
    expect(button('60 秒后可重发')!.attributes('disabled')).toBe('')
    for (const [i, value] of ['123456', 'Reset-2026!', 'other'].entries()) await inputs()[i + 2].setValue(value)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('两次输入的密码不一致')
    expect(authApi.resetPassword).not.toHaveBeenCalled()
    await inputs()[4].setValue('Reset-2026!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(authApi.resetPassword).toHaveBeenCalledWith({ username: 's_a', email: 'a@example.edu', email_code: '123456', password: 'Reset-2026!' })
    expect(wrapper.text()).toContain('密码已重置，请用新密码登录。')
    wrapper.unmount()
  })

  it('shows a refused code under its field', async () => {
    vi.mocked(authApi.resetPassword).mockRejectedValue(
      new ApiError(400, { code: 'validation_error', message: '提交的数据有误', errors: { email_code: ['验证码不对或已过期，请重新获取'] } }),
    )
    const wrapper = show()
    await flushPromises()
    for (const [i, value] of ['s_a', 'a@example.edu', '000000', 'Reset-2026!', 'Reset-2026!'].entries()) {
      await wrapper.findAll('input')[i].setValue(value)
    }
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await new Promise((resolve) => setTimeout(resolve, 150)) // Element Plus shows a field's error a moment later
    expect(wrapper.findAll('.el-form-item__error').map((e) => e.text())).toEqual(['验证码不对或已过期，请重新获取'])
    expect(wrapper.find('.auth-alert').exists()).toBe(false)
    wrapper.unmount()
  })
})
