import 'docx-preview' // Load the real renderer before the layout assertions start their timers.
import { strToU8, zipSync } from 'fflate'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import PaneEdge from './PaneEdge.vue'
import ThreadFiles from './ThreadFiles.vue'
import WordPages from './WordPages.vue'
import { holder } from './zoom'

// jsdom reads style rules only in the document of the window.
beforeEach(() => { vi.spyOn(document.implementation, 'createHTMLDocument').mockReturnValue(document) })
afterEach(() => vi.restoreAllMocks())

const rels = (items: string) => strToU8('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + items + '</Relationships>')
const kind = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
const link = (id: string, text: string, anchor = '') => `<w:hyperlink ${id && `r:id="${id}"`} ${anchor && `w:anchor="${anchor}"`}><w:r><w:t>${text}</w:t></w:r></w:hyperlink>`
const word = (body: string, { header = '', color = '000000', wide = '12240' } = {}) => new Uint8Array(zipSync({
  '_rels/.rels': rels(`<Relationship Id="a" Type="${kind}officeDocument" Target="word/document.xml"/>`),
  'word/_rels/document.xml.rels': rels(['https://example.org/ok', 'javascript:alert(1)', 'file:///C:/a.txt', '/api/auth/logout/', 'mailto:a@example.org']
    .map((to, i) => `<Relationship Id="r${i}" Type="${kind}hyperlink" Target="${to}" TargetMode="External"/>`).join('') + `<Relationship Id="html" Type="${kind}aFChunk" Target="evil.html"/><Relationship Id="head" Type="${kind}header" Target="header1.xml"/><Relationship Id="look" Type="${kind}styles" Target="styles.xml"/>`),
  'word/styles.xml': strToU8(`<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:style w:type="paragraph" w:styleId="Big"><w:name w:val="Big"/><w:rPr><w:b/><w:color w:val="${color}"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Red"><w:name w:val="Red"/><w:rPr><w:color w:val="FF0000"/></w:rPr></w:style></w:styles>`),
  'word/header1.xml': strToU8(`<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">${header}</w:hdr>`),
  'word/document.xml': strToU8(`<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>${body}<w:sectPr>${header && '<w:headerReference w:type="default" r:id="head"/>'}<w:type w:val="continuous"/><w:pgSz w:w="${wide}" w:h="15840"/></w:sectPr></w:body></w:document>`),
  'word/evil.html': strToU8('<script>1</script>'),
}))
const show = (data: Uint8Array<ArrayBuffer>) => mount(WordPages, { props: { data }, global: { plugins: [ElementPlus] }, attachTo: document.body })

it('lays a Word file out in pages of its own, with ordinary links only and no embedded HTML', async () => {
  const page = show(word(`<w:p>${link('r0', '网址')}${link('r1', '脚本')}${link('r2', '文件')}${link('r3', '站内')}${link('r4', '邮件')}${link('', '文内', 'far')}</w:p>` +
    '<w:altChunk r:id="html"/><w:p><w:bookmarkStart w:id="1" w:name="far"/><w:r><w:t>目标</w:t></w:r></w:p>'))
  await vi.waitFor(() => expect(page.get('.word').attributes('aria-busy')).toBe('false'))
  const inside = page.get('.sheet > div').element.shadowRoot!
  expect(inside.querySelectorAll('section.docx')).toHaveLength(1)
  expect([...inside.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href'), a.target])).toEqual([
    ['网址', 'https://example.org/ok', '_blank'], ['脚本', null, ''], ['文件', null, ''], ['站内', null, ''],
    ['邮件', 'mailto:a@example.org', '_blank'], ['文内', '#far', '']])
  expect(inside.querySelector('iframe, script')).toBeNull()
  const scroll = Element.prototype.scrollIntoView = vi.fn()
  const event = new MouseEvent('click', { bubbles: true, composed: true, cancelable: true })
  inside.querySelector('a[href="#far"]')!.dispatchEvent(event)
  expect(event.defaultPrevented).toBe(true)
  expect(scroll.mock.contexts[0]).toBe(inside.getElementById('far'))
  page.unmount()
})

const par = (inner: string, props = '') => `<w:p><w:pPr>${props}</w:pPr><w:r>${inner}</w:r></w:p>`
const saved = '<w:lastRenderedPageBreak/>', turned = '<w:br w:type="page"/>', section = (type: string, size = 'w:w="12240" w:h="15840"') => `<w:sectPr>${type && `<w:type w:val="${type}"/>`}<w:pgSz ${size}/></w:sectPr>`
it.each([
  ['where Word turned it, once with a break of the author', par('<w:t>1</w:t>') + par(saved + '<w:t>2</w:t>') + par(turned) + par(saved + '<w:t>3</w:t>'), ['1', '2', '3']],
  ['after a paragraph that runs over the end of a page', par('<w:t>1</w:t>' + saved + '<w:t>1</w:t>') + par('<w:t>2</w:t>'), ['11', '2']],
  ['once before a heading that asks for a new page itself', par('<w:t>1</w:t>') + par(saved + '<w:t>2</w:t>', '<w:pageBreakBefore/>'), ['1', '2']],
  ['before a table', par('<w:t>1</w:t>' + saved + '<w:t>1</w:t>') + '<w:tbl><w:tr><w:tc>' + par('<w:t>2</w:t>') + '</w:tc></w:tr></w:tbl>', ['11', '2']],
  ['not for a section that goes on where it is', par('<w:t>1</w:t>', section('')) + par('<w:t>1</w:t>', section('continuous')) + par('<w:t>1</w:t>'), ['111']],
  ['once around a page on its side', par('<w:t>1</w:t>', section('')) + par('<w:t>2</w:t>', section('', 'w:w="15840" w:h="12240" w:orient="landscape"')) + par('<w:t>3</w:t>', section('')), ['1', '2', '3']],
  ['for a section on a new page', par('<w:t>1</w:t>', section('')) + par('<w:t>2</w:t>', section('nextPage')) + par('<w:t>2</w:t>'), ['1', '22']],
])('turns the page %s', async (_, body, pages) => {
  const page = show(word(body))
  await vi.waitFor(() => expect(page.get('.word').attributes('aria-busy')).toBe('false'))
  expect([...page.get('.sheet > div').element.shadowRoot!.querySelectorAll('section.docx article')].map(n => n.closest('section')!)
    .filter((n, i, all) => all.indexOf(n) === i).map(n => n.textContent!.trim())).toEqual(pages)
  page.unmount()
})

it.each(['background: url(/api/x)', '--a: u\\72l(/api/x); background: var(--a)'])('drops the rule of a style that asks for an address: %s', async rule => {
  const page = show(word(par('<w:t>1</w:t>', '<w:pStyle w:val="Big"/>'), { color: 'red; ' + rule }))
  await vi.waitFor(() => expect(page.get('.word').attributes('aria-busy')).toBe('false'))
  const rules = [...page.get('.sheet > div').element.shadowRoot!.querySelectorAll('style')].map(n => n.textContent).join('')
  expect(rules).not.toContain('/api/x')
  expect(rules).toMatch(/_red[^{]*\{[^}]*color/i) // the others stay
  page.unmount()
})

it('shows the text of a Word file whose page has no width', async () => {
  const page = show(word(par('<w:t>1</w:t>'), { wide: '0' }))
  await vi.waitFor(() => expect(page.emitted('error')).toHaveLength(1))
  page.unmount()
})

it('does not lay out a header a thousand times over', async () => {
  const page = show(word(par(turned).repeat(1500), { header: par('<w:t>h</w:t>').repeat(1000) }))
  await vi.waitFor(() => expect(page.emitted('error')).toHaveLength(1))
  page.unmount()
})

it('ignores a picture that finishes loading after another was opened', async () => {
  vi.stubGlobal('URL', class extends URL { static n = 0; static createObjectURL = () => 'blob:' + ++this.n; static revokeObjectURL = vi.fn() })
  const sent: { id: string }[] = [], files = [{ id: 'a', name: 'a.png' }, { id: 'b', name: 'b.png' }]
  const page = mount(ThreadFiles, { props: { files, selection: 's', send: async (op: unknown) => { sent.push(op as { id: string }) } }, global: { plugins: [ElementPlus] } })
  const arrive = async () => {
    page.vm.receive({ kind: 'file', request: sent.at(-1)!.id, selection: 's', data: btoa('x'), total: 1, offset: 0, more: false, version: 'v' })
    await flushPromises()
  }
  page.vm.open(files[0])
  await arrive()
  const first = page.get('img')
  page.vm.open(files[1])
  Object.defineProperties(first.element, { naturalWidth: { value: 3000 }, naturalHeight: { value: 600 } })
  first.element.dispatchEvent(new Event('load'))
  await arrive()
  expect(page.find('.picture').exists()).toBe(false) // its own size is not known yet
  page.unmount()
  vi.unstubAllGlobals()
})

it('reports a Word file that cannot be laid out', async () => {
  const page = show(new Uint8Array([80, 75, 3, 4, 0]))
  await vi.waitFor(() => expect(page.emitted('error')).toHaveLength(1))
  page.unmount()
})

it('keeps the spot under the pointer in place through many small steps, although scrolling goes by whole pixels', async () => {
  let width = 1000, left = 0
  const box = { getBoundingClientRect: () => ({ left: 0, top: 0 }), scrollTop: 0, get scrollLeft() { return left },
    set scrollLeft(x: number) { left = Math.round(Math.max(0, x)) } } as unknown as HTMLElement
  const content = { getBoundingClientRect: () => ({ left: -left, top: 0, width, height: 100 }) } as Element
  const hold = holder()
  for (let i = 0; i < 60; i++) await hold(box, content, { x: 333, y: 0 }, () => { width *= 1.03 })
  expect((left + 333) / width).toBeCloseTo(.333, 3)
})

it('moves the edge of a pane by keyboard within its limits and forgets the width on a double click', async () => {
  const pane = document.createElement('aside')
  let wide = 400
  Object.defineProperty(pane, 'offsetWidth', { get: () => wide })
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(380) // the conversation can give 28px
  const edge = mount(PaneEdge, { props: { label: '宽度', side: 'right', pane: () => pane, min: 320, max: 2400,
    'onUpdate:modelValue': (to?: number) => { wide = to ?? 400; void edge.setProps({ modelValue: to }) } } })
  await edge.trigger('keydown', { key: 'ArrowLeft' })
  expect(edge.props('modelValue')).toBe(424)
  await edge.trigger('keydown', { key: 'ArrowLeft' })
  expect(edge.props('modelValue')).toBe(448)
  wide = 330
  await edge.trigger('keydown', { key: 'ArrowRight' })
  expect(edge.props('modelValue')).toBe(320)
  expect(edge.attributes('aria-valuenow')).toBe('320')
  await edge.trigger('dblclick')
  expect(edge.props('modelValue')).toBeUndefined()
  edge.unmount()
})
