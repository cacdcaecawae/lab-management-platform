// The members page by tag: a 终审人 gives the 管理员 tag; a 管理员 edits plain students (and themselves) only.
import { beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElFormItem, ElOption, ElSelect } from 'element-plus'
import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { ApiError } from '@/api/client'
import FormDialog from '@/components/FormDialog.vue'
import { membersApi } from '@/modules/members/api'
import type { Me, MemberListItem } from '@/api/types'
import MembersView from './MembersView.vue'

vi.mock('@/modules/members/api', () => ({
  membersApi: { list: vi.fn(), setManager: vi.fn(), update: vi.fn(), pending: vi.fn(), signup: vi.fn(), exportUrl: () => '/api/members/export/' },
}))
vi.mock('element-plus', async (original) => ({
  ...(await original<typeof import('element-plus')>()),
  ElMessageBox: { confirm: vi.fn().mockResolvedValue('confirm') },
}))

const person = (id: number, name: string, extra: Partial<MemberListItem> = {}): MemberListItem => ({
  id, name, avatar_url: null, role: 'student', is_manager: false, is_approver: false, identity: '', enrollment_year: null,
  member_status: 'active', tags: [], research_direction: '', is_active: true, ...extra,
})
const student = person(2, '学生乙', {
  identity: 'phd', enrollment_year: 2024, tags: ['安全员'],
  username: '登录名示例', email: '邮箱示例', phone: '电话示例', wechat: '微信示例',
})
const advisor = person(3, '导师甲', { role: 'advisor', identity: 'teacher', is_approver: true })

async function show(me: Partial<Me>, results = [student, advisor]) {
  vi.mocked(membersApi.list).mockResolvedValue({ count: results.length, next: null, previous: null, results })
  vi.mocked(membersApi.pending).mockResolvedValue([])
  vi.mocked(membersApi.signup).mockResolvedValue({ code: '', version: 'closed' })
  const pinia = createPinia()
  useAuthStore(pinia).user = { id: 9, name: '我', role: 'student', is_manager: false, is_approver: false, is_supervisor: false, ...me } as Me
  const wrapper = mount(MembersView, { global: { plugins: [ElementPlus, pinia] }, attachTo: document.body })
  await flushPromises()
  const row = (name: string) => wrapper.findAll('.el-table__body tr').find((r) => r.text().includes(name))!
  return { wrapper, row }
}

beforeEach(() => vi.clearAllMocks())

it.each(['success', 'error'])('keeps the next editor independent of a late %s', async (outcome) => {
  let finish!: () => void
  vi.mocked(membersApi.update).mockImplementationOnce(() => new Promise((resolve, reject) => {
    finish = () => outcome === 'success' ? resolve({} as never) : reject(new ApiError(409, { code: 'conflict', message: '登录名已存在' }))
  }))
  const { wrapper, row } = await show({ is_manager: true, is_supervisor: true }, [student, person(4, '学生丙')])
  const dialog = wrapper.getComponent(FormDialog)
  const edit = async (name: string) => {
    await row(name).get('button[aria-label="编辑"]').trigger('click')
    await flushPromises()
  }
  await edit('学生乙')
  dialog.vm.$emit('submit')
  await flushPromises()
  const locked = dialog.get('input').element.disabled
  dialog.vm.$emit('update:modelValue', false)
  await edit('学生丙')
  const field = dialog.findAllComponents(ElFormItem).find(item => item.props('label') === '姓名')!
  await field.get('input').setValue('丙的草稿')
  finish()
  await flushPromises()
  expect(dialog.props('modelValue')).toBe(true)
  expect(field.get('input').element.value).toBe('丙的草稿')
  expect(dialog.findAllComponents(ElFormItem).some(item => item.props('error'))).toBe(false)
  expect(locked).toBe(true)
  expect(field.get('input').element.disabled).toBe(false)
  wrapper.unmount()
})

it('separates name, login, role, identity and permissions while keeping the roster details', async () => {
  const { wrapper, row } = await show({ role: 'advisor', is_approver: true, is_supervisor: true })
  const headers = wrapper.findAll('.el-table__header th').map(th => th.text())
  const fields = (name: string) => Object.fromEntries(row(name).findAll('td').map((td, i) =>
    [headers[i], headers[i] === '姓名' ? td.get('.account-label').text() : td.text()]))
  expect(fields('导师甲')).toMatchObject({ 姓名: '导师甲', 角色: '导师', 身份: '教师', 权限: '终审人' })
  expect(fields('学生乙')).toMatchObject({ 姓名: '学生乙', '学号 / 工号': '登录名示例', 角色: '学生', 身份: '博士生', 权限: '' })
  expect(row('学生乙').text()).toContain('2024级')
  expect(row('学生乙').text()).toContain('安全员')
  for (const field of ['登录名示例', '邮箱示例', '电话示例', '微信示例']) {
    expect(row('学生乙').text()).toContain(field)
  }
  expect(row('学生乙').findAll('.contact [role="img"]').map(icon => icon.attributes('aria-label'))).toEqual(['邮箱', '电话', '微信号'])
  wrapper.unmount()
})

it('shows group membership and uses the first character when a portrait is missing or fails', async () => {
  const avatar = '/api/members/3/avatar/?v=1'
  const { wrapper, row } = await show({ group: { id: 1, name: '声学课题组' } }, [student, { ...advisor, avatar_url: avatar }])
  expect(wrapper.get('.group-heading h2').text()).toBe('声学课题组')
  expect(wrapper.get('.group-count').text()).toBe('在籍 2 人')
  expect(wrapper.findAll('.group-composition span').map(item => item.text())).toEqual(['导师 1', '博士生 1'])
  expect(wrapper.findAll('.el-table__header th').map(th => th.text())).not.toContain('权限')
  expect(row('导师甲').get('.member-name').text()).toContain('终审人')
  expect(row('学生乙').get('.el-avatar').text()).toBe('学')
  const picture = row('导师甲').get('.el-avatar img')
  expect(picture.attributes('src')).toBe(avatar)
  await picture.trigger('error')
  expect(row('导师甲').get('.el-avatar').text()).toBe('导')
  wrapper.unmount()
})

it('labels a member with no display name by id and hides group totals while filtering', async () => {
  const { wrapper, row } = await show({}, [person(7, ' ', { username: 'private-login' })])
  expect(row('成员 7').get('.el-avatar').text()).toBe('成')
  expect(wrapper.text()).not.toContain('private-login')
  expect(wrapper.get('.group-composition').text()).toBe('学生 1')
  await wrapper.get('.member-filters input').setValue('成员')
  await wrapper.get('.member-filters input').trigger('change')
  await flushPromises()
  expect(wrapper.get('.group-count').text()).toBe('找到 1 人')
  expect(wrapper.find('.group-composition').exists()).toBe(false)
  wrapper.unmount()
})

it('keeps both permissions separate from the role when a manager edits their own profile', async () => {
  const me = { ...advisor, is_manager: true, is_supervisor: true }
  const { wrapper, row } = await show(me, [me])
  expect(row('导师甲').findAll('.member-tags .el-tag').map(tag => tag.text())).toEqual(['管理员', '终审人'])
  await row('导师甲').get('button[aria-label="编辑"]').trigger('click')
  await flushPromises()
  const field = (label: string) => wrapper.findAllComponents(ElFormItem).find(i => i.props('label') === label)!.text()
  expect(field('角色')).toBe('角色导师')
  expect(field('权限')).toBe('权限管理员、终审人')
  wrapper.unmount()
})

it('omits login names and contact details from the student directory even on the viewer’s own row', async () => {
  const { wrapper, row } = await show({ id: student.id })
  expect(wrapper.text()).not.toContain('学号 / 工号')
  expect(wrapper.text()).not.toContain('联系方式')
  expect(row('学生乙').text()).not.toContain('示例')
  expect(row('学生乙').text()).toContain('博士生')
  wrapper.unmount()
})

it('keeps three visible actions when a manager also handles final reviews', async () => {
  const { wrapper, row } = await show({ is_manager: true, is_approver: true, is_supervisor: true })
  const labels = (name: string) => row(name).findAll('button').map((b) => b.attributes('aria-label') || b.text())
  expect(labels('学生乙')).toEqual(['编辑', '重置密码', '更多'])
  expect(labels('导师甲')).toEqual(['设为管理员'])
  wrapper.unmount()
})

it('lets the 终审人 give the 管理员 tag', async () => {
  vi.mocked(membersApi.setManager).mockResolvedValue({} as never)
  const { wrapper, row } = await show({ role: 'advisor', is_approver: true, is_supervisor: true })
  await row('学生乙').findAll('button').find((b) => b.text() === '设为管理员')!.trigger('click')
  await flushPromises()
  expect(membersApi.setManager).toHaveBeenCalledWith(2, true)
  expect(row('学生乙').find('button[aria-label="编辑"]').exists()).toBe(false) // not a manager
  wrapper.unmount()
})

it('offers a student the identities a student can have', async () => {
  const { wrapper, row } = await show({ is_manager: true, is_supervisor: true })
  await row('学生乙').get('button[aria-label="编辑"]').trigger('click')
  await flushPromises()
  const identity = wrapper.findAllComponents(ElFormItem).find((i) => i.props('label') === '身份')!
  expect(identity.findAllComponents(ElOption).map((o) => o.props('label'))).toEqual(['博士后', '博士生', '硕士生', '本科生', '科研助理'])
  expect(identity.getComponent(ElSelect).props('modelValue')).toBe('phd')
  wrapper.unmount()
})

it('labels everyone with an identity or the base role, and offers 其他 no identity', async () => {
  const people = [student, advisor, person(4, '没填的'), person(5, '访客', { role: 'other' })]
  const { wrapper, row } = await show({ is_manager: true, is_supervisor: true }, people)
  expect(people.map(p => row(p.name).get('.identity').text())).toEqual(['博士生', '教师', '学生', '其他'])
  expect(wrapper.findAll('.group-composition span').map(item => item.text())).toEqual(['导师 1', '博士生 1', '学生 1', '其他 1'])
  await row('访客').get('button[aria-label="编辑"]').trigger('click')
  await flushPromises()
  const labels = wrapper.findAllComponents(ElFormItem).map(i => i.props('label'))
  expect(labels).toContain('入学年份')
  expect(labels).not.toContain('身份')
  wrapper.unmount()
})

it('lets a 管理员 edit plain students only, and hand out no tag', async () => {
  const { wrapper, row } = await show({ is_manager: true, is_supervisor: true })
  const labels = (name: string) => row(name).findAll('button').map((b) => b.attributes('aria-label') || b.text())
  expect(labels('学生乙')).toEqual(expect.arrayContaining(['编辑', '重置密码', '停用']))
  expect(labels('导师甲')).toEqual([])
  expect(row('导师甲').text()).toContain('由运维管理')
  expect(wrapper.text()).not.toContain('设为管理员')
  wrapper.unmount()
})
