import { ElMessageBox } from 'element-plus'

// A submit pins the files as they are now, so the ones that failed to upload are not in that version: the owner
// decides whether to go on without them.
export async function confirmFailedUploads(failed: number) {
  if (!failed) return true
  try {
    await ElMessageBox.confirm(`有 ${failed} 个文件没有传上去，提交后固定的版本里不含它们。只提交已上传的文件？`, '提交', {
      type: 'warning', confirmButtonText: '仍然提交', cancelButtonText: '返回重传',
    })
    return true
  } catch {
    return false
  }
}
