import { expect, it, vi } from 'vitest'
import { singleFlight } from './singleFlight'

it('shares the call in flight and starts a new one afterwards', async () => {
  let finish!: (value: number) => void
  const run = vi.fn(() => new Promise<number>((resolve) => { finish = resolve }))
  const once = singleFlight(run)
  const [first, second] = [once(), once()]
  expect(run).toHaveBeenCalledOnce()
  finish(7)
  expect(await Promise.all([first, second])).toEqual([7, 7])
  void once()
  expect(run).toHaveBeenCalledTimes(2)
})

it('lets the next call through after a failure', async () => {
  const run = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(1)
  const once = singleFlight(run)
  await expect(once()).rejects.toThrow('offline')
  expect(await once()).toBe(1)
})
