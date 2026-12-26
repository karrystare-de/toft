// Where an entry stands in the week and in the month: worked out of the days and times the server says.
import { describe, expect, it } from 'vitest'
import { barsOf, fullOf, hoursOf, hoursShown, keyOf, lengthOf, monthAfter, nextOf, partsOf, saidOf, shownIn, spanOf, startsIn, timeOf, weekNumber, weeksOf } from '../src/screens/schedule/schedule'
import type { Entry } from '../src/screens/schedule/shapes'

const TODAY = '2026-12-24'
const entry = (at: string | null, until: string | null, more: Partial<Entry> = {}): Entry => ({
  id: 'A', on: 'x', title: 'Review', kind: 'meeting', free: false, day: TODAY, at, until, last_day: more.day ?? TODAY, all_day: at === null, minutes: 60, length: '1 h',
  start: more.start ?? `${more.day ?? TODAY}T${at ?? ''}`, end: more.end ?? `${more.last_day ?? more.day ?? TODAY}T${until ?? at ?? ''}`, repeats: null, series: false, changed: false, clock: null, clock_at: null, notes: [], join: null, document: null, edit: 'R', level: 'tenant', read_only: false, ...more,
})
const drawn = (entries: Entry[], day = TODAY) => partsOf(entries, day).map(({ from, to, column, columns }) => [timeOf(from), timeOf(to), `${column + 1} of ${columns}`])

it('an entry is known by one name through a change of its hour, and each day of a series by its own', () => {
  const weekly = { repeats: 'every week on Thu', series: true }
  const [day, later, next] = [entry('14:30', '15:15', { ...weekly, on: '2026-12-24T14:30' }), entry('16:00', '16:45', { ...weekly, on: '2026-12-24T16:00' }), entry('14:30', '15:15', { ...weekly, on: '2026-12-31T14:30' })]
  expect([keyOf(day) === keyOf(later), keyOf(day) === keyOf(next)]).toEqual([true, false])
  expect(keyOf(entry('09:00', '10:00', { on: '2026-12-24T09:00' }))).toBe(keyOf(entry('11:00', '12:00', { on: '2026-12-25T11:00' })))
  // it repeats no more, and a day that was changed by itself while it did is still there beside it
  const [first, own] = [entry('14:30', '15:15', { on: '2026-12-03T14:30', series: true }), entry('10:00', '10:45', { on: '2026-12-24T14:30', series: true, changed: true })]
  expect(keyOf(first)).not.toBe(keyOf(own))
})

describe('a day of the week', () => {
  it('has each entry from when it begins until it ends', () => {
    expect(drawn([entry('14:30', '15:15')])).toEqual([['14:30', '15:15', '1 of 1']])
    expect(drawn([entry('22:00', '00:00')])).toEqual([['22:00', '24:00', '1 of 1']])
    expect(drawn([entry('00:00', '00:00', { minutes: 1440 })])).toEqual([['00:00', '24:00', '1 of 1']])
  })

  it('draws a moment, and what is short, as high as its title needs', () => {
    expect(drawn([entry('14:00', null, { kind: 'deadline', minutes: 0 }), entry('16:00', '16:05', { minutes: 5 })])).toEqual([['14:00', '14:25', '1 of 1'], ['16:00', '16:25', '1 of 1']])
    expect(drawn([entry('23:55', null, { kind: 'deadline', minutes: 0 })])).toEqual([['23:35', '24:00', '1 of 1']])
  })

  it('goes on past midnight on the next day', () => {
    const night = entry('22:00', '07:00', { last_day: '2026-12-25' })
    expect(drawn([night])).toEqual([['22:00', '24:00', '1 of 1']])
    expect(partsOf([night], '2026-12-25').map(({ from, to, more, goesOn }) => [from, to, more, goesOn])).toEqual([[0, 420, true, false]])
    expect(drawn([night], '2026-12-26')).toEqual([])
  })

  it('has one that ends before it began by the clock as long as it lasts: the clocks went back', () => {
    expect(drawn([entry('02:30', '02:00', { minutes: 30 })])).toEqual([['02:30', '03:00', '1 of 1']])
    expect(drawn([entry('02:30', '02:30')])).toEqual([['02:30', '03:30', '1 of 1']])
  })

  it('sets side by side what is on at once, and nothing else', () => {
    const [first, second, third, after] = [entry('09:00', '10:30'), entry('09:30', '10:00'), entry('10:00', '11:00'), entry('11:00', '12:00')]
    expect(drawn([after, third, second, first])).toEqual([['09:00', '10:30', '1 of 2'], ['09:30', '10:00', '2 of 2'], ['10:00', '11:00', '2 of 2'], ['11:00', '12:00', '1 of 1']])
  })

  it('gives one the room beside it that nothing else takes', () => {
    const wide = (...entries: Entry[]) => partsOf(entries, TODAY).map(({ one, column, wide: has, columns }) => `${one.at} ${column + 1}+${has} of ${columns}`)
    expect(wide(entry('10:00', '12:00'), entry('10:15', '10:30'), entry('11:00', '12:00'), entry('11:15', '12:45'))).toEqual(['10:00 1+1 of 3', '10:15 2+2 of 3', '11:00 2+1 of 3', '11:15 3+1 of 3'])
    expect(wide(entry('10:00', '11:00'))).toEqual(['10:00 1+1 of 1'])
  })

  it('never draws one over another, of 500 made-up days', () => {
    let seed = 7
    const next = (below: number) => (seed = (seed * 48271) % 2147483647) % below
    for (let day = 0; day < 500; day += 1) {
      const entries = Array.from({ length: 1 + next(12) }, (_, at) => {
        const from = 5 * next(285)
        const to = Math.min(1435, from + 5 * next(60))
        return entry(timeOf(from), to === from ? null : timeOf(to), { id: String(at), minutes: to - from })
      })
      const parts = partsOf(entries, TODAY)
      expect(parts).toHaveLength(entries.length)
      for (const one of parts) {
        expect(one.wide).toBeGreaterThan(0)
        expect(one.column + one.wide).toBeLessThanOrEqual(one.columns)
        for (const other of parts) {
          const sides = ({ column, wide, columns }: typeof one) => [column / columns, (column + wide) / columns] as const
          const [[left, right], [begins, ends]] = [sides(one), sides(other)]
          const isApart = one === other || one.to <= other.from || other.to <= one.from || right <= begins + 1e-9 || ends <= left + 1e-9
          expect(isApart, `${day}: ${JSON.stringify([one, other])}`).toBe(true)
        }
      }
    }
  })

  it('shows 08 to 18, and as far as something is on', () => {
    const of = (...entries: Entry[]) => hoursShown(partsOf(entries, TODAY))
    expect(of()).toEqual([8, 18])
    expect(of(entry('07:45', '08:15'), entry('18:00', '18:30'))).toEqual([7, 19])
    expect(of(entry('22:00', '00:00'))).toEqual([8, 24])
  })
})

describe('whole days', () => {
  const whole = (day: string, last_day: string, id = day) => entry(null, null, { id, day, last_day, minutes: null })
  const bars = (...entries: Entry[]) => barsOf(entries, '2026-12-21').map(({ first, last, row, more, goesOn }) => [first, last, row, more, goesOn])

  it('are a bar over the days they last, each on a line of its own while they overlap', () => {
    expect(bars(whole('2026-12-22', '2026-12-24'), whole('2026-12-24', '2026-12-24'), whole('2026-12-25', '2026-12-25'))).toEqual([[1, 3, 0, false, false], [3, 3, 1, false, false], [4, 4, 0, false, false]])
  })

  it('and what has a time and lasts into other days is one too, for a month', () => {
    expect(bars(entry('17:00', '08:00', { day: '2026-12-25', last_day: '2026-12-28' }), whole('2026-12-26', '2026-12-26'))).toEqual([[4, 6, 0, false, true], [5, 5, 1, false, false]])
  })

  it('go on from the week before and into the next', () => {
    expect(bars(whole('2026-12-18', '2026-12-21'), whole('2026-12-27', '2027-01-03'), whole('2026-12-28', '2026-12-28'))).toEqual([[0, 0, 0, true, false], [6, 6, 0, false, true]])
  })
})

describe('in words', () => {
  it('a span, a month, a week', () => {
    expect([spanOf('2026-12-21'), spanOf('2026-11-30'), spanOf('2026-12-28')]).toEqual(['21 – 27 Dec 2026', '30 Nov – 6 Dec 2026', '28 Dec 2026 – 3 Jan 2027'])
    expect(weeksOf('2026-12')).toEqual(['2026-11-30', '2026-12-07', '2026-12-14', '2026-12-21', '2026-12-28'])
    expect(weeksOf('2027-02')).toEqual(['2027-02-01', '2027-02-08', '2027-02-15', '2027-02-22'])
    expect([monthAfter('2026-12', 1), monthAfter('2027-01', -1), monthAfter('2026-12', -12)]).toEqual(['2027-01', '2026-12', '2025-12'])
    expect([weekNumber('2026-12-24'), weekNumber('2027-01-03'), weekNumber('2027-01-04')]).toEqual(['52', '53', '1'])
  })

  it('a time and a length', () => {
    expect([lengthOf(45), lengthOf(60), lengthOf(90), lengthOf(65)]).toEqual(['45 min', '1 h', '1 h 30', '1 h 05'])
    expect(hoursOf(entry('14:30', '15:15'), TODAY)).toBe('14:30–15:15')
    expect(hoursOf(entry('22:00', '00:00'), TODAY)).toBe('22:00–24:00')
    expect(hoursOf(entry('22:00', '07:00', { last_day: '2026-12-25' }), TODAY)).toBe('22:00–07:00 on Fri 25 Dec')
    expect(hoursOf(entry('14:00', null), TODAY)).toBe('14:00')
  })

  it('an entry, whole, for who can’t see where it stands', () => {
    expect(saidOf(entry('14:30', '15:15', { repeats: 'every Thu', changed: true }), TODAY, ['picked up'])).toBe('Review, meeting, Thu 24 Dec 14:30–15:15, every Thu, this day was changed by itself, picked up')
    expect(saidOf(entry(null, null, { id: 'personal:A', title: 'personal:Trip', kind: 'time_block', last_day: '2026-12-26' }), TODAY)).toBe('Trip, time block, Thu 24 Dec to Sat 26 Dec, Personal’s, read-only')
    expect(saidOf(entry(null, null, { title: 'Birthday', kind: 'time_block', free: true }), TODAY)).toBe('Birthday, time block, Thu 24 Dec all day, takes no time')
    expect(saidOf(entry('17:00', null, { kind: 'deadline', free: true }), TODAY)).toBe('Review, deadline, Thu 24 Dec 17:00')
  })
})

describe('now, and next', () => {
  const at = (from: string, to: string | null, more: Partial<Entry> = {}) => entry(from, to, { id: from, start: `${more.day ?? TODAY}T${from}+01:00`, end: `${more.last_day ?? more.day ?? TODAY}T${to ?? from}+01:00`, ...more })
  const said = (now: string, ...entries: Entry[]) => {
    const { on, next } = nextOf(entries, `${TODAY}T${now}+01:00`)
    return [on?.at ?? null, next?.at ?? null]
  }

  it('is what began and has not ended, and what begins after it', () => {
    const day = [at('09:00', '10:00'), at('10:00', '11:00'), at('17:00', null, { kind: 'deadline' })]
    expect([said('08:59', ...day), said('09:00', ...day), said('09:59', ...day), said('10:00', ...day), said('11:00', ...day), said('17:00', ...day)]).toEqual([
      [null, '09:00'], ['09:00', '10:00'], ['09:00', '10:00'], ['10:00', '17:00'], [null, '17:00'], [null, null], // a deadline is a moment
    ])
  })
  it('is the one that began last, of two that are on; one of whole days is not a thing to go to', () => {
    expect(said('09:30', at('00:00', '12:00'), at('09:15', '10:00'), entry(null, null))).toEqual(['09:15', null])
  })
  it('goes by the moment where the clock shows a time twice', () => {
    const night = [entry('02:30', '02:45', { start: '2027-10-31T02:30+02:00', end: '2027-10-31T02:45+02:00' }), entry('02:15', '02:30', { start: '2027-10-31T02:15+01:00', end: '2027-10-31T02:30+01:00' })]
    expect(nextOf(night, '2027-10-31T02:35+02:00')).toEqual({ on: night[0], next: night[1] })
    expect(nextOf(night, '2027-10-31T02:20+01:00')).toEqual({ on: night[1], next: null })
  })
})

describe('an hour for a task', () => {
  const slot = (at: string, until: string, minutes: number) => ({ day: TODAY, at, until, length: '', minutes })
  const starts = (minutes: number, ...free: ReturnType<typeof slot>[]) => startsIn(free, minutes).map((one) => one.at)

  it('begins where one is free, or each half hour after that while it fits', () => {
    expect(starts(60, slot('09:15', '10:15', 60), slot('13:00', '15:00', 120))).toEqual(['09:15', '13:00', '13:30', '14:00'])
    expect(starts(120, slot('09:15', '10:15', 60), slot('13:00', '15:00', 120))).toEqual(['13:00'])
    expect(starts(60, slot('22:30', '00:00', 90))).toEqual(['22:30', '23:00'])
  })
  it('ends in it where the clocks change', () => {
    expect(starts(60, slot('00:00', '04:00', 300))).toEqual(['00:00', '00:30', '01:00', '01:30', '02:00', '02:30', '03:00']) // an hour comes twice
    expect(starts(60, slot('00:00', '04:00', 180)).at(-1)).toBe('02:00') // one is missing
  })
  it('tells of days that are full for one reason at once', () => {
    const full = (day: number, why: string) => ({ day: `2026-12-${day}`, why })
    expect(fullOf([full(21, 'Trip'), full(22, 'Trip'), full(24, 'Trip'), full(25, 'Christmas')])).toEqual([
      { from: '2026-12-21', to: '2026-12-22', why: 'Trip' }, { from: '2026-12-24', to: '2026-12-24', why: 'Trip' }, { from: '2026-12-25', to: '2026-12-25', why: 'Christmas' },
    ])
    expect(fullOf([])).toEqual([])
  })
})

it('an address names a day or a month that there is, or nothing', () => {
  expect([shownIn('2026-12'), shownIn('2026-12-24'), shownIn('2028-02-29')]).toEqual([{ month: '2026-12' }, { day: '2026-12-24' }, { day: '2028-02-29' }])
  expect(['2026-13', '2026-02-30', '2027-02-29', '2026-1', 'today', '1026-12-24', '9026-12', '2026-12-24T10:00', ' 2026-12'].map(shownIn)).toEqual(Array(9).fill(null))
})
