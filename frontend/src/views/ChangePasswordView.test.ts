import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, expect, it, vi } from 'vitest'
import ElementPlus from 'element-plus'
import { authApi } from '@/api/auth'
import { ApiError } from '@/api/client'
import type { Me } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import ChangePasswordView from './ChangePasswordView.vue'

vi.mock('@/api/auth', () => ({ authApi: { me: vi.fn(), changePassword: vi.fn() } }))
beforeEach(() => vi.resetAllMocks())

const target = '/projects/1?tab=tasks#records'
async function show(required = true) {
  const page = { template: '<div />' }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/password', name: 'password', component: page },
      { path: '/projects/:id', name: 'project', component: page },
    ],
  })
  await router.push({ name: 'password', query: { next: target } })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.user = { id: 1, must_change_password: required } as Me
  const wrapper = mount(ChangePasswordView, { global: { plugins: [pinia, router, ElementPlus] } })
  const submit = async () => {
    await wrapper.get('form').trigger('submit')
    await flushPromises()
  }
  const check = async () => {
    await wrapper.get('.auth-submit').trigger('click')
    await flushPromises()
  }
  return { wrapper, auth, router, submit, check }
}

it('accepts a confirmed change without another read and returns to the original page', async () => {
  const { auth, router, submit } = await show()
  await submit()
  expect(authApi.changePassword).toHaveBeenCalledOnce()
  expect(authApi.me).not.toHaveBeenCalled()
  expect(auth.user?.must_change_password).toBe(false)
  expect(router.currentRoute.value.fullPath).toBe(target)
})

it('checks a missing response without resubmitting, including a failed first check', async () => {
  const { wrapper, router, submit, check } = await show()
  vi.mocked(authApi.changePassword).mockRejectedValueOnce(new TypeError('offline'))
  vi.mocked(authApi.me).mockRejectedValueOnce(new TypeError('offline'))
    .mockResolvedValueOnce({ id: 1, must_change_password: false } as Me)
  await submit()
  expect(wrapper.text()).toContain('检查登录状态')
  await submit()
  await check()
  expect(wrapper.text()).toContain('暂时无法确认修改结果')
  await check()
  expect(authApi.changePassword).toHaveBeenCalledOnce()
  expect(router.currentRoute.value.fullPath).toBe(target)
})

it('lets the user retry only after the server confirms the initial password still needs changing', async () => {
  const { wrapper, auth, submit, check } = await show()
  vi.mocked(authApi.changePassword).mockRejectedValueOnce(new ApiError(502, { code: 'gateway', message: '' }))
  vi.mocked(authApi.me).mockResolvedValueOnce(auth.user!)
  await submit()
  await check()
  expect(wrapper.text()).toContain('仍需修改初始密码')
  expect(wrapper.get('.auth-submit').text()).toBe('确认修改')
  expect(authApi.changePassword).toHaveBeenCalledOnce()
})

it('does not infer an ordinary password change from the first-login flag', async () => {
  const { wrapper, router, submit } = await show(false)
  vi.mocked(authApi.changePassword).mockRejectedValueOnce(new TypeError('offline'))
  await submit()
  expect(wrapper.text()).toContain('下次登录请先试新密码')
  expect(wrapper.text()).not.toContain('检查登录状态')
  expect(router.currentRoute.value.name).toBe('password')
  expect(authApi.me).not.toHaveBeenCalled()
})
