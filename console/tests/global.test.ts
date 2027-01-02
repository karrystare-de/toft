// Screen 34: every level side by side, in numbers alone.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { withSizes } from '../src/screens/global/numbers'
import type { Held, Numbers, Stretch } from '../src/screens/global/shapes'
import { MEASURES } from '../src/screens/global/trends'
import { holds } from '../src/screens/global/words'
import { monday, monthDay, plus } from '../src/days'
import { REAL } from './answers'
import { type Answers, close, later, level, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const TODAY = '2026-12-22' // as `open` has it: a Tuesday

const NONE = { runs: 0, failed: 0, job_seconds: 0, jobs_untimed: 0, done: 0, open: 0, late: 0, created: 0, changed: 0, meeting_seconds: 0, block_seconds: 0 }
const MIB = 2 ** 20
const GIB = 2 ** 30
const days = Array.from({ length: 15 }, (_, back) => plus(TODAY, back - 14))
const weeks = Array.from({ length: 9 }, (_, back) => plus(monday(TODAY), 7 * (back - 8)))
const BEGINS = { day: days, week: weeks, month: ['2026-11-01', '2026-12-01'] }

/** The lines of a level that was there on these days, all alike but for what `told` says of one. */
function lines(name: string, { from = '2026-01-01', to = TODAY, ...told }: { from?: string; to?: string } & Record<string, Partial<Stretch> | string> = {}): Stretch[] {
  return Object.entries(BEGINS).flatMap(([by, begins]) => begins.flatMap((begin, n) => {
    const next = begins[n + 1] ?? plus(TODAY, 1)
    return next > from && begin <= to ? [{ level: name, by, begins: begin, ...NONE, ...(told[`${by}:${begin}`] as Partial<Stretch>) }] : []
  }))
}
const held = (name: string, more: Partial<Held> = {}): Held => ({
  name, status: 'active', created_at: '2026-03-02T08:00:00Z', archived_at: null, last_active: `${TODAY}T09:41:00Z`,
  documents: 0, tasks: 0, open_tasks: 0, projects: 0, lake_tables: 0, runtimes: 0, scopes: 0, profiles: 0, queries: 0, pipelines: 0, lookups: 0, entries: 0, ...more,
})
const sizes = (bytes: number, lakes = 0, left = 0) => ({ bytes, lake_bytes: lakes, unread_folders: left, size: `${(bytes / GIB).toFixed(1)} GiB` })

/** Personal and three tenants: acme works, borealis was archived on 30 November, dunmore was made today. */
function world() {
  const quick: Numbers = {
    at: `${TODAY}T09:05:00Z`, unread: [],
    levels: [
      held('personal', { documents: 41 }),
      held('acme', { documents: 1204, tasks: 214, open_tasks: 12, projects: 3, lake_tables: 18, runtimes: 2 }),
      held('borealis', { status: 'archived', archived_at: '2026-11-30T12:00:00Z', last_active: '2026-11-28T12:00:00Z', tasks: 1 }),
      held('dunmore', { created_at: `${TODAY}T08:00:00Z`, last_active: null }),
    ],
    trends: [
      ...lines('personal', { 'month:2026-12-01': { block_seconds: 1800 }, 'month:2026-11-01': { meeting_seconds: 60 } }),
      ...lines('acme', {
        'week:2026-12-14': { runs: 40, failed: 2, job_seconds: 5400, done: 3, open: 14, late: 5, created: 20, changed: 1 },
        'week:2026-12-21': { runs: 1, job_seconds: 60, done: 1, open: 12, late: 4 },
        'day:2026-12-22': { runs: 1, job_seconds: 60, done: 1, open: 12, late: 4 },
        'week:2026-12-07': { meeting_seconds: 3 * 3600, block_seconds: 5400 }, 'month:2026-12-01': { meeting_seconds: 3 * 3600, block_seconds: 5400 },
      }),
      ...lines('borealis', { to: '2026-11-30', 'week:2026-11-23': { runs: 10, open: 1 }, 'week:2026-11-30': { open: 1 } }),
      ...lines('dunmore', { from: TODAY }),
    ],
  }
  const grown: Record<string, Partial<Stretch>> = {
    'week:2026-12-14': { lake_size: 2 * GIB, lake_growth: 512 * MIB }, 'week:2026-12-21': { lake_size: 1.5 * GIB, lake_growth: -512 * MIB },
    'month:2026-11-01': { lake_size: GIB, lake_growth: 256 * MIB }, 'month:2026-12-01': { lake_size: 1.5 * GIB, lake_growth: 512 * MIB },
  }
  const sized: Record<string, ReturnType<typeof sizes>> = { personal: sizes(GIB), acme: sizes(3 * GIB, 2 * GIB), borealis: sizes(0), dunmore: sizes(0) }
  const one = (name: string): Numbers => ({
    ...quick,
    levels: quick.levels.filter((level) => level.name === name).map((level) => ({ ...level, ...sized[name] })),
    trends: quick.trends.filter((line) => line.level === name).map((line) => ({ ...line, lake_size: 0, lake_growth: 0, ...(name === 'acme' ? grown[`${line.by}:${line.begins}`] : {}) })),
  })
  return { quick, sized, one }
}
const LEVELS = [
  level('personal', 1, null), level('acme', 2, 'blue', { display_name: 'Acme Retail' }),
  level('borealis', 3, 'brown', { status: 'archived', archived_at: '2026-11-30T12:00:00Z' }), level('dunmore', 4, 'teal'),
]
const answersOf = (of = world()): Answers => ({
  '/api/start': { ...START, levels: LEVELS },
  '/api/global': () => of.quick,
  ...Object.fromEntries(of.quick.levels.map(({ name }) => [`/api/global/levels/${name}`, () => of.one(name)])),
})
async function show(address = '/global', of = world()) {
  return opened(address, answersOf(of))
}
async function opened(address: string, answers: Answers) {
  const page = await open(address, answers)
  await vi.dynamicImportSettled() // the page comes in a file of its own
  await later(100)
  return page
}
const at = () => location.pathname + location.search
const said = (one: Element | null | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
/** The rows of a table, each with its cells. */
const cells = (page: ShownPage, table: string) => page.all(`${table} tr`).map((row) => [...row.children].map(said))
/** What the trends say of a level: its rows by name, without the bars. */
function trend(page: ShownPage, name: string) {
  const body = page.all('.every-trends tbody').find((one) => said(one.querySelector('th'))?.startsWith(name))
  return Object.fromEntries([...body?.querySelectorAll('tr') ?? []].slice(1).map((row) => { const [first, ...rest] = [...row.children].map(said); return [first, rest] }))
}
const heads = (page: ShownPage) => page.all('.every-trends thead th').map(said)
const card = (page: ShownPage) => page.the('.every-storage', '')

describe('Global', () => {
  it('has a place for every number that the server tells of a level', () => {
    const { levels, trends } = REAL.global.acme
    const facts = ['bytes', 'lake_bytes', 'unread_folders', 'open_tasks'] // in "Storage used" and in "Tasks"
    const kinds = levels.flatMap((told) => Object.entries(told)).filter(([name, n]) => typeof n === 'number' && !facts.includes(name)).map(([name]) => name)
    expect(kinds.length).toBeGreaterThan(9)
    const none = Object.fromEntries(kinds.map((name) => [name, 0]))
    const only = (kind: string): Numbers => ({ ...REAL.global.acme, unread: [], levels: levels.map((told) => ({ ...told, ...none, size: null, [kind]: 7 })) })
    expect(kinds.filter((kind) => !holds(only(kind), 'acme').includes('7 '))).toEqual([])
    const shown = ['level', 'by', 'begins', ...MEASURES.flatMap(({ rows }) => rows.flatMap(({ of, lacks }) => [of, lacks]))]
    expect(Object.keys(trends[0] ?? {}).filter((name) => !shown.includes(name))).toEqual([])
  })
  it('says of a level that can’t be read what is wrong once, and folds what more than three say', async () => {
    const of = world()
    const about = (level: string, code: string) => ({ code: 'LEVEL_NOT_COUNTED', message: `not all of ${level} could be read (${code})`, hint: `toft --tenant ${level} doctor` })
    const busy = of.quick.levels.map(({ name }) => about(name, 'CATALOG_BUSY'))
    const answers = answersOf(of)
    const page = await opened('/global', {
      ...answers, '/api/global': { ...of.quick, warnings: busy },
      '/api/global/levels/acme': { ...of.one('acme'), warnings: [about('acme', 'CATALOG_BUSY'), about('acme', 'LAKE_UNREADABLE')] },
    })
    await later(100)
    const [box, ...others] = page.all('.not-answered')
    expect(others).toEqual([])
    const inBox = (which: string) => [...box?.querySelectorAll(which) ?? []].map(said)
    expect(inBox('li')).toHaveLength(5)
    expect(inBox('details li')).toEqual([expect.stringContaining('all of dunmore'), expect.stringContaining('acme could be read (LAKE_UNREADABLE)')])
    expect(inBox('summary')).toEqual(['2 more like these'])
    expect(box?.querySelector('details')?.open).toBe(false)
    await close()
    const few = await opened('/global', { ...answers, '/api/global': { ...of.quick, warnings: busy.slice(0, 3) } })
    expect([few.all('.not-answered li').length, few.all('.not-answered details').length]).toEqual([3, 0])
  })
  it('names a level that only who counts its files could not read whole', async () => {
    const of = world()
    of.quick.unread = []
    of.sized['acme'] = sizes(3 * GIB, 0, 2)
    const why = [{ level: 'acme', module: 'storage', code: 'FOLDER_UNREADABLE' }]
    const sized = { ...of.one('acme'), unread: why, warnings: [{ code: 'LEVEL_NOT_COUNTED', message: 'not all of acme could be read (FOLDER_UNREADABLE)', hint: 'toft --tenant acme doctor' }] }
    const page = await opened('/global', { ...answersOf(of), '/api/global/levels/acme': sized })
    await later(100)
    expect(page.all('.not-answered li').map(said)).toEqual([expect.stringContaining('not all of acme could be read')])
    expect(cells(page, '.every-facts')[4]).toEqual(['Storage used', '1.0 GiB', 'at least 3.0 GiB', 'nothing yet', 'nothing yet'])
    const all = withSizes(of.quick, [{ ...of.one('personal'), unread: [] }, sized])
    expect(all.unread).toEqual(why)
    expect([holds(all, 'acme'), holds(all, 'personal')]).toEqual([expect.stringMatching(/, and what can’t be read now$/), expect.not.stringContaining('can’t be read')])
  })

  it('says what each level holds, in a column of its own', async () => {
    const page = await show()
    expect(page.the('h1', '').textContent).toBe('Global schedule and metrics')
    expect(cells(page, '.every-facts')).toEqual([
      ['Fact', 'Personal', 'acme', 'borealis', 'dunmore'],
      ['Status', 'active', 'active', expect.stringMatching(/^archived 30 Nov \d\d:\d\d$/), 'active'],
      ['Created', ...[2, 2, 2].map((day) => expect.stringMatching(new RegExp(`^${day} Mar \\d\\d:\\d\\d$`)) as string), expect.stringMatching(/^today \d\d:\d\d$/)],
      ['Last active', expect.stringMatching(/^today \d\d:41$/), expect.stringMatching(/^today \d\d:41$/), expect.stringMatching(/^28 Nov /), 'not yet'],
      ['Storage used', '1.0 GiB', '3.0 GiB', 'nothing yet', 'nothing yet'],
      ['Documents', '41', '1,204', '0', '0'],
      ['Tasks', '0', '214, 12 open', '1, none open', '0'],
      ['Projects', '0', '3', '0', '0'], ['Lake tables', '0', '18', '0', '0'], ['Runtimes', '0', '2', '0', '0'],
    ])
  })

  it('leads to a level by its name, and each goes by its own colour', async () => {
    const page = await show()
    for (const table of ['.every-storage', '.every-hours', '.every-facts']) {
      const links = page.all<HTMLAnchorElement>(`${table} a`)
      expect(links.map(said)).toEqual(['Personal', 'acme', 'borealis', 'dunmore'])
      expect(page.all(`${table} .level-square`).map((one) => [...one.classList].find((name) => name.startsWith('tone-')))).toEqual(['tone-personal', 'tone-blue', 'tone-brown', 'tone-teal'])
    }
    await page.click(page.the('.every-storage a', 'acme'))
    expect(at()).toMatch(/^\/l\/acme\//)
  })

  it('draws the runs of the last nine weeks at first, one scale for all levels', async () => {
    const page = await show()
    expect(heads(page)).toEqual(['Level', ...weeks.map((begin, n) => `W${44 + n}${n === 8 ? 'so far' : monthDay(begin, TODAY)}`), 'in all'])
    expect(trend(page, 'acme')).toEqual({
      Runs: ['0', '0', '0', '0', '0', '0', '0', '40', '1', '41'], Failed: ['0', '0', '0', '0', '0', '0', '0', '2', '0', '2'],
      'Job time, h': ['0', '0', '0', '0', '0', '0', '0', '1.5', '<0.1', '1.5'],
    })
    expect(trend(page, 'borealis')['Runs']).toEqual(['0', '0', '0', '0', '10', '0', '–', '–', '–', '10'])
    expect(said(page.the('.every-trends caption', ''))).toBe('Runs by week in each level')
    expect(page.text).toContain('Same scale for every level: the tallest bar is 40 runs.')
    const [bars] = page.all('.every-trends tbody').slice(1).map((body) => [...body.querySelectorAll('td')].slice(0, 9))
    expect(bars?.[7]?.title).toBe('acme, week 51, 14 Dec to 20 Dec: 40 runs, 2 failed, 1.5 h of job time')
    expect(page.text).toContain('Failed is every run that failed, also one that ran well later.') // Today shows fewer
    expect(bars?.[8]?.title).toBe('acme, week 52, 21 Dec to today: 1 run, 0 failed, <0.1 h of job time')
    const height = (one: Element | undefined) => [...one?.querySelectorAll('rect') ?? []].map((rect) => Number(rect.getAttribute('height')))
    expect(height(bars?.[7])).toEqual([44, 2]) // 46 high, 2 of 40 failed
    expect(height(bars?.[8])).toEqual([2]) // one of forty is still seen
    expect(height(bars?.[0])).toEqual([])
    const theirs = [...page.all('.every-trends tbody')[2]?.querySelectorAll('td') ?? []]
    expect(page.all('.every-trends .every-bars th').map(said)).toEqual(['Personal', 'acme', 'borealisarchived 30 Nov'])
    expect(theirs[4]?.title).toBe('borealis, week 48, 23 Nov to 29 Nov: 10 runs, 0 failed, 0 h of job time')
    expect(theirs[7]?.title).toBe('borealis, week 51, 14 Dec to 20 Dec: archived')
  })

  it('says of the time of jobs what of it nobody knows', async () => {
    const of = world()
    const untimed: Record<string, Partial<Stretch>> = { '2026-12-07': { runs: 1, job_seconds: null, jobs_untimed: 1 }, '2026-12-14': { runs: 40, job_seconds: 5400, jobs_untimed: 2 } }
    of.quick.trends = of.quick.trends.map((one) => (one.level === 'acme' && one.by === 'week' ? { ...one, ...untimed[one.begins] } : one))
    const page = await show('/global', of)
    expect(trend(page, 'acme')['Job time, h']).toEqual(['0', '0', '0', '0', '0', '0', '?', '≥1.5', '<0.1', '≥1.5'])
    const bars = [...page.all('.every-trends tbody')[1]?.querySelectorAll('td') ?? []]
    expect(bars[6]?.title).toBe('acme, week 50, 7 Dec to 13 Dec: 1 run, 0 failed, 1 job whose time is not known')
    expect(bars[7]?.title).toBe('acme, week 51, 14 Dec to 20 Dec: 40 runs, 2 failed, 1.5 h of job time and 2 jobs whose time is not known')
    expect(page.text).toContain('“≥” leaves out jobs that were killed or still run: nobody knows how long they worked.')
    expect(page.text).toContain('“?” is what can’t be read now, days whose runs were deleted (toft runs gc), or the time of such jobs alone.')
    close()
    of.quick.trends = of.quick.trends.map((one) => (one.level === 'acme' && one.job_seconds ? { ...one, job_seconds: 0 } : one))
    const again = await show('/global', of)
    expect(trend(again, 'acme')['Job time, h']?.at(-1)).toBe('?')
  })

  it('draws another number, and by day, and keeps that in its address', async () => {
    const page = await show()
    await page.click(page.the('[role=radiogroup] label', 'Tasks'))
    await settled()
    expect(at()).toBe('/global?show=tasks')
    expect(trend(page, 'acme')).toEqual({
      Done: ['0', '0', '0', '0', '0', '0', '0', '3', '1', '4'], Open: ['0', '0', '0', '0', '0', '0', '0', '14', '12', '12 now'], Late: ['0', '0', '0', '0', '0', '0', '0', '5', '4', '4 now'],
    })
    expect(trend(page, 'borealis')['Open']?.at(-1)).toBe('1 now') // as it was archived
    expect(page.text).toContain('A task that waits for somebody is not late.')
    await page.click(page.the('[role=radiogroup] label', 'By day'))
    await settled()
    expect(at()).toBe('/global?show=tasks&by=day')
    expect(heads(page).slice(0, 3)).toEqual(['Level', 'Tue8', 'Wed9'])
    expect(heads(page).slice(-2)).toEqual(['Tueso far', 'in all'])
    expect(page.all('.every-trends thead .is-off')).toHaveLength(4) // two weekends
    expect(page.text).toContain('The last 15 days.')
    await page.click(page.the('[role=radiogroup] label', 'Runs'))
    await settled()
    expect(at()).toBe('/global?by=day')
  })

  it('says why a level has no numbers: archived before, or made today', async () => {
    const page = await show('/global?by=day')
    const last = (name: string) => said(page.all('.every-trends tbody').find((one) => said(one).startsWith(name)))
    expect(last('borealis')).toBe('borealisArchived 30 Nov, before these days. By week shows it.')
    expect(last('dunmore')).toBe('dunmoreMade today: nothing to count yet.')
    close()
    const long = world()
    long.quick.trends = long.quick.trends.filter((line) => line.level !== 'borealis')
    const again = await show('/global', long)
    expect(said(again.all('.every-trends tbody')[2])).toBe('borealisArchived 30 Nov, before these weeks.')
  })

  it('says of a level made today only what it was told of it', async () => {
    const of = world()
    const answers = answersOf(of)
    const page = await opened('/global?show=lakes', { ...answers, '/api/global/levels/dunmore': () => new Promise(() => undefined) })
    expect(trend(page, 'dunmore')['Size, GiB']?.at(-1)).toBe('…') // its lakes are still being looked at
    close()
    of.quick.trends = of.quick.trends.map((one) => (one.level === 'dunmore' ? { ...one, runs: null, failed: null, job_seconds: null, jobs_untimed: null } : one))
    const unread = await show('/global', of)
    expect(trend(unread, 'dunmore')['Runs']?.at(-1)).toBe('?')
  })

  it('draws no bar of a size that nobody knows the growth in', async () => {
    const of = world()
    const told = of.one
    of.one = (name) => ({ ...told(name), trends: told(name).trends.map((one) => (one.begins === '2026-12-14' ? { ...one, lake_growth: null } : one)) }) as never
    const page = await show('/global?show=lakes', of)
    const bars = [...page.all('.every-trends tbody')[1]?.querySelectorAll('td') ?? []]
    expect(bars[7]?.title).toBe('acme, week 51, 14 Dec to 20 Dec: 2.0 GiB, growth not known')
    expect([bars[7], bars[8]].map((bar) => bar?.querySelectorAll('rect').length)).toEqual([0, 1])
  })

  it('has the sizes of the others when those of one could not be told', async () => {
    const page = await opened('/global', { ...answersOf(), '/api/global/levels/personal': () => refused(500, 'INTERNAL', 'it broke', 'Report it.') })
    expect(cells(page, '.every-facts')[4]).toEqual(['Storage used', '…', '3.0 GiB', 'nothing yet', 'nothing yet'])
  })

  it('counts documents, and tells the size of the lakes and how it changed', async () => {
    const page = await show('/global?show=documents')
    expect(trend(page, 'acme')['Created']?.slice(-3)).toEqual(['20', '0', '20'])
    expect(trend(page, 'acme')['Changed']?.slice(-3)).toEqual(['1', '0', '']) // two weeks' may be one document
    expect(page.text).toContain('Changed counts documents, not saves: one that was changed in two weeks is in both, so they are not added up.')
    close()
    const lakes = await show('/global?show=lakes')
    expect(trend(lakes, 'acme')).toEqual({
      'Size, GiB': ['0', '0', '0', '0', '0', '0', '0', '2.0', '1.5', '1.5 now'], 'Growth, MiB': ['0', '0', '0', '0', '0', '0', '0', '512', '−512', '0'],
    })
    const bars = [...lakes.all('.every-trends tbody')[1]?.querySelectorAll('td') ?? []]
    expect(bars[7]?.title).toBe('acme, week 51, 14 Dec to 20 Dec: 2.0 GiB, 512 MiB more')
    expect(bars[8]?.title).toBe('acme, week 52, 21 Dec to today: 1.5 GiB, 512 MiB less')
    expect(bars[7]?.querySelectorAll('rect')).toHaveLength(2)
    expect(bars[8]?.querySelectorAll('rect')).toHaveLength(1) // what is left was there before
  })

  it('shows runs by week for an address that names nothing it knows', async () => {
    const page = await show('/global?show=names&by=hour&month=2020-01-01')
    expect(said(page.the('.every-trends caption', ''))).toBe('Runs by week in each level')
    expect(said(card(page))).toContain('in December')
  })

  it('says what the files of each level take, and how its lakes grew in a month', async () => {
    const page = await show()
    const rows = () => cells(page, '.every-storage')
    expect(said(card(page))).toMatch(/^4\.0 GiB used now by all levels/)
    expect(rows()).toEqual([
      ['Level', 'What its files take'],
      ['Personal', '1.0 GiB no lakes'], ['acme', '3.0 GiB lakes 2.0 GiB, 512.0 MiB more in December'],
      ['borealis', 'none nothing stored'], ['dunmore', 'none nothing stored'],
    ])
    const [mine, acme] = page.all('.every-storage tbody tr').map((row) => [...row.querySelectorAll('rect')].map((rect) => parseFloat(rect.getAttribute('width') ?? '')))
    expect(acme?.reduce((sum, one) => sum + one)).toBeCloseTo(100) // the most of all
    expect(mine?.reduce((sum, one) => sum + one)).toBeCloseTo(100 / 3)
    await page.click(page.the('[role=radiogroup] label', 'November'))
    await settled()
    expect(at()).toBe('/global?month=2026-11-01')
    expect(rows()[2]?.[1]).toBe('3.0 GiB lakes 2.0 GiB, 256.0 MiB more in November')
  })

  it('says how many hours went into meetings and into time blocks, up to now', async () => {
    const page = await show('/global?show=hours')
    const hours = () => said(page.the('.every-hours', ''))
    expect(hours()).toMatch(/^5\.0 h in meetings and time blocks, 1 to 22 Dec/)
    expect(cells(page, '.every-hours')).toEqual([
      ['Level', 'Hours in meetings and time blocks'], ['Personal', '0.5 h 0 h in meetings, 0.5 h in time blocks · 10 %'],
      ['acme', '4.5 h 3.0 h in meetings, 1.5 h in time blocks · 90 %'], ['borealis', 'none archived 30 Nov'], ['dunmore', 'none nothing booked'],
    ])
    expect(trend(page, 'acme')).toEqual({ 'Meetings, h': ['0', '0', '0', '0', '0', '0', '3.0', '0', '0', '3.0'], 'Blocks, h': ['0', '0', '0', '0', '0', '0', '1.5', '0', '0', '1.5'] })
    const [, acme] = page.all('.every-trends tbody')
    expect(acme?.querySelectorAll('td')[6]?.title).toBe('acme, week 50, 7 Dec to 13 Dec: 3.0 h in meetings, 1.5 h in time blocks')
    expect(page.text).toContain('the tallest bar is 4.5 h.')
    await page.click(page.the('[role=radiogroup] label', 'November'))
    await settled()
    expect(hours()).toMatch(/^<0\.1 h in meetings and time blocks, 1 to 30 Nov/)
    expect(cells(page, '.every-hours')[4]).toEqual(['dunmore', 'none not made yet in November'])
  })

  it('says what hours are not known, and shares out no whole that isn’t one', async () => {
    const of = world()
    of.quick.trends = of.quick.trends.map((one) => (one.level === 'acme' ? { ...one, meeting_seconds: null, block_seconds: null } : one))
    const page = await show('/global', of)
    expect(said(page.the('.every-hours', ''))).toMatch(/^at least 0\.5 h in meetings/)
    expect(cells(page, '.every-hours').slice(1, 3)).toEqual([['Personal', '0.5 h 0 h in meetings, 0.5 h in time blocks'], ['acme', 'not known it can’t be read now']])
  })

  it('shows what each level holds while its files are still being counted', async () => {
    const of = world()
    let tell: (() => void) | undefined
    const answers = answersOf(of)
    const page = await opened('/global?show=lakes', { ...answers, '/api/global/levels/acme': () => new Promise((told) => { tell = () => told(of.one('acme')) }) })
    expect(said(card(page))).toMatch(/^1\.0 GiB used now, as far as it is counted/)
    expect(cells(page, '.every-storage')[2]).toEqual(['acme', '… being counted'])
    expect(cells(page, '.every-facts')[4]).toEqual(['Storage used', '1.0 GiB', '…', '…', '…'])
    expect(trend(page, 'acme')['Size, MiB']).toEqual(Array.from({ length: 10 }, () => '…'))
    expect(trend(page, 'acme')['Growth, MiB']).toEqual(Array.from({ length: 10 }, () => '…'))
    tell?.()
    await later(100)
    expect(said(card(page))).toMatch(/^4\.0 GiB used now by all levels/)
  })

  it('says what is not known instead of 0, and never why in a level’s own words', async () => {
    const of = world()
    of.quick.unread = [{ level: 'acme', module: 'docs', code: 'CATALOG_CORRUPT' }, { level: 'acme', module: 'storage', code: 'CATALOG_CORRUPT' }]
    of.quick.levels = of.quick.levels.map((one) => (one.name === 'acme' ? { ...one, documents: null } : one))
    of.quick.trends = of.quick.trends.map((one) => (one.level === 'acme' ? { ...one, created: null, changed: null } : one))
    of.sized['acme'] = { bytes: null, lake_bytes: null, unread_folders: null, size: null } as never
    of.sized['personal'] = sizes(GIB, 0, 2)
    const page = await show('/global?show=documents', of)
    expect(cells(page, '.every-facts')[5]).toEqual(['Documents', '41', 'not known', '0', '0'])
    expect(cells(page, '.every-facts')[4]).toEqual(['Storage used', 'at least 1.0 GiB', 'not known', 'nothing yet', 'nothing yet'])
    expect(trend(page, 'acme')['Created']).toEqual(Array.from({ length: 10 }, () => '?'))
    expect(page.all('.every-trends tbody')[1]?.querySelector('td')?.title).toBe('acme, week 44, 26 Oct to 1 Nov: ? created, ? changed')
    expect(page.text).toContain('“?” is what can’t be read now.')
    expect(said(card(page))).toMatch(/^at least 1\.0 GiB used now by all levels/)
    expect(cells(page, '.every-storage')[2]).toEqual(['acme', 'not known it can’t be read now'])
  })

  it('says of what its lakes take, and of how they grew, that it is not known', async () => {
    const of = world()
    of.sized['acme'] = { ...sizes(3 * GIB, 0, 1), lake_bytes: null } as never
    of.quick.levels = of.quick.levels.map((one) => (one.name === 'acme' ? { ...one, lake_tables: null } : one))
    const told = of.one
    of.one = (name) => {
      const all = told(name)
      if (name !== 'acme') return all
      const why = [{ level: 'acme', module: 'storage', code: 'SCOPE_FOLDER_MISSING' }, { level: 'acme', module: 'dataset', code: 'LAKE_FOLDER_MISSING' }]
      return { ...all, unread: why, trends: all.trends.map((one) => ({ ...one, lake_size: null, lake_growth: null })) }
    }
    const page = await show('/global?show=lakes', of)
    expect(cells(page, '.every-storage')[2]).toEqual(['acme', 'at least 3.0 GiB lakes not known'])
    const [, acme] = page.all('.every-storage tbody tr')
    expect([...acme?.querySelectorAll('rect') ?? []].map((rect) => rect.getAttribute('class'))).toEqual(['every-ground']) // it is neither
    expect(cells(page, '.every-facts')[8]).toEqual(['Lake tables', '0', 'not known', '0', '0'])
    expect(trend(page, 'acme')['Size, MiB']).toEqual(Array.from({ length: 10 }, () => '?'))
    expect(page.text).toContain('“?” is what can’t be read now, or what a table’s log doesn’t tell any more')
    close()
    of.sized['acme'] = sizes(3 * GIB, 2 * GIB) // a table's log that can't be read
    const again = await show('/global', of)
    expect(cells(again, '.every-storage')[2]).toEqual(['acme', '3.0 GiB lakes 2.0 GiB, growth in December not known'])
  })

  it('asks soon again for what was only busy, the sizes too', async () => {
    const of = world()
    const busy = [{ level: 'acme', module: 'storage', code: 'CATALOG_BUSY' }]
    const told = of.one
    of.one = (name) => (name === 'acme' ? { ...told(name), unread: busy, levels: told(name).levels.map((one) => ({ ...one, bytes: null, lake_bytes: null, size: null })) } : { ...told(name), unread: [] })
    of.quick.unread = busy
    const page = await show('/global', of)
    const asked = (path: string) => page.asked.filter((one) => one.path === path).length
    expect(cells(page, '.every-facts')[4]?.[2]).toBe('not known')
    of.one = (name) => ({ ...told(name), unread: [] })
    of.quick = { ...of.quick, unread: [] }
    await later(15_000)
    expect(cells(page, '.every-facts')[4]?.[2]).toBe('3.0 GiB')
    expect([asked('/api/global'), asked('/api/global/levels/acme'), asked('/api/global/levels/personal')]).toEqual([2, 2, 1])
    await later(30_000)
    expect([asked('/api/global'), asked('/api/global/levels/acme')]).toEqual([2, 2]) // and now as rarely as ever
  })

  it('asks for numbers alone, and has nothing that changes a level', async () => {
    const page = await show()
    const asked = page.asked.map(({ method, path }) => `${method} ${path}`)
    expect(asked).toEqual(expect.arrayContaining(['GET /api/global', ...LEVELS.map(({ name }) => `GET /api/global/levels/${name}`)]))
    expect(asked.filter((one) => !one.startsWith('GET ') || one.includes('/api/levels/'))).toEqual([
      'GET /api/levels/personal/screens/everywhere', 'GET /api/levels/personal/screens/global', // whether the menu is folded, and how it was left
      expect.stringMatching(/inbox.capture\/typed$/), 'GET /api/levels/personal/week', // the shell's own, and Personal's entries
    ])
    expect(page.all('main form, main input:not([type=radio])')).toEqual([])
    expect(page.all('main button').map((one) => one.closest('.group')?.getAttribute('aria-labelledby')).filter((of) => of !== 'every-schedule')).toEqual([])
  })

  it('is picked from by keys alone', async () => {
    const page = await show()
    await page.press('Alt+K')
    expect(document.activeElement?.closest('label')?.textContent?.trim()).toBe('Runs')
    await page.press('Alt+Y')
    expect(document.activeElement?.closest('label')?.textContent?.trim()).toBe('By week')
    await page.press('Alt+W')
    expect(document.activeElement?.closest('label')?.textContent?.trim()).toBe('December so far')
  })

  it('has one month to pick from no more than there is', async () => {
    const of = world()
    of.quick.trends = of.quick.trends.filter((line) => line.by !== 'month' || line.begins > '2026-11-30')
    const page = await show('/global', of)
    expect(page.the('main', '').textContent).not.toContain('November')
  })
})
