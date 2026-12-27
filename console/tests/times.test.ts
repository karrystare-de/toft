// A moment has one form on every page: `today 09:58`, `yesterday 17:52`, `24 Dec 06:30`, and the whole of
// it on hover. That each page keeps to it is looked at in tests/everykey.test.ts, which opens them all;
// here are their dialogs, and what else they have only after something was done.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import TimedWords from '../src/components/TimedWords.vue'
import TimeOf from '../src/components/TimeOf.vue'
import { clockOf, followClock, leftUntil, midnight, plainly, soFar, timed, when, wholeMoment } from '../src/time'
import { REAL } from './answers'
import { later, open, settled } from './page'
import { FURTHER, leave } from './states'
import { oddTimes } from './times'

const atNoon = () => { vi.useFakeTimers({ now: new Date('2026-12-24T12:00:00') }) }
afterEach(() => { leave(); vi.useRealTimers(); document.body.replaceChildren() })
function shown(what: object, given: object): HTMLElement {
  const place = document.body.appendChild(document.createElement('p'))
  createApp({ render: () => h(what as never, given) }).mount(place)
  return place
}

describe('the form of a moment', () => {
  beforeEach(atNoon)
  it.each([
    ['2026-12-24T09:58:07', 'today 09:58'], ['2026-12-24T00:00:00', 'today 00:00'], ['2026-12-24T23:59:59', 'today 23:59'],
    ['2026-12-23T23:59:59', 'yesterday 23:59'], ['2026-12-23T00:00:00', 'yesterday 00:00'], ['2026-12-22T23:59:59', '22 Dec 23:59'],
    ['2026-12-25T00:00:00', 'tomorrow 00:00'], ['2026-12-26T00:00:00', '26 Dec 00:00'], ['2026-01-01T06:05:04', '1 Jan 06:05'],
    ['2025-12-31T23:59:59', '31 Dec 2025'], ['2027-01-03T09:00:00', '3 Jan 09:00'],
  ])('%s is %s', (at, said) => { expect(when(at)).toBe(said) })
  it('is the reader’s own, of a moment that the server says in UTC', () => {
    const at = new Date('2026-12-24T09:58:07')
    expect([when(at.toISOString()), when(at.getTime()), when(at)]).toEqual(Array(3).fill('today 09:58'))
  })
  it('says yesterday and tomorrow over the turn of a year too', () => {
    expect(when('2025-12-31T23:59:00', new Date('2026-01-01T00:10:00'))).toBe('yesterday 23:59')
    expect(when('2026-01-01T00:10:00', new Date('2025-12-31T23:59:00'))).toBe('tomorrow 00:10')
  })
  it('has its year, and no time, when it is of another year and half a year away or more', () => {
    const inJanuary = new Date('2027-01-02T09:00:00') // the runs of December keep their times
    expect(['2026-12-27T17:52:09', '2026-07-04T00:00:00', '2026-07-03T23:59:59', '2025-12-27T17:52:09'].map((at) => when(at, inJanuary))).toEqual(['27 Dec 17:52', '4 Jul 00:00', '3 Jul 2026', '27 Dec 2025'])
    expect(['2027-06-24T23:59:59', '2027-06-25T00:00:00'].map((at) => when(at))).toEqual(['24 Jun 23:59', '25 Jun 2027'])
    expect([when('2026-12-27T17:52:09', inJanuary, true), when('2026-07-03T17:52:09', inJanuary, true)]).toEqual(['27 Dec 17:52:09', '3 Jul 2026 17:52:09'])
  })
  it('counts days and not hours, as one has 23 or 25 of them where the clocks change', () => {
    const [late, early] = [new Date(2026, 2, 28, 23, 30), new Date(2026, 2, 29, 23, 30)]
    expect([when(late, early), when(late, new Date(2026, 2, 30, 0, 1)), when(new Date(2026, 9, 24, 0, 5), new Date(2026, 9, 25, 23, 55))]).toEqual(['yesterday 23:30', '28 Mar 23:30', 'yesterday 00:05'])
  })
  it('has the seconds on a run’s page, and in any year', () => {
    expect([when('2026-12-24T09:58:07', undefined, true), when('2025-12-21T09:05:07', undefined, true)]).toEqual(['today 09:58:07', '21 Dec 2025 09:05:07'])
  })
  it('says nothing of what is no moment', () => {
    for (const none of [null, undefined, '', 'nonsense']) expect([when(none), clockOf(none), wholeMoment(none), timed(none)]).toEqual(['–', '–', '–', '–'])
  })
})

describe('a moment on a page', () => {
  beforeEach(atNoon)
  it('has the whole of it on hover, with the seconds', () => {
    const place = shown(TimeOf, { at: '2026-12-23T17:52:09' })
    expect([place.textContent, place.querySelector('time')?.title]).toEqual(['yesterday 17:52', '2026-12-23 17:52:09'])
    expect(oddTimes(place)).toEqual([])
    expect([shown(TimeOf, { at: null }).textContent, document.querySelectorAll('time')]).toEqual(['–', expect.objectContaining({ length: 1 })])
  })
  it('has it within a sentence too, each of several its own', () => {
    const text = `Checked ${timed('2026-12-24T09:58:07')} at version 3, written ${timed('2026-12-20T08:00:00')}.`
    const place = shown(TimedWords, { text })
    expect(place.textContent).toBe('Checked today 09:58 at version 3, written 20 Dec 08:00.')
    expect([...place.querySelectorAll('time')].map((one) => one.title)).toEqual(['2026-12-24 09:58:07', '2026-12-20 08:00:00'])
    expect(plainly(text)).toBe(place.textContent)
  })
  it('of today is one of yesterday once midnight is past, on a page that nobody touched', async () => {
    vi.setSystemTime(new Date('2026-12-24T23:59:50'))
    const end = followClock()
    const place = shown(TimeOf, { at: '2026-12-24T23:58:00' })
    expect([place.textContent, midnight()]).toEqual(['today 23:58', '2026-12-24'])
    vi.advanceTimersByTime(20_000)
    await nextTick()
    expect([place.textContent, midnight()]).toEqual(['yesterday 23:58', '2026-12-25'])
    end()
    expect(vi.getTimerCount()).toBe(0)
  })
  it('is right as soon as a page that slept over midnight is looked at again', async () => {
    const end = followClock()
    const place = shown(TimeOf, { at: '2026-12-24T09:58:00' })
    vi.setSystemTime(new Date('2026-12-25T08:00:00')) // no timer ran
    document.dispatchEvent(new Event('visibilitychange'))
    await nextTick()
    expect(place.textContent).toBe('yesterday 09:58')
    end()
  })
})

describe('what goes on', () => {
  beforeEach(atNoon)
  const LONG = '2026-12-24T08:52:18'
  it('says how long, and an expiry what is left', () => {
    expect([soFar(LONG), soFar('2026-12-24T11:58:55'), soFar('2026-12-24T12:00:03'), soFar(null)]).toEqual(['3h07m', '1m05s', '0s', '–']) // of two clocks one may be ahead
    expect(['2026-12-24T23:59:30', '2026-12-24T12:34:10', '2026-12-24T12:00:40', '2026-12-24T11:59:00', '2026-12-27T14:05:00', null].map((at) => leftUntil(at)))
      .toEqual(['11h59m left', '34m left', 'under a minute left', '', '74h05m left', ''])
  })
  it('goes on by the one clock of the page, and ends with it', async () => {
    const end = followClock()
    const place = shown({ render: () => h('p', `${soFar(LONG)}, ${leftUntil('2026-12-24T12:01:05')}`) }, {})
    expect(place.textContent).toBe('3h07m, 1m left')
    vi.advanceTimersByTime(30_000)
    await nextTick()
    expect(place.textContent).toBe('3h08m, under a minute left')
    end()
    expect(vi.getTimerCount()).toBe(0)
  })
})

it('what looks at the pages sees a moment that is written otherwise', () => {
  const looks = (html: string, exact?: boolean) => oddTimes(new DOMParser().parseFromString(html, 'text/html').body, exact).length
  expect(['<p>3 min ago</p>', '<p>2026-12-24</p>', '<p title="2026-12-24 09:58:07">at 09:58:07</p>', '<p>today 09:58</p>', '<p title="Its page">24 Dec 06:30</p>', '<p title="3 h ago">a</p>', '<p aria-label="\uE000">a</p>', '<p>at 15:00</p>', '<p>12/22/2026</p>', '<p>Tue 15:00</p>', '<p>Tue today 15:00</p>'].map((one) => looks(one))).toEqual([1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
  expect(['<p title="2026-12-24 09:58:07">today <b>09:58</b></p>', '<p>09:00–10:00</p>', '<code>2026-12-24</code>', '<p>Thu 24 Dec</p>', '<p>Thu 24 Dec 09:15 to 14:30</p>', '<p>v1/2/2026b</p>', '<p>in 3:2</p>'].map((one) => looks(one))).toEqual([0, 0, 0, 0, 0, 0, 0])
  expect(looks('<p title="2026-12-24 09:58:07">today 09:58:07</p>', true)).toBe(0)
})

it.each(FURTHER)('$name: each moment has the one form', { timeout: 30_000 }, async ({ address, answers, typed, go }) => {
  const page = await open(address, typeof answers === 'function' ? answers() : answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  await go(page)
  await later(500)
  expect(oddTimes(document.body, /\/runs\/[^/?]+/.test(address))).toEqual([])
})

it('a page that is open over midnight says yesterday of what was today', async () => {
  const page = await open('/l/acme/presets', { '/api/levels/acme/presets': REAL.presets })
  await settled()
  const said = () => page.all('main time').map((one) => one.textContent?.split(' ')[0])
  expect(said()).toEqual(expect.arrayContaining(['today']))
  vi.setSystemTime(Date.now() + 86_400_000)
  document.dispatchEvent(new Event('visibilitychange'))
  await nextTick()
  expect(said()).toEqual(expect.arrayContaining(['yesterday']))
  expect(said()).not.toContain('today')
})

it('no page reads the hours of a moment itself, or cuts them out of a text', () => {
  /** What is no moment on a page: names of files and texts, and the server's own clock on a calendar. */
  const APART = [
    'src/time.ts', 'src/days.ts', 'src/screens/inbox/capturing.ts', 'src/screens/documents/UnkeptBox.vue', 'src/screens/global/EveryWeek.vue',
    'src/screens/schedule/NextLine.vue', 'src/screens/schedule/SchedulePage.vue', 'src/screens/schedule/schedule.ts', 'src/screens/today/ScheduleCard.vue',
  ]
  const root = join(import.meta.dirname, '..')
  const reads = readdirSync(join(root, 'src'), { recursive: true, encoding: 'utf-8' }).map((name) => `src/${name.replaceAll('\\', '/')}`).filter((name) => /\.(vue|ts)$/.test(name))
    .filter((name) => /\.get(?:UTC)?(?:Hours|Minutes|Seconds)\(|toLocale(?:Date|Time)?String\('(?!en)|toLocale(?:Date|Time)String|wholeMoment\([^)]*\)\.slice|\.slice\(11|toISOString\(\)\.(?:slice|replace)/.test(readFileSync(join(root, name), 'utf-8')))
  expect(reads.sort()).toEqual(APART.sort())
})
