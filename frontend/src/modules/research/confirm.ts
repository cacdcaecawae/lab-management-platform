import { ElMessageBox } from 'element-plus'
import type { ProjectBrief } from '@/api/types'

// Saving a draft also runs before uploading. Do not silently undo a change to who will see the submission.
export function confirmSavedProject(project?: ProjectBrief | null) {
  const sharing = project
    ? `将保留原项目“${project.name}”。提交后，原项目成员可以查看这条记录及提交的文件。`
    : '这条记录仍不关联项目，提交后不会分享给项目成员。'
  return ElMessageBox.confirm(`项目功能已关闭，刚才的项目修改无法保存。${sharing}`, '确认共享范围', {
    type: 'warning', confirmButtonText: project ? '保留原项目并继续' : '不关联项目并继续', cancelButtonText: '取消',
  }).then(() => true, () => false)
}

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
