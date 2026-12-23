import { afterEach, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ThreadList from './ThreadList.vue'
import type { Computer } from './computer'
import type { Thread } from './handoff'

afterEach(() => vi.useRealTimers())

const pc = { id: 'pc', label: '实验室电脑', online: true, seen_at: null }
const now = new Date('2026-12-19T12:00:00Z').getTime() / 1000
const row = (id: string, ago: number, state: 'idle' | 'running' | 'attention' = 'idle', extra: Partial<Thread> = {}) =>
  ({ pc, row: { id, title: id, project: 'paper', updated: now - ago, state, ...extra } })
const sample = [row('跑着', 30, 'running'), row('等我', 90, 'attention'), row('刚才', 20), row('上午', 3 * 3600),
  row('前天', 2 * 86400 + 60), row('上月', 40 * 86400)]
const mountList = (computers = [pc], rows = sample, manage = false) => mount(ThreadList, {
  props: {
    computers, filter: '', busy: false, query: '', rows,
    links: new Map(computers.map(c => [c.id, { state: { ready: true, problem: '', loading: false, more: false, manage } } as unknown as Computer])),
  },
  global: { plugins: [ElementPlus] },
})

it('names the computer with a green online tag, puts live conversations first and dates the rest relatively', () => {
  vi.useFakeTimers({ now: now * 1000 })
  const list = mountList()
  expect(list.get('.name').text()).toBe('实验室电脑')
  expect(list.get('.online').text()).toBe('在线')
  expect(list.get('.online.ready').text()).toBe('在线')
  expect(list.findAll('.section').map(h => h.text())).toEqual(['进行中', '最近'])
  expect(list.findAll('.entry').map(e => e.text())).toEqual(['跑着', '等我', '刚才刚刚', '上午3 小时前', '前天2 天前', '上月11/9'])
  expect(list.findAll('.live').map(s => s.attributes('aria-label'))).toEqual(['运行中', '待确认'])
  expect(list.text()).not.toContain('paper')
})

it('groups by folder with an older helper, the chats under it, and folds a folder', async () => {
  const list = mountList()
  expect(list.find('.aside').exists()).toBe(false) // an older helper takes no pin, archive or delete
  await list.get('[aria-label="按项目分组"]').trigger('click')
  const folder = list.get('.dir .folder')
  expect(folder.text()).toBe('paper')
  expect(list.findAll('.dir .item.nested .entry')).toHaveLength(6)
  await folder.trigger('click')
  expect(folder.attributes('aria-expanded')).toBe('false')
  expect(list.findAll('.entry')).toHaveLength(0)
})

it('collapses a same-named folder on just the chosen computer even without project IDs', async () => {
  const other = { ...pc, id: 'two', label: '宿舍' }
  const list = mountList([pc, other], [row('甲', 10), { ...row('乙', 20), pc: other }])
  await list.get('[aria-label="按项目分组"]').trigger('click')
  const folders = list.findAll('.folder')
  expect(folders.map(f => f.text())).toEqual(['paper', 'paper'])
  expect(folders.map(f => f.attributes('aria-description'))).toEqual(['实验室电脑', '宿舍'])
  await folders[0]!.trigger('click')
  expect(list.findAll('.entry .title').map(t => t.text())).toEqual(['乙'])
  expect(folders[1]!.attributes('aria-expanded')).toBe('true')
  expect(list.findAll('.folder-line button')).toHaveLength(2)
})

it('tells several computers apart by name only when more than one is listed', () => {
  vi.useFakeTimers({ now: now * 1000 })
  const list = mountList([pc, { ...pc, id: 'two', label: '宿舍' }])
  expect(list.get('.online').text()).toBe('2 台在线')
  expect(list.findAll('.entry small').every(s => s.text() === '实验室电脑')).toBe(true)
})

it('keeps pinned chats on top, groups by ChatGPT project with loose chats last, and offers the menu', async () => {
  const list = mountList([pc], [row('新聊天', 10, 'idle', { group: '' }), row('第一章', 20, 'idle', { group: '论文' }),
    row('老的', 50 * 86400, 'idle', { group: '论文', pinned: true }), row('跑着', 30, 'running', { group: '周报' })], true)
  expect(list.findAll('.section').map(h => h.text())).toEqual(['置顶', '进行中', '最近'])
  expect(list.get('.entry').text()).toContain('老的')
  await list.get('[aria-label="按项目分组"]').trigger('click')
  expect(list.findAll('.section, .folder').map(h => h.text())).toEqual(['置顶', '项目', '论文', '周报', '最近'])
  expect(list.findAll('.entry .title').map(t => t.text())).toEqual(['老的', '第一章', '跑着', '新聊天'])
  const menus = list.findAllComponents({ name: 'ElDropdown' })
  expect(menus).toHaveLength(4)
  menus[0]!.vm.$emit('command', 'unpin')
  expect(list.emitted('manage')).toEqual([['pc', expect.objectContaining({ id: '老的' }), 'unpin']])
})

it('marks a folded project while a chat in it waits for you or runs', async () => {
  const list = mountList([pc], [row('等批准', 10, 'attention', { group: '论文', groupKey: 'a' }),
    row('在跑', 9, 'running', { group: '论文', groupKey: 'a' }), row('训练', 8, 'running', { group: '模型', groupKey: 'b' })])
  await list.setProps({ links: new Map([[pc.id, { state: { ready: true, space: { create: true, projects: [
    { key: 'a', name: '论文' }, { key: 'b', name: '模型' }, { key: 'c', name: '空' },
  ] } } } as unknown as Computer]]) })
  expect(list.findAll('.folder .live').map(e => e.attributes('aria-label'))).toEqual(['待确认', '运行中'])
  await list.get('.folder').trigger('click')
  expect(list.findAll('.folder .live').map(e => e.attributes('aria-label'))).toEqual(['运行中'])
  expect(list.find('.nested .live.attention').exists()).toBe(true)
})

it('keeps pinned and same-named desktop projects separate without putting the path in the row', async () => {
  const list = mountList([pc], [
    row('旧对话', 10, 'idle', { group: '论文', groupKey: 'a' }),
    row('主目录', 8, 'idle', { group: '论文', groupKey: 'b' }),
    row('移出项目', 7, 'idle', { group: '旧项目', groupKey: 'gone' }),
  ])
  await list.setProps({ links: new Map([[pc.id, { state: { ready: true, space: { create: true, projects: [
    { key: 'a', name: '论文', path: 'D:/旧稿/论文' },
    { key: 'b', name: '论文', path: 'D:/工作/论文', pinned: true },
    { key: 'c', name: '旧助手', hint: '/旧助手' },
  ] } } } as unknown as Computer]]) })
  expect(list.findAll('.section, .folder').map(e => e.text())).toEqual(['置顶', '论文', '项目', '论文', '旧助手', '最近'])
  expect(list.findAll('.folder-line small')).toHaveLength(0)
  expect(list.findAll('.entry .title').map(e => e.text())).toEqual(['移出项目'])
  await list.get('.folder').trigger('click')
  expect(list.get('.nested .entry .title').text()).toBe('主目录')
  await list.get('[aria-label="在「论文」中新建对话"]').trigger('click')
  expect(list.emitted('new')).toEqual([[pc.id, 'b']])
  await list.setProps({ query: '论文' })
  expect(list.findAll('.nested .entry')).toHaveLength(2)
})

it('mixes pinned chats and projects in the order of the computer', async () => {
  const list = mountList([pc], [row('甲', 10, 'idle', { group: '', pinned: true, order: 2 }), row('乙', 90, 'idle', { group: '', pinned: true, order: 0 }),
    row('丙', 5, 'idle', { group: '', pinned: true, order: 3 }), row('丁', 1, 'idle', { group: '' })])
  await list.setProps({ links: new Map([[pc.id, { state: { ready: true, space: { create: true, projects: [
    { key: 'a', name: '论文', pinned: true, order: 1 }, { key: 'b', name: '周报' },
  ] } } } as unknown as Computer]]) })
  expect(list.findAll('.section, .folder, .entry .title').map(e => e.text()))
    .toEqual(['置顶', '乙', '论文', '甲', '丙', '项目', '周报', '最近', '丁'])
  await list.get('[aria-label="按最近更新排序"]').trigger('click')
  expect(list.findAll('.entry .title').map(e => e.text())).toEqual(['乙', '甲', '丙', '丁'])
})

it('fetches the older chats of every open project, says what is missing, and leaves no hole in the list by time', async () => {
  const asked: [string, boolean][] = []
  const make = (filled: [string, boolean][] = [], more = true, fill = true) => ({
    fill: (key: string, again = false) => asked.push([key, again]),
    state: { ready: true, more, loading: false, filled: new Map(filled), space: { create: true, fill, projects: [
      { key: 'a', name: '论文' }, { key: 'b', name: '空的' }, { key: 'c', name: '只有置顶' }] } },
  } as unknown as Computer)
  const links = (...args: Parameters<typeof make>) => list.setProps({ links: new Map([[pc.id, make(...args)]]) })
  const rows = [row('刚才', 5, 'idle', { group: '' }), row('半年前', 180 * 86400, 'idle', { group: '论文', groupKey: 'a', older: true }),
    row('钉住的', 50, 'idle', { group: '只有置顶', groupKey: 'c', pinned: true })]
  const list = mountList([pc], rows)
  await links()
  const folder = (name: string) => list.findAll('.folder').find(f => f.text() === name)!
  const said = () => list.find('.vacant').exists() ? list.get('.vacant').text() : ''
  // The project of the open chat is open without a click.
  await list.setProps({ active: { pc: pc.id, thread: '半年前' } })
  expect(asked).toEqual([['a', false]])
  await folder('空的').trigger('click')
  expect(asked).toContainEqual(['b', true])
  expect(said()).toBe('正在读取…')
  await links([['b', false]])
  expect(said()).toBe('没能读取，再点一次重试')
  asked.length = 0
  await folder('空的').trigger('click')
  expect(asked).toContainEqual(['b', true])
  expect(list.emitted('new')).toBeUndefined()
  await links([['b', true]])
  expect(said()).toBe('还没有对话')
  asked.length = 0
  await links() // the list was replaced: what was fetched is gone, and asked for again
  expect(asked.map(a => a[0]).sort()).toEqual(['a', 'b'])
  expect(said()).toBe('正在读取…')
  await links([['b', true], ['c', true]])
  await folder('空的').trigger('click')
  expect(list.emitted('new')).toEqual([[pc.id, 'b']])
  // An older helper cannot fetch one project: nothing is claimed, a click starts a chat as before.
  await links([], true, false)
  expect(said()).not.toBe('正在读取…')
  await list.get('[aria-label="按最近更新排序"]').trigger('click')
  expect(list.findAll('.entry .title').map(e => e.text())).toEqual(['钉住的', '刚才'])
  await links([], false)
  expect(list.findAll('.entry .title').map(e => e.text())).toEqual(['钉住的', '刚才', '半年前'])
})
