// The day field of the daily log and its small month: the days that have a log, marked for who sees no
// colour and who sees nothing, walked as a date grid, and a day typed as it is said.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { keepers } from '../src/screens/documents/keeper'
import type { Day } from '../src/screens/daily/shapes'
import { askedFor, cellsOf, dayBy, dayIn, monthFrom } from '../src/screens/daily/month'
import { daysTo, plus } from '../src/days'
import { beside, shownTabs } from '../src/tabs'
import { REAL } from './answers'
import cases from './logmonths.json'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage } from './page'

const AT = '/api/levels/acme'
const { daily: DAILY } = REAL
const { error: MISREAD } = DAILY.misread
const TODAY = '2026-12-14' // a Monday, as the server's answers have it
/** Those that have a log. */
const LOGS = ['2026-12-14', '2026-12-11', '2026-12-02', '2026-11-30', '2026-11-20', '2026-09-01']

/** The server's `docs.daily_days`, as `toft_docs/daily.py` gives the days. */
function days({ query }: Asked): Day {
  const { day = 'today', count = '8' } = query as Record<string, string>
  if (day === 'fry') return refused(422, MISREAD.code, MISREAD.message, MISREAD.hint ?? '') as unknown as Day
  const at = { today: TODAY, fri: '2026-12-11', 'last week': '2026-12-07', '30 Dec': '2025-12-30' }[day] ?? day
  const ago = daysTo(at, TODAY)
  const last = ago >= 0 && ago < Number(count) ? TODAY : plus(at, Math.floor((Number(count) - 1) / 2))
  const all = Array.from({ length: Number(count) }, (_, n) => plus(last, n + 1 - Number(count)))
  return { ...DAILY.none, day: at, today: TODAY, days: all.map((one) => ({ day: one, id: LOGS.includes(one) ? `L-${one}` : null })) }
}
const dayAt = (day: string, more: Partial<Day> = {}): Day => ({ ...DAILY.none, today: TODAY, day, id: null, ...more })
const answers = (more: Answers = {}): Answers => ({
  [`${AT}/daily/days`]: days,
  [`${AT}/daily/today`]: dayAt(TODAY),
  ...Object.fromEntries(['2026-12-14', '2026-12-11', '2026-12-07', '2025-12-30', '2026-12-02', '2026-11-30'].map((day) => [`${AT}/daily/${day}`, dayAt(day)])),
  ...more,
})
const show = (more: Answers = {}, at = 'daily') => open(`/l/acme/${at}`, answers(more))
const FIELD = 'Another day'
const cell = (page: ShownPage, day: string) => page.all('.log-month [data-row]').find((one) => (one as HTMLElement).dataset.row === day) as HTMLElement | undefined
const month = (page: ShownPage) => page.all('.log-month b')[0]?.textContent
/** The day that has the focus, or the name of what has it. */
const at = () => (document.activeElement as HTMLElement | null)?.dataset.row ?? document.activeElement?.getAttribute('aria-label')
const asks = (page: ShownPage) => page.of('/daily/days').map(({ query }) => ({ ...query }))
async function opened(more?: Answers, address?: string): Promise<ShownPage> {
  const page = await show(more, address)
  await page.press('Alt+G')
  await settled()
  return page
}

const { removeChild } = Node.prototype
/** A browser says that the focus goes with what is taken away; jsdom says nothing. */
beforeEach(() => {
  vi.spyOn(Node.prototype, 'removeChild').mockImplementation(function (this: Node, child) {
    const had = document.activeElement
    if (had && had !== document.body && child.contains(had)) had.dispatchEvent(new FocusEvent('focusout', { bubbles: true }))
    return removeChild.call(this, child)
  })
})
afterEach(() => { close(); keepers.clear(); vi.restoreAllMocks() })

describe('what the server is asked for a month', () => {
  it.each(cases)('$first to $last on $today', ({ today, first, last, asks: { day, count } }) => {
    expect(askedFor(first, last, today)).toEqual({ day, count })
  })
  it('is whole weeks, which begin on Monday', () => {
    const weeks = cellsOf('2026-12')
    expect([weeks[0]?.[0], weeks.at(-1)?.at(-1), weeks.length]).toEqual([{ day: '2026-11-30', isOther: true }, { day: '2027-01-03', isOther: true }, 5])
    expect(cellsOf('2027-02').map((week) => week.length)).toEqual([7, 7, 7, 7])
  })
})

describe('the keys of a date grid', () => {
  it.each([
    ['ArrowLeft', '2026-12-01', '2026-11-30'], ['ArrowDown', '2026-12-28', '2027-01-04'], ['Home', '2026-12-11', '2026-12-07'], ['End', '2026-12-11', '2026-12-13'],
    ['PageUp', '2026-12-31', '2026-11-30'], ['PageDown', '2027-01-31', '2027-02-28'], ['PageUp', '2027-01-15', '2026-12-15'],
  ])('%s from %s', (key, from, to) => expect(dayBy(key, from)).toBe(to))
  it('are no others', () => expect(dayBy('a', TODAY)).toBeNull())
  it('go to no month that can have no log', () => {
    expect([monthFrom('2026-12', 1, '2026-12'), monthFrom('2026-12', -1, '2026-12'), monthFrom('1900-01', -1, '2026-12')]).toEqual([null, '2026-11', null])
    expect(dayIn('2028-02', '2026-12-31')).toBe('2028-02-29')
  })
})

describe('the small month', () => {
  it('opens under the field by its key, and marks the days that have a log by more than a colour', async () => {
    const page = await opened()
    expect([at(), month(page)]).toEqual([FIELD, 'December 2026'])
    const [has, none] = [cell(page, '2026-12-11'), cell(page, '2026-12-10')]
    expect([has?.className.includes('is-log'), none?.className.includes('is-log')]).toEqual([true, false])
    expect(has?.getAttribute('aria-label')).toBe('Friday 11 December 2026, has a log')
    expect(none?.getAttribute('aria-label')).toBe('Thursday 10 December 2026, no log')
    expect(cell(page, TODAY)?.getAttribute('aria-label')).toBe('Monday 14 December 2026, today, it shows, has a log')
    expect(cell(page, '2026-12-15')?.getAttribute('aria-label')).toBe('Tuesday 15 December 2026, still to come')
    expect([has?.getAttribute('href'), none?.getAttribute('href'), none?.getAttribute('aria-disabled')]).toEqual(['/l/acme/daily/2026-12-11', null, 'true'])
    expect(page.all('.log-month [tabindex="0"]').map((one) => (one as HTMLElement).dataset.row)).toEqual([TODAY])
  })
  it('says nothing of a day before the server did', async () => {
    const page = await opened({ [`${AT}/daily/days`]: () => new Promise(() => undefined) })
    expect(cell(page, '2026-12-10')?.getAttribute('aria-label')).toBe('Thursday 10 December 2026, not known yet')
  })
  it('is walked by the arrows, over the end of a month too, and Enter opens a log', async () => {
    const page = await opened()
    await page.press('ArrowDown')
    expect(at()).toBe(TODAY)
    await page.press('ArrowLeft')
    await page.press('ArrowUp')
    expect(at()).toBe('2026-12-06')
    await page.press('ArrowUp')
    await settled()
    expect([at(), month(page)]).toEqual(['2026-11-29', 'November 2026'])
    await page.press('ArrowRight')
    await settled()
    expect([at(), month(page)]).toEqual(['2026-11-30', 'November 2026'])
    expect(cell(page, '2026-11-20')?.className).toContain('is-log')
    await page.click(cell(page, '2026-11-30') as HTMLElement)
    expect(window.location.pathname).toBe('/l/acme/daily/2026-11-30')
    expect(page.all('.log-month')).toEqual([])
  })
  it('goes on from its last week to a month that has no such week', async () => {
    const page = await opened({}, 'daily/2026-11-30')
    await page.press('ArrowDown')
    expect([at(), page.all('.log-month tbody tr').length]).toEqual(['2026-11-30', 6])
    await page.press('ArrowRight')
    await settled()
    expect([at(), month(page), page.all('.log-month tbody tr').length]).toEqual(['2026-12-01', 'December 2026', 5])
  })
  it('goes a month back and on, and not on to one that can have no log', async () => {
    const page = await opened()
    await page.press('ArrowDown')
    await page.press('PageDown')
    expect([at(), month(page)]).toEqual([TODAY, 'December 2026'])
    await page.press('PageUp')
    await settled()
    expect([at(), month(page)]).toEqual(['2026-11-14', 'November 2026'])
    await page.click(page.the('.log-month button', 'The month before'))
    await settled()
    expect(month(page)).toBe('October 2026')
    expect(page.all('.log-month [tabindex="0"]').map((one) => (one as HTMLElement).dataset.row)).toEqual(['2026-10-01'])
    expect(asks(page).at(-1)).toEqual({ day: '2026-10-15', count: '35' })
  })
  it('opens a day beside the page and in a tab, as a row does', async () => {
    const page = await opened()
    await page.press('ArrowDown')
    for (let n = 0; n < 3; n += 1) await page.press('ArrowLeft')
    expect(at()).toBe('2026-12-11')
    await page.press('Alt+Enter')
    expect([beside.value?.place, window.location.pathname]).toEqual(['/l/acme/daily/2026-12-11', '/l/acme/daily'])
    beside.value = null
    await settled()
    await page.press('Alt+G')
    await settled()
    cell(page, '2026-12-11')?.focus()
    await page.press('Ctrl+Enter')
    expect([shownTabs.value.length, window.location.pathname]).toEqual([2, '/l/acme/daily/2026-12-11'])
  })
  it('opens nothing for a day without a log', async () => {
    const page = await opened()
    await page.click(cell(page, '2026-12-10') as HTMLElement)
    expect([window.location.pathname, page.all('.log-month').length]).toEqual(['/l/acme/daily', 1])
  })
  it('closes with Esc, and its reader is in the field again', async () => {
    const page = await opened()
    await page.press('ArrowDown')
    await page.press('Escape')
    expect([page.all('.log-month'), at()]).toEqual([[], FIELD])
    await page.press('ArrowDown')
    expect(at()).toBe(TODAY)
  })
  it('closes as its reader goes elsewhere on the page', async () => {
    const page = await opened()
    page.the('button', 'Previous').focus()
    await settled()
    expect(page.all('.log-month')).toEqual([])
  })
  it('stays while its reader looks at another window', async () => {
    const page = await opened()
    const has = vi.spyOn(document, 'hasFocus').mockReturnValue(false)
    const leaves = async () => { document.activeElement?.dispatchEvent(new FocusEvent('focusout', { bubbles: true })); await settled() }
    await leaves()
    expect(page.all('.log-month')).toHaveLength(1)
    has.mockReturnValue(true)
    await leaves()
    expect(page.all('.log-month')).toEqual([])
  })
  it('knows of the log that was made meanwhile', async () => {
    let id: string | null = null
    const page = await opened({
      [`${AT}/daily/days`]: (asked: Asked) => { const all = days(asked); return { ...all, days: all.days.map((one) => (one.day === TODAY ? { ...one, id } : one)) } },
      [`${AT}/daily/today`]: () => dayAt(TODAY, id ? { id, status: 'trashed', title: 'x', restore_by: null } : {}),
      [`${AT}/daily/${TODAY}`]: () => dayAt(TODAY, id ? { id, status: 'trashed', title: 'x', restore_by: null } : {}),
    })
    expect(cell(page, TODAY)?.getAttribute('aria-label')).toContain('no log')
    id = 'L-NEW'
    await later(10_500)
    expect(cell(page, TODAY)?.getAttribute('aria-label')).toContain('has a log')
  })
})

describe('a day that is typed', () => {
  it('is read by the server, and its log opens', async () => {
    const page = await opened()
    await page.fill(FIELD, ' fri ')
    await page.press('Enter')
    await settled()
    expect(asks(page).filter(({ count }) => count === '1')).toEqual([{ day: 'fri', count: '1' }])
    expect(window.location.pathname).toBe('/l/acme/daily/2026-12-11')
  })
  it('that is today’s is at the screen’s own address', async () => {
    const page = await opened({}, 'daily/2026-12-11')
    await page.fill(FIELD, 'today')
    await page.press('Enter')
    await settled()
    expect(window.location.pathname).toBe('/l/acme/daily')
  })
  it('that is none is refused in the server’s words, and stays to be mended', async () => {
    const page = await opened()
    await page.press('Escape')
    await page.fill(FIELD, 'fry')
    await page.press('Enter')
    await settled()
    expect(page.all('.log-month .error')[0]?.textContent).toContain(MISREAD.hint)
    expect([at(), (document.activeElement as HTMLInputElement).value, window.location.pathname]).toEqual([FIELD, 'fry', '/l/acme/daily'])
    await page.fill(FIELD, 'fri')
    expect(page.all('.log-month .error')).toEqual([])
  })
  it('goes nowhere when its reader types on before the answer', async () => {
    let answer: (day: Day) => void = () => undefined
    const page = await opened({ [`${AT}/daily/days`]: (asked: Asked) => (asked.query.count === '1' ? new Promise((done) => { answer = done }) : days(asked)) })
    await page.fill(FIELD, 'fri')
    await page.press('Enter')
    await page.fill(FIELD, 'fri 4')
    answer(dayAt('2026-12-11'))
    await settled()
    expect(window.location.pathname).toBe('/l/acme/daily')
  })
  it('is in no address', async () => {
    const page = await opened()
    await page.fill(FIELD, '30 Dec')
    await page.press('Enter')
    await settled()
    expect(window.location.href).not.toContain('30%20Dec')
    expect(window.location.pathname).toBe('/l/acme/daily/2025-12-30')
  })
})
