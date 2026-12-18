import { ElMessage } from 'element-plus'

export async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // Plain HTTP pages have no clipboard API (as in MemberSignups), and the page may show the text differently
    // (rendered Markdown, coloured code): copy the exact text through a hidden field.
    const button = document.activeElement
    const field = document.createElement('textarea')
    field.value = text
    field.style.position = 'fixed'
    field.style.opacity = '0'
    document.body.append(field)
    field.select()
    const copied = document.execCommand('copy')
    field.remove()
    if (button instanceof HTMLElement) button.focus() // select() took the focus: Tab goes on from the button
    if (!copied) return ElMessage.warning('无法访问剪贴板，请选中文字复制')
  }
  ElMessage.success('已复制')
}
