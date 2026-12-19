import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import AnswerText from './AnswerText.vue'

afterEach(() => vi.unstubAllGlobals())

const render = (text: string, live = false) => mount(AnswerText, { props: { text, live }, global: { plugins: [ElementPlus] } })

it('labels a fenced code block with its language, colours it and copies the code as written', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const code = 'x = 1  # 注释\nprint("**不是加粗**")'
  const wrapper = render('看这段：\n```python title\n' + code + '\n```\n完')
  expect(wrapper.get('.code-head').text()).toBe('python')
  expect(wrapper.get('pre').text()).toBe(code)
  expect(wrapper.get('pre .comment').text()).toBe('# 注释')
  expect(wrapper.get('pre .string').text()).toBe('"**不是加粗**"')
  expect(wrapper.find('pre strong').exists()).toBe(false)
  await wrapper.get('button[aria-label="复制代码"]').trigger('click')
  await flushPromises()
  expect(writeText).toHaveBeenCalledWith(code)
  expect(wrapper.text()).toContain('完')
  wrapper.unmount()
})

it('keeps a code block without a language plain', () => {
  const wrapper = render('```\nif x: 1\n```')
  expect(wrapper.get('.code-head').text()).toBe('')
  expect(wrapper.find('pre span').exists()).toBe(false)
  wrapper.unmount()
})

it('hides markers the model has not closed yet only while the answer is arriving', () => {
  const live = render('结论：\n应力为 **52', true)
  expect(live.get('strong').text()).toBe('52')
  expect(live.text()).not.toContain('*')
  for (const [text, shown] of [['应力为 **', '应力为'], ['用 `np.', '用 np.'], ['已 **完成** 再看 `a', '已 完成 再看 a'], ['2 * 3 = *', '2 * 3 =']]) {
    expect(render(text!, true).text()).toBe(shown)
  }
  const table = render('|编号|值|\n|---|---|\n|A|52|\n|B|2', true)
  expect(table.findAll('td').map(cell => cell.text())).toEqual(['A', '52'])
  expect(table.text()).not.toContain('|')
  expect(render('|编号|值|\n|--', true).text()).toBe('')
  expect(render('应力为 **52').text()).toBe('应力为 **52')
  expect(render('|B|2').text()).toBe('|B|2')
  live.unmount()
})

it('links only http(s) addresses, named or bare, in a new tab and without trailing punctuation', () => {
  const wrapper = render('[查看预报](https://www.weather.com.cn/a.shtml)，另见 https://example.org/p?q=1。\n' +
    '[坏链接](javascript:alert(1)) `https://in.code` **https://bold.example**')
  const links = wrapper.findAll('a')
  expect(links.map(a => [a.text(), a.attributes('href')])).toEqual([
    ['查看预报', 'https://www.weather.com.cn/a.shtml'], ['https://example.org/p?q=1', 'https://example.org/p?q=1'],
  ])
  expect(links.every(a => a.attributes('target') === '_blank' && a.attributes('rel') === 'noopener noreferrer')).toBe(true)
  expect(wrapper.find('a[href^="javascript"]').exists()).toBe(false)
  expect(wrapper.findAll('.file-ref').map(f => [f.text(), f.attributes('title')])).toEqual([['坏链接', 'javascript:alert(1)']])
  expect(wrapper.get('code').text()).toBe('https://in.code')
  expect(wrapper.get('strong').text()).toBe('https://bold.example')
  wrapper.unmount()
})

it('keeps parentheses that belong to an address and leaves the ones around it', () => {
  const wrapper = render('[应力](https://en.wikipedia.org/wiki/Stress_(mechanics)) 见 https://en.wikipedia.org/wiki/Strain_(mechanics)，' +
    '原文（https://example.org/paper）和 (https://example.org/note).')
  expect(wrapper.findAll('a').map(a => a.attributes('href'))).toEqual([
    'https://en.wikipedia.org/wiki/Stress_(mechanics)', 'https://en.wikipedia.org/wiki/Strain_(mechanics)',
    'https://example.org/paper', 'https://example.org/note',
  ])
  expect(wrapper.text()).toContain('(https://example.org/note).')
  wrapper.unmount()
})

it('shows a file Codex cites on the computer by its name only', () => {
  const wrapper = render('改了 [DeviceTask.vue](F:\work\DeviceTask.vue:12) 和 [说明.md](<E:\my docs\说明.md>)。')
  expect(wrapper.find('a').exists()).toBe(false)
  expect(wrapper.findAll('.file-ref').map(f => [f.text(), f.attributes('title')])).toEqual([
    ['DeviceTask.vue', 'F:\work\DeviceTask.vue:12'], ['说明.md', 'E:\my docs\说明.md'],
  ])
  expect(wrapper.text()).toBe('改了 DeviceTask.vue 和 说明.md。')
  wrapper.unmount()
})

it('turns consecutive bullet or numbered lines into one list each', () => {
  const wrapper = render('天气：\n- **天气**：晴\n- 风力：3～4级\n\n步骤：\n2. 先保存\n3. 再重启\n* 另一组')
  expect(wrapper.findAll('ul').map(u => u.findAll('li').map(li => li.text()))).toEqual([['天气：晴', '风力：3～4级'], ['另一组']])
  const ol = wrapper.get('ol')
  expect(ol.attributes('start')).toBe('2')
  expect(ol.findAll('li').map(li => li.text())).toEqual(['先保存', '再重启'])
  expect(wrapper.get('li strong').text()).toBe('天气')
  expect(wrapper.text()).not.toContain('•')
  wrapper.unmount()
})
