// Screen 34's week over all levels, and a day of it as a list.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Entry } from '../src/screens/schedule/shapes'
import type { Busy } from '../src/screens/global/shapes'
import { monday, plus } from '../src/days'
import { type Answers, type Asked, close, later, level, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const WEEK = '2026-12-21' // its Monday: `open` has Tuesday 22 December, and now is 16:00 there
const FREE = { hours: '09:00-17:00', days: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'] }

type Given = Pick<Busy, 'day'> & Partial<Busy>
/** From `at` for so many minutes, or whole days up to `last_day`. */
function time({ day, at = null, minutes = null, last_day: last = day }: Given): Omit<Busy, 'level'> {
  if (at === null) return { day, at, until: null, last_day: last, all_day: true, minutes: null, start: day, end: last }
  const ends = new Date(Date.parse(`${day}T${at}Z`) + (minutes ?? 0) * 60_000).toISOString()
  const until = ends.slice(11, 16)
  return {
    day, at, until: minutes ? until : null, last_day: until === '00:00' ? plus(ends.slice(0, 10), -1) : ends.slice(0, 10), all_day: false, minutes,
    start: `${day}T${at}+01:00`, end: `${ends.slice(0, 16)}+01:00`,
  }
}
const busy = (name: string, given: Given): Busy => ({ level: name, ...time(given) })
const mine = (title: string, given: Given, more: Partial<Entry> = {}): Entry => ({
  ...time(given), id: title.replace(/ /g, ''), title, kind: 'meeting', length: given.minutes ? `${given.minutes} min` : null, repeats: null, series: false, changed: false, free: false,
  on: `${given.day}T${given.at ?? ''}`, clock: null, clock_at: null, notes: [], join: null, document: null, edit: 'E', level: 'personal', read_only: false, ...more,
})
const WED = '2026-12-23'
const THEIRS = [
  busy('acme', { day: '2026-12-25', last_day: '2026-12-28' }), busy('acme', { day: '2026-12-22', at: '23:00', minutes: 120 }),
  busy('acme', { day: WED, at: '10:00', minutes: 60 }), busy('dunmore', { day: WED, at: '10:45', minutes: 30 }),
]
const MINE = [
  mine('Day off', { day: '2026-12-24' }), mine('Tax call', { day: WED, at: '10:15', minutes: 45 }),
  mine('Send the form', { day: WED, at: '12:00', minutes: 0 }, { kind: 'deadline' }),
]
const slot = (day: string, at: string, until: string) => ({ day, at, until, length: '', minutes: 0 })
interface World { theirs?: Busy[]; mine?: Entry[]; unread?: object[]; more?: Answers }
const within = ({ query }: Asked) => monday(query['day'] ?? query['when']?.slice(0, 10) ?? '')
async function show(address = '/global', { theirs = THEIRS, mine: my = MINE, unread = [], more = {} }: World = {}): Promise<ShownPage> {
  const page = await open(address, {
    '/api/start': { ...START, levels: [level('personal', 1, null), level('acme', 2, 'blue', { display_name: 'Zanzibar' }), level('dunmore', 4, 'teal')] },
    '/api/global/week': (asked: Asked) => ({ from: within(asked), to: plus(within(asked), 6), now: '2026-12-22T16:00+01:00', unread, busy: within(asked) === WEEK ? theirs : [] }),
    '/api/levels/personal/week': (asked: Asked) => ({ entries: within(asked) === WEEK ? my : [] }),
    '/api/levels/personal/week/free': ({ query }: Asked) => ({ ...FREE, free: [slot(query['when'] ?? '', '09:00', '10:15'), slot(query['when'] ?? '', '11:00', '17:00')] }),
    ...more,
  })
  await vi.dynamicImportSettled()
  await later(100)
  return page
}
const at = () => location.pathname + location.search
const said = (one: Element | null | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
const title = (page: ShownPage) => said(page.the('#every-schedule', ''))
/** What stands on each day of the week, as its tip says it. */
const onDays = (page: ShownPage) => Object.fromEntries(page.all('.every-day').map((day) => [day.getAttribute('aria-label'), [...day.querySelectorAll<HTMLElement>('.every-busy')].map((one) => one.title)]))
const rows = (page: ShownPage) => page.all('.every-list tbody tr').map((row) => [...row.children].map(said))

describe('the global week', () => {
  it('has Personal’s entries by their titles, and a tenant’s by its name and its length', async () => {
    const page = await show()
    expect(title(page)).toBe('Global schedule Week 52, 21 – 27 Dec 2026, this week')
    expect(onDays(page)).toEqual({
      'Mon 21 Dec': [], 'Tue 22 Dec': ['acme: busy, 23:00–01:00 on Wed 23 Dec, 2 h'],
      'Wed 23 Dec': [
        'acme: busy, 23:00–01:00 on Wed 23 Dec, 2 h', 'acme: busy, 10:00–11:00, 1 h', 'Personal: Tax call, 10:15–11:00, 45 min',
        'dunmore: busy, 10:45–11:15, 30 min', 'Personal: Send the form, 12:00',
      ],
      'Thu 24 Dec': [], 'Fri 25 Dec': [], 'Sat 26 Dec': [], 'Sun 27 Dec': [],
    })
    expect(page.all('.every-whole .every-busy').map((one) => one.title)).toEqual(['Personal: Day off, all day', 'acme: busy, all day, Fri 25 Dec to Mon 28 Dec'])
    const [first] = page.all('.every-day')[2]?.querySelectorAll('.every-busy b') ?? []
    expect(said(first)).toBe('acme')
    expect(page.all('.every-busy.is-mine')).toHaveLength(3)
  })

  it('has the colour of its level on each, the whole days too', async () => {
    const page = await show()
    const tones = (of: string) => page.all(`${of} .every-busy`).map((one) => [said(one.querySelector('b')), [...one.classList].filter((name) => name.startsWith('tone-'))])
    expect(tones('.every-whole')).toEqual([['Day off', ['tone-personal']], ['acme', ['tone-blue']]])
    expect(tones('[aria-label="Wed 23 Dec"]')).toEqual([
      ['acme', ['tone-blue']], ['acme', ['tone-blue']], ['Tax call', ['tone-personal']], ['dunmore', ['tone-teal']], ['Send the form', ['tone-personal']],
    ])
  })

  it('stands side by side what is on at once, and has as many hours as it needs', async () => {
    const page = await show()
    const clock = page.all('.every-clock span').map(said)
    expect([clock[0], clock.at(-1), clock.length]).toEqual(['01:00', '23:00', 23]) // one goes past midnight
    const [, acme, tax, dunmore] = page.all<HTMLElement>('.every-day')[2]?.querySelectorAll<HTMLElement>('.every-busy') ?? []
    expect([acme, tax, dunmore].map((one) => one?.style.left)).toEqual(['calc(0% + 2px)', expect.stringMatching(/^calc\(33\./), expect.stringMatching(/^calc\(66\./)])
    expect([acme?.style.top, acme?.style.height]).toEqual(['480px', '47px'])
    close()
    const quiet = await show('/global', { theirs: THEIRS.slice(2) })
    expect(quiet.all('.every-clock span').map(said)).toEqual(['09:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '16:00', '17:00'])
  })

  it('names what overlaps, and each leads to its day', async () => {
    const page = await show()
    expect(page.all('.every-overlaps button').map(said)).toEqual([
      'Wed 23 Dec 10:15 to 11:00, acme and Personal', 'Wed 23 Dec 10:45 to 11:00, acme and dunmore', 'Wed 23 Dec 10:45 to 11:00, Personal and dunmore',
    ].map((one) => expect.stringContaining(one)))
    expect(said(page.the('.every-overlaps', ''))).toMatch(/^3 overlaps:/)
    await page.click(page.the('.every-overlaps button', '10:15 to 11:00'))
    await settled()
    expect(at()).toBe('/global?day=2026-12-23')
    close()
    const more = Array.from({ length: 4 }, (_, n) => busy('acme', { day: '2026-12-26', at: '10:00', minutes: 60 + n }))
    const many = await show('/global', { theirs: more })
    expect(many.all('.every-overlaps button').map(said).slice(3)).toEqual([expect.stringContaining('Sat 26 Dec 10:00 to 11:01, two of acme'), expect.stringContaining('and 2 more')])
    close()
    expect(said((await show('/global', { theirs: [] })).the('.every-overlaps', ''))).toBe('No overlaps this week.')
  })

  it('marks now in this week alone', async () => {
    const page = await show()
    expect(page.all<HTMLElement>('.every-now').map((dot) => [dot.title, dot.closest('.every-day')?.getAttribute('aria-label')])).toEqual([['now, 16:00', 'Tue 22 Dec']])
    expect(page.text).toContain('The red dot is now.')
    close()
    const other = await show('/global?week=2026-12-28')
    expect(other.all('.every-now')).toEqual([])
    expect(other.text).not.toContain('The red dot is now.')
  })

  it('goes from week to week by keys, and its address says which', async () => {
    const page = await show('/global?show=tasks')
    await page.press('Alt+F')
    await later(100)
    expect(at()).toBe('/global?show=tasks&week=2026-12-28')
    expect(title(page)).toBe('Global schedule Week 53, 28 Dec 2026 – 3 Jan 2027')
    expect(page.asked.filter(({ path }) => path.endsWith('/week')).slice(-2).map(({ path, query }) => [path, query])).toEqual([
      ['/api/global/week', { day: '2026-12-28' }], ['/api/levels/personal/week', { when: '2026-12-28..2027-01-03' }],
    ])
    expect(page.all('.every-busy')).toEqual([])
    expect(said(page.the('.every-overlaps', ''))).toBe('No overlaps in this week.')
    await page.press('Alt+P')
    await page.press('Alt+P')
    await later(100)
    expect(at()).toBe('/global?show=tasks&week=2026-12-14')
    await page.press('Alt+O')
    await later(100)
    expect(at()).toBe('/global?show=tasks')
    expect(title(page)).toContain('this week')
  })

  it.each([['the tenants’', '/api/global/week'], ['Personal’s', '/api/levels/personal/week']])('shows no entry of the week before while %s of this one are on their way', async (_, slow) => {
    let tell: (() => void) | undefined
    const answer = (asked: Asked) => (slow.includes('global') ? { from: within(asked), to: plus(within(asked), 6), now: '2026-12-22T16:00+01:00', unread: [], busy: [] } : { entries: [] })
    let waits = false
    const first = slow.includes('global') ? { from: WEEK, to: plus(WEEK, 6), now: '2026-12-22T16:00+01:00', unread: [], busy: THEIRS } : { entries: MINE }
    const page = await show('/global', { more: { [slow]: (asked: Asked) => (waits ? new Promise((told) => { tell = () => told(answer(asked)) }) : first) } })
    expect(page.all('.every-busy').length).toBeGreaterThan(3)
    waits = true
    await page.press('Alt+F')
    await later(100)
    expect(page.all('.every-busy')).toEqual([])
    expect(page.text).toContain('Asking every level for 28 Dec 2026 – 3 Jan 2027…')
    tell?.()
    await later(100)
    expect(said(page.the('.every-overlaps', ''))).toBe('No overlaps in this week.')
  })

  it('claims nothing of a day’s free hours while they are on their way, nor those of the day before', async () => {
    let tell: (() => void) | undefined
    const page = await show('/global?day=2026-12-29', { more: {
      '/api/levels/personal/week/free': ({ query }: Asked) => {
        const told = { ...FREE, free: [slot(query['when'] ?? '', '09:00', '12:00')] }
        return query['when'] === '2026-12-29' ? told : new Promise((answer) => { tell = () => answer(told) })
      },
    } })
    expect(page.text).toContain('Free between 09:00 and 17:00: 09:00 to 12:00.')
    await page.press('Alt+F')
    await later(100)
    expect(at()).toBe('/global?day=2026-12-30')
    expect(page.text).not.toMatch(/[Ff]ree between/)
    tell?.()
    await later(100)
    expect(page.text).toContain('Free between 09:00 and 17:00: 09:00 to 12:00.')
  })

  it('calls half an hour free, and less than that not', async () => {
    const from = (at: string, minutes: number) => show('/global?day=2026-12-23', { mine: [], theirs: [busy('acme', { day: WED, at, minutes })] })
    expect((await from('09:29', 451)).text).toContain('No half hour is free between 09:00 and 17:00.')
    close()
    expect((await from('09:30', 450)).text).toContain('Free between 09:00 and 17:00: 09:00 to 09:30.')
  })

  it('finds no overlap of what ends as the other begins, nor of what takes no time', async () => {
    const page = await show('/global', {
      theirs: [busy('acme', { day: WED, at: '10:00', minutes: 60 }), busy('dunmore', { day: WED, at: '11:00', minutes: 30 }), busy('acme', { day: WED })],
      mine: [mine('Due', { day: WED, at: '10:30', minutes: 0 }, { kind: 'deadline' })],
    })
    expect(said(page.the('.every-overlaps', ''))).toBe('No overlaps this week.')
  })

  it('shows Personal’s that take no time as such: they overlap with nothing, and an hour of theirs is free', async () => {
    const page = await show('/global', {
      theirs: [busy('acme', { day: WED, at: '10:00', minutes: 60 })],
      mine: [mine('Radio', { day: WED, at: '10:00', minutes: 120 }, { free: true }), mine('Birthday', { day: WED }, { free: true }), mine('Due', { day: WED, at: '10:30', minutes: 0 }, { kind: 'deadline', free: true })],
    })
    expect(said(page.the('.every-overlaps', ''))).toBe('No overlaps this week.')
    expect(onDays(page)['Wed 23 Dec']).toEqual(['Personal: Radio, 10:00–12:00, 120 min, takes no time', 'acme: busy, 10:00–11:00, 1 h', 'Personal: Due, 10:30'])
    expect(page.all('.every-whole .every-busy').map((one) => [one.title, one.classList.contains('is-free')])).toEqual([['Personal: Birthday, all day, takes no time', true]])
    expect(page.all('.every-day .is-free')).toHaveLength(1)
    await page.click(page.the('.every-head button', 'Wed 23'))
    await later(100)
    expect(rows(page)).toEqual([
      ['all day', '–', 'Personal', 'Birthday, takes no time', '–'],
      ['10:00–12:00', '120 min', 'Personal', 'Radio, takes no time', '–'],
      ['10:00–11:00', '1 h', 'acme', 'busy: to its schedule', 'nothing'],
      ['10:30', '–', 'Personal', 'Due', '–'],
    ])
  })

  it('reads a day as a list: what, how long, and with what it overlaps', async () => {
    const page = await show()
    await page.click(page.the('.every-head button', 'Wed 23'))
    await later(100)
    expect(at()).toBe('/global?day=2026-12-23')
    expect(title(page)).toBe('Global schedule Wed 23 Dec')
    expect(rows(page)).toEqual([
      ['Tue 22 Dec 23:00–01:00 on Wed 23 Dec', '2 h', 'acme', 'busy: to its schedule', 'nothing'],
      ['10:00–11:00', '1 h', 'acme', 'busy: to its schedule', 'Personal, 45 min; dunmore, 15 min'],
      ['10:15–11:00', '45 min', 'Personal', 'Tax call', 'acme, 45 min; dunmore, 15 min'],
      ['10:45–11:15', '30 min', 'dunmore', 'busy: to its schedule', 'acme, 15 min; Personal, 15 min'],
      ['12:00', '–', 'Personal', 'Send the form', '–'],
    ])
    expect(page.all<HTMLAnchorElement>('.every-list a').map((a) => a.getAttribute('href'))).toEqual([
      '/l/acme/schedule?when=2026-12-21', '/l/acme/schedule?when=2026-12-21', '/l/personal/schedule/Taxcall?on=2026-12-23T10%3A15',
      '/l/dunmore/schedule?when=2026-12-21', '/l/personal/schedule/Sendtheform?on=2026-12-23T12%3A00',
    ])
    // of Personal's free hours, what the tenants leave: 15 minutes before 11:30 are none
    expect(page.text).toContain('Free between 09:00 and 17:00: 09:00 to 10:00, 11:15 to 17:00.')
    await page.press('Alt+F')
    await later(100)
    expect(at()).toBe('/global?day=2026-12-24')
    expect(rows(page)).toEqual([['all day', '–', 'Personal', 'Day off', '–']])
    await page.press('Alt+B')
    await later(100)
    expect(at()).toBe('/global')
    expect(page.all('.every-day')).toHaveLength(7)
  })

  it('leads the focus to the list and back to its day', async () => {
    const page = await show()
    const pressed = async (button: HTMLElement) => { button.focus(); await page.click(button); await later(100) }
    await pressed(page.the('.every-head button', 'Fri 25'))
    expect([document.activeElement?.tagName, said(document.activeElement)]).toEqual(['BUTTON', expect.stringMatching(/^Show the week/)])
    await page.press('Alt+F')
    await later(100)
    await pressed(page.the('main button', 'Show the week'))
    expect(document.activeElement?.closest('.every-head')?.getAttribute('data-day')).toBe('2026-12-26')
  })

  it('says what is free of a day that is not over, and that its reader works on', async () => {
    const taken = await show('/global?day=2026-12-25')
    expect(taken.text).toContain('No half hour is free between 09:00 and 17:00.') // acme has the whole day
    close()
    for (const day of ['2026-12-21', '2026-12-26']) { // Monday is over, and nobody works on Saturday
      const page = await show(`/global?day=${day}`)
      expect(page.text).not.toMatch(/[Ff]ree between/)
      close()
    }
    const page = await show('/global?day=2026-12-29')
    expect(page.text).toContain('Nothing on this day in any level.')
    expect(page.text).toContain('Free between 09:00 and 17:00: 09:00 to 10:15, 11:00 to 17:00.')
  })

  it('shows this week for an address that names no day', async () => {
    for (const query of ['week=never', 'day=2026-13-01', 'week=2026-12']) {
      const page = await show(`/global?${query}`)
      expect(title(page)).toContain('this week')
      close()
    }
  })

  it('says of whom not all is here, and claims no hour of it to be free', async () => {
    const page = await show('/global', { theirs: [], unread: [{ level: 'acme', module: 'schedule', code: 'ENTRIES_LEFT_OUT' }] })
    expect(page.text).toContain('Not every entry of acme is here, so an hour that looks free may not be.')
    expect(said(page.the('.every-overlaps', ''))).toBe('No overlaps among what is here.')
    close()
    const day = await show('/global?day=2026-12-23', { unread: [{ level: 'acme', module: null, code: 'LEVEL_BEING_RESTORED' }] })
    expect(rows(day)).toHaveLength(5)
    expect(day.text).not.toContain('Free between')
  })

  it('shows the tenants’ when Personal’s can’t be read, and the other way round', async () => {
    const no = () => refused(500, 'CATALOG_CORRUPT', 'the schedule can’t be read', 'Restore it.')
    const page = await show('/global', { more: { '/api/levels/personal/week': no } })
    expect(page.all('.every-day .every-busy')).toHaveLength(4)
    expect(page.text).toContain('Not every entry of Personal is here')
    close()
    const own = await show('/global', { more: { '/api/global/week': no } })
    expect(own.all('.every-day .every-busy')).toHaveLength(2)
    expect(own.text).toContain('Not every entry of the tenants is here')
    close()
    const none = await show('/global', { more: { '/api/global/week': no, '/api/levels/personal/week': no } })
    expect(none.text).toContain('The week could not be read, so nothing here says what is on in it.')
    expect(none.all('.every-busy')).toEqual([])
  })

  it('asks for nothing of Personal’s that a console held to a tenant is refused, and says why it isn’t here', async () => {
    const start = { ...START, levels: [level('personal', 1, null), level('acme', 2, 'blue')], held_to: 'acme' }
    for (const address of ['/global', '/global?day=2026-12-23']) {
      const page = await show(address, { theirs: THEIRS.slice(0, 3), more: { '/api/start': start } })
      expect(page.text).toContain('Personal’s entries are not here, so an hour that looks free may not be: TOFT_TENANT holds this console to acme.')
      expect(page.text).not.toContain('Not every entry of')
      expect(page.text).not.toMatch(/[Ff]ree between/)
      expect(page.asked.filter(({ path }) => path.startsWith('/api/levels/personal/week'))).toEqual([])
      expect(page.all('.every-busy, .every-list tbody tr').length).toBeGreaterThan(1)
      close()
    }
    const gone = await show('/global', { unread: [{ level: 'acme', module: 'schedule', code: 'CATALOG_BUSY' }], more: { '/api/start': start } })
    expect(gone.text).toContain('Not every entry of acme is here, so an hour that looks free may not be.')
    expect(gone.text).toContain('Personal’s entries are not here')
    close()
    const alone = await show('/global', { theirs: THEIRS.slice(0, 1), more: { '/api/start': start } })
    expect(alone.text).toContain('No overlaps among what is here.')
    close()
    const own = await show('/global', { more: { '/api/start': { ...start, held_to: 'personal' } } })
    expect(own.all('.every-busy.is-mine').length).toBeGreaterThan(1)
  })

  it('has nothing that changes an entry, and asks no tenant what it is busy with', async () => {
    const page = await show('/global?day=2026-12-23')
    expect(page.asked.filter(({ method, path }) => method !== 'GET' || /levels\/(acme|dunmore)\/(schedule|week)/.test(path))).toEqual([])
    expect(page.all('main form, main [draggable=true]')).toEqual([])
  })
})
