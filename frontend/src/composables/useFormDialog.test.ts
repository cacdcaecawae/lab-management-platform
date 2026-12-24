import { expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import { useFormDialog } from './useFormDialog'

it('keeps a second submission busy and reports its own field errors', async () => {
  const dialog = useFormDialog(['name'])
  const pending = () => {
    let finish!: () => void
    const promise = new Promise<void>(resolve => { finish = resolve })
    return { promise, finish }
  }
  const a = pending()
  const b = pending()
  dialog.show()
  const first = dialog.submit(() => a.promise)
  dialog.open.value = false
  dialog.show()
  const second = dialog.submit(async () => {
    await b.promise
    throw new ApiError(400, { code: 'invalid', message: '请检查输入', errors: { name: ['名称重复'] } })
  })
  a.finish()
  await first
  expect(dialog.open.value).toBe(true)
  expect(dialog.saving.value).toBe(true)
  const duplicate = vi.fn()
  await dialog.submit(duplicate)
  expect(duplicate).not.toHaveBeenCalled()
  b.finish()
  await second
  expect(dialog.saving.value).toBe(false)
  expect(dialog.open.value).toBe(true)
  expect(dialog.errors.fe('name')).toBe('名称重复')
  await dialog.submit(async () => {})
  expect(dialog.open.value).toBe(false)
})
