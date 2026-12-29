// Screen 7: a week and a month of a schedule, what is moved in it with the keys and the mouse, the form of
// an entry, an hour for a task, and a calendar file. The server's answers are its own (`answers.json`): it
// is Thursday 24 December 2026, 09:12, in Oslo. Where an entry stands is in tests/timetable.test.ts.
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { nextTick } from 'vue'
import { notice } from '../src/notices'
import { entryOf, REAL, weekOf } from './answers'
import { type Answers, type Asked, close, hand, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'
import { daysAsked, REVIEW, SCHEDULED } from './scheduling'

afterEach(close)
const AT = '/api/levels/acme/schedule'
const WEEK = '/l/acme/schedule?when=2026-12-21'
const ENTRY = `/l/acme/schedule/${REVIEW}?on=2026-12-24T14:30`
const week = weekOf('week')
const idOf = (title: string) => week.entries.find((one) => one.title.includes(title))?.id ?? ''
const editOf = (title: string) => week.entries.find((one) => one.title.includes(title))?.edit
const takes = (id: string, answer: Answers[string] = () => ({ ...REAL.schedule.moved, ...undoneBy() })): Answers => ({ [`POST ${AT}/${id}/update`]: answer })
const at = () => location.pathname + location.search
const entry = (page: ShownPage, title: string) => page.the('.entry-link', title)
/** What was sent there, but for what says which draft it is of. */
const bodies = (page: ShownPage, path: string) => page.of(path, 'POST').map(({ body }) => Object.fromEntries(Object.entries(body as object).filter(([name]) => name !== 'draft')))
const weeksAsked = (page: ShownPage) => page.of('/schedule').map(({ query }) => query.when)
const field = (page: ShownPage, name: string) => (page.all<HTMLInputElement>('label.entry-field').find((one) => one.textContent?.trim().startsWith(name))?.querySelector('input, textarea') as HTMLInputElement | null)?.value
/** Press the entry's own keys, one after another, from where the focus is. */
const keys = async (page: ShownPage, ...pressed: string[]) => { for (const one of pressed) await page.press(one) }

it('says of a task that waits since when it is to chase, and not that it is late', async () => {
  const [task] = week.tasks
  const waits = { ...task, status: 'waiting', due: '2026-12-22', late: false }
  const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => ({ ...daysAsked(asked), tasks: [waits] }) })
  const link = page.the('.entry-link.is-task', '')
  expect(link.getAttribute('aria-label')).toMatch(/, a task, to chase since Tue 22 Dec$/)
  expect(link.className).not.toContain('is-late')
})

it('Personal’s entries and tasks have a lock in a tenant, and none in Personal, where they are its own', async () => {
  const locked = (page: ShownPage) => page.all('.entry-link').filter((one) => one.querySelector('.icon')).map((one) => /^[^,]*/.exec(one.getAttribute('aria-label') ?? '')?.[0])
  const [task] = week.tasks
  const theirs = { ...task, id: 'personal:T1', title: 'personal:Pay the rent' }
  for (const address of [WEEK, `${WEEK}&view=month`]) {
    const page = await open(address, { ...SCHEDULED, [AT]: (asked: Asked) => ({ ...daysAsked(asked), tasks: [task, theirs] }) })
    expect(new Set(locked(page)), address).toEqual(new Set(['Dentist', 'Pay the rent']))
    close()
  }
  const own = await open(WEEK.replace('acme', 'personal'), Object.fromEntries(Object.entries(SCHEDULED).map(([path, answer]) => [path.replace('/acme/', '/personal/'), answer])))
  expect([own.all('.entry-link').length > 5, locked(own)]).toEqual([true, []])
})

it('Ctrl+K says of each act of the page what it is of', async () => {
  const page = await open(WEEK, SCHEDULED)
  await page.press('Ctrl+K')
  const group = page.all('.palette [role=group]').find((one) => one.querySelector('.palette-group')?.textContent?.startsWith('On this page'))
  const lines = [...group?.querySelectorAll('[role=option]') ?? []].map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim()).join('\n')
  for (const line of [/^Join “Grants review”: https:/m, /^Meeting notes/m, /^Import \.ics…/m, /^New entry…/m]) expect(lines).toMatch(line)
})

describe('the week', () => {
  it('is asked for by its days, and shows each entry on its own, with the tasks that are due', async () => {
    const page = await open(WEEK, SCHEDULED)
    expect(weeksAsked(page).sort()).toEqual(['2026-12-21..2026-12-27', 'today'])
    const days = page.all('.timetable-day').map((day) => `${day.getAttribute('aria-label')}: ${[...day.querySelectorAll('.entry-link')].map((one) => one.textContent?.trim().replace(/\s+/g, ' ')).join(' | ')}`)
    expect(days).toEqual([
      'Mon 21 Dec: ', 'Tue 22 Dec: Dentist12:00–13:00 | Night watch22:00–07:00', 'Wed 23 Dec: … Night watchuntil 07:00 | Copy them10:00 | 10:15 Stand-up | 17:00 Close the quarter',
      'Thu 24 Dec: Grants review14:30–15:15 ↻', 'Fri 25 Dec: ', 'Sat 26 Dec: ', 'Sun 27 Dec: ',
    ])
    // a box beside another has room for the hour it begins at: how long it is, its height and its name say
    expect(page.all('.is-thin .entry-link').map((one) => one.getAttribute('aria-label'))).toContain('Copy them, time block, Wed 23 Dec 10:00–12:00')
    const dues = page.all('.timetable-cell').map((cell) => cell.textContent?.trim())
    expect(dues).toEqual(['', 'Hold the totals against last month', '', '', 'Copy the <b>invoices</b>', '', ''])
    expect(page.all('.entry-bar').map((bar) => [bar.textContent?.trim(), bar.style.gridColumn])).toEqual([['Year-end freeze', '6 / 9']])
    expect(page.the('.timetable-head[aria-current=date]', '').textContent).toContain('Thu 24')
    expect(page.all('.entry-link').filter((one) => one.textContent?.includes('Night watch'))[1]?.getAttribute('aria-label')).toBe('Night watch, time block, Tue 22 Dec 22:00–07:00 on Wed 23 Dec')
    expect(page.all('b').map((one) => one.textContent)).not.toContain('invoices') // a title is a text
    expect(page.asked.filter(({ method, path }) => method !== 'GET' && path.startsWith('/api/levels'))).toEqual([]) // to look records no run
  })

  it('draws what takes no time without a colour, and says so in its name', async () => {
    const entries = week.entries.map((one) => ({ ...one, free: one.title === 'Year-end freeze' || one.kind === 'deadline' }))
    const page = await open(WEEK, { ...SCHEDULED, [AT]: { ...week, entries } })
    expect(page.all('.entry-link.is-free').map((one) => one.getAttribute('aria-label'))).toEqual(['Year-end freeze, time block, Fri 25 Dec to Sun 27 Dec, takes no time'])
  })
  it('is this week at the screen’s own address, and the days are walked by the week', async () => {
    const page = await open('/l/acme/schedule', SCHEDULED)
    expect(page.button('This week').getAttribute('aria-current')).toBe('true')
    await page.click(page.button('The week after'))
    expect([at(), page.text.includes('28 Dec 2026 – 3 Jan 2027')]).toEqual(['/l/acme/schedule?when=2026-12-28', true])
    await page.press('Alt+P')
    expect(at()).toBe('/l/acme/schedule')
    await page.press('Alt+B')
    expect(at()).toBe('/l/acme/schedule?show=month') // this month, whichever that is when it opens
    expect(page.the('h2', '').textContent).toContain('December 2026')
    await page.press('Alt+F')
    expect(at()).toBe('/l/acme/schedule?when=2027-01&show=month')
    await page.press('Alt+O')
    expect(at()).toBe('/l/acme/schedule?show=month')
    await page.press('Alt+B')
    expect(at()).toBe('/l/acme/schedule')
  })

  it('that can’t be read says so, and never that nothing is on', async () => {
    const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => (asked.query.when === 'today' ? weekOf('today') : refused(500, 'CATALOG_BROKEN', 'the catalog can’t be read', 'Run toft doctor.')) })
    expect(page.text).toContain('The week could not be read, so nothing here says what is on in it.')
    expect(page.text).toContain('the catalog can’t be read')
    expect(page.text).not.toContain('Nothing in this week')
    expect(page.all('.timetable')).toEqual([])
  })
  it('says what was left out of it, and why', async () => {
    const warnings = [{ code: 'ENTRY_DAMAGED', message: 'the rule of “Backup” can’t be read, so it is on no day here', hint: 'Give it another: toft schedule update' }]
    const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => ({ ...daysAsked(asked), warnings }) })
    expect(page.text).toContain('the rule of “Backup” can’t be read, so it is on no day here')
  })
  it('with nothing on says that, with what to do about it; one with only Personal’s says whose', async () => {
    const page = await open('/l/acme/schedule?when=2026-12-07', SCHEDULED)
    expect(page.text).toContain('Nothing in this week yet')
    const [dentist] = week.entries
    page.answers[AT] = () => ({ ...week, entries: [dentist], tasks: [] })
    await page.click(page.button('This week'))
    await page.click(page.the('label.check', 'Personal’s'))
    expect(at()).toBe('/l/acme/schedule?personal=no')
    expect(page.text).toContain('Nothing of acme’s own in this week')
  })

  it('is the one that was asked for last, whichever answer comes last', async () => {
    const page = await open(WEEK, SCHEDULED)
    page.answers[AT] = async (asked: Asked) => {
      if (asked.query.when?.startsWith('2026-12-28')) await new Promise((done) => setTimeout(done, 900))
      return daysAsked(asked)
    }
    await page.click(page.button('The week after'))
    expect(page.text).toContain('Asking for 28 Dec 2026 – 3 Jan 2027')
    expect(page.all('.timetable')).toEqual([])
    await page.click(page.button('The week before'))
    await later(1000)
    expect(page.the('h2', '21 – 27 Dec').textContent).toContain('week 52')
    entry(page, 'Close the quarter')
  })

  it('tells where the clocks change, on its line and on the day', async () => {
    const page = await open('/l/acme/schedule?when=2027-03-22', SCHEDULED)
    expect(page.text).toContain('the clocks go forward on Sun 28 Mar 2027')
    expect(page.all('.clock-change')).toEqual([]) // that hour is above those that show
    page.answers[AT] = (asked: Asked) => ({ ...daysAsked(asked), ...(asked.query.when === 'today' ? {} : { entries: [{ ...weekOf('summer').entries[1], at: '01:30', until: '05:30', minutes: 180, notes: ['the clocks go forward while it lasts: it ends at 05:30'] }] }) })
    await later(20_000)
    expect(page.all('.clock-change').map((one) => one.textContent)).toEqual(['No 02:00–03:00'])
    expect(entry(page, 'Call the').textContent).toContain('The clocks go forward while it lasts: it ends at 05:30.')
    expect(entry(page, 'Call the').closest<HTMLElement>('.entry-box')?.style.height).toBe('199px') // four hours of the clock
    await page.click(page.button('This week'))
    page.answers[AT] = (asked: Asked) => ({ ...weekOf('autumn'), from: asked.query.when?.split('..')[0], to: asked.query.when?.split('..')[1] })
    await page.click(page.button('The week after'))
    expect(page.text).toContain('the clocks go back on Sun 31 Oct 2027')
  })
})

describe('to a day', () => {
  it('goes by what is typed, as the server reads it', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.press('Alt+W')
    await page.fill('Go to a day', '28 mar')
    await page.press('Enter')
    expect(bodies(page, '/read')).toEqual([{ kind: 'deadline', day: '28 mar' }])
    expect(at()).toBe('/l/acme/schedule?when=2027-03-22')
    await page.press('Alt+B')
    await page.fill('Go to a day', '28 mar')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/schedule?when=2027-03&show=month') // of a month, its month
  })
  it('says why it goes nowhere, and stays', async () => {
    const page = await open(WEEK, { ...SCHEDULED, [`POST ${AT}/read`]: { wrong: { param: 'day', message: '`day` is no day', hint: 'Write 28 Mar, fri or tomorrow.' } } })
    await page.fill('Go to a day', 'soon')
    await page.press('Enter')
    expect(page.the('[role=alert]', '').textContent).toContain('is no day. Write 28 Mar, fri or tomorrow.')
    expect(at()).toBe(WEEK)
    await page.fill('Go to a day', 'soone')
    expect(page.all('[role=alert]')).toEqual([])
  })
  it('that an address has wrong says so over this week', async () => {
    const page = await open('/l/acme/schedule?when=2026-02-30', SCHEDULED)
    expect(page.text).toContain('The address names no day and no month: “2026-02-30”. This is the current week.')
    expect(weeksAsked(page)).toContain('2026-12-21..2026-12-27')
  })
})

describe('the month', () => {
  it('shows an entry with a time on each of its days, as the week does', async () => {
    const [one] = weekOf('month').entries.filter(({ all_day }) => !all_day)
    const lasting = (title: string, day: string, at: string, last_day: string, until: string) => ({ ...one, id: title, on: `${day}T${at}`, title, day, at, last_day, until, series: false, repeats: null })
    const page = await open('/l/acme/schedule?when=2027-02', { ...SCHEDULED, [AT]: (asked: Asked) => ({
      ...daysAsked(asked), entries: [lasting('On call', '2027-01-29', '17:00', '2027-02-02', '08:00'), lasting('Load', '2027-02-10', '22:00', '2027-02-11', '06:00'), lasting('Late', '2027-02-12', '22:00', '2027-02-12', '00:00')],
    }) })
    // begun in the month before, it is on the first two days of this one
    expect(page.all('.month-week').map((week) => [...week.querySelectorAll<HTMLElement>('.entry-bar')].map((bar) => [bar.style.gridColumn, bar.textContent])).filter((bars) => bars.length)).toEqual([
      [['2 / 4', '‹ On call, until 08:00']], [['4 / 6', '22:00 Load']],
    ])
    expect(page.all('.month-day').filter((day) => day.textContent?.includes('Late'))).toHaveLength(1)
    // and what is a bar is in no day's own list too
    expect(page.all('.month-day').filter((day) => /On call|Load/.test(day.textContent ?? ''))).toEqual([])
    expect(page.all('.entry-link')).toHaveLength(3)
    expect(page.the('.entry-bar a', 'On call').getAttribute('aria-label')).toContain('Fri 29 Jan 2027 17:00–08:00 on Tue 2 Feb 2027')
  })

  it('has four of a day, says how many more, and goes to a day’s week', async () => {
    const more = week.entries.filter((one) => one.day === '2026-12-23')
    const page = await open('/l/acme/schedule?when=2026-12', { ...SCHEDULED, [AT]: (asked: Asked) => ({ ...daysAsked(asked), entries: [...weekOf('month').entries, ...more.map((one) => ({ ...one, id: `${one.id}B` }))] }) })
    expect(weeksAsked(page)).toContain('2026-11-30..2027-01-03')
    const day = page.the('.month-day', 'Wed 23 Dec')
    expect([day.querySelectorAll('.entry-link').length, day.textContent?.includes('and 3 more')]).toEqual([3, true])
    expect(page.all('.month-day.is-other')).toHaveLength(4)
    await page.click(page.the('button', '3 more on Wed 23 Dec: open its week'))
    expect(at()).toBe('/l/acme/schedule') // which is this one
  })
  it('is walked by the arrows, over the days with nothing on', async () => {
    const page = await open('/l/acme/schedule?when=2026-12', SCHEDULED)
    const now = () => document.activeElement?.textContent?.trim()
    entry(page, 'Thu 17 Dec').focus()
    await page.press('ArrowRight')
    expect(now()).toBe('22:00 Night watch') // it lasts into the next day, so it is above what is on this one
    await page.press('ArrowDown')
    expect(now()).toBe('Hold the totals against last month')
    await page.press('ArrowDown')
    await page.press('ArrowRight')
    expect(now()).toBe('17:00 Close the quarter')
    entry(page, 'Thu 24 Dec').focus()
    await page.press('ArrowUp')
    expect(now()).toBe('14:30 Grants review')
    expect(document.activeElement?.getAttribute('aria-label')).toContain('Thu 17 Dec')
  })
})

describe('what is on now, and next', () => {
  it('is said first, and joined at its whole address by the key', async () => {
    const page = await open(WEEK, SCHEDULED)
    expect(page.the('.next-up', '').textContent?.replace(/\s+/g, ' ')).toContain('Thursday 24 December 2026, 09:12 · next is Grants reviewEnter at 14:30, for 45 min')
    expect(page.the('.next-up .tip', 'Join').textContent).toContain('https://meet.example/j/845?pwd=a1')
    expect(page.tabs).toEqual([])
    await page.press('Alt+C')
    expect(page.tabs).toEqual(['https://meet.example/j/845?pwd=a1'])
    const opens = vi.fn()
    vi.stubGlobal('open', opens)
    await page.press('Alt+C')
    // the page there gets neither a hold of the console nor its address
    expect(opens).toHaveBeenCalledExactlyOnceWith('https://meet.example/j/845?pwd=a1', '_blank', 'noopener,noreferrer')
    expect(page.the('.entry-box', 'Grants review').querySelector('.entry-acts button')?.textContent).toContain('https://meet.example/j/845?pwd=a1')
  })
  it('is asked for again after a change', async () => {
    const page = await open(WEEK, { ...SCHEDULED, ...takes(idOf('Stand-up')) })
    entry(page, 'Stand-up').focus()
    await keys(page, ' ', 'ArrowDown')
    const today = () => weeksAsked(page).filter((when) => when === 'today').length
    const before = today()
    page.answers[AT] = (asked: Asked) => ({ ...daysAsked(asked), ...(asked.query.when === 'today' && { entries: [{ ...week.entries.find((one) => one.id === REVIEW), title: 'Moved to now', at: '10:00', until: '10:30', start: '2026-12-24T10:00+01:00', end: '2026-12-24T10:30+01:00' }] }) })
    await page.press(' ')
    expect([today(), page.the('.next-up', '').textContent]).toEqual([before + 1, expect.stringContaining('next is Moved to now')])
  })
  it('opens nothing but an address of the web', async () => {
    const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => {
      const all = daysAsked(asked) as typeof week
      return { ...all, entries: all.entries.map((one) => ({ ...one, join: one.join && 'file:///C:/Windows/notepad.exe' })) }
    } })
    await page.press('Alt+C')
    expect(page.tabs).toEqual([])
    expect(page.the('.notice', '').textContent).toContain('There is no web address to open.')
  })
  it('gives its keys to the entry that has the focus, and has them again after', async () => {
    const page = await open(WEEK, { ...SCHEDULED, [`POST ${AT}/${idOf('Copy them')}/notes`]: refused(409, 'X', 'not now', 'Later.') })
    const next = () => page.all('.next-up button').filter((one) => one.getAttribute('aria-keyshortcuts')).map((one) => one.textContent?.trim().slice(0, 4))
    expect(next()).toEqual(['Join', 'Meet'])
    entry(page, 'Copy them, time block').focus()
    await settled()
    expect(next()).toEqual(['Join']) // that one has no address
    await page.press('Alt+E')
    expect(page.of(`/${idOf('Copy them')}/notes`, 'POST')).toHaveLength(1)
    page.button('New entry…').focus()
    await later(400)
    expect(next()).toEqual(['Join', 'Meet'])
  })
  it('changes nothing of the page while the focus is on its way from one entry to another', async () => {
    // a press of the mouse takes it off the first before the second has it: what is drawn then gives it back
    // (`rows.ts`), and the browser begins no drag
    const page = await open(WEEK, SCHEDULED)
    entry(page, 'Copy them, time block').focus()
    await settled()
    const was = page.the('.next-up', '').textContent
    ;(document.activeElement as HTMLElement).blur()
    await nextTick()
    await nextTick()
    expect(page.the('.next-up', '').textContent).toBe(was)
    entry(page, 'Close the quarter').focus()
    await later(0)
    expect(document.activeElement?.textContent).toContain('Close the quarter')
  })
  it('makes the notes of that day of the series, and goes to them', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.press('Alt+E')
    expect(bodies(page, '/notes')).toEqual([{ on: '2026-12-24T14:30' }])
    expect(at()).toBe(`/l/acme/documents/${REAL.schedule.notes.document}`)
    expect(page.the('.notice', '').textContent).toContain('Made “Grants review, 24 Dec 2026” (schedule.notes).')
    expect(page.the('.notice', '').textContent).toContain('Undo')
  })
})

describe('an entry that is moved', () => {
  it('goes with the keys where they say, and is changed once it is set down', async () => {
    const page = await open(WEEK, { ...SCHEDULED, ...takes(idOf('Stand-up')) })
    entry(page, 'Stand-up').focus()
    await page.press(' ')
    expect(page.the('.moving', '').textContent).toContain('“Stand-up”, Wed 23 Dec 10:15–10:30, 15 min')
    await keys(page, 'ArrowRight', 'ArrowDown', 'ArrowDown', 'Shift+ArrowDown')
    expect(page.the('.moving', '').textContent).toContain('“Stand-up”, Thu 24 Dec 10:45–11:15, 30 min')
    expect(document.activeElement?.getAttribute('aria-label')).toContain('picked up') // it has the focus where it went
    expect(bodies(page, '/update')).toEqual([])
    await page.press(' ')
    expect(bodies(page, '/update')).toEqual([{ day: '2026-12-24', at: '10:45', length: '30 min', seen: editOf('Stand-up') }])
    expect(page.the('.notice', '').textContent).toContain('(schedule.update).')
  })
  it('says what the change makes of it, and which days stay as they were', async () => {
    const page = await open(WEEK, { ...SCHEDULED, ...takes(idOf('Stand-up'), () => ({ ...REAL.schedule.moved, notes: ['its first day is there too'], stays: ['Thu 31 Dec stays at 10:00'], ...undoneBy() })) })
    entry(page, 'Stand-up').focus()
    await keys(page, ' ', 'ArrowDown', ' ')
    expect(page.the('.notice', '').textContent).toContain('(schedule.update). Its first day is there too. Thu 31 Dec stays at 10:00.')
  })
  it('is never left in the air: Tab goes nowhere while one is, and a press of the mouse puts it back', async () => {
    const page = await open(WEEK, SCHEDULED)
    entry(page, 'Stand-up').focus()
    await keys(page, ' ', 'ArrowRight')
    const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })
    entry(page, 'Stand-up').dispatchEvent(tab)
    await settled()
    expect([tab.defaultPrevented, page.the('.moving', '').textContent?.includes('Thu 24 Dec')]).toEqual([true, true])
    page.the('h1', '').dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await settled()
    expect([entry(page, 'Stand-up').getAttribute('aria-label')?.includes('Wed 23 Dec 10:15'), page.all('.moving')]).toEqual([true, []])
    expect(bodies(page, '/update')).toEqual([])
  })
  it('stays picked up while Space is held', async () => {
    const page = await open(WEEK, SCHEDULED)
    entry(page, 'Stand-up').focus()
    await page.press(' ')
    await page.press(' ', undefined, true)
    expect(page.the('.moving', '').textContent).toContain('“Stand-up”')
  })
  it('stands where it was after Esc, or when it is set down there', async () => {
    const page = await open(WEEK, SCHEDULED)
    entry(page, 'Stand-up').focus()
    await keys(page, ' ', 'ArrowRight')
    expect(entry(page, 'Stand-up').getAttribute('aria-label')).toContain('Thu 24 Dec')
    await page.press('Escape')
    expect(entry(page, 'Stand-up').getAttribute('aria-label')).toContain('Wed 23 Dec 10:15')
    await keys(page, ' ', 'ArrowRight', 'ArrowLeft', 'Enter')
    expect(bodies(page, '/update')).toEqual([])
  })
  it('stands there while that is being done, and where it was when it is refused', async () => {
    const page = await open(WEEK, { ...SCHEDULED, ...takes(idOf('Stand-up'), async () => {
      await new Promise((done) => setTimeout(done, 500))
      return refused(409, 'ENTRY_CHANGED', 'the entry was changed since you read it', 'See what it says now.')
    }) })
    entry(page, 'Stand-up').focus()
    await keys(page, ' ', 'ArrowDown', ' ')
    expect(entry(page, 'Stand-up').getAttribute('aria-label')).toContain('10:30–10:45')
    await later(600)
    expect(entry(page, 'Stand-up').getAttribute('aria-label')).toContain('10:15–10:30')
    expect(page.the('.notice', '').textContent).toContain('the entry was changed since you read it')
  })
  it('of a series asks which ones first, and only then changes that day, or every one', async () => {
    const page = await open(WEEK, SCHEDULED)
    const move = async () => { entry(page, 'Grants review').focus(); await keys(page, ' ', 'ArrowDown', ' '); await later(500) }
    await move()
    expect(page.the('[role=alertdialog]', '').textContent).toContain('Move it to Thu 24 Dec 14:45?')
    expect(page.the('[role=alertdialog]', '').textContent).toContain('“Grants review” repeats every Thu.')
    await page.press('Escape')
    expect([bodies(page, '/update'), entry(page, 'Grants review').getAttribute('aria-label')?.includes('14:30')]).toEqual([[], true])
    await move()
    await page.press('Enter')
    expect(bodies(page, '/update')).toEqual([{ at: '14:45', on: '2026-12-24T14:30', seen: editOf('Grants') }])
    await move()
    await page.click(page.button('Every one'))
    expect(bodies(page, '/update')[1]).toEqual({ at: '14:45', on: '2026-12-24T14:30', every: true, seen: editOf('Grants') })
  })
  it('keeps the focus when it is known otherwise from then on: at another hour, or on another day, of each week', async () => {
    let [day, time, title] = ['2026-12-24', '14:30', 'Grants review']
    const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => {
      const all = daysAsked(asked) as typeof week
      return { ...all, entries: all.entries.map((one) => (one.id === REVIEW ? { ...one, title, day, last_day: day, at: time, on: `${day}T${time}` } : one)) }
    } })
    const every = async () => { await page.press(' '); await later(500); await page.click(page.button('Every one')); await later(500) }
    entry(page, 'Grants review').focus()
    ;[time, title] = ['14:15', 'Grants, at 14:15'] // as the server says it once it is moved
    await keys(page, ' ', 'ArrowUp')
    await every()
    expect(document.activeElement?.getAttribute('aria-label')).toContain('Grants, at 14:15')
    ;[day, title] = ['2026-12-23', 'Grants, on Wed']
    await keys(page, ' ', 'ArrowLeft')
    await every()
    expect(document.activeElement?.getAttribute('aria-label')).toContain('Grants, on Wed')
    await keys(page, ' ', 'ArrowDown') // and it is there to be moved on
    expect(page.the('.moving', '').textContent).toContain('“Grants, on Wed”, Wed 23 Dec 14:30')
  })
  it('is moved on from where it is by then, when one move of a series comes right after another', async () => {
    let time = '14:30'
    const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => {
      const all = daysAsked(asked) as typeof week
      return { ...all, entries: all.entries.map((one) => (one.id === REVIEW ? { ...one, at: time, on: `2026-12-24T${time}`, edit: `at ${time}` } : one)) }
    }, ...takes(REVIEW, async () => {
      await new Promise((done) => setTimeout(done, 1500))
      time = '14:45'
      return { ...REAL.schedule.moved, ...undoneBy() }
    }) })
    const later15 = async () => { entry(page, 'Grants review').focus(); await keys(page, ' ', 'ArrowDown', ' '); await later(500); await page.click(page.button('Every one')) }
    await later15()
    await later15()
    await later(3000)
    expect(bodies(page, '/update')).toEqual([
      { at: '14:45', on: '2026-12-24T14:30', every: true, seen: 'at 14:30' }, { at: '15:00', on: '2026-12-24T14:45', every: true, seen: 'at 14:45' },
    ])
  })
  it('is moved, and opens, by its day in the series also when the rest repeats no more', async () => {
    const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => {
      const all = daysAsked(asked) as typeof week
      return { ...all, entries: all.entries.flatMap((one) => (one.id === REVIEW ? [{ ...one, repeats: null }, { ...one, title: 'Grants, early', repeats: null, changed: true, on: '2026-12-31T14:30', day: '2026-12-23', last_day: '2026-12-23', at: '08:00', until: '08:45' }] : [one])) }
    } })
    entry(page, 'Grants, early').focus()
    await keys(page, ' ', 'ArrowDown')
    expect(page.all('.is-held').map((one) => one.textContent)).toEqual([expect.stringContaining('Grants, early')]) // that one alone
    await page.press(' ')
    await later(500)
    expect(page.the('[role=alertdialog]', '').textContent).toContain('“Grants, early” repeats no more: it is on this day and on others.')
    await page.press('Enter')
    expect(bodies(page, '/update')).toEqual([{ at: '08:15', on: '2026-12-31T14:30', seen: editOf('Grants') }])
    await page.click(entry(page, 'Grants, early'))
    expect(page.of(`/schedule/${REVIEW}`).map(({ query }) => query.on)).toEqual(['2026-12-31T14:30'])
  })
  it('of Personal’s is not picked up in a tenant, nor a task’s due date', async () => {
    const page = await open(WEEK, SCHEDULED)
    entry(page, 'Dentist').focus()
    await page.press(' ')
    expect(page.the('.notice', '').textContent).toContain('Personal’s is read-only in acme: open it in Personal.')
    expect(page.the('.entry-box', 'Dentist').textContent).not.toContain('Notes') // they would be the tenant's
    page.link('Hold the totals against last month, a task').focus()
    await page.press(' ')
    expect(page.the('.notice', '').textContent).toContain('Its due date is changed on its own page')
    expect(page.all('.moving')).toEqual([])
  })
  it('goes with the mouse, by quarters of an hour from where it was held', async () => {
    const page = await open(WEEK, { ...SCHEDULED, ...takes(idOf('Stand-up')) })
    const data = { types: ['text/plain'], items: [], getData: () => '', setData: () => undefined } as unknown as DataTransfer
    const one = entry(page, 'Stand-up')
    hand('dragover', page.the('.timetable-day', 'Fri 25 Dec'), data) // of something else
    const drag = Object.assign(new Event('dragstart', { bubbles: true }), { clientX: 0, clientY: 0, dataTransfer: data })
    one.dispatchEvent(drag)
    const over = Object.assign(new Event('dragover', { bubbles: true, cancelable: true }), { clientX: 0, clientY: 14.2 * 50, dataTransfer: data })
    page.the('.timetable-day', 'Fri 25 Dec').dispatchEvent(over)
    await settled()
    expect([over.defaultPrevented, page.the('.entry-ghost', '').textContent]).toEqual([true, 'Stand-up14:15']) // the day begins at 00:00: a night is in the week
    hand('drop', page.the('.timetable-day', 'Fri 25 Dec'), data)
    await settled()
    expect(bodies(page, '/update')).toEqual([{ day: '2026-12-25', at: '14:15', seen: editOf('Stand-up') }])
  })
  it('stays under the mouse where that has it: in its middle, or on the last of its days', async () => {
    const page = await open(WEEK, { ...SCHEDULED, ...takes(idOf('Stand-up')), ...takes(idOf('Year-end')) })
    const drag = async (one: Element, from: object, onto: Element, to: object) => {
      const dataTransfer = { types: ['text/plain'], items: [], getData: () => '', setData: () => undefined }
      one.dispatchEvent(Object.assign(new Event('dragstart', { bubbles: true }), { clientX: 0, clientY: 0, ...from, dataTransfer }))
      onto.dispatchEvent(Object.assign(new Event('dragover', { bubbles: true, cancelable: true }), { clientX: 0, clientY: 0, ...to, dataTransfer }))
      hand('drop', onto, dataTransfer as unknown as DataTransfer)
      await settled()
    }
    // half an hour (25 px) into it, over 14:45 of the other day: it begins at 14:15
    await drag(entry(page, 'Stand-up'), { clientY: 25 }, page.the('.timetable-day', 'Fri 25 Dec'), { clientY: 14.75 * 50 })
    // a bar of three days that is held on its last one, over the Thursday
    const bar = entry(page, 'Year-end freeze')
    bar.getBoundingClientRect = () => new DOMRect(300, 0, 300, 25)
    await drag(bar, { clientX: 550 }, page.the('.timetable-cell', 'Thu 24 Dec'), {})
    expect(bodies(page, '/update')).toEqual([{ day: '2026-12-25', at: '14:15', seen: editOf('Stand-up') }, { day: '2026-12-22', seen: editOf('Year-end') }])
  })
  it('is walked to by the arrows, by days and within one', async () => {
    const page = await open(WEEK, SCHEDULED)
    const now = () => document.activeElement?.getAttribute('aria-label')?.split(',')[0]
    entry(page, 'Dentist').focus()
    const seen: (string | undefined)[] = []
    for (const key of ['ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowRight', 'ArrowRight', 'ArrowDown']) { await page.press(key); seen.push(now()) }
    expect(seen).toEqual(['Night watch', 'Close the quarter', 'Stand-up', 'Grants review', 'Year-end freeze', 'Copy the <b>invoices</b>'])
  })
})

describe('the form of an entry', () => {
  it('opens on the day that was pressed, and saves what was typed of that day alone', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.click(entry(page, 'Grants review'))
    expect(at()).toBe(WEEK) // it opens over the week
    expect([field(page, 'What'), field(page, 'Day'), field(page, 'At'), field(page, 'Length')]).toEqual(['Grants review', '24 Dec 2026', '14:30', '45 min'])
    expect(page.button('only Thu 24 Dec').getAttribute('aria-current')).toBe('true')
    expect(page.button('Save').getAttribute('aria-disabled')).toBe('true')
    await page.fill('At', '15:00')
    await later(200)
    expect(bodies(page, '/read').at(-1)).toEqual({ entry: REVIEW, on: '2026-12-24T14:30', at: '15:00' })
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/update')).toEqual([{ at: '15:00', on: '2026-12-24T14:30', seen: entryOf('day').edit }])
    expect(page.all('dialog')).toEqual([])
  })
  it('changes every one when its reader says so, or when only the whole series has it', async () => {
    const page = await open(ENTRY, SCHEDULED)
    await page.fill('At', '15:00')
    await page.click(page.button('every one'))
    await later(200)
    expect(page.text).toContain('Thu 31 Dec 10:00-10:45 was changed by itself, and stays there.')
    await page.click(page.button('only Thu 24 Dec'))
    await page.click(page.the('button', 'every month'))
    expect([page.button('only Thu 24 Dec').getAttribute('aria-disabled'), page.the('.entry-scope [aria-current=true]', '').textContent]).toEqual(['true', expect.stringContaining('every one')])
    await later(200)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/update')[0]).toMatchObject({ at: '15:00', on: '2026-12-24T14:30', every: true, repeat: expect.stringContaining('') as string })
  })
  it('says what is wrong as it is typed, sends nothing then, and goes to that field', async () => {
    const page = await open(ENTRY, SCHEDULED)
    await page.fill('At', '25:00')
    await later(200)
    expect(page.the('.problem', '').textContent).toContain('is no time of day. Write it as 14:30: a day goes from 00:00 to 23:59.')
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/update')).toEqual([])
    expect((document.activeElement as HTMLInputElement).value).toBe('25:00')
  })
  it('that was saved, and only the answer was lost, says so and closes', async () => {
    const page = await open(ENTRY, { ...SCHEDULED, [`POST ${AT}/${REVIEW}/update`]: ({ body }: Asked) => {
      page.drafts.saved('schedule.update', (body as { draft: object }).draft)
      throw new TypeError('Failed to fetch')
    } })
    await page.fill('At', '15:00')
    await later(200)
    await page.press('Ctrl+Enter')
    await later(3000)
    expect([page.all('.entry-form'), page.the('.notice', '').textContent]).toEqual([[], expect.stringContaining('It was saved after all.')])
  })
  it('that is closed before the answer says all the same that it was not saved', async () => {
    const page = await open(ENTRY, { ...SCHEDULED, [`POST ${AT}/${REVIEW}/update`]: async () => {
      await new Promise((done) => setTimeout(done, 1000))
      return refused(409, 'ENTRY_BUSY', 'something else keeps changing the same entries', 'Try it again in a moment.')
    } })
    await page.fill('At', '15:00')
    await later(200)
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    await later(1500)
    expect(page.the('.notice', '').textContent).toContain('The entry was not saved: something else keeps changing the same entries')
  })
  it('that is closed before its answer got lost says that it can’t tell, and has the page look again', async () => {
    let breaks = () => {}
    const page = await open(ENTRY, { ...SCHEDULED, [`POST ${AT}/${REVIEW}/update`]: () => new Promise((_, failed) => { breaks = () => failed(new TypeError('Failed to fetch')) }) })
    await page.fill('At', '15:00')
    await later(200)
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    const before = page.asked.length
    breaks()
    await settled()
    expect(page.the('.notice', '').textContent).toContain('The entry may be saved or not: the connection broke before the console said what came of this')
    const looked = page.asked.slice(before).filter(({ method }) => method === 'GET').map(({ path }) => path)
    expect(looked).toContain(AT)
  })
  it('stays for who types on while it is saved, and the next press saves that of the entry as it is by then', async () => {
    const day = entryOf('day')
    let now = day
    const page = await open(ENTRY, { ...SCHEDULED, [`${AT}/${REVIEW}`]: () => now, [`POST ${AT}/${REVIEW}/update`]: async () => {
      await new Promise((done) => setTimeout(done, 500))
      now = now === day ? { ...day, at: '15:00', edit: 'NEW' } : now
      return { ...REAL.schedule.moved, ...undoneBy() }
    } })
    await page.fill('At', '15:00')
    await later(200)
    await page.press('Ctrl+Enter')
    await page.fill('What', 'Grants review, and')
    await later(600)
    expect([page.all('dialog').length, field(page, 'What'), field(page, 'At')]).toEqual([1, 'Grants review, and', '15:00'])
    await page.fill('What', 'Grants review, and the rest')
    await later(200)
    await page.press('Ctrl+Enter')
    await later(600)
    expect(bodies(page, '/update')).toMatchObject([{ at: '15:00', seen: day.edit }, { title: 'Grants review, and the rest', seen: 'NEW' }])
    expect(bodies(page, '/update')[1]).not.toHaveProperty('at')
    expect(page.all('dialog')).toEqual([])
  })
  it('sends a field that was emptied as it is, so that nobody takes it for unchanged', async () => {
    const page = await open(ENTRY, { ...SCHEDULED, [`POST ${AT}/${REVIEW}/update`]: refused(400, 'INVALID_PARAMS', '`at` is empty', 'Say when it begins.') })
    await page.fill('At', '')
    await later(200)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/update')).toMatchObject([{ at: '' }])
    expect(page.text).toContain('Say when it begins.')
    expect(field(page, 'At')).toBe('')
  })
  it('keeps what was typed when the entry was changed meanwhile, and shows the rest as it is now', async () => {
    const day = entryOf('day')
    let now = day
    const page = await open(ENTRY, { ...SCHEDULED, [`${AT}/${REVIEW}`]: () => now, [`POST ${AT}/${REVIEW}/update`]: ({ body }: Asked) => ((body as { seen: string }).seen === 'NEW' ? { ...REAL.schedule.moved, ...undoneBy() } : Response.json(REAL.schedule.refused, { status: 409 })) })
    await page.fill('At', '15:00')
    await later(200)
    now = { ...day, title: 'Grants, again', edit: 'NEW' }
    const before = bodies(page, '/read').length
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('The form shows it as it is now, with what you typed. Save it again to keep yours.')
    expect([field(page, 'What'), field(page, 'At')]).toEqual(['Grants, again', '15:00'])
    await later(400)
    expect(bodies(page, '/read').length).toBe(before + 1) // what was typed is another day by now
    // the second of two quick presses does nothing
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/update')[1]).toMatchObject({ at: '15:00', seen: 'NEW' })
    expect(page.all('dialog')).toEqual([])
  })
  describe('of a series that gets another time meanwhile', () => {
    // a day is named by its date in the series and the time the series has: the server knows the old one no more
    const as = { at: '15:00', until: '15:45', edit: 'NEW' }
    let isLater = false
    const answers: Answers = {
      ...SCHEDULED, [`POST ${AT}/${REVIEW}/update`]: ({ body }: Asked) => ((body as { seen: string }).seen === 'NEW' ? { ...REAL.schedule.moved, ...undoneBy() } : Response.json(REAL.schedule.refused, { status: 409 })),
      [AT]: (asked: Asked) => ({ ...daysAsked(asked), entries: week.entries.filter((one) => one.id === REVIEW).map((one) => (isLater ? { ...one, ...as, on: '2026-12-24T15:00' } : one)) }),
      [`${AT}/${REVIEW}`]: ({ query: { on } }: Asked) => {
        if (!isLater) return entryOf('day')
        if (on === '2026-12-24T14:30') return refused(409, 'NOT_ON_THAT_DAY', 'the entry has no such day and time in its series by now', 'Read it again.')
        return on === '2026-12-24T15:00' ? { ...entryOf('day'), ...as, on } : { ...entryOf('series'), ...as, next: { on: '2026-12-31T15:00', day: '2026-12-31' } }
      },
    }
    const isSavedOfThatDay = async (page: ShownPage) => {
      expect([field(page, 'What'), field(page, 'At')]).toEqual(['Grants, all of them', '15:00'])
      expect(page.text).not.toContain('This is what you typed for')
      await later(500) // no form takes a yes before it could be read
      await page.press('Ctrl+Enter')
      expect(bodies(page, '/update').at(-1)).toEqual({ title: 'Grants, all of them', on: '2026-12-24T15:00', seen: 'NEW' })
    }
    it('goes on with that day when it is open', async () => {
      isLater = false
      const page = await open(ENTRY, answers)
      await page.fill('What', 'Grants, all of them')
      isLater = true
      await page.press('Ctrl+Enter')
      expect(page.text).toContain('The form shows it as it is now, with what you typed.')
      await isSavedOfThatDay(page)
    })
    it('has what was typed for that day before', async () => {
      isLater = false
      const page = await open(ENTRY, answers)
      await page.fill('What', 'Grants, all of them')
      await later(2000)
      await page.press('Escape')
      isLater = true
      await later(20_000)
      await page.click(entry(page, 'Grants review'))
      await isSavedOfThatDay(page)
    })
  })
  it('has the day that the server read, not the word, in what is saved', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.click(page.button('New entry…'))
    expect([field(page, 'Day'), field(page, 'At')]).toEqual(['24 Dec 2026', '09:30']) // from now on
    expect((document.activeElement as HTMLInputElement).placeholder).toBe('DBA team: grants review') // to type at once
    await page.fill('What', 'Lunch')
    await page.fill('Day', 'fri')
    await page.fill('At', '14:30')
    await later(200)
    expect(page.the('.entry-reads', '').textContent).toBe('Fri 25 Dec 14:30-15:30')
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/create')).toEqual([{ title: 'Lunch', kind: 'meeting', day: '2026-12-25', at: '14:30', length: '1 h' }])
    expect(page.the('.notice', '').textContent).toContain('(schedule.create).')
  })
  it('begins at the next half hour also before the page has heard what is on today, as Ctrl+K opens it', async () => {
    vi.stubEnv('TZ', 'UTC') // where the page's clock says 15:00
    onTestFinished(() => { vi.unstubAllEnvs() })
    const page = await open(WEEK, { ...SCHEDULED, [AT]: (asked: Asked) => (asked.query.when === 'today' ? new Promise(() => undefined) : daysAsked(asked)) })
    await page.click(page.button('New entry…'))
    expect([field(page, 'Day'), field(page, 'At')]).toEqual(['24 Dec 2026', '15:00'])
  })
  it('has no length for a deadline and counts whole days in days', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.click(page.button('New entry…'))
    await page.fill('What', 'Tax return')
    await page.click(page.the('.entry-form button', 'deadline'))
    expect(field(page, 'Length')).toBeUndefined()
    await page.click(page.the('.entry-whole input', ''))
    expect(field(page, 'At')).toBeUndefined()
    await later(200)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/create')).toEqual([{ title: 'Tax return', kind: 'deadline', day: '2027-03-28', all_day: true }]) // the day that was read
  })
  it('says that an entry takes no time, and asks what is on beside it then', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.click(page.button('New entry…'))
    await page.fill('What', 'Lunch is served')
    await page.click(page.the('.entry-free input', ''))
    await later(200)
    expect(bodies(page, '/read').at(-1)).toMatchObject({ free: true })
    expect(page.the('.entry-command code', '').textContent).toContain('--free')
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/create')).toEqual([expect.objectContaining({ title: 'Lunch is served', free: true })])
    // a deadline takes none anyway: there is nothing to tick, and nothing is sent of it
    await page.click(page.button('New entry…'))
    await page.fill('What', 'Tax return')
    await page.click(page.the('.entry-free input', ''))
    await page.click(page.the('.entry-form button', 'deadline'))
    expect(page.all('.entry-free')).toEqual([])
    await later(200)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/create')[1]).not.toHaveProperty('free')
  })
  const ticked = (page: ShownPage) => (page.the('.entry-free input', '') as HTMLInputElement).checked
  it('gives one day of a series its time again', async () => {
    const free = { ...entryOf('day'), free: true }
    const page = await open(ENTRY, { ...SCHEDULED, [`${AT}/${REVIEW}`]: free })
    expect(ticked(page)).toBe(true)
    await page.click(page.the('.entry-free input', ''))
    await later(2000)
    await page.press('Escape')
    await page.click(entry(page, 'Grants review')) // what was typed is there again, a tick too
    expect(ticked(page)).toBe(false)
    await later(600) // a box takes no yes before it could be read
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/update')).toEqual([{ free: false, on: '2026-12-24T14:30', seen: free.edit }])
  })
  it('keeps what was typed after Esc, and has it again', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.click(page.button('New entry…'))
    await page.fill('What', 'Lunch')
    await later(2000)
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
    expect(page.text).toContain('What you typed for a new entry')
    await page.click(page.the('.timetable-day', 'Fri 25 Dec'))
    expect(field(page, 'What')).toBe('Lunch')
    expect(page.text).toContain('This is what you typed before, and did not save. Discard it to begin with 25 Dec 2026')
    await page.press('Alt+L')
    expect([field(page, 'What'), field(page, 'Day')]).toEqual(['', '25 Dec 2026'])
  })
  it('of another day of the series has what was typed for that one, and says so', async () => {
    const page = await open(ENTRY, SCHEDULED)
    await page.fill('At', '15:00')
    await later(2000)
    await page.press('Escape')
    expect(page.the('.notice', '').textContent).toContain('What you typed for “Grants review” is kept, and not saved.')
    await page.press('Alt+F')
    page.answers[AT] = (asked: Asked) => ({ ...daysAsked(asked), entries: [{ ...week.entries.find((one) => one.id === REVIEW), day: '2026-12-31', last_day: '2026-12-31', at: '10:00', until: '10:45', on: '2026-12-31T14:30', title: 'Grants review, early' }] })
    await later(20_000)
    await page.click(entry(page, 'Grants review, early'))
    expect([field(page, 'At'), page.button('only Thu 24 Dec').getAttribute('aria-current')]).toEqual(['15:00', 'true'])
    expect(page.text).toContain('This is what you typed for Thu 24 Dec, and did not save.')
    await page.press('Alt+L')
    expect([field(page, 'What'), field(page, 'At')]).toEqual(['Grants review, early', '10:00'])
  })

  it('asks which ones go of a series, and removes one of its own at once, with its Undo', async () => {
    const page = await open(ENTRY, { ...SCHEDULED, [`POST ${AT}/${REVIEW}/remove`]: () => ({ ...REAL.schedule.removed, ...undoneBy() }) })
    await page.press('Delete', document.body)
    await later(500)
    expect(page.the('[role=alertdialog]', '').textContent).toContain('Remove “Grants review”?')
    await page.press('Enter')
    expect(bodies(page, '/remove')).toEqual([{ on: '2026-12-24T14:30', seen: entryOf('day').edit }])
    expect(page.the('.notice', '').textContent).toContain('Removed “Grants review” on Thu 24 Dec (schedule.remove).')
    expect(at()).toBe('/l/acme/schedule')
  })
  it('makes a day of its own like the others again', async () => {
    const page = await open(ENTRY, SCHEDULED)
    expect(page.text).toContain('Thu 7 Jan 2027: taken out')
    await page.click(page.the('button', 'Make it like the others, Thu 7 Jan 2027'))
    expect(bodies(page, '/put-back')).toEqual([{ on: '2027-01-07T14:30' }])
  })
  it('has nothing that a day could be like which the series falls on no more', async () => {
    const day = entryOf('day')
    const page = await open(ENTRY, { ...SCHEDULED, [`${AT}/${REVIEW}`]: { ...day, days: day.days.map((one) => ({ ...one, in_series: false })) } })
    const buttons = ['Thu 31 Dec', 'Thu 7 Jan 2027'].map((one) => page.the('button', `Make it like the others, ${one}`))
    expect(buttons.map((one) => one.querySelector('.tip')?.textContent?.trim())).toEqual(['The series falls on that day no more: open it from its week to change or remove it', 'The series falls on that day no more'])
    for (const one of buttons) await page.click(one)
    expect(bodies(page, '/put-back')).toEqual([])
  })
  it('of a series that its address names with no day is that of its next one, over its week', async () => {
    const page = await open(`/l/acme/schedule/${REVIEW}`, { ...SCHEDULED, [`${AT}/${REVIEW}`]: ({ query }: Asked) => (query.on ? entryOf('changed') : { ...entryOf('series'), next: { on: '2026-12-31T14:30', day: '2026-12-31' } }) })
    await settled()
    expect(field(page, 'What')).toBe('Grants review, early')
    expect(weeksAsked(page)).toContain('2026-12-28..2027-01-03')
    await page.press('Escape')
    expect(at()).toBe('/l/acme/schedule?when=2026-12-28')
  })
  it('that is not there says so, over this week', async () => {
    const page = await open('/l/acme/schedule/01K00000000000000000009999', { ...SCHEDULED, [`${AT}/01K00000000000000000009999`]: refused(404, 'ENTRY_NOT_FOUND', 'no such entry here', 'See toft schedule list.') })
    expect(page.the('dialog', '').textContent).toContain('no such entry here')
    entry(page, 'Close the quarter')
  })
  it('of Personal’s is there to read, and leads to where it is changed', async () => {
    const id = idOf('Dentist')
    const address = `schedule/${encodeURIComponent(id)}`
    const page = await open(`/l/acme/${address}`, { ...SCHEDULED, [`/api/levels/acme/${address}`]: { ...REAL.schedule.entry.personals, free: true } })
    const box = page.the('dialog', '')
    expect(box.textContent).toContain('Personal’s is read-only in acme')
    expect(box.textContent).toContain('12:00-13:00, takes no time')
    expect(box.querySelectorAll('input, textarea')).toHaveLength(0)
    expect(page.link('Open in Personal').getAttribute('href')).toBe(`/l/personal/schedule/${id.slice(9)}`)
  })
  it('says how to do the same in a terminal, in words that any shell takes', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.click(page.button('New entry…'))
    await page.fill('What', 'Lunch with Ana')
    await page.fill('At', '14:30')
    await later(200)
    expect(page.the('.entry-command code', '').textContent).toBe("toft --tenant acme schedule create 'Lunch with Ana' --kind meeting --day 2026-12-25 --at 14:30 --length '1 h'")
    await page.fill('What', 'Two\'s "company"')
    expect(page.the('.entry-command code', '').textContent).toContain('can’t be one command')
  })
})

describe('time for a task', () => {
  it('is offered where nothing is on: a press begins a time block there', async () => {
    const page = await open(WEEK, SCHEDULED)
    const card = page.the('.free-hours', '').textContent?.replace(/\s+/g, ' ')
    expect(card).toContain('Thu 24 Dec')
    expect(card).toContain('Fri 25 Dec: Year-end freeze')
    await page.click(page.the('.free-slot', '15:15 to 17:00'))
    expect([field(page, 'Day'), field(page, 'At'), field(page, 'Length'), page.the('.entry-form [aria-current=true].chip', 'time block') !== null]).toEqual(['24 Dec 2026', '15:15', '1 h 45', true])
  })
  it('is set aside at the first hour that is free, or another that its reader steps to', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.click(page.the('button', 'Find an hour for Copy'))
    expect(page.of('/free').at(-1)?.query).toEqual({ when: '2026-12-24..2027-01-07', length: '1 h' })
    const said = () => page.the('.set-aside b, .set-aside strong', '').textContent
    expect(said()).toContain('Thu 24 Dec 09:15–10:15 for “Copy the <b>invoices</b>”')
    await later(500)
    await page.press('ArrowRight')
    expect(said()).toContain('Thu 24 Dec 09:45–10:45')
    await page.press('ArrowLeft')
    await page.press('ArrowLeft')
    expect(said()).toContain('Thu 24 Dec 09:15–10:15')
    await later(500) // the question says something else now
    await page.press('Enter')
    const task = week.tasks.find(({ title }) => title.startsWith('Copy'))
    expect(bodies(page, '/create')).toEqual([{ title: task?.title, kind: 'time_block', day: '2026-12-24', at: '09:15', length: '1 h', about: [task?.id] }])
    expect(page.all('.set-aside')).toEqual([])
  })
  it('leaves its reader at the next task that needs one, or at what makes a new entry', async () => {
    // the hour is set aside, and the plan has the task no more
    let left = [...REAL.schedule.plan.unplanned]
    const page = await open(WEEK, { ...SCHEDULED, [`${AT}/plan`]: () => ({ ...REAL.schedule.plan, unplanned: left }) })
    const aside = async (title: string, unplanned: typeof left) => {
      const button = page.the('button', `Find an hour for ${title}`)
      button.focus() // as a browser does with what is pressed
      await page.click(button)
      await later(500)
      left = unplanned
      await page.press('Enter')
      await later(100)
      expect(page.all('.set-aside')).toEqual([])
      const { activeElement: at } = document
      return `${at?.tagName} ${at?.textContent?.trim()}`
    }
    expect(left.length).toBeGreaterThan(1)
    const [first, second] = left.map(({ title }) => title)
    expect(await aside(first ?? '', left.slice(1))).toBe(`A ${second}`)
    expect(await aside(second ?? '', [])).toMatch(/^BUTTON New entry…/)
  })
  it('says when nothing is free, and when what is comes after the task is due', async () => {
    const page = await open(WEEK, { ...SCHEDULED, [`${AT}/free`]: ({ query }: Asked) => ({ ...REAL.schedule.free, free: query.length === '1 h' ? [] : [{ day: '2026-12-28', at: '09:00', until: '10:00', length: '1 h', minutes: 60 }] }) })
    await page.click(page.the('button', 'Find an hour for Copy'))
    expect(page.the('.set-aside', '').textContent).toContain('Nothing of 1 h is free until')
    expect(page.button('Set it aside').getAttribute('aria-disabled')).toBe('true')
    await page.click(page.button('30 min'))
    expect(page.the('.set-aside', '').textContent).toContain('It is due tomorrow. That is 3 days after it is due.')
    page.answers[`${AT}/free`] = () => new Promise(() => undefined)
    await page.click(page.button('2 h'))
    expect(page.the('.set-aside', '').textContent).not.toMatch(/Mon 28 Dec|Nothing of/) // that was said of half an hour
  })
  it('is offered in no month, no week that is over, and not where nothing can be changed', async () => {
    const page = await open('/l/acme/schedule?when=2026-12-07', SCHEDULED)
    expect(page.all('.free-hours')).toEqual([])
    await page.press('Alt+B')
    expect([page.all('.free-hours'), page.of('/schedule/plan')]).toEqual([[], []])
  })
})

describe('a calendar file', () => {
  const PATH = 'or a path on this computer'
  const look = async (page: ShownPage) => {
    await page.press('Alt+S')
    await page.fill(PATH, 'D:/invitation.ics')
    await page.press('Enter')
    await later(100)
  }
  it('goes on at the end of a path that was left', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.press('Alt+S')
    await page.fill(PATH, 'D:/invit')
    await page.press('Escape')
    await later(1000)
    await page.press('Alt+S')
    const box = document.activeElement as HTMLInputElement
    expect([box.value, box.selectionStart, box.selectionEnd]).toEqual(['D:/invit', 8, 8])
  })
  it('shows what it would add, what is here and what is left out, and adds nothing', async () => {
    const page = await open(WEEK, SCHEDULED)
    await look(page)
    expect(bodies(page, '/import')).toEqual([{ file: 'D:/invitation.ics', dry_run: true }])
    const box = page.the('dialog', '').textContent?.replace(/\s+/g, ' ')
    expect(box).toContain('invitation.ics: 4 events. Nothing is added yet.')
    expect(box).toContain('Would be added · 2')
    expect(box).toContain('Kick-off with <b>Contoso</b> meetinghttps://meet.example/kick-off')
    expect(box).toContain('Mon 11 Jan 2027 09:00-09:30 (08:00 in UTC, which it goes by), every Mon, 3 times')
    expect(box).toContain('Tue 12 Jan 2027, all day, takes no time')
    expect(box).toContain('Here already, left as they are · 1Audit')
    expect(box).toContain('The file says Thu 14 Jan 2027 10:00-11:00.')
    expect(box).toContain('Left out · 1')
    expect(box).toContain('It repeats every second week; toft repeats every one.')
    expect(box).toContain('Not kept: 1 alarm.')
    expect([page.tabs, page.all('dialog a')]).toEqual([[], []]) // an address in it is a text
  })
  it('adds what stays ticked, of the very file that was looked at', async () => {
    const page = await open(WEEK, SCHEDULED)
    await look(page)
    await page.click(page.the('label.event-line', 'Office closed').querySelector('input') as HTMLElement)
    expect(page.button('Add 1 entry').getAttribute('aria-disabled')).toBeNull()
    await page.press('Ctrl+Enter')
    const { seen, added } = REAL.schedule.brought
    expect(bodies(page, '/import')[1]).toEqual({ file: 'D:/invitation.ics', seen, leave_out: [added[1]?.key] })
    expect(page.the('.notice', '').textContent).toContain('from invitation.ics (schedule.import).')
    expect(page.the('.notice', '').textContent).toContain('Undo')
    expect(page.all('dialog')).toEqual([])
  })
  it('that is being added says so, and is added also when its reader goes on', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open(WEEK, { ...SCHEDULED, [`POST ${AT}/import`]: ({ body }: Asked) => ((body as { dry_run?: boolean }).dry_run ? REAL.schedule.brought : new Promise((then) => { answer = then })) })
    await look(page)
    expect(page.text).not.toContain('They are being added.')
    await page.press('Ctrl+Enter')
    // above the list, where it stays in sight: the list may be long, and Ctrl+Enter is pressed at its top
    expect(page.the('dialog .entry-scope.import-adding', '').textContent).toBe('They are being added. You can close this: it goes on, and a notice says when it is done.')
    expect(page.all('dialog [role=status]')[0]?.textContent).toContain('They are being added.')
    expect(page.text).not.toContain('Nothing is added yet.')
    await page.click(page.button('Close'))
    expect([page.all('dialog'), page.all('.notice')]).toEqual([[], []])
    answer({ ...REAL.schedule.brought, dry_run: false, ...undoneBy() })
    await later(100)
    expect(page.the('.notice', '').textContent).toContain('Added 2 entries from invitation.ics (schedule.import).')
  })
  it.each([
    [() => refused(503, 'CATALOG_BUSY', 'why', 'how'), 'Nothing was added from invitation.ics: why'],
    [() => { throw new TypeError('Failed to fetch') }, 'What invitation.ics holds may be added or not: the connection broke before the console said what came of this'],
  ])('that was closed before the answer says whether anything may be added: %#', async (answer, says) => {
    const page = await open(WEEK, { ...SCHEDULED, [`POST ${AT}/import`]: async ({ body }: Asked) => ((body as { dry_run?: boolean }).dry_run ? REAL.schedule.brought : later(50).then(answer)) })
    await look(page)
    await page.press('Ctrl+Enter')
    await page.click(page.button('Close'))
    await later(500)
    expect(notice.value).toMatchObject({ failed: true, text: says })
  })
  it('is shown again when it was changed since, and nothing is added', async () => {
    let changed = false
    const page = await open(WEEK, { ...SCHEDULED, [`POST ${AT}/import`]: ({ body }: Asked) => {
      if ((body as { dry_run?: boolean }).dry_run) return changed ? { ...REAL.schedule.brought, seen: 'NEW', added: REAL.schedule.brought.added.slice(1), new: 1 } : REAL.schedule.brought
      return (body as { seen: string }).seen === 'NEW' ? { ...REAL.schedule.brought, dry_run: false, ...undoneBy() } : refused(409, 'FILE_CHANGED', 'the file was changed since you looked at it', 'Look at it again.')
    } })
    await look(page)
    changed = true
    await page.press('Ctrl+Enter')
    await later(100)
    expect(page.text).toContain('the file was changed since you looked at it')
    expect(page.text).toContain('Would be added · 1')
    await later(400)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/import').at(-1)).toMatchObject({ seen: 'NEW' })
  })
  it('that is dropped or picked is sent as it is, and looked at the same way', async () => {
    const page = await open(WEEK, SCHEDULED)
    await page.press('Alt+S')
    const picker = page.the('input[type=file]', '') as HTMLInputElement
    Object.defineProperty(picker, 'files', { value: [new File(['BEGIN:VCALENDAR'], 'my.ics')] })
    picker.dispatchEvent(new Event('change', { bubbles: true }))
    await vi.waitFor(async () => { await settled(); if (!page.text.includes('my.ics: 4 events')) throw new Error(page.text) })
    expect(bodies(page, '/sent')).toEqual([{ name: 'my.ics', dry_run: true, bytes: 'BEGIN:VCALENDAR' }])
    expect(page.all('.entry-command')).toEqual([]) // a page is not told its path
  })
  it('that is none says why, and shows nothing of the one before it', async () => {
    const page = await open(WEEK, SCHEDULED)
    await look(page)
    page.answers[`POST ${AT}/import`] = refused(400, 'NOT_A_CALENDAR', 'cv.pdf is no calendar file', 'Give an .ics file.')
    await page.fill(PATH, 'D:/cv.pdf')
    await page.press('Enter')
    await later(100)
    expect(page.text).toContain('cv.pdf is no calendar file')
  })
})

describe('where nothing can be changed', () => {
  const OLD: Answers = { '/api/start': { ...START, levels: [...START.levels, level('old', 4, 'teal', { status: 'archived' })] } }
  it('an archived tenant’s schedule shows, and each button says why it does nothing', async () => {
    const page = await open('/l/old/schedule?when=2026-12-21', { ...OLD, '/api/levels/old/schedule': daysAsked, [`/api/levels/old/schedule/${REVIEW}`]: { ...entryOf('day'), read_only: true } })
    for (const name of ['Import .ics…', 'New entry…']) expect(page.button(name).getAttribute('aria-disabled')).toBe('true')
    await page.click(page.the('.timetable-day', 'Fri 25 Dec'))
    expect(page.all('dialog')).toEqual([])
    entry(page, 'Stand-up').focus()
    await page.press(' ')
    expect(page.all('.moving')).toEqual([])
    await page.click(entry(page, 'Grants review'))
    expect(page.the('dialog', '').querySelectorAll('input, textarea')).toHaveLength(0)
    expect(page.the('dialog', '').textContent).toContain('archived')
  })
})

it('Global says how many entries each level has this week, and never a title', async () => {
  const page = await open('/global/schedule', { '/api/levels/acme/schedule/counts': { week: 7 }, '/api/levels/personal/schedule/counts': { week: 1 }, '/api/levels/borealis/schedule/counts': { week: 0 } })
  expect(page.text).toContain('7 entries this week')
  expect(page.text).toContain('1 entry this week')
})
