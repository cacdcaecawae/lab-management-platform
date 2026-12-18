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
