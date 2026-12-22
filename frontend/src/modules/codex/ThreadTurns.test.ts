import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import ThreadTurns from './ThreadTurns.vue'
import type { Turn } from './handoff'

function turn(id: string, ...items: Turn['items']): Turn {
  return { id, at: new Date(2026, 11, 19, 14, 32).getTime(), items }
}

it('keeps message order, groups adjacent operations and updates a live answer in place', async () => {
  vi.setSystemTime(new Date(2026, 11, 20))
  const first = turn('first',
    { role: 'user', text: '整理周报' },
    { role: 'step', text: '执行命令' },
    { role: 'step', text: '文件变更 · 周报.md' },
    { role: 'step', text: '执行命令' },
    { role: 'assistant', text: '整理中' },
    { role: 'step', text: '联网搜索' },
  )
  const page = mount(ThreadTurns, { props: { turns: [first] } })
  expect(page.findAll('summary').map(s => s.text())).toEqual(['过程：3 个操作（执行命令 2、文件变更 1）', '过程：1 个操作（联网搜索 1）'])
  const detail = page.get<HTMLDetailsElement>('details')
  expect(detail.element.open).toBe(false)
  detail.get('summary').element.click()
  const update = turn('next', { role: 'user', text: '继续' }, { role: 'assistant', text: '已整理' })
  await page.setProps({ turns: [first, update] })
  expect(detail.element.open).toBe(true)
  expect(page.findAll('li').map(li => li.text())).toEqual(['执行命令', '文件变更 · 周报.md', '执行命令', '联网搜索'])
  expect(page.findAll('p').map(p => p.text())).toEqual(['整理周报', '整理中', '继续', '已整理'])
  vi.useRealTimers()
  expect(page.findAll('.date').map(d => d.text())).toEqual(['2026-12-19 14:32'])
  expect(page.findAll('[aria-label="Codex"]')).toHaveLength(2)
  await page.setProps({ turns: [] })
  expect(page.text()).toBe('')
})

it('formats answers like web chat while keeping typed Markdown literal', () => {
  const text = '**结果**\n\n- 第一组'
  const record = turn('report', { role: 'user', text }, { role: 'assistant', text })
  const page = mount(ThreadTurns, { props: { turns: [record] } })
  expect(page.get('.question').text()).toBe(text)
  expect(page.get('.answer strong').text()).toBe('结果')
  expect(page.get('.answer li').text()).toBe('第一组')
})

it('renders only expanded CSVs, preserving literal text, plus signs and quoted newlines', async () => {
  const hostile = '<img src="https://test.invalid/"><script>alert(1)</script>'
  const record = turn('csv',
    { role: 'user', text: hostile },
    { role: 'assistant', text: hostile },
    { role: 'csv', name: hostile, text: '+1,"a,b"\r\n+2,"a\nb"\r\n+3,=1+2' },
    { role: 'csv', name: '周报.csv', text: '--- /dev/null\n+++ b/周报.csv\n@@ -0,0 +1,2 @@\n+已提交,15\n+请假,1\n' },
    { role: 'csv', name: '宽表.csv', text: hostile + ','.repeat(25) },
  )
  const page = mount(ThreadTurns, { props: { turns: [record] } })
  expect(page.findAll('script, iframe, embed')).toHaveLength(0)
  // Only plain http(s) links the page builds itself, opened in a new tab.
  expect(page.findAll('a').every(a => /^https:\/\//.test(a.attributes('href')!) && a.attributes('rel') === 'noopener noreferrer')).toBe(true)
  expect(page.findAll('img')).toHaveLength(0)
  expect(page.findAll('p').map(p => p.text())).toEqual([hostile, hostile])
  expect(page.find('table, pre').exists()).toBe(false)
  for (const card of page.findAll<HTMLDetailsElement>('details')) {
    card.element.open = true
    await card.trigger('toggle')
  }
  expect(page.get('pre').text()).toContain(hostile)
  expect(page.findAll('script, iframe, embed')).toHaveLength(0)
  // Only plain http(s) links the page builds itself, opened in a new tab.
  expect(page.findAll('a').every(a => /^https:\/\//.test(a.attributes('href')!) && a.attributes('rel') === 'noopener noreferrer')).toBe(true)
  expect(page.findAll('td').map(td => td.text())).toEqual(['+1', 'a,b', '+2', 'a\nb', '+3', '=1+2', '已提交', '15', '请假', '1'])
  const card = page.get<HTMLDetailsElement>('details')
  card.element.open = false
  await card.trigger('toggle')
  expect(page.findAll('td')).toHaveLength(4)
})
