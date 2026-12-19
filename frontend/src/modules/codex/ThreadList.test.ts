import { afterEach, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ThreadList from './ThreadList.vue'
import type { Computer } from './computer'

afterEach(() => vi.useRealTimers())

const pc = { id: 'pc', label: '实验室电脑', online: true, seen_at: null }
const now = new Date('2026-12-19T12:00:00Z').getTime() / 1000
const row = (id: string, ago: number, state: 'idle' | 'running' | 'attention' = 'idle') =>
  ({ pc, row: { id, title: id, project: 'paper', updated: now - ago, state } })
const mountList = (computers = [pc]) => mount(ThreadList, {
  props: {
    computers, filter: '', busy: false, query: '',
    links: new Map(computers.map(c => [c.id, { state: { ready: true, problem: '', loading: false, more: false } } as unknown as Computer])),
    rows: [row('跑着', 30, 'running'), row('等我', 90, 'attention'), row('刚才', 20), row('上午', 3 * 3600), row('前天', 2 * 86400 + 60), row('上月', 40 * 86400)],
  },
  global: { plugins: [ElementPlus] },
})

it('names the computer with a green online tag, puts live conversations first and dates the rest relatively', () => {
  vi.useFakeTimers({ now: now * 1000 })
  const list = mountList()
  expect(list.get('.name').text()).toBe('实验室电脑')
  expect(list.get('.online').text()).toBe('在线')
  expect(list.get('.el-tag--success').text()).toBe('在线')
  expect(list.findAll('.section').map(h => h.text())).toEqual(['进行中', '最近'])
  expect(list.findAll('.entry').map(e => e.text())).toEqual(['跑着', '等我', '刚才刚刚', '上午3 小时前', '前天2 天前', '上月11/9'])
  expect(list.findAll('.live').map(s => s.attributes('aria-label'))).toEqual(['运行中', '待确认'])
  expect(list.text()).not.toContain('paper')
})

it('groups by folder with the chats under it, and folds a folder', async () => {
  const list = mountList()
  await list.get('[aria-label="按文件夹分组"]').trigger('click')
  const folder = list.get('.dir .folder')
  expect(folder.text()).toBe('paper')
  expect(list.findAll('.dir .entry.nested')).toHaveLength(6)
  await folder.trigger('click')
  expect(folder.attributes('aria-expanded')).toBe('false')
  expect(list.findAll('.entry')).toHaveLength(0)
})

it('tells several computers apart by name only when more than one is listed', () => {
  vi.useFakeTimers({ now: now * 1000 })
  const list = mountList([pc, { ...pc, id: 'two', label: '宿舍' }])
  expect(list.get('.online').text()).toBe('2 台在线')
  expect(list.findAll('.entry small').every(s => s.text() === '实验室电脑')).toBe(true)
})
