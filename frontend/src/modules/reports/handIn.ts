import { onBeforeUnmount, ref } from 'vue'
import { ElMessage, type UploadFile } from 'element-plus'
import type { WeeklyReport } from '@/api/types'
import { showActionError } from '@/utils/errors'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { reportsApi } from './api'

const LIMIT = 1024 ** 3
export const FORMATS = ['zip', '7z', 'rar']
export const ACCEPT = FORMATS.map((f) => '.' + f).join()

/** The picked package, or nothing when it cannot be handed in. */
export function packageOf(picked: UploadFile): File | undefined {
  const raw = picked.raw
  if (!raw) return
  if (!FORMATS.includes(raw.name.split('.').pop()!.toLowerCase())) return void ElMessage.error('只收 zip、7z 和 rar')
  if (raw.size > LIMIT) return void ElMessage.error('压缩包超过 1 GB')
  return raw
}

/** Hands a package in where the reader is. percent is null while nothing is on its way. */
export function useHandIn(saved: (report: WeeklyReport) => void) {
  const percent = ref<number | null>(null)
  const busy = () => percent.value !== null
  let sending: AbortController | undefined
  useUnsavedGuard({}, busy, busy)
  onBeforeUnmount(() => sending?.abort()) // leaving gives it up, as the question said
  async function handIn(week: string, file: File) {
    if (busy()) return
    ElMessage.closeAll() // an earlier refusal is not about this file
    percent.value = 0
    const mine = (sending = new AbortController())
    try {
      saved(await reportsApi.handIn(week, file, (p) => { percent.value = p }, mine.signal))
      ElMessage.success('已提交')
    } catch (e) {
      if (!mine.signal.aborted) showActionError(e)
    } finally {
      percent.value = null
    }
  }
  return { percent, handIn, cancel: () => sending?.abort() }
}
