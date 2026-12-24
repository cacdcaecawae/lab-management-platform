import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { showError, useFieldErrors } from '@/utils/errors'

// A save can finish after 取消 and a new opening, even for the same record.
export function useFormDialog(fields: string[], conflictField?: string) {
  const errors = useFieldErrors(fields, conflictField)
  const open = ref(false)
  const saving = ref(false)
  let generation = 0

  function show() {
    generation++
    saving.value = false
    errors.clear()
    open.value = true
  }

  async function submit(write: () => Promise<string | void>) {
    if (saving.value) return
    const current = generation
    saving.value = true
    try {
      const message = await write()
      if (current !== generation) return
      if (message) ElMessage.success(message)
      open.value = false
    } catch (e) {
      if (current === generation) errors.handle(e)
      else showError(e)
    } finally {
      if (current === generation) saving.value = false
    }
  }

  return { open, saving, errors, show, submit }
}
