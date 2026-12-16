import { ElMessageBox } from 'element-plus'

export function confirmSkippedLinks(name: string, action: '保存' | '登记') {
  const message = action === '登记'
    ? `这笔记录将不关联原先选的${name}，登记后无法补上。`
    : '刚才的关联修改不会保存。已有记录会保留原关联。'
  return ElMessageBox.confirm(`${name}功能已关闭，${message}确定继续？`, `确认${action}`, {
    type: 'warning', confirmButtonText: action === '登记' ? '不关联并登记' : '跳过关联并继续', cancelButtonText: '取消',
  }).then(() => true, () => false)
}
