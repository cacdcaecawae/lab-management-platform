import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import AnswerText from './AnswerText.vue'

afterEach(() => vi.unstubAllGlobals())

const render = (text: string, live = false) => mount(AnswerText, { props: { text, live }, global: { plugins: [ElementPlus] } })

it('typesets inline and display math without parsing money, escaped symbols or code', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const raw = '\\[\n\\begin{pmatrix}a & b \\\\ c & d\\end{pmatrix}\n\\]'
  const page = render('花费 $10 到 $20，计算 $v^2$ 与 \\(x_i\\)，保留 `$x$` 和 \\$5。\n' + raw + '\n```\n$$a$$\n```')
  expect(page.findAll('.inline-math math')).toHaveLength(2)
  expect(page.get('p').text()).toContain('$10 到 $20')
  expect(page.get('code').text()).toBe('$x$')
  expect(page.get('pre').text()).toBe('$$a$$')
  expect(page.find('.formula math mtable').exists()).toBe(true)
  await page.get('button[aria-label="复制 LaTeX"]').trigger('click')
  await flushPromises()
  expect(writeText).toHaveBeenCalledWith(raw)
  page.unmount()
})

it('keeps prices beside Chinese punctuation separate from the next inline expression', () => {
  const page = render('价格 $10、$20，公式为$x^2$。单价 $12.50每件，计算$2x+1$。')
  expect(page.get('p').text()).toContain('价格 $10、$20，公式为')
  expect(page.get('p').text()).toContain('单价 $12.50每件，计算')
  expect(page.findAll('math annotation').map(n => n.text())).toEqual(['x^2', '2x+1'])
  page.unmount()
})

it('ends a display formula at its closing mark, whatever follows on that line', () => {
  const page = render('\\[ x = 1 \\]。\n中间一段\n\\[\ny = 2\n\\]\n$$E=mc^2$$，其中 $c$ 是光速。\n**能量 $E$ 守恒**')
  expect(page.findAll('math annotation').map(n => n.text())).toEqual(['x = 1', 'y = 2', 'E=mc^2', 'c', 'E'])
  expect(page.findAll('p').map(n => n.text().slice(0, 4))).toEqual(['中间一段', '，其中 ', '能量 E'])
  page.unmount()
})

it('preserves TeX norm bars and matrix rows in a table while unescaping plain cell text', () => {
  const page = render(String.raw`|说明|式子|
|---|---|
|A \| B|$\|x\|$|
|矩阵|\(\begin{matrix}1&2\\3&4\end{matrix}\)|
|$10|$x^2$|
|绝对值|$|x|$|`)
  expect(page.findAll('td')).toHaveLength(8)
  expect(page.findAll('td')[4]!.text()).toBe('$10')
  expect(page.get('td').text()).toBe('A | B')
  expect(page.get('math annotation').text()).toBe(String.raw`\|x\|`)
  expect(page.findAll('math mtr')).toHaveLength(2)
  page.unmount()
})

it('waits for streamed formulas and wraps a text sum without changing real math', async () => {
  const page = render('推导\n\\[\n\\boxed{\\text{减少搬运}', true)
  expect(page.get('.pending-formula').text()).toBe('')
  expect(page.text()).not.toContain('boxed')
  await page.setProps({ text: '推导\n\\[\n\\boxed{\\text{减少搬运}\\quad+\\quad\\text{复用算子}\n+\\text{减少访存}}\n\\]' })
  expect(page.findAll('.term').map(n => n.text())).toEqual(['减少搬运', '+复用算子', '+减少访存'])
  await page.setProps({ text: '推导\n$$\\boxed{x + y}$$', live: false })
  expect(page.get('.formula math').text()).toContain('x')
  await page.setProps({ text: '推导\n\\[\n未闭合' })
  expect(page.text()).toContain('未闭合')
  page.unmount()
})

it('keeps unsafe TeX commands inert and falls back to the complete original for bad input', () => {
  const page = render('$$\\href{javascript:alert(1)}{click}$$\n$$\\includegraphics{https://example.org/a}$$\n$$\\bad{<img onerror=alert(1)>}$$')
  expect(page.find('a, img, script, iframe, [onerror]').exists()).toBe(false)
  expect(page.text()).toContain('$$\\bad{<img onerror=alert(1)>}$$')
  page.unmount()
})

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
