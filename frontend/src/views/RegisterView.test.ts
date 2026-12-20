import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ElementPlus from 'element-plus'
import RegisterView from './RegisterView.vue'
import { authApi } from '@/api/auth'
import { ApiError } from '@/api/client'

const query: { code?: string } = {}
vi.mock('vue-router', () => ({ useRoute: () => ({ query }) }))
vi.mock('@/api/auth', () => ({ authApi: { csrf: vi.fn(), register: vi.fn(), registration: vi.fn(), emailCode: vi.fn() } }))

function show(code?: string) {
  query.code = code
  return mount(RegisterView, { global: { plugins: [ElementPlus], stubs: { RouterLink: { template: '<a><slot /></a>' } } } })
}

async function fill(wrapper: ReturnType<typeof show>, password = 'Signup-2026!', confirm = password) {
  const inputs = wrapper.findAll('input')
  for (const [i, value] of ['2026001', '新同学', 'new@example.edu', password, confirm].entries()) await inputs[i].setValue(value)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
}

describe('RegisterView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(authApi.registration).mockResolvedValue({ verify_email: false }) // the site's mail is off
  })

  it('shows a paused invitation instead of collecting an application', async () => {
    vi.mocked(authApi.registration).mockResolvedValue({ verify_email: false, open: false })
    const wrapper = show('invite')
    await flushPromises()
    expect(wrapper.text()).toContain('自助注册已暂停')
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it.each(['emailCode', 'register'] as const)('recognises a pause after opening the form on %s', async (action) => {
    vi.mocked(authApi.registration).mockResolvedValue({ verify_email: action === 'emailCode' })
    vi.mocked(authApi[action]).mockRejectedValueOnce(new ApiError(403, { code: 'module_disabled', message: '自助注册已暂停' }))
    const wrapper = show('invite')
    await flushPromises()
    if (action === 'emailCode') {
      await wrapper.findAll('input')[2].setValue('new@example.edu')
      await wrapper.findAll('button').find(b => b.text() === '发送验证码')!.trigger('click')
      await flushPromises()
    } else await fill(wrapper)
    expect(wrapper.text()).toContain('自助注册已暂停')
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it('without a link explains where registration starts', () => {
    const wrapper = show()
    expect(wrapper.text()).toContain('注册要用课题组管理员发的注册链接打开')
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it('sends the form with the code from the link and says it waits for approval', async () => {
    vi.mocked(authApi.register).mockResolvedValue(undefined)
    const wrapper = show('abc123def456')
    await fill(wrapper)
    expect(authApi.csrf).toHaveBeenCalled()
    expect(authApi.register).toHaveBeenCalledWith({
      code: 'abc123def456', username: '2026001', name: '新同学', email: 'new@example.edu', password: 'Signup-2026!',
      identity: '', enrollment_year: null, // optional, left empty
    })
    expect(wrapper.text()).toContain('已提交，等待课题组管理员审核')
  })

  it("sends the identity and year when given, offering only a student's identities", async () => {
    vi.mocked(authApi.register).mockResolvedValue(undefined)
    const wrapper = show('abc123def456')
    await flushPromises()
    const select = wrapper.getComponent({ name: 'ElSelect' })
    expect(select.findAllComponents({ name: 'ElOption' }).map((o) => o.props('label'))).toEqual(['博士后', '博士生', '硕士生', '本科生', '科研助理'])
    select.vm.$emit('update:modelValue', 'master')
    wrapper.getComponent({ name: 'ElInputNumber' }).vm.$emit('update:modelValue', 2025)
    await fill(wrapper)
    expect(authApi.register).toHaveBeenCalledWith(expect.objectContaining({ identity: 'master', enrollment_year: 2025 }))
  })

  it('keeps the form on network errors and distinguishes a missing receipt from an unsent request', async () => {
    const wrapper = show('current')
    vi.mocked(authApi.csrf).mockRejectedValueOnce(new TypeError('offline'))
    await fill(wrapper)
    expect(wrapper.text()).toContain('申请还未发出')
    expect(authApi.register).not.toHaveBeenCalled()
    vi.mocked(authApi.register).mockRejectedValueOnce(new TypeError('offline'))
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('没有收到申请结果')
    expect(authApi.register).toHaveBeenCalledOnce()
    expect(wrapper.get('input').element.value).not.toBe('')
    expect(wrapper.get('input').element.disabled).toBe(false)
    wrapper.unmount()
  })

  it('allows only one in-flight application', async () => {
    const wrapper = show('current')
    let resume!: () => void
    vi.mocked(authApi.csrf).mockImplementationOnce(() => new Promise<void>((resolve) => { resume = resolve }))
    vi.mocked(authApi.register).mockResolvedValueOnce(undefined)
    await fill(wrapper)
    expect(wrapper.get('input').element.disabled).toBe(true)
    await wrapper.get('form').trigger('submit')
    resume()
    await flushPromises()
    expect(authApi.register).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('已提交')
    wrapper.unmount()
  })

  it('with mail on asks for the code mailed to the address and sends it with the application', async () => {
    vi.mocked(authApi.registration).mockResolvedValue({ verify_email: true })
    vi.mocked(authApi.emailCode).mockResolvedValue(undefined)
    vi.mocked(authApi.register).mockResolvedValue(undefined)
    const wrapper = show('abc123def456')
    await flushPromises()
    const inputs = () => wrapper.findAll('input')
    const button = (text: string) => wrapper.findAll('button').find((b) => b.text() === text)
    expect(inputs()).toHaveLength(8) // the code's field joined the seven (the last two optional)
    for (const unfinished of ['', 'new@', 'new@example']) {
      await inputs()[2].setValue(unfinished)
      expect(button('发送验证码')!.attributes('disabled')).toBe('')
    }
    await inputs()[2].setValue('new@example.edu')
    await button('发送验证码')!.trigger('click')
    await flushPromises()
    expect(authApi.emailCode).toHaveBeenCalledWith({ code: 'abc123def456', email: 'new@example.edu' })
    expect(button('60 秒后可重发')!.attributes('disabled')).toBe('') // the server holds the address for a minute
    await inputs()[2].setValue('corrected@example.edu') // another address: no hold
    expect(button('发送验证码')!.attributes('disabled')).toBeUndefined()
    const values = ['2026001', '新同学', 'new@example.edu', '123456', 'Signup-2026!', 'Signup-2026!']
    for (const [i, value] of values.entries()) await inputs()[i].setValue(value)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(authApi.register).toHaveBeenCalledWith({
      code: 'abc123def456', username: '2026001', name: '新同学', email: 'new@example.edu', email_code: '123456', password: 'Signup-2026!',
      identity: '', enrollment_year: null,
    })
    wrapper.unmount()
  })

  it('shows the code field when the server asks for a code the page did not know about', async () => {
    vi.mocked(authApi.registration).mockRejectedValue(new TypeError('offline'))
    vi.mocked(authApi.emailCode).mockRejectedValue(new ApiError(429, { code: 'throttled', message: '刚给这个邮箱发过验证码，请 41 秒后再试' }))
    vi.mocked(authApi.register).mockRejectedValueOnce(
      new ApiError(400, { code: 'validation_error', message: '提交的数据有误', errors: { email_code: ['验证码不对或已过期，请重新获取'] } }),
    )
    const wrapper = show('abc123def456')
    await fill(wrapper)
    expect(wrapper.findAll('input')).toHaveLength(8)
    // Element Plus shows a field's error a moment (100 ms) after it is set
    const underField = async () => {
      await new Promise((resolve) => setTimeout(resolve, 150))
      return wrapper.findAll('.el-form-item__error').map((e) => e.text())
    }
    expect(await underField()).toEqual(['验证码不对或已过期，请重新获取']) // under its field, not in the list above the button
    expect(wrapper.find('.auth-alert').exists()).toBe(false)
    await wrapper.findAll('button').find((b) => b.text() === '发送验证码')!.trigger('click')
    await flushPromises()
    expect(await underField()).toEqual(['刚给这个邮箱发过验证码，请 41 秒后再试']) // what the server said, under the address
    wrapper.unmount()
  })

  it('checks the repeated password and shows what the server rejected', async () => {
    const wrapper = show('abc123def456')
    await fill(wrapper, 'Signup-2026!', 'other')
    expect(wrapper.text()).toContain('两次输入的密码不一致')
    expect(authApi.register).not.toHaveBeenCalled()
    vi.mocked(authApi.register).mockRejectedValue(
      new ApiError(400, { code: 'validation_error', message: '提交的数据有误', errors: { code: ['注册链接已失效，请向课题组管理员要新的链接'] } }),
    )
    await fill(wrapper)
    expect(wrapper.text()).toContain('注册链接已失效')
    expect(wrapper.text()).not.toContain('已提交')
  })
})
