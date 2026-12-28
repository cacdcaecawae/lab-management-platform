import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import FullCalendar from '@fullcalendar/vue3'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { bookingFilters, listQuery } from '../bookingScope'
import BookingDevicePicker from '../components/BookingDevicePicker.vue'
import type { Booking, Equipment } from '@/api/types'
import BookingsView from './BookingsView.vue'

const bookingsMock = vi.hoisted(() => ({ list: vi.fn(), get: vi.fn(), report: vi.fn(), cancel: vi.fn() }))
const equipmentMock = vi.hoisted(() => ({ list: vi.fn() }))
const preparePhotoMock = vi.hoisted(() => vi.fn<(file: File) => Promise<File>>())

vi.mock('../api', () => ({ bookingsApi: bookingsMock, equipmentApi: equipmentMock }))
vi.mock('@/modules/projects/api', () => ({ projectsApi: { list: () => Promise.resolve({ results: [] }) } }))
vi.mock('@/utils/image', () => ({ preparePhoto: preparePhotoMock }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ showModule: () => true, user: { id: 2, name: '学生甲' }, isManager: false }) }))
const route = reactive({ query: {} as Record<string, string> })
const replace = vi.fn()
vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ replace }),
}))

const startedBooking: Booking = {
  id: 7,
  equipment: { id: 1, code: 'EQ-01', name: '示波器', status: 'available' },
  user: { id: 2, name: '学生甲' },
  project: null,
  kind: 'use',
  start_at: '2026-01-01T08:00:00+08:00',
  end_at: '2026-01-01T10:00:00+08:00',
  purpose: '采集波形',
  cancelled_at: null,
  planned_end_at: null,
  report: null,
  created_at: '2026-01-01T07:00:00+08:00',
}

beforeEach(() => {
  vi.clearAllMocks()
  route.query = { booking: '7' }
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockReturnValue({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }),
  })
  equipmentMock.list.mockResolvedValue({ results: [] })
  bookingsMock.list.mockResolvedValue([])
  bookingsMock.get.mockResolvedValue(startedBooking)
  bookingsMock.report.mockResolvedValue({
    ...startedBooking,
    report: { condition: 'normal', description: '', photo_url: '/api/bookings/7/photo/', reported_at: '2026-01-01T10:05:00+08:00' },
  })
})
afterEach(() => vi.restoreAllMocks())

function mountBookings() {
  return mount(BookingsView, {
    global: {
      plugins: [ElementPlus],
      stubs: {
        BookingFormDialog: true,
        BookingList: true,
        RouterLink: { template: '<a><slot /></a>' },
      },
    },
  })
}

function pickFile(inputEl: HTMLInputElement, file: File) {
  Object.defineProperty(inputEl, 'files', { value: [file], configurable: true })
  inputEl.dispatchEvent(new Event('change'))
}

it('blocks usage report submission until selected photo finishes compressing', async () => {
  let resolvePhoto!: (f: File) => void
  preparePhotoMock.mockImplementation(
    () =>
      new Promise<File>((resolve) => {
        resolvePhoto = resolve
      }),
  )

  const wrapper = mountBookings()
  await flushPromises()

  const submitBtn = () => wrapper.findAll('button').find((b) => b.text() === '登记')!
  const raw = new File([new Uint8Array(4096)], 'device.png', { type: 'image/png' })
  const compressed = new File([new Uint8Array(512)], 'device.jpg', { type: 'image/jpeg' })

  const fileInput = wrapper.find('input[type="file"]').element as HTMLInputElement
  pickFile(fileInput, raw)
  await flushPromises()

  expect(submitBtn().attributes('disabled')).toBeDefined()
  await submitBtn().trigger('click')
  await flushPromises()
  expect(bookingsMock.report).not.toHaveBeenCalled()

  resolvePhoto(compressed)
  await flushPromises()

  expect(submitBtn().attributes('disabled')).toBeUndefined()
  await submitBtn().trigger('click')
  await flushPromises()
  expect(bookingsMock.report).toHaveBeenCalledWith(7, expect.objectContaining({ condition: 'normal', photo: compressed }))
  wrapper.unmount()
})

it.each([-1, 1])('opens a cancelled booking from a link as read-only (start offset %i)', async (offset) => {
  const now = Date.now()
  bookingsMock.get.mockResolvedValue({
    ...startedBooking, start_at: new Date(now + offset * 60_000).toISOString(),
    end_at: new Date(now + 3_600_000).toISOString(), cancelled_at: new Date(now - 120_000).toISOString(),
  })
  const wrapper = mountBookings()
  await flushPromises()
  const text = wrapper.text()
  wrapper.unmount()
  expect(text).toContain('已取消')
  expect(text).not.toMatch(/取消预约|提前结束|登记使用结果/)
})

it('updates actions at the start and end without reopening the booking', async () => {
  vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
  const now = Date.now()
  bookingsMock.get.mockResolvedValue({
    ...startedBooking, start_at: new Date(now + 1000).toISOString(), end_at: new Date(now + 2000).toISOString(),
  })
  const wrapper = mountBookings()
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('取消预约')
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.text()).not.toContain('取消预约')
    expect(wrapper.text()).toContain('提前结束')
    expect(wrapper.text()).toContain('登记使用结果')
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.text()).not.toContain('提前结束')
    expect(wrapper.text()).toContain('登记使用结果')
  } finally {
    wrapper.unmount()
    vi.useRealTimers()
  }
})

it('ends a booking under way now and shows the end it had before', async () => {
  const end = new Date(Date.now() + 3_600_000).toISOString()
  const running = { ...startedBooking, start_at: new Date(Date.now() - 3_600_000).toISOString(), end_at: end }
  bookingsMock.get.mockResolvedValue(running)
  const endNow = vi.fn().mockResolvedValue({ ...running, end_at: new Date().toISOString(), planned_end_at: end })
  Object.assign(bookingsMock, { endNow })
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
  const wrapper = mountBookings()
  await flushPromises()
  await wrapper.findAll('button').find((b) => b.text() === '提前结束')!.trigger('click')
  await flushPromises()
  expect(endNow).toHaveBeenCalledWith(7)
  expect(wrapper.text()).toContain('提前结束，原定到')
  expect(wrapper.findAll('button').some((b) => b.text() === '提前结束')).toBe(false) // over now
  wrapper.unmount()
})

it('does not let the equipment directory replace a pending or project list link', async () => {
  route.query = { view: 'list', project: '2', pending: '1' }
  equipmentMock.list.mockResolvedValue({ results: [startedBooking.equipment] })
  const wrapper = mountBookings()
  await flushPromises()
  expect(wrapper.find('booking-list-stub').exists()).toBe(true)
  expect(replace).not.toHaveBeenCalled()
  expect(bookingFilters(route.query)).toMatchObject({ project: 2, mine: 1, pending: 1 })
  wrapper.unmount()
})

it('distinguishes the workbench default from explicitly clearing my bookings', () => {
  const query = { view: 'list', pending: '1', mine: '0', from: '2026-12-10', to: '2026-12-18', equipment: '23' }
  const filters = bookingFilters(query)
  expect(filters).toMatchObject({ mine: '', pending: 1, equipment: 23 })
  expect(listQuery(filters)).toMatchObject({ ...query, equipment: 23, pending: 1 })
})

it('keeps the most recently linked booking when the previous detail arrives late', async () => {
  let finish!: (value: Booking) => void
  bookingsMock.get.mockReturnValueOnce(new Promise<Booking>((resolve) => { finish = resolve }))
  bookingsMock.get.mockResolvedValueOnce({ ...startedBooking, id: 8, purpose: '后选的预约' })
  const wrapper = mountBookings()
  await flushPromises()
  route.query = { booking: '8' }
  await flushPromises()
  finish(startedBooking)
  await flushPromises()
  expect(wrapper.text()).toContain('后选的预约')
  expect(wrapper.text()).not.toContain('采集波形')
  wrapper.unmount()
})

it('repaints existing events when the directory arrives without changing the filter or querying again', async () => {
  route.query = { equipment: '2' }
  let finish!: (result: unknown) => void
  equipmentMock.list.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const device = { ...startedBooking.equipment, id: 2, code: 'EQ-02' }
  bookingsMock.list.mockResolvedValue([
    { ...startedBooking, id: 1, equipment: device },
    { ...startedBooking, id: 2, equipment: device, user: { id: 3, name: '学生乙' } },
    { ...startedBooking, id: 3, equipment: device, kind: 'maintenance' },
  ])
  const wrapper = mountBookings()
  await flushPromises()
  const calendar = wrapper.getComponent(FullCalendar).vm.getApi()
  const picker = wrapper.getComponent(BookingDevicePicker)
  const fallback = picker.props('colorOf')(device.id)
  expect(calendar.getEventById('1')?.borderColor).toBe(fallback)
  finish({ results: [startedBooking.equipment, device] })
  await flushPromises()
  const color = picker.props('colorOf')(device.id)
  expect(color).not.toBe(fallback)
  for (const id of ['1', '2', '3']) expect(calendar.getEventById(id)?.borderColor).toBe(color)
  expect(calendar.getEventById('1')?.backgroundColor).toBe(color)
  expect(calendar.getEventById('2')?.backgroundColor).toMatch(/^color-mix\(/)
  expect(calendar.getEventById('3')?.backgroundColor).toBe('')
  expect(bookingsMock.list).toHaveBeenCalledTimes(1)
  expect(replace).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('filters device choices locally and only changes the calendar on explicit selection', async () => {
  route.query = {}
  const devices = Array.from({ length: 8 }, (_, i) => ({
    id: i + 1, code: `EQ-0${i + 1}`, name: `示波器${i + 1}`, status: 'available',
  })) as Equipment[]
  equipmentMock.list.mockResolvedValue({ results: devices })
  const wrapper = mountBookings()
  await flushPromises()
  await wrapper.get('.options input[placeholder="搜索编号、名称"]').setValue('eq-07')
  expect(wrapper.findAll('.devices .el-checkbox')).toHaveLength(1)
  expect(replace).not.toHaveBeenCalled()
  await wrapper.get('.options button').trigger('click')
  expect(replace).toHaveBeenCalledWith({ query: { equipment: 7 } })
  wrapper.unmount()
})
