import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import LoginView from './LoginView.vue'
import { ApiError } from '@/api/client'

const login = vi.hoisted(() => vi.fn())
const verifyBrowser = vi.hoisted(() => vi.fn())
const recoverEmail = vi.hoisted(() => vi.fn())
const signedIn = vi.hoisted(() => ({ user: null as null | { group: object | null } }))
const forgotPassword = vi.hoisted(() => vi.fn())
vi.mock('@/api/auth', () => ({ authApi: { forgotPassword, recoverEmail, csrf: vi.fn() } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({
  login, verifyBrowser, home: 'workbench', showModule: () => true, get user() { return signedIn.user },
}) }))
vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} })
// jsdom has no modal dialogs
Object.assign(HTMLDialogElement.prototype, {
  showModal(this: HTMLDialogElement) { this.setAttribute('open', '') },
  close(this: HTMLDialogElement) { this.removeAttribute('open') },
})

async function show(path: string) {
  const page = { template: '<div />' }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/login', name: 'login', component: page },
      { path: '/', name: 'workbench', component: page },
      { path: '/datasets', name: 'datasets', component: page },
      { path: '/forgot-password', name: 'forgot-password', component: page },
    ],
  })
  await router.push(path)
  const wrapper = mount(LoginView, { global: { plugins: [router], stubs: { GlassRing: true } } })
  await flushPromises()
  return { wrapper, router, open: () => wrapper.get('dialog').attributes('open') !== undefined }
}

async function signIn(wrapper: Awaited<ReturnType<typeof show>>['wrapper']) {
  await wrapper.get('#login-user').setValue('s_a')
  await wrapper.get('#login-pass').setValue('Verify-2026!')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
}

describe('LoginView (the home page)', () => {
  beforeEach(() => {
    login.mockReset()
    signedIn.user = null
    forgotPassword.mockResolvedValue({ available: false })
  })

  it('offers 忘记密码 only while the site can mail a code', async () => {
    expect((await show('/login')).wrapper.text()).not.toContain('忘记密码')
    forgotPassword.mockResolvedValue({ available: true })
    const { wrapper } = await show('/login')
    expect(wrapper.get('a.forgot').attributes('href')).toBe('/forgot-password')
    forgotPassword.mockRejectedValue(new TypeError('offline'))
    expect((await show('/login')).wrapper.find('a.forgot').exists()).toBe(false)
  })

  it('signed in (the sidebar leads here), its button goes in instead of opening the sheet', async () => {
    signedIn.user = { group: { id: 1 } }
    const { wrapper, router, open } = await show('/login')
    expect(wrapper.get('main button').text()).toBe('进入工作台')
    await wrapper.get('main button').trigger('click')
    await flushPromises()
    expect(open()).toBe(false)
    expect(router.currentRoute.value.name).toBe('workbench')
    signedIn.user = { group: null } // ops: the guard takes it to 存储与备份
    expect((await show('/login')).wrapper.get('main button').text()).toBe('进入系统管理')
  })

  it('shows the home page; 登录 opens the sign-in sheet', async () => {
    const { wrapper, open } = await show('/login')
    expect(wrapper.get('h1').text()).toBe('Phase')
    expect(wrapper.text()).toContain('你的周报只有你和本组导师能看。')
    expect(open()).toBe(false)
    await wrapper.get('main button').trigger('click')
    expect(open()).toBe(true)
  })

  it('keeps the sheet open on backdrop clicks, including after dragging out of a field', async () => {
    const { wrapper, open } = await show('/login')
    await wrapper.get('main button').trigger('click')
    const dialog = wrapper.get('dialog')
    const user = wrapper.get<HTMLInputElement>('#login-user')
    await user.setValue('12345')
    await dialog.trigger('click')
    expect(open()).toBe(true)

    await user.trigger('mousedown')
    await dialog.trigger('mouseup')
    await dialog.trigger('click')
    expect(open()).toBe(true)
    expect(user.element.value).toBe('12345')
    await dialog.get('button[aria-label="关闭"]').trigger('click')
    expect(open()).toBe(false)
  })

  it('stays on the home page for someone who only typed the address', async () => {
    const { open } = await show('/login?next=/') // where the guard sends the site's root
    expect(open()).toBe(false)
  })

  it('sent from a page, opens the sheet straight away and goes back there', async () => {
    login.mockResolvedValue(undefined)
    const { wrapper, router, open } = await show('/login?next=/datasets')
    expect(open()).toBe(true)
    await signIn(wrapper)
    expect(login).toHaveBeenCalledWith('s_a', 'Verify-2026!')
    expect(router.currentRoute.value.fullPath).toBe('/datasets')
  })

  it('waits for the code and trusts a browser only by choice', async () => {
    login.mockRejectedValueOnce(new ApiError(403, { code: 'verify_browser', message: '' }))
    const { wrapper, router } = await show('/login?next=/datasets')
    await signIn(wrapper)
    expect(router.currentRoute.value.name).toBe('login')
    expect(wrapper.find('#login-pass').exists()).toBe(false)
    expect(wrapper.get('#login-title').text()).toBe('验证您的身份')
    expect(wrapper.get('dialog').text()).toContain('10 分钟内有效')
    const remember = wrapper.get<HTMLInputElement>('input[type=checkbox]')
    expect(remember.element.checked).toBe(false)
    await wrapper.get('#login-code').setValue('012345')
    verifyBrowser.mockRejectedValueOnce(new ApiError(400, { code: 'invalid', message: '', errors: { code: ['验证码已失效'] } }))
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(verifyBrowser).toHaveBeenCalledWith('012345', false)
    expect(wrapper.get('[role=alert]').text()).toBe('验证码已失效')
    await remember.setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(verifyBrowser).toHaveBeenLastCalledWith('012345', true)
    expect(router.currentRoute.value.name).toBe('datasets')
  })

  it('requires the managed challenge only when requested and clears its token after failure', async () => {
    const render = vi.fn((_el: HTMLElement, _options: { callback: (s: string) => void }) => 'widget')
    const remove = vi.fn()
    vi.stubGlobal('turnstile', { render, remove })
    try {
      const { wrapper } = await show('/login?next=/datasets')
      expect(render).not.toHaveBeenCalled()
      login.mockRejectedValue(new ApiError(403, { code: 'captcha_required', site_key: 'public', message: '请验证' }))
      await signIn(wrapper)
      expect(render).toHaveBeenCalledWith(expect.any(HTMLElement), expect.objectContaining({ sitekey: 'public', action: 'login' }))
      expect(wrapper.get('button[type=submit]').attributes('disabled')).toBeDefined()
      const options = render.mock.calls[0][1]
      options.callback('proof')
      await signIn(wrapper)
      expect(login).toHaveBeenLastCalledWith('s_a', 'Verify-2026!', 'proof')
      expect(remove).toHaveBeenCalledWith('widget')
      expect(wrapper.get('button[type=submit]').attributes('disabled')).toBeDefined()
      wrapper.unmount()
    } finally {
      vi.stubGlobal('turnstile', undefined)
    }
  })

  it('clears credentials and asks for a fresh login after operator-assisted recovery', async () => {
    forgotPassword.mockResolvedValue({ available: true })
    const { wrapper, router } = await show('/login?next=/datasets')
    expect(wrapper.get('button.forgot').text()).toBe('无法使用原邮箱？')
    await wrapper.get('button.forgot').trigger('click')
    expect(wrapper.get('#login-title').text()).toBe('更换绑定邮箱')
    expect(wrapper.get('dialog').text()).toContain('验证码会发到您的新邮箱')
    await wrapper.get('#login-email').setValue('new@example.test')
    await wrapper.get('#login-code').setValue('001122')
    await signIn(wrapper)
    expect(recoverEmail).toHaveBeenCalledWith({ username: 's_a', password: 'Verify-2026!', email: 'new@example.test', code: '001122' })
    expect(wrapper.get<HTMLInputElement>('#login-pass').element.value).toBe('')
    expect(wrapper.find('#login-code').exists()).toBe(false)
    expect(login).not.toHaveBeenCalled()
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('goes to the workbench, or says why it could not sign in', async () => {
    login.mockRejectedValueOnce(new ApiError(400, { code: 'invalid_credentials', message: '用户名或密码错误' }))
    const { wrapper, router } = await show('/login')
    await wrapper.get('main button').trigger('click')
    await signIn(wrapper)
    expect(wrapper.get('dialog [role=alert]').text()).toBe('用户名或密码错误')
    expect(router.currentRoute.value.name).toBe('login')
    login.mockResolvedValue(undefined)
    await signIn(wrapper)
    expect(router.currentRoute.value.name).toBe('workbench')
  })
})
