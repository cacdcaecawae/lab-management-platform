import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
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
    { role: 'step', text: '执行命令', status: 'failed', exitCode: 3, durationMs: 1200 },
    { role: 'step', text: '文件变更 · 周报.md' },
    { role: 'step', text: '执行命令' },
    { role: 'assistant', text: '整理中' },
    { role: 'step', text: '联网搜索' },
  )
  const page = mount(ThreadTurns, { props: { turns: [first] }, global: { plugins: [ElementPlus] } })
  expect(page.findAll('summary').map(s => s.text())).toEqual(['3 项操作 1 项失败', '1 项操作'])
  const detail = page.get<HTMLDetailsElement>('details')
  expect(detail.element.open).toBe(false)
  detail.get('summary').element.click()
  const update = turn('next', { role: 'user', text: '继续' }, { role: 'assistant', text: '已整理' })
  await page.setProps({ turns: [first, update] })
  expect(detail.element.open).toBe(true)
  expect(page.findAll('li').map(li => li.text())).toEqual(['终端命令失败 · 退出码 3 · 1.2 s', '文件变更 · 周报.md', '终端命令', '联网搜索'])
  expect(page.findAll('p').map(p => p.text())).toEqual(['整理周报', '整理中', '继续', '已整理'])
  vi.useRealTimers()
  expect(page.findAll('.date').map(d => d.text())).toEqual(['2026-12-19 14:32'])
  expect(page.findAll('[aria-label="Codex"]')).toHaveLength(2)
  await page.setProps({ turns: [] })
  expect(page.text()).toBe('')
})

it('keeps command details expanded while live steps finish and opens only offered pictures', async () => {
  const image = { id: 'image', name: 'out/plot.png' }
  const row = turn('live', { role: 'step', activity: 'command', status: 'inProgress', text: '读取 记录.md', detail: 'Get-Content' },
    { role: 'step', activity: 'command', text: '运行 Python', detail: 'python' },
    { role: 'step', activity: 'image', text: 'plot.png', ref: image.id },
    { role: 'step', activity: 'image', text: '查看图片' },
    { role: 'assistant', text: '分析完成。' })
  const page = mount(ThreadTurns, { props: { turns: [{ ...row, files: [image] }], live: true }, global: { plugins: [ElementPlus] } })
  const groups = page.findAll<HTMLDetailsElement>('.steps')
  expect(groups.map(g => g.get('.heading').text())).toEqual(['2 条命令 进行中', '2 张图片'])
  groups[0]!.get('summary').element.click()
  groups[0]!.get<HTMLElement>('li summary').element.click()
  const [first, ...rest] = row.items
  await page.setProps({ turns: [{ ...row, files: [image], items: [
    { ...first!, status: 'completed', exitCode: 0, durationMs: 207 }, ...rest,
  ] }], live: false })
  expect(groups[0]!.element.open).toBe(true)
  expect(groups[0]!.get<HTMLDetailsElement>('li details').element.open).toBe(true)
  expect(groups[0]!.text()).toContain('已完成 · 207 ms')
  expect(groups[0]!.get('pre').text()).toBe('Get-Content')
  expect(groups[0]!.text()).not.toContain('进行中')
  expect(groups[1]!.findAll('button')).toHaveLength(1)
  await groups[1]!.get('button').trigger('click')
  expect(page.emitted('preview')).toEqual([[image]])
})

it('formats answers like web chat while keeping typed Markdown literal', () => {
  const text = '**结果**\n\n- 第一组'
  const record = turn('report', { role: 'user', text }, { role: 'assistant', text })
  const page = mount(ThreadTurns, { props: { turns: [record] }, global: { plugins: [ElementPlus] } })
  expect(page.get('.question').text()).toBe(text)
  expect(page.get('.answer strong').text()).toBe('结果')
  expect(page.get('.answer li').text()).toBe('第一组')
})

it('opens only exact local links offered for this turn, even with duplicate basenames', async () => {
  const first = { id: 'a', name: '甲/code.py', refs: ['甲/code.py:7'] }
  const second = { id: 'b', name: '乙/code.py', refs: ['乙/code.py:12:5'] }
  const answer = { role: 'assistant', text: '[源代码](<乙/code.py:12:5>) [其他](丙/code.py)' } as const
  const page = mount(ThreadTurns, { props: { turns: [
    { ...turn('one', answer), files: [first, second] }, turn('two', answer),
  ] }, global: { plugins: [ElementPlus] } })
  expect(page.findAll('.open-file')).toHaveLength(1)
  expect(page.findAll('.file-ref')).toHaveLength(3)
  await page.get('.open-file').trigger('click')
  expect(page.emitted('preview')).toEqual([[second]])
})

it('puts each desktop result in place once and never resolves a missing handle from another turn', async () => {
  const doc = { id: 'word', name: '计算 (二)/总结.docx' }
  const pdf = { id: 'pdf', name: '计算 (二)/总结_v2.pdf' }
  const first = turn('result', { role: 'assistant', text: '报告完成。' },
    { role: 'attachment', text: doc.name, ref: doc.id }, { role: 'assistant', text: '另附 PDF。' },
    { role: 'attachment', text: pdf.name, ref: pdf.id }, { role: 'attachment', text: doc.name, ref: doc.id })
  const page = mount(ThreadTurns, { props: { turns: [
    { ...first, files: [pdf, doc] },
    turn('no-access', { role: 'attachment', text: '总结.docx', ref: doc.id, note: '请授权' }),
    turn('older', { role: 'assistant', text: ':codex-file-citation{path="D:/旧项目/总结.docx" purpose="output"}' }),
  ] }, global: { plugins: [ElementPlus] } })
  const cards = page.findAll('.file-card')
  expect(cards.map(c => c.attributes('title'))).toEqual([doc.name, pdf.name])
  expect(page.findAll('.turn:first-child .answer, .turn:first-child .file-card').map(el => el.classes()[0]))
    .toEqual(['answer', 'file-card', 'answer', 'file-card'])
  expect(page.get('.pending-file').text()).toContain('请授权')
  expect(page.text()).not.toContain('codex-file-citation')
  expect(page.text()).toContain('更新电脑助手')
  await cards[1]!.trigger('click')
  expect(page.emitted('preview')).toEqual([[pdf]])
  const code = ':codex-file-citation{path="demo.pdf" purpose="output"}'
  await page.setProps({ turns: [turn('code', { role: 'assistant', text: '```\n' + code + '\n```' })] })
  expect(page.text()).toContain(code)
  expect(page.find('.file-card').exists()).toBe(false)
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
  const page = mount(ThreadTurns, { props: { turns: [record] }, global: { plugins: [ElementPlus] } })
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

const step = (text: string) => ({ role: 'step', activity: 'command', status: 'completed', text }) as const
it('folds what led to an answer into one line, keeps questions in place and copies what is shown', async () => {
  const copy = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copy } })
  const chart = { id: 'c', name: 'out/图.png' }
  const row = { ...turn('one', { role: 'user', text: '算一下' }, { role: 'assistant', text: '我先看看数据' }, step('读取'), { role: 'user', text: '用新数据' },
    { role: 'assistant', text: '换成新数据' }, { role: 'attachment', text: '图.png', ref: 'c' }, step('计算'), step('绘图'), { role: 'assistant', text: '结论：42' }), ms: 141_000, files: [chart] }
  const page = mount(ThreadTurns, { props: { turns: [row], working: true, canQuote: true }, global: { plugins: [ElementPlus] } })
  expect(page.find('.process').exists()).toBe(false)
  await page.setProps({ working: false })
  expect(page.findAll('.process').map(b => b.text())).toEqual(['处理过程 · 1 步', '处理过程 · 2 步 · 用时 2 分 21 秒'])
  expect(page.findAll('.question').map(p => p.text())).toEqual(['算一下', '用新数据'])
  expect(page.text()).not.toContain('我先看看数据')
  expect(page.findAll('.file-card')).toHaveLength(1) // named only in the folded part, still a result
  await page.get('[aria-label="复制回答"]').trigger('click')
  expect(copy).toHaveBeenCalledWith('结论：42')
  await page.findAll('.process')[1]!.trigger('click')
  expect(page.text()).toContain('换成新数据')
  await page.get('[aria-label="复制回答"]').trigger('click')
  expect(copy).toHaveBeenLastCalledWith('换成新数据\n\n图.png\n\n结论：42')
  await page.get('[aria-label="引用回答"]').trigger('click')
  expect(page.emitted('quote')).toEqual([['结论：42']])
  // One group of steps is a line already, and a turn without an answer keeps everything in sight.
  await page.setProps({ turns: [turn('two', step('读取'), { role: 'assistant', text: '好了' }), turn('three', { role: 'assistant', text: '先查' }, step('读取'))] })
  expect(page.find('.process').exists()).toBe(false)
  vi.unstubAllGlobals()
})

it('does not fold a turn under somebody who reads further up in it', async () => {
  const row = turn('one', { role: 'assistant', text: '第一步' }, step('读取'), { role: 'assistant', text: '结论' })
  const page = mount(ThreadTurns, { props: { turns: [row], working: true, reading: true }, global: { plugins: [ElementPlus] } })
  await page.setProps({ working: false })
  expect(page.text()).toContain('第一步')
  await page.setProps({ reading: false })
  expect(page.text()).toContain('第一步')
})

it('keeps open what is being read when the next turn starts at once, tables outside the fold and one card for a file', async () => {
  const report = { id: 'r', name: 'out/报告.pdf' }
  const first = { ...turn('one', { role: 'attachment', text: '报告.pdf', ref: 'r' }, step('读取'), { role: 'csv', text: '1,2', name: '表.csv' }, step('计算'),
    { role: 'assistant', text: '完成' }, { role: 'attachment', text: '报告.pdf', ref: 'r' }), files: [report] }
  const next = turn('two', { role: 'user', text: '继续' })
  const page = mount(ThreadTurns, { props: { turns: [first], working: true }, global: { plugins: [ElementPlus] } })
  await page.setProps({ turns: [first, next] })
  expect(page.findAll('.process')).toHaveLength(0) // two single groups of steps are one line each already
  expect(page.find('.report').exists()).toBe(true)
  expect(page.findAll('.file-card')).toHaveLength(1)
  const long = turn('three', { role: 'assistant', text: '第一步' }, step('读取'), { role: 'assistant', text: '结论' })
  await page.setProps({ turns: [long], reading: true })
  await page.setProps({ turns: [long, next] })
  expect(page.text()).toContain('第一步')
})

it('shows everything again when a folded turn goes on with the same items', async () => {
  const items = [{ role: 'user', text: '算' } as const, { role: 'assistant', text: '先看数据' } as const, step('读取'), { role: 'assistant', text: '好了' } as const]
  const page = mount(ThreadTurns, { props: { turns: [{ id: 'one', at: 0, items }] }, global: { plugins: [ElementPlus] } })
  expect(page.text()).not.toContain('先看数据')
  await page.setProps({ turns: [{ id: 'one', at: 0, items: [...items, step('再算')] }] }) // another program goes on
  expect(page.find('.process').exists()).toBe(false)
  expect(page.text()).toContain('先看数据')
  await page.setProps({ turns: [{ id: 'one', at: 0, items }], working: true }) // a subagent asks after the end
  expect(page.text()).toContain('先看数据')
})

it('works a finished turn out once, however long the next one streams', async () => {
  const done = turn('done', { role: 'assistant', text: '第一步' }, step('读取'), { role: 'assistant', text: '结论' })
  const page = mount(ThreadTurns, { props: { turns: [done, turn('live', { role: 'assistant', text: '一' })], live: true, working: true }, global: { plugins: [ElementPlus] } })
  const steps = done.items[1]!
  let read = 0
  Object.defineProperty(done.items, 1, { get: () => { read++; return steps } })
  for (const text of ['一二', '一二三', '一二三四']) await page.setProps({ turns: [done, turn('live', { role: 'assistant', text })] })
  expect(read).toBe(0)
  expect(page.text()).toContain('一二三四')
  await page.get('.process').trigger('click')
  expect(read).toBeGreaterThan(0)
  expect(page.text()).toContain('第一步')
})
