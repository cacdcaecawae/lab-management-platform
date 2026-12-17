import { ElMessageBox } from 'element-plus'

// 保存 edits a record or creates one; 登记 / 预约 / 借用 write a new entry whose link cannot be added later.
export function confirmSkippedLinks(name: string, action: '保存' | '登记' | '预约' | '借用') {
  const message = action === '保存'
    ? `这次保存不会带上刚选的${name}，原有关联不变。`
    : `这笔${action}将不关联原先选的${name}，${action}后无法补上。`
  return ElMessageBox.confirm(`${name}功能已关闭，${message}确定继续？`, `确认${action}`, {
    type: 'warning', confirmButtonText: action === '保存' ? '跳过关联并继续' : `不关联并${action}`, cancelButtonText: '取消',
  }).then(() => true, () => false)
}
