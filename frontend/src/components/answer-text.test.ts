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
  expect(page.findAll('p').map(n => n.text().slice(0, 4))).toEqual(['中间一段', '，其中 '])
  expect(page.findAll('p')[1]!.text()).toMatch(/是光速。\n能量/)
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
    ['https://bold.example', 'https://bold.example'],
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

it('nests what is indented under a list item, and copies a code block there without the indentation', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const page = render('1. 修改中继\n   - 增加心跳\n     - 十秒一次\n   ```python\n   def f():\n       return 1\n   ```\n\n2. 修改助手\n\n- [x] 已跑通\n- [ ] 待对照\n\n之后')
  expect(page.findAll('.answer > *').map(n => n.element.tagName)).toEqual(['OL', 'UL', 'P'])
  expect(page.findAll('ol > li')).toHaveLength(2)
  expect(page.get('ol > li > ul > li > ul > li').text()).toBe('十秒一次')
  expect(page.findAll('li.task input').map(n => (n.element as HTMLInputElement).checked)).toEqual([true, false])
  await page.get('button[aria-label="复制代码"]').trigger('click')
  await flushPromises()
  expect(writeText).toHaveBeenCalledWith('def f():\n    return 1')
  page.unmount()
  // Models indent a nested list by four and the code after it by two.
  const mixed = render('- 步骤\n    - 说明\n\n  ```python\n  if True:\n    print(1)\n  ```')
  expect(mixed.get('li > ul > li').text()).toBe('说明')
  expect(mixed.get('pre').text()).toBe('if True:\n  print(1)')
  mixed.unmount()
})

it('reads marks inside bold and link names, and leaves products and snake_case alone', () => {
  const page = render('**改了 `a.py`** 与 [`b.py`](b.py)，*强调* 和 ~~旧方案~~，![图](out/a.png)\n' +
    '2 * 3 * 4 = 24，x*y*z，snake_case_name，__init__，报告_v2_最终.docx\n列一 | 列二\n--- | ---\n1 | 2')
  expect(page.findAll('strong code, .file-ref code').map(n => n.text())).toEqual(['a.py', 'b.py'])
  expect(page.findAll('em').map(n => n.text())).toEqual(['强调'])
  expect(page.get('del').text()).toBe('旧方案')
  expect(page.get('p').text()).not.toContain('!')
  expect(page.get('p').text().split('\n')[1]).toBe('2 * 3 * 4 = 24，x*y*z，snake_case_name，__init__，报告_v2_最终.docx')
  expect(page.findAll('td').map(n => n.text())).toEqual(['1', '2'])
  page.unmount()
})

it('keeps a quote in one piece, with its lists, code and inner quotes', async () => {
  const page = render('> 优先开展四组实验。\n>\n> 1. **消融实验**。说明\n>    - 常规计算\n> 2. 步长实验\n>\n> ```js\n> let a = 1\n> ```\n>\n> > 内层引用\n>\n> 保留原始记录。\n\n后文\n>\n> 第二段')
  const quotes = page.findAll('.answer > blockquote')
  expect(quotes).toHaveLength(2)
  expect([...quotes[0]!.element.children].map(n => n.tagName)).toEqual(['P', 'OL', 'DIV', 'BLOCKQUOTE', 'P'])
  expect(quotes[0]!.findAll('ol > li')).toHaveLength(2)
  expect(quotes[0]!.get('ol ul li').text()).toBe('常规计算')
  expect(quotes[0]!.get('pre').text()).toBe('let a = 1')
  expect(quotes[0]!.get('blockquote').text()).toBe('内层引用')
  expect(quotes[1]!.text()).toBe('第二段')
  expect(page.text()).not.toContain('>')
  // The line still being written is settled inside a quote too.
  await page.setProps({ text: '> 结论是 **52', live: true })
  expect(page.get('blockquote strong').text()).toBe('52')
  page.unmount()
})

// What the reader gets, without attributes: compared with the parser of ChatGPT's desktop app.
const shape = (text: string) => {
  const page = render(text), html = page.get('.answer').element.innerHTML
  page.unmount()
  return html.replace(/<!--.*?-->/g, '').replace(/<svg.*?<\/svg>/g, '').replace(/<(\w+)[^>]*>/g, '<$1>')
}
it.each([
  ['a line break stays inside its paragraph', '第一行。\n第二行。\n\n第三段。', '<p>第一行。\n第二行。</p><p>第三段。</p>'],
  ['bold across a line break', '**很长的结论，\n分成两行**，继续。', '<p><strong>很长的结论，\n分成两行</strong>，继续。</p>'],
  ['a line break tag, and no other tag', '甲<br>乙<br/><b>丙</b>', '<p>甲<br>乙<br>&lt;b&gt;丙&lt;/b&gt;</p>'],
  ['an item continued at the margin', '- 第一项很长，\n继续。\n- 第二项\n\n后文', '<ul><li>第一项很长，\n继续。</li><li>第二项</li></ul><p>后文</p>'],
  ['a block that starts beside the mark', '- ### 标题\n  内容\n- > 引用\n- - 甲', '<ul><li><h3>标题</h3><p>内容</p></li><li><blockquote><p>引用</p></blockquote></li><li><ul><li>甲</li></ul></li></ul>'],
  ['a tab nests', '- 甲\n\t- 乙', '<ul><li>甲<ul><li>乙</li></ul></li></ul>'],
  ['a new kind of mark, a new list', '1) 甲\n2) 乙\n\n1. 丙', '<ol><li>甲</li><li>乙</li></ol><ol><li>丙</li></ol>'],
  ['a year is not a list', '发生在\n2025. 之后再说', '<p>发生在\n2025. 之后再说</p>'],
  ['a quote without a space, and one inside', '>外层\n>> 内层', '<blockquote><p>外层</p><blockquote><p>内层</p></blockquote></blockquote>'],
  ['a comparison is not a quote', '>50 dB 的峰', '<p>&gt;50 dB 的峰</p>'],
  ['rules', '上\n\n* * *\n\n___', '<p>上</p><hr><hr>'],
  ['headings', '总标题\n===\n结论\n---\n ## 关于 C#\n### 尾巴 ##', '<h3>总标题</h3><h3>结论</h3><h3>关于 C#</h3><h3>尾巴</h3>'],
  ['an address in angle brackets or before a Chinese bracket', '<https://a.example/b> 与 https://a.example/c（中文版）', '<p><a>https://a.example/b</a> 与 <a>https://a.example/c</a>（中文版）</p>'],
  ['brackets, marks, a title and a picture in a link', '[数组 a[0]](https://a.example) [**文档**](https://a.example "说明") [![状态](https://a.example/b.svg)](https://a.example/ci)', '<p><a>数组 a[0]</a> <a><strong>文档</strong></a> <a>状态</a></p>'],
  ['the parameters of an address as they are', '[x](https://a.example/?q=1&region=cn&copy=2&amp;b=3)', '<p><a>x</a></p>'],
  ['no link inside a link', '[https://a.example/b](https://a.example/b)', '<p><a>https://a.example/b</a></p>'],
  ['a picture without a name', '![](out/a.png)', '<p><span>a.png</span></p>'],
  ['escaped marks but not a path', '\\*注：1\\. 甲 snake\\_case，C:\\work\\_build', '<p>*注：1. 甲 snake_case，C:\\work\\_build</p>'],
  ['entities, but not in code', 'a &lt; b &amp;&amp; c&#39; `&lt;`', "<p>a &lt; b &amp;&amp; c' <code>&amp;lt;</code></p>"],
  ['code before bold', '2**10 次，用 `a**b`\n\n**使用 `**kwargs`**', '<p>2**10 次，用 <code>a**b</code></p><p><strong>使用 <code>**kwargs</code></strong></p>'],
  ['Python arguments are not bold', '参数 **kwargs 和 **args 都可以', '<p>参数 **kwargs 和 **args 都可以</p>'],
  ['bold italics', '***重点*** 与 *斜体 **重点** 结束*', '<p><strong><em>重点</em></strong> 与 <em>斜体 <strong>重点</strong> 结束</em></p>'],
  ['longer fences of inline code', '```npm ci```\n\n``a`b``', '<p><code>npm ci</code></p><p><code>a`b</code></p>'],
  ['shell variables and prices are not formulas', '$HOME/$USER 与 $JAVA_HOME/bin:$PATH，$20/月', '<p>$HOME/$USER 与 $JAVA_HOME/bin:$PATH，$20/月</p>'],
])('lays out %s', (_, text, html) => expect(shape(text)).toBe(html))

it('ends a formula before a word or a unit', () => {
  const page = render('第 $n$th 个，$x$ 与 $\\alpha$-phase，$5$MHz，$E$GPa，$EI/L$MPa')
  expect(page.findAll('math annotation').map(n => n.text())).toEqual(['n', 'x', '\\alpha', '5', 'E', 'EI/L'])
  page.unmount()
})

it('keeps the answer after a code block that opens beside a list mark', () => {
  const page = render('- ```bash\n  npm ci\n  ```\n- 下一项\n\n后文')
  expect(page.get('pre').text()).toBe('npm ci')
  expect(page.findAll('.answer > ul > li').map(n => n.text())).toEqual([expect.stringContaining('npm ci'), '下一项'])
  expect(page.get('.answer > p').text()).toBe('后文')
  page.unmount()
})

it('aligns the columns of a table and keeps code with $, | and \\ in its own cell', () => {
  const page = render('| 项 | 数值 | 居中 |\n|:---|---:|:---:|\n| `$a` | `$b` | `\\\\\\\\server\\\\share` |\n| $20 | 共$n$个 | `a \\| b` |')
  expect(page.findAll('th').map(n => (n.element as HTMLElement).style.textAlign)).toEqual(['', 'right', 'center'])
  expect(page.findAll('td').map(n => (n.element as HTMLElement).style.textAlign)).toEqual(['', 'right', 'center', '', 'right', 'center'])
  expect(page.findAll('td code').map(n => n.text())).toEqual(['$a', '$b', '\\\\\\\\server\\\\share', 'a | b'])
  expect(page.findAll('td')[3]!.text()).toBe('$20')
  expect(page.findAll('math')).toHaveLength(1)
  page.unmount()
})

it('opens the address of a link as it was written', () => {
  const page = render('[x](https://a.example/?q=1&region=cn&timestamp=2&copy=3&amp;b=4)')
  expect(page.get('a').attributes('href')).toBe('https://a.example/?q=1&region=cn&timestamp=2&copy=3&b=4')
  page.unmount()
})

it('keeps the tabs of code in a list item', () => {
  const page = render('- Makefile：\n  ```make\n  all:\n  \tgcc a.c\n  ```\n- 乙\n\t- 丙\n\n\t  ```make\n\t  all:\n\t  \tgcc\n\t  ```')
  expect(page.findAll('pre').map(n => n.element.textContent)).toEqual(['all:\n\tgcc a.c', 'all:\n\tgcc'])
  page.unmount()
})

it('closes an open mark only on the line still being written', () => {
  const page = render('共 2**10 个点。\n第二行 `x，\n第三行 **52', true)
  expect(page.findAll('strong').map(n => n.text())).toEqual(['52'])
  expect(page.text()).toContain('2**10 个点。\n第二行 `x，')
  page.unmount()
})

it('stays quick on long lines full of unfinished marks, and stops nesting at some depth', () => {
  const before = performance.now()
  render('参考 [' + '[1](https://a.example/1), '.repeat(400)).unmount()
  render('没有空格的中文，'.repeat(3000) + '2\\*3').unmount()
  for (const piece of ['**a `b` ', '[a\\[ ', '*a ', '$a ', '\\_a', '``a`', '![a](b "', '> ', '- ']) render(piece.repeat(1500)).unmount()
  expect(performance.now() - before).toBeLessThan(3000)
})
