import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus, { ElInput } from 'element-plus'
import { Printer, Refresh } from '@element-plus/icons-vue'
import StatusTag from './StatusTag.vue'
import IconButton from './IconButton.vue'
import PinnedDatasets from './PinnedDatasets.vue'
import FormDialog from './FormDialog.vue'

const global = { plugins: [ElementPlus] }

describe('StatusTag', () => {
  it.each([
    ['draft', '草稿'],
    ['submitted', '已提交'],
    ['reviewed', '已阅'],
  ])('shows %s as %s', (status, label) => {
    expect(mount(StatusTag, { props: { status }, global }).text()).toBe(label)
  })
})

describe('FormDialog', () => {
  it('stays open on a click outside; 取消, × and Esc still close it', () => {
    const dialog = mount(FormDialog, { props: { modelValue: true, title: '新建设备' }, global }).findComponent({ name: 'ElDialog' })
    expect(dialog.props('closeOnClickModal')).toBe(false)
    expect(dialog.props('closeOnPressEscape')).toBe(true)
  })

  it('stays open and takes no input until a save is answered', async () => {
    const wrapper = mount(FormDialog, { props: { modelValue: true, title: '编辑设备' }, slots: { default: ElInput }, global })
    const dialog = wrapper.getComponent({ name: 'ElDialog' })
    const done = vi.fn()
    const close = () => (dialog.props('beforeClose') as (done: () => void) => void)(done) // 取消, × and Esc
    await wrapper.setProps({ loading: true })
    close()
    expect(done).not.toHaveBeenCalled()
    expect(wrapper.get('input').element.disabled).toBe(true)
    await wrapper.setProps({ loading: false })
    close()
    expect(done).toHaveBeenCalledOnce()
    expect(wrapper.get('input').element.disabled).toBe(false)
  })
})

describe('IconButton', () => {
  it('is named by its label and passes clicks, disabled and links to the button', async () => {
    const onClick = vi.fn()
    const button = mount(IconButton, { props: { icon: Printer, label: '打印标签' }, attrs: { onClick }, global }).find('button')
    expect(button.attributes('aria-label')).toBe('打印标签')
    expect(button.text()).toBe('') // no words on the button itself
    await button.trigger('click')
    expect(onClick).toHaveBeenCalledOnce()
    const off = mount(IconButton, { props: { icon: Printer, label: '打印标签' }, attrs: { disabled: true }, global })
    expect(off.find('button').attributes('disabled')).toBeDefined()
    const link = mount(IconButton, { props: { icon: Printer, label: '导出 Excel' }, attrs: { tag: 'a', href: '/x.xlsx' }, global })
    expect(link.find('a').attributes()).toMatchObject({ href: '/x.xlsx', 'aria-label': '导出 Excel' })
  })

  it('leaves Enter and Space to the button, so the keyboard can press it', () => {
    const wrapper = mount(IconButton, { props: { icon: Printer, label: '打印标签' }, global, attachTo: document.body })
    for (const code of ['Enter', 'Space']) {
      const key = new KeyboardEvent('keydown', { code, key: code === 'Space' ? ' ' : code, bubbles: true, cancelable: true })
      wrapper.find('button').element.dispatchEvent(key)
      expect(key.defaultPrevented).toBe(false) // the tooltip around it would cancel the press
    }
    wrapper.unmount()
  })

  it('shows its name to a mouse, not to a finger, which never leaves again', async () => {
    const wrapper = mount(IconButton, { props: { icon: Printer, label: '打印标签' }, global })
    const off = () => wrapper.findComponent({ name: 'ElTooltip' }).props('disabled')
    await wrapper.find('.icon-button').trigger('pointerenter', { pointerType: 'touch' })
    expect(off()).toBe(true)
    await wrapper.find('.icon-button').trigger('pointerenter', { pointerType: 'mouse' })
    expect(off()).toBe(false)
  })

  it('turns 刷新 for whole turns until the answer is in, and holds back a second press', async () => {
    const onClick = vi.fn()
    const wrapper = mount(IconButton, { props: { icon: Refresh, label: '刷新' }, attrs: { onClick }, global })
    const turning = () => wrapper.find('.icon-button').classes('turning')
    expect(turning()).toBe(false)
    await wrapper.find('button').trigger('click')
    await wrapper.setProps({ loading: true })
    await wrapper.find('button').trigger('click')
    expect(onClick).toHaveBeenCalledOnce()
    await wrapper.find('.el-icon').trigger('animationiteration')
    expect(turning()).toBe(true) // still loading
    await wrapper.setProps({ loading: false })
    expect(turning()).toBe(true) // the turn is finished first
    await wrapper.find('.el-icon').trigger('animationiteration')
    expect(turning()).toBe(false)
    const other = mount(IconButton, { props: { icon: Printer, label: '打印标签' }, global })
    await other.find('button').trigger('click')
    expect(other.find('.icon-button').classes('turning')).toBe(false)
  })
})

describe('PinnedDatasets', () => {
  it('shows the short version code, the "added since" mark, and older records without a version', () => {
    const datasets = [
      { id: 1, code: 'DS-2026-0001', name: '原始', kind: 'raw' as const, version: 'a'.repeat(64), changed: true },
      { id: 2, code: 'DS-2026-0002', name: '旧', kind: 'raw' as const, version: null, changed: false },
      null,
    ]
    const stubs = { RouterLink: { template: '<a><slot /></a>' } }
    const text = mount(PinnedDatasets, { props: { datasets }, global: { ...global, stubs } }).text()
    expect(text).toContain('DS-2026-0001 原始')
    expect(text).toContain(`@ ${'a'.repeat(12)}`)
    expect(text).not.toContain('a'.repeat(13))
    expect(text).toContain('提交后有新增')
    expect(text).toContain('无版本（旧记录）')
  })
})

// DESIGN.md: pages use the shared skeleton. These read the page sources and fail on the hand-rolled versions.
const pages = import.meta.glob<string>('/src/modules/**/*.vue', { query: '?raw', import: 'default', eager: true })
const offenders = (re: RegExp) => Object.keys(pages).filter((path) => re.test(pages[path]))

describe('pages use the shared skeleton (DESIGN.md)', () => {
  it('uses theme colours and type sizes in business pages', () => {
    expect(offenders(/\b(?:color|background|border)\s*:[^;{}\n]*(?:#[\da-f]{3,8}\b|(?:rgb|hsl)a?\()/i)).toEqual([])
    expect(offenders(/\bfont-size\s*:\s*[\d.]+px\b/i)).toEqual([])
  })

  it('a dialog with a form is a FormDialog; el-dialog only shows content', () => {
    const withForm = Object.keys(pages).filter((path) =>
      (pages[path].match(/<el-dialog\b[\s\S]*?<\/el-dialog>/g) ?? []).some((dialog) => /<el-form\b|<el-input\b/.test(dialog)),
    )
    expect(withForm).toEqual([])
  })

  it('forms are laid out with .form-grid, not el-row / el-col', () => {
    expect(offenders(/<el-(row|col)\b/)).toEqual([])
  })

  it('list toolbars are PageToolbar and page headers are PageHeader', () => {
    expect(offenders(/class="page-toolbar"/)).toEqual([])
    expect(offenders(/<el-page-header\b/)).toEqual([])
  })

  it('new things are 新建, not 新增', () => {
    expect(offenders(/[>'"`]新增/)).toEqual([])
  })

  it('filters live in PageToolbar and apply on change: no inline filter forms, no 查询 button', () => {
    expect(offenders(/<el-form\b[^>]*\sinline\b|>\s*查询\s*<\/el-button>/)).toEqual([])
  })

  it('tool actions are IconButtons, not worded pills', () => {
    // the page's main button keeps its words (打印标签 on the labels page)
    const tool = /<el-button(?![^>]*type="primary")[^>]*>\s*(修改历史|打印标签|复制链接|换一个链接|导出[^<]*|[^<>]*统计|重新检查|全部标为已读)\s*<\/el-button>/
    expect(offenders(tool)).toEqual([])
  })

  it('every table says what is missing when empty (暂无 X), not the default 暂无数据', () => {
    const bare = Object.keys(pages).filter((path) =>
      (pages[path].match(/<el-table(?=[\s>])[^>]*>/g) ?? []).some((tag) => !/empty-text=/.test(tag)),
    )
    expect(bare).toEqual([])
  })

  it('every 操作 column is fixed="right" so phone cards place its actions at the bottom right', () => {
    const unfixed = Object.keys(pages).filter((path) =>
      (pages[path].match(/<el-table-column\b[^>]*label="操作"[^>]*>/g) ?? []).some((tag) => !/fixed="right"/.test(tag)),
    )
    expect(unfixed).toEqual([])
  })
})
