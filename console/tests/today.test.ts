// Today (screen 1), with the server's own answers: what the day holds, a part at a time. What must never
// be: that it looks clear when it isn't, or that a tick, or "Seen", is of something else than was meant.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { pageActs } from '../src/keys'
import { MOMENT } from '../src/moment'
import { WORDS } from '../src/screens/today/parts'
import type { Failed, Going, PlanLine, Scheduled } from '../src/screens/today/shapes'
import { type DayTold, DAYS, madeOf, NESTED, REAL, taskOf } from './answers'
import { type Answers, type Asked, callOf, close, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'

const AT = '/api/levels/acme'
const { whole: WHOLE, empty: EMPTY } = DAYS
const copy = <T>(one: T): T => structuredClone(one)
/** The one at that place, which there must be. */
function nth<T>(all: readonly T[] | null | undefined, at = 0): T {
  const one = all?.at(at)
  if (one === undefined) throw new Error(`there is no ${at}`)
  return one
}
let day: DayTold
beforeEach(() => { day = copy(WHOLE) })
afterEach(close)

type Part = keyof DayTold
/** A server of that day: what is done on the page is so the next time it is asked. */
function served(more: Answers = {}): Answers {
  const close_ = (ids: string[]) => {
    const { tasks, log } = day
    const were = tasks.tasks.due
    tasks.tasks = { ...tasks.tasks, due: were.filter(({ id }) => !ids.includes(id)), total: tasks.tasks.total - were.filter(({ id }) => ids.includes(id)).length }
    for (const line of log.log.plan) line.tasks = (line.tasks ?? []).map((task) => (ids.includes(task.id) ? { ...task, status: 'done' as const } : task))
  }
  return {
    ...Object.fromEntries((Object.keys(day) as Part[]).map((part) => [`${AT}/today/${part}`, () => day[part]])),
    [`POST ${AT}/today/visit`]: {},
    [`POST ${AT}/today/tick`]: ({ body }: Asked) => {
      const { line, key, closes } = body as { line: number; key: string; closes: string }
      const its = day.log.log.plan.find((one) => one.line === line && one.key === key)
      if (!its) return refused(409, 'LINE_CHANGED', REAL.today.changed.error.message, REAL.today.changed.error.hint ?? '')
      const before = copy(day)
      its.ticked = true
      if (closes) close_([closes])
      its.closes = null
      return { ...REAL.today.ticked, line, task: closes, ...undoneBy(() => { day = before; return {} }) }
    },
    [`POST ${AT}/tasks/status`]: ({ body }: Asked) => {
      const { tasks: ids } = body as { tasks: string[] }
      const before = copy(day)
      const its = day.tasks.tasks.due.filter(({ id }) => ids.includes(id))
      close_(ids)
      return {
        status: 'done', changed: its.length, unchanged: 0, left: 0, made: 0,
        tasks: its.map(({ id, title, status }) => ({ id, title, was: status, status: 'done', next_id: null, next_due: null, subtasks_open: 0, changes: true, why: null })),
        ...undoneBy(() => { day = before; return {} }),
      }
    },
    [`POST ${AT}/today/line`]: ({ body }: Asked) => {
      day.log.log.entries.push({ line: 99, at: '15:00', says: [{ text: (body as { text: string }).text, to: null }], more: false })
      return { ...REAL.today.line, ...undoneBy() }
    },
    [`POST ${AT}/today/seen`]: ({ body }: Asked) => {
      const { runs } = body as { runs: string[] }
      const now = day.failures.failures
      const left = <Run extends { run_id: string }>(of: Run[] = []): Run[] => of.filter(({ run_id }) => !runs.includes(run_id))
      const went = now.runs.length - left(now.runs).length
      day.failures.failures = { ...now, runs: left(now.runs), total: now.total - went, older: 0, mended: (now.mended ?? 0) - runs.length + went, mended_runs: left(now.mended_runs) }
      return { ...REAL.today.seen, seen: runs.length, ...undoneBy(() => { day.failures.failures = now; return {} }) }
    },
    ...more,
  }
}
const show = async (more?: Answers, at = '/l/acme/today'): Promise<ShownPage> => {
  const page = await open(at, served(more))
  await vi.dynamicImportSettled()
  await settled()
  return page
}
const card = (page: ShownPage, title: string) => page.the('section.day-card', title)
const said = (page: ShownPage, title: string) => (card(page, title).textContent ?? '').replace(/\s+/g, ' ')
const boxOf = (page: ShownPage, name: string) => page.the('input[type=checkbox]', name)
const posted = (page: ShownPage, what: string) => page.of(what, 'POST').map(({ body }) => body)
const rows = (page: ShownPage, title: string) => [...card(page, title).querySelectorAll('.day-row')].map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim())
const headline = (page: ShownPage) => page.all('main .page .muted')[0]?.textContent
const TASKS = 'Tasks due or carried over'
const LOG = 'Today’s daily log'
const SCHEDULE = 'Schedule'
const gone = () => refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')

describe('what the day holds', () => {
  it('leads to all that it speaks of, whatever those screens were left with', async () => {
    const left = (kept: object) => ({ kept, names: {}, gone: [] })
    const screens = { [`${AT}/screens/tasks`]: left({ priority: 'high' }), [`${AT}/screens/inbox`]: left({ kind: 'idea' }), [`${AT}/screens/schedule`]: left({ show: 'month' }) }
    for (const [title, link, there] of [[TASKS, 'All tasks', 'tasks'], ['Inbox', 'Sort now', 'inbox'], [SCHEDULE, 'Open the schedule', 'schedule?show=month']] as const) {
      const page = await show(screens)
      await page.click([...card(page, title).querySelectorAll('a')].find((one) => one.textContent?.trim() === link) as HTMLElement)
      expect(location.pathname + location.search).toBe(`/l/acme/${there}`)
      expect(page.all('.as-left')).toEqual([])
      close()
    }
  })
  it('shows with every part of it, and is no change and no more than one visit', async () => {
    const page = await show()
    expect(page.all('h1')[0]?.textContent).toBe('Today')
    expect(headline(page)).toBe('Tuesday 22 December 2026 · week 52 · 1 task late · 1 to chase · 2 failures to look at · 1 failed and ran well sinceEnter · 1 job running')
    expect(rows(page, SCHEDULE)).toHaveLength(7)
    expect(rows(page, TASKS)).toHaveLength(4)
    expect(said(page, TASKS)).toContain('1 late, 2 due today, 1 to chase')
    expect(rows(page, TASKS)[0]).toContain('Load the <b>ledger</b>')
    expect(said(page, 'Running jobs')).toContain('echo.register')
    expect(said(page, 'Recent failures')).toContain("no scope 'nowhere'")
    expect(said(page, 'Inbox')).toContain('2 captures wait to be sorted.')
    expect(said(page, 'Pipelines to run again')).toContain('No table is known to be newer')
    expect(said(page, 'Last backup')).toContain('depot has no backup')
    expect(page.asked.filter(({ method }) => method === 'POST').map(({ path }) => path.split('/').at(-1))).toEqual(['visit'])
    expect(document.title).toBe('Today · acme · toft')
  })
  it('says what to do next where there is nothing, and only when that was the answer', async () => {
    day = copy(EMPTY)
    const page = await show()
    expect(headline(page)).toBe('Tuesday 22 December 2026 · week 52 · nothing late, failed or running')
    expect(said(page, SCHEDULE)).toContain('Nothing is on today. Plan something in Schedule.')
    expect(said(page, TASKS)).toContain('Nothing is late or due today. Give a task a day in Tasks')
    expect(said(page, LOG)).toContain('No log for today yet. It starts from the daily log template.')
    expect(said(page, 'Running jobs')).toContain('Nothing is running.')
    expect(said(page, 'Recent failures')).toContain('Nothing failed in the last 3 days.')
    expect(said(page, 'Inbox')).toContain('Nothing waits to be sorted. Capture a thought')
    expect(said(page, 'Pipelines to run again')).toContain('No table is known to be newer')
  })
  it('says how many calls were refused as they were typed, whether something failed or not', async () => {
    for (const [refused, words] of [[1, '1 call was refused as it was typed'], [1200, '1,200 calls were refused as they were typed']] as const) {
      for (const from of [EMPTY, WHOLE]) {
        day = copy(from)
        day.failures.failures.refused = refused
        const page = await show()
        expect(said(page, 'Recent failures')).toContain(`${words}: among the failed runs.`)
        expect(said(page, 'Recent failures').includes('Nothing failed')).toBe(from === EMPTY)
        expect(page.the('a', 'failed runs').getAttribute('href')).toBe('/l/acme/runs?status=failed')
        close()
      }
    }
    day = copy(EMPTY)
    expect(said(await show(), 'Recent failures')).not.toContain('refused')
  })
  it('says where the first pipeline is made', async () => {
    day.pipelines.pipelines = { ...copy(EMPTY).pipelines.pipelines, total: 0 }
    expect(said(await show(), 'Pipelines to run again')).toContain('There are no pipelines here. Make the first in Pipelines.')
  })
  it('draws what a person wrote as text', async () => {
    const page = await show()
    expect(page.all('main b, main i')).toEqual([])
    expect(page.text).toContain('Chase: the <i>DBA</i> team')
  })
})

describe('a part that has no answer', () => {
  it('is asked for, and is not empty', async () => {
    const page = await show({ [`${AT}/today/tasks`]: () => new Promise(() => undefined) })
    expect(said(page, TASKS)).toContain('Asking for the tasks…')
    expect(said(page, TASKS)).not.toContain('Nothing')
    expect(headline(page)).toContain('asking…')
    expect(rows(page, 'Recent failures').length).toBe(2) // it holds up no other
  })
  it.each(['tasks', 'failures', 'running'])('that is still asked for (%s) is no reason to say that all is well', async (name) => {
    day = copy(EMPTY)
    const page = await show({ [`${AT}/today/${name}`]: () => new Promise(() => undefined) })
    expect(headline(page)).toContain('asking…')
    expect(headline(page)).not.toContain('nothing')
  })
  it('says why it can’t be read in its own place, once for one reason', async () => {
    const page = await show({ [`${AT}/today/tasks`]: gone, [`${AT}/today/failures`]: gone })
    expect(card(page, TASKS).querySelectorAll('.error')).toHaveLength(1)
    expect(said(page, TASKS)).not.toContain('Nothing')
    expect(said(page, 'Recent failures')).toContain('Not known, for the same reason as the tasks.')
    expect(headline(page)).toContain('not known now: the tasks, the failures')
    expect(headline(page)).not.toContain('nothing late')
    expect(rows(page, 'Running jobs')).toHaveLength(1)
  })
  it('keeps what it said before, with when that was so', async () => {
    const page = await show()
    expect(headline(page)).toMatch(/\d tasks? late/)
    page.answers[`${AT}/today/tasks`] = gone
    await later(30_000)
    expect(headline(page)).not.toMatch(/ late/) // that count is not of now
    expect(rows(page, TASKS)).toHaveLength(4)
    expect(said(page, TASKS)).toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    expect(card(page, TASKS).querySelectorAll('.error')).toHaveLength(1)
  })
  it('is not known in the headline either, whatever it said before', async () => {
    day = copy(EMPTY)
    const page = await show()
    expect(headline(page)).toContain('nothing late, failed or running')
    page.answers[`${AT}/today/tasks`] = gone
    await later(30_000)
    expect(headline(page)).toContain('not known now: the tasks')
    expect(headline(page)).not.toContain('nothing')
  })
  it.each([
    ['tasks', TASKS, 'the tasks'], ['failures', 'Recent failures', 'the failures'], ['running', 'Running jobs', 'the running jobs'],
    ['inbox', 'Inbox', ''], ['pipelines', 'Pipelines to run again', ''],
  ] as const)('of which not all could be read (%s) says so, and never that there is nothing', async (name, title, called) => {
    day = copy(EMPTY)
    const left = { code: 'CATALOG_CORRUPT', message: 'personal’s are left out: their catalog is damaged', hint: 'Restore it' }
    Object.assign(day[name], { not_whole: [name], warnings: [left] })
    const page = await show()
    expect(said(page, title)).toContain('personal’s are left out: their catalog is damaged')
    expect(said(page, title)).toContain('Restore it')
    expect(said(page, title)).toContain('Not all of it could be read: there may be more.')
    expect(said(page, title)).not.toMatch(/Nothing|No table|no pipelines/)
    if (called) {
      expect(headline(page)).toContain(`not all known: ${called}`)
      expect(headline(page)).not.toContain('nothing')
    }
  })
  it('says of the plan and of a line that they say more than shows', async () => {
    const [line, other] = [nth(day.log.log.plan), nth(day.log.log.plan, 1)]
    const read_only = { ...nth(line.tasks), read_only: true }
    day.log.log = {
      ...day.log.log, plan_after: 0, plan_says_more: true,
      plan: [{ ...line, more: true, closes: null }, { ...other, ticked: false, links: 1, alike: 0, tasks: [read_only], closes: null }],
    }
    day.log.log.entries = [{ line: 40, at: '09:00', says: [{ text: 'A long one', to: null }], more: true }]
    const page = await show()
    const [first, second] = rows(page, LOG)
    expect(first).toContain('… it says more')
    expect(first).toContain('It says more than shows here: the tick is for the line alone.')
    expect(second).not.toContain('it says more')
    expect(second).toContain('The task is read-only here: the tick is for the line alone.')
    expect(said(page, LOG)).toContain('And the plan says more besides its lines.')
    expect(said(page, LOG)).toContain('A long one… it says more')
  })
  it('says how many more there are than it shows', async () => {
    const one = nth(day.tasks.tasks.due)
    day.tasks.tasks = { due: Array.from({ length: 12 }, (_, at) => ({ ...one, id: `T${at}` })), total: 40, late: 37, to_chase: 2 }
    day.log.log = { ...day.log.log, plan_after: 3, unticked_elsewhere: 2, log_before: 5 }
    day.running.running = { ...day.running.running, total: 9 }
    day.failures.failures = { ...day.failures.failures, total: 69 }
    day.pipelines.pipelines = { behind: [], total: 9, not_known: 4 }
    const page = await show()
    expect(rows(page, TASKS)).toHaveLength(8)
    expect(said(page, TASKS)).toContain('Show 4 more')
    expect(said(page, TASKS)).toContain('And 28 more in Tasks.')
    expect(said(page, LOG)).toContain('And 3 more lines of the plan, and 2 unticked lines elsewhere in it.')
    expect(said(page, LOG)).toContain('5 earlier lines')
    expect(said(page, 'Running jobs')).toContain('And 8 more.')
    expect(said(page, 'Recent failures')).toContain('And 67 more among the runs that failed, were interrupted, or did a part of it.')
    expect(card(page, 'Recent failures').querySelectorAll('a[href*="status="]').length).toBe(3)
    expect([...card(page, 'Recent failures').querySelectorAll('a[href*="status="]')].map((a) => a.getAttribute('href'))).toEqual(
      ['failed', 'interrupted', 'partial'].map((status) => `/l/acme/runs?status=${status}`),
    )
    expect(headline(page)).toContain('37 tasks late · 2 to chase · 69 failures to look at · 1 failed and ran well sinceEnter · 9 jobs running')
    expect(said(page, TASKS)).toContain('37 late, 1 due today, 2 to chase')
    expect(said(page, 'Pipelines to run again')).toContain('Of 4 pipelines nobody can say.')
  })
  it('is asked for again soon after it failed, also the backup, which nobody asks for but every ten minutes', async () => {
    let broken = true
    const page = await show({ [`${AT}/today/backup`]: () => (broken ? gone() : day.backup) })
    expect(said(page, 'Last backup')).toContain('its catalog can’t be read')
    broken = false
    await later(20_000)
    expect(page.of('/today/backup')).toHaveLength(2)
    expect(said(page, 'Last backup')).toContain('depot has no backup')
    await later(60_000)
    expect(page.of('/today/backup')).toHaveLength(2)
  })
  it('and of which not all could be read is asked for again soon too', async () => {
    Object.assign(day.pipelines, { not_whole: ['pipelines'], warnings: [] })
    const page = await show()
    await later(20_000)
    expect(page.of('/today/pipelines')).toHaveLength(2)
  })
  it.each([
    [['tasks'], 'nothing failed or running'], [['tasks', 'running'], 'nothing failed'], [['failures'], 'nothing late or running'], [['tasks', 'failures', 'running'], ''],
  ] as const)('of a toft without it (%s) is in no word of the line under the title', async (parts, words) => {
    day = copy(EMPTY)
    const none = (part: string) => ({ day: '2026-12-22', week: 52, at: WHOLE.inbox.at, not_here: [part], warnings: [] })
    const page = await show(Object.fromEntries(parts.map((part) => [`${AT}/today/${part}`, none(part)])))
    expect(headline(page)).toBe(['Tuesday 22 December 2026 · week 52', words].filter(Boolean).join(' · '))
  })
  it('has a card for each part that the server has', async () => {
    const page = await show()
    expect(Object.keys(WORDS)).toEqual(Object.keys(WHOLE))
    expect(page.all('.day-card')).toHaveLength(Object.keys(WHOLE).length)
  })
  it('of a toft without it says so, and is no failure', async () => {
    const page = await show({ [`${AT}/today/inbox`]: { day: '2026-12-22', week: 52, at: WHOLE.inbox.at, not_here: ['inbox'], warnings: [] } })
    expect(said(page, 'Inbox')).toContain('This toft has nothing that knows of it.')
  })
})

describe('the day', () => {
  it('is one for all parts: once one is of the next day, the others are asked again', async () => {
    const page = await show()
    const before = page.of('/today/tasks').length
    for (const part of Object.keys(day) as Part[]) Object.assign(day[part], { day: '2026-12-23', at: '2026-12-22T17:00:03.000+00:00' })
    await later(10_000) // the running jobs answer first
    expect(page.of('/today/tasks').length).toBe(before + 1)
    expect(headline(page)).toContain('Wednesday 23 December 2026')
    expect(page.of('/today/backup').length).toBe(2)
  })
  it('is there again with the page, with what it said before, also when that was yesterday', async () => {
    const page = await show()
    await page.click(page.the('nav a', 'Artifacts'))
    let answer: () => void = () => undefined
    page.answers[`${AT}/today/tasks`] = () => new Promise((done) => { answer = () => done({ ...day.tasks, day: '2026-12-23', at: '2026-12-23T00:10:00.000+00:00' }) })
    await page.press('Alt+ArrowLeft')
    expect(page.all('h1')[0]?.textContent).toBe('Today')
    expect(rows(page, TASKS)).toHaveLength(4)
    expect(headline(page)).toContain('Tuesday 22 December 2026')
    const before = page.of('/today/log').length
    answer()
    await settled()
    expect(headline(page)).toContain('Wednesday 23 December 2026')
    expect(page.of('/today/log').length).toBe(before + 1)
  })
  it('that is there again with the page is of before until its answer is there', async () => {
    const page = await show()
    await page.click(page.the('nav a', 'Artifacts'))
    for (const part of Object.keys(day)) page.answers[`${AT}/today/${part}`] = () => new Promise(() => undefined)
    await page.press('Alt+ArrowLeft')
    expect(rows(page, TASKS)).toHaveLength(4)
    await later(1500)
    expect(said(page, TASKS)).toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    expect(headline(page)).toContain('asking…')
    expect(page.of('/today/visit', 'POST')).toHaveLength(1) // nobody saw what there is now
  })
  it('is not asked for while nobody looks, and is once somebody does', async () => {
    const page = await show()
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    await later(1000)
    const before = page.asked.length
    await later(60_000)
    // one that was on its way may still have come
    expect(page.asked.slice(before).filter(({ path }) => path.includes('/today/')).length).toBeLessThanOrEqual(1)
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await settled()
    expect(page.asked.slice(before).filter(({ path }) => path.endsWith('/today/tasks'))).toHaveLength(1)
  })
  const never = () => new Promise(() => undefined)
  const hide = (is: boolean) => {
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(is)
    document.dispatchEvent(new Event('visibilitychange'))
  }
  it('is not told as of now once two answers failed to come', async () => {
    day = copy(EMPTY)
    const page = await show()
    page.answers[`${AT}/today/tasks`] = never
    await later(58_000)
    expect(headline(page)).toContain('nothing late, failed or running')
    expect(said(page, TASKS)).not.toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    await later(3000)
    expect(headline(page)).toContain('asking…')
    expect(headline(page)).not.toContain('nothing')
    expect(said(page, TASKS)).toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    expect(said(page, 'Recent failures')).not.toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
  })
  it('that a hidden page shows is of before until the answer is there, and a quick one says none of it', async () => {
    day = copy(EMPTY)
    const page = await show()
    hide(true)
    await later(3_600_000)
    hide(false)
    await later(100)
    expect(page.text).not.toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    expect(headline(page)).toContain('nothing late, failed or running')
    hide(true)
    await later(3_600_000)
    let answer: () => void = () => undefined
    page.answers[`${AT}/today/tasks`] = () => new Promise((done) => { answer = () => done(day.tasks) })
    hide(false)
    await later(900)
    expect(page.text).not.toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    await later(200)
    expect(headline(page)).toContain('asking…')
    expect(headline(page)).not.toContain('nothing')
    expect(said(page, TASKS)).toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    answer()
    await settled()
    expect(headline(page)).toContain('nothing late, failed or running')
    expect(said(page, TASKS)).not.toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
  })
  it('of a server that takes its time is of now, however long that is between two answers', async () => {
    const page = await show({ [`${AT}/today/running`]: () => new Promise((done) => setTimeout(() => done(day.running), 2000)) })
    for (let second = 0; second < 60; second++) {
      await later(1000)
      if (second > 2) expect(said(page, 'Running jobs')).not.toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    }
    expect(page.of('/today/running').length).toBeGreaterThan(2)
  })
  it('of an archived tenant shows all the same, and changes nothing', async () => {
    const archived = { ...START, levels: [nth(START.levels), level('acme', 2, 'blue', { status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' })] }
    const page = await show({ '/api/start': archived })
    expect(rows(page, TASKS)).toHaveLength(4)
    expect(page.all('main input[type=checkbox]:not(:disabled)')).toEqual([])
    expect(page.all('main input[type=text]')).toEqual([])
    await page.click(nth(page.all('main button').filter((one) => one.textContent?.includes('Tomorrow'))))
    expect(page.asked.filter(({ method, path }) => method === 'POST' && !path.endsWith('/visit'))).toEqual([])
  })
})

describe('the schedule', () => {
  const entries = () => day.schedule.schedule.entries
  const named = (title: string): Scheduled => nth(entries().filter((one) => one.title === title))
  const link = (page: ShownPage, title: string) => nth([...card(page, SCHEDULE).querySelectorAll('a')].filter((one) => one.textContent === title))

  it('stands by the hour, with what is over, on now and next', async () => {
    const page = await show()
    const told = [...card(page, SCHEDULE).querySelectorAll('.day-row')].map((row) => [...row.querySelectorAll('.day-when, a, .pill, .muted')].map((one) => one.textContent))
    expect(told).toEqual([
      ['all day', 'Fair', 'takes no time'], ['09:15–09:30', 'Stand-up', 'over', '15 min · every Tue'], ['11:45–12:30', 'DBA <b>review</b>', 'on now', '45 min'], ['14:00–15:00', 'Call the bank', 'next', '1 h'],
      ['15:30–17:30', 'Focus', 'time block · 2 h'], ['17:00', 'Close the quarter', 'deadline'], ['from 22:00', 'Load window', 'time block · 9 h'],
    ])
    expect(said(page, SCHEDULE)).toContain('7 entries')
    const [line] = card(page, SCHEDULE).querySelectorAll('.day-now')
    expect(line?.textContent).toContain('12:00')
    expect(line?.previousElementSibling?.textContent).toContain('DBA') // that began before now
    expect(line?.nextElementSibling?.textContent).toContain('Call the bank')
    expect(decodeURIComponent(link(page, 'Stand-up').getAttribute('href') ?? '')).toBe(`/l/acme/schedule/${named('Stand-up').id}?on=2026-12-22T09:15`)
  })
  it('is joined from its row, by its key too, at the whole address, which is seen before', async () => {
    const page = await show()
    const [tip] = [...card(page, SCHEDULE).querySelectorAll('.tip')].filter((one) => one.textContent?.includes('DBA <b>review</b>'))
    expect(tip?.textContent).toContain('https://meet.example/j/845?pwd=a1')
    await page.press('Alt+C') // no row has the focus
    expect(page.tabs).toEqual([])
    link(page, 'Call the bank').focus()
    await page.press('Alt+C')
    expect(page.tabs).toEqual(['https://meet.example/j/9'])
    const opens = vi.fn()
    vi.stubGlobal('open', opens)
    link(page, 'DBA <b>review</b>').focus()
    await page.press('Alt+C')
    expect(opens).toHaveBeenCalledExactlyOnceWith('https://meet.example/j/845?pwd=a1', '_blank', 'noopener,noreferrer')
    link(page, 'Close the quarter').focus() // it has no address
    await page.press('Alt+C')
    expect(opens).toHaveBeenCalledOnce()
  })
  it('leaves its key to a running job that has the focus, which is asked about', async () => {
    const page = await show()
    nth(page.all('[data-rows=running] a')).focus()
    await page.press('Alt+C')
    expect(page.tabs).toEqual([])
    expect(page.button('Cancel job')).toBeTruthy()
  })
  it('opens nothing but an address of the web', async () => {
    named('DBA <b>review</b>').join = 'file:///C:/Windows/notepad.exe'
    const page = await show()
    link(page, 'DBA <b>review</b>').focus()
    await page.press('Alt+C')
    expect(page.tabs).toEqual([])
    expect(page.text).toContain('There is no web address to open.')
  })
  it('of which something could not be read never says that nothing is on', async () => {
    day = copy(EMPTY)
    Object.assign(day.schedule, { not_whole: ['schedule'], warnings: [{ code: 'ENTRY_DAMAGED', message: '1 entry(s) are left out: toft can’t read their repeat rule', hint: 'See which.', category: 'conflict' }] })
    const page = await show()
    expect(said(page, SCHEDULE)).toContain('1 entry(s) are left out')
    expect(said(page, SCHEDULE)).toContain('there may be more')
    expect(said(page, SCHEDULE)).not.toContain('Nothing is on')
  })
  it('that is long leaves out what is over first, and says how many there are', async () => {
    const over = named('Stand-up')
    entries().splice(1, 0, ...Array.from({ length: 6 }, (_, at) => ({ ...over, id: `early${at}`, title: `Early ${at}`, series: false })))
    const page = await show()
    const seen = rows(page, SCHEDULE).join(' ')
    expect(rows(page, SCHEDULE)).toHaveLength(8)
    expect(seen).toContain('Fair')
    expect(seen).toContain('Load window')
    expect(seen).not.toContain('Early 4')
    expect(said(page, SCHEDULE)).toContain('13 entries')
    await page.click(page.button('Show 5 more'))
    expect(rows(page, SCHEDULE)).toHaveLength(13)
  })
  it('has what time it is after the last one, when nothing comes any more', async () => {
    day.schedule.schedule.entries = entries().filter((one) => one.state === 'over' || one.state === 'on now')
    const page = await show()
    const [line, ...others] = card(page, SCHEDULE).querySelectorAll('.day-now')
    expect(others).toEqual([])
    expect(line?.previousElementSibling?.textContent).toContain('DBA')
    expect(line?.nextElementSibling?.textContent).toBe('Open the schedule')
  })
  it('has Personal’s beside a tenant’s, read-only, and says what the clocks do', async () => {
    Object.assign(named('Focus'), { title: 'personal:Focus', id: 'personal:F1', level: 'personal', read_only: true, clock: 'America/New_York', clock_at: '08:30', notes: ['the clocks go back while it lasts: it ends at 17:30'] })
    const page = await show()
    const [row] = rows(page, SCHEDULE).filter((one) => one.includes('Focus'))
    expect(row).toContain('Personal')
    expect(row).toContain('08:30 in America/New_York')
    expect(row).toContain('The clocks go back while it lasts: it ends at 17:30.')
    expect(row).not.toContain('personal:')
  })
  it('of an archived tenant is joined all the same', async () => {
    const page = await show({ '/api/start': { ...START, levels: [nth(START.levels), level('acme', 2, 'blue', { status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' })] } })
    link(page, 'Call the bank').focus()
    await page.press('Alt+C')
    expect(page.tabs).toHaveLength(1)
  })
})

describe('a tick', () => {
  const FIGURES = 'Send the figures'
  const ID = nth(WHOLE.tasks.tasks.due.filter(({ title }) => title === FIGURES)).id
  it('marks the task done, with an Undo, and the task leaves the list only once its notice is there', async () => {
    const page = await show()
    let answer: (value: object) => void = () => undefined
    const real = page.answers[`POST ${AT}/tasks/status`] as (asked: Asked) => object
    page.answers[`POST ${AT}/tasks/status`] = (asked: Asked) => new Promise((done) => { answer = () => done(real(asked)) })
    await page.click(boxOf(page, `Mark done: ${FIGURES}`))
    expect(posted(page, '/tasks/status')).toEqual([{ status: 'done', tasks: [ID] }])
    expect(rows(page, TASKS)).toHaveLength(4)
    answer({})
    await settled()
    expect(page.text).toContain(`“${FIGURES}” is done (work.set_status).`)
    expect(rows(page, TASKS)).toHaveLength(3)
    await page.press('Ctrl+Z')
    expect(rows(page, TASKS)).toHaveLength(4)
  })
  it('of a line that links to one task marks both, with one Undo', async () => {
    const page = await show()
    await page.click(boxOf(page, 'Tick it, and mark its task done: Load the <b>ledger</b>'))
    const { line, key, closes } = nth(WHOLE.log.log.plan)
    expect(posted(page, '/today/tick')).toEqual([{ line, day: '2026-12-22', key, closes }])
    expect(posted(page, '/tasks/status')).toEqual([])
    expect(page.text).toContain('“Load the <b>ledger</b>” is done, and ticked in the plan (day.tick).')
    expect(rows(page, TASKS)).toHaveLength(3)
    await page.press('Ctrl+Z')
    expect(rows(page, TASKS)).toHaveLength(4)
    expect((boxOf(page, 'Load the <b>ledger</b> before ten') as HTMLInputElement).checked).toBe(false)
  })
  it('says when the next one is due, and what is still open below it', async () => {
    const page = await show({ [`POST ${AT}/today/tick`]: { ...REAL.today.ticked, next_due: '2026-12-29', subtasks_open: 2, already: false, ...undoneBy() } })
    await page.click(boxOf(page, 'Tick it, and mark its task done: Load the <b>ledger</b>'))
    expect(page.text).toContain('is done, and ticked in the plan (day.tick). The next one is due Tue 29 Dec. 2 subtasks are still open.')
  })
  it('of a task ticks the line that says nothing but that task, and no other line', async () => {
    const page = await show()
    await page.click(boxOf(page, 'Mark done: Load the <b>ledger</b>')) // its line says more: “before ten”
    expect(posted(page, '/today/tick')).toEqual([])
    expect(posted(page, '/tasks/status')).toHaveLength(1)
    close()
    day = copy(WHOLE)
    const line = nth(day.log.log.plan)
    line.says = line.says.slice(0, 1)
    const again = await show()
    await again.click(boxOf(again, 'Mark done: Load the <b>ledger</b>'))
    expect(posted(again, '/today/tick')).toHaveLength(1)
    expect(posted(again, '/tasks/status')).toEqual([])
  })
  it('of a line that links to two tasks is for the line alone, and says so', async () => {
    const page = await show()
    const [, two, coffee] = rows(page, LOG)
    expect(two).toContain('It links to 2 tasks: the tick is for the line alone.')
    expect(coffee).not.toContain('alone')
    await page.click(boxOf(page, 'Tick it: Send the figures, then Later'))
    expect(posted(page, '/today/tick')).toEqual([expect.objectContaining({ closes: '' })] /* none: a null would be "not said" */)
    expect(rows(page, TASKS)).toHaveLength(4)
    expect(page.text).toContain('Ticked “Send the figures, then Later” in the plan (day.tick).')
  })
  it('is made of a log without a part named Plan too, which shows all its lines with a box', async () => {
    const line = nth(day.log.log.plan)
    day.log.log = { ...day.log.log, has_plan: false, plan: [line, { ...line, line: 9, key: 'other', says: [{ text: 'Ask Bo', to: null }], tasks: [], links: 0, closes: null }], plan_after: 2, unticked: 2, unticked_elsewhere: 0 }
    const page = await show()
    expect(rows(page, LOG)).toHaveLength(2)
    expect(said(page, LOG)).toContain('The log has no part named Plan. These are its lines with a box.')
    expect(said(page, LOG)).toContain('And 2 more lines.')
    await page.click(boxOf(page, 'Tick it, and mark its task done: Load the <b>ledger</b>'))
    expect(posted(page, '/today/tick')).toEqual([expect.objectContaining({ line: line.line, key: line.key })])
  })
  it('has nothing to be made of when such a log has no line with a box', async () => {
    day.log.log = { ...day.log.log, has_plan: false, plan: [], plan_after: 0, plan_says_more: false, unticked: 0, unticked_elsewhere: 0 }
    const page = await show()
    expect(said(page, LOG)).toContain('The log has no part named Plan.')
    expect(said(page, LOG)).not.toContain('Nothing is planned')
  })
  it('of a line with a title that two open tasks have is for the line alone, and each pill leads to its own', async () => {
    const line = nth(day.log.log.plan)
    const its = nth(line.tasks)
    const says = line.says.map((one) => ({ ...one, to: null }))
    Object.assign(line, { says, alike: 2, closes: null, tasks: [its, { ...its, id: 'OTHER', due: '2026-12-28' }] })
    const page = await show()
    const [row] = rows(page, LOG)
    expect(row).toContain('2 open tasks are called so: the tick is for the line alone.')
    expect(row).toMatch(/open due Sun 20 Dec.*open due Mon 28 Dec/)
    const leads = [...nth([...card(page, LOG).querySelectorAll('.day-row')]).querySelectorAll('a')].map((one) => one.getAttribute('href'))
    expect(leads).toEqual([`/l/acme/tasks/${its.id}`, '/l/acme/tasks/OTHER'])
    await page.click(boxOf(page, 'Tick it: Load the <b>ledger</b>'))
    expect(posted(page, '/today/tick')).toEqual([expect.objectContaining({ closes: '' })])
    expect(rows(page, TASKS)).toHaveLength(4)
  })
  it('of a line whose task is not known now can’t be made here, and says why', async () => {
    Object.assign(nth(day.log.log.plan), { tasks: null, closes: null })
    const page = await show()
    expect(rows(page, LOG)[0]).toContain('What its task is at is not known now, so it can’t be ticked here.')
    const box = nth(page.all('[data-rows=plan] input')) as HTMLInputElement
    expect(box.disabled).toBe(true)
  })
  it('of a line that was changed meanwhile ticks nothing, and shows the plan as it is', async () => {
    const page = await show()
    Object.assign(nth(day.log.log.plan), { key: 'another', says: [{ text: 'Load it tomorrow', to: null }], tasks: [], closes: null })
    await page.click(boxOf(page, 'Tick it, and mark its task done: Load the <b>ledger</b>'))
    expect(page.text).toContain('the line was changed since it was listed, or is gone, so nothing was ticked')
    expect(rows(page, LOG)[0]).toContain('Load it tomorrow')
    expect(rows(page, TASKS)).toHaveLength(4)
  })
  it('twice in a row is one: the next row takes none that was not meant', async () => {
    const page = await show()
    boxOf(page, `Mark done: ${FIGURES}`).focus()
    const press = (at: { x: number; y: number }) => {
      document.activeElement?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1, clientX: at.x, clientY: at.y }))
    }
    press({ x: 20, y: 200 })
    press({ x: 20, y: 200 })
    await settled()
    await later(300)
    press({ x: 21, y: 200 }) // the next row is where that one was
    await settled()
    expect(posted(page, '/tasks/status')).toHaveLength(1)
    press({ x: 20, y: 240 }) // and this is another place: it is meant
    await settled()
    expect(posted(page, '/tasks/status')).toHaveLength(2)
  })
  /** A server that answers a tick only when it is let. */
  const slowly = (path: string) => {
    const answer = nth(Object.values({ its: served()[path] })) as (asked: Asked) => unknown
    const waits: (() => void)[] = []
    const held: Answers = { [path]: (asked: Asked) => new Promise((done) => { waits.push(() => done(answer(asked))) }) }
    return { held, go: async () => { waits.shift()?.(); await settled() } }
  }
  it('says in its row that it is on its way, and one of another row waits its turn', async () => {
    const { held, go } = slowly(`POST ${AT}/today/tick`)
    day.log.log.plan.push({ ...nth(day.log.log.plan), line: 9, key: 'ana', says: [{ text: 'Ask Ana', to: null }], tasks: [], links: 0, closes: null, ticked: false, more: false })
    const page = await show(held)
    const [ledger, ana] = ['Tick it, and mark its task done: Load the <b>ledger</b>', 'Tick it: Ask Ana']
    await page.click(boxOf(page, ledger))
    expect(rows(page, LOG)[0]).toContain('being ticked…')
    expect(nth(rows(page, TASKS))).toContain('being marked done…') // it is its task too
    await page.click(boxOf(page, ana))
    await page.click(boxOf(page, ana))
    await page.click(boxOf(page, ledger))
    expect(rows(page, LOG).at(-1)).toContain('being ticked…')
    expect(posted(page, '/today/tick')).toHaveLength(1)
    await go()
    expect(posted(page, '/today/tick')).toHaveLength(2)
    expect(rows(page, LOG)[0]).not.toContain('being ticked…')
    await go()
    expect(posted(page, '/today/tick').map((body) => (body as { line: number }).line)).toEqual([nth(day.log.log.plan).line, 9])
    expect(day.log.log.plan.filter(({ ticked }) => ticked).length).toBeGreaterThanOrEqual(2)
    expect(page.text).not.toContain('being ticked…')
  })
  it('of a second line about the same task waits its turn too, and the task is marked once', async () => {
    const { held, go } = slowly(`POST ${AT}/today/tick`)
    const line = nth(day.log.log.plan)
    day.log.log.plan = [{ ...line, line: 3, key: 'one' }, { ...line, line: 4, key: 'two', says: [...line.says, { text: ' and tell Bo', to: null }] }]
    const page = await show(held)
    const boxes = () => page.all('[data-rows=plan] input[type=checkbox]') as HTMLInputElement[]
    await page.click(nth(boxes()))
    await page.click(nth(boxes(), 1))
    expect(rows(page, LOG).filter((row) => row.includes('being ticked…'))).toHaveLength(2)
    await go()
    await go()
    expect(posted(page, '/today/tick').map((body) => (body as { line: number }).line)).toEqual([3, 4])
  })
  it('that marks a task done takes its own row with it: a press there is no second one', async () => {
    const { held, go } = slowly(`POST ${AT}/today/tick`)
    const line = nth(day.log.log.plan)
    day.log.log.plan = [{ ...line, says: [...line.says, { text: ' and tell Bo', to: null }] }]
    const page = await show(held)
    await page.click(nth(page.all('[data-rows=plan] input[type=checkbox]')))
    const its = nth(page.all('[data-rows=due] .day-row').filter((one) => one.textContent?.includes('being marked done…')))
    await page.click(its.querySelector('input') as HTMLElement)
    await go()
    await settled()
    expect([posted(page, '/today/tick').length, posted(page, '/tasks/status')]).toEqual([1, []])
  })
  it('of a second line that says the same waits its turn too', async () => {
    const { held, go } = slowly(`POST ${AT}/today/tick`)
    const line = { ...nth(day.log.log.plan), key: 'call', says: [{ text: 'Call the bank', to: null }], tasks: [], links: 0, closes: null, ticked: false, more: false }
    day.log.log.plan = [{ ...line, line: 3 }, { ...line, line: 4 }]
    const page = await show(held)
    const boxes = () => page.all('[data-rows=plan] input[type=checkbox]') as HTMLInputElement[]
    await page.click(nth(boxes()))
    expect(rows(page, LOG).map((row) => row.includes('being ticked…'))).toEqual([true, false])
    await page.click(nth(boxes(), 1))
    await go()
    await go()
    expect(posted(page, '/today/tick').map((body) => (body as { line: number }).line)).toEqual([3, 4])
    expect(boxes().map(({ checked }) => checked)).toEqual([true, true])
  })
  it('of a line, and of the one that it is under before the log is read again, is of each that was pressed', async () => {
    const { held, go } = slowly(`POST ${AT}/today/tick`)
    const page = await show(held)
    await page.click(boxOf(page, 'Tick it: and answer Ana'))
    await page.click(boxOf(page, 'Tick it: Read <i>the</i> mail'))
    await go()
    day.log = copy(NESTED) // what the server's own log is after the first
    await go()
    expect(posted(page, '/today/tick').map((body) => (body as { line: number }).line)).toEqual([7, 6])
    expect(day.log.log.plan.filter(({ ticked }) => ticked).map(({ line }) => line)).toEqual([3, 5, 6, 7])
    expect(page.text).not.toContain('was changed since it was listed')
    expect(rows(page, LOG).join()).not.toContain('being ticked…')
  })
  it('leaves the focus in the plan: on the next line that can be ticked, else on the one before, else on the line', async () => {
    const line = nth(day.log.log.plan)
    const plain = (text: string, at: number, ticked = false): PlanLine => ({ ...line, line: at, key: text, says: [{ text, to: null }], tasks: [], links: 0, closes: null, ticked, more: false })
    day.log.log.plan = [plain('One', 3), plain('Two', 4), plain('Done', 5, true), plain('Three', 6)]
    const page = await show()
    const at = () => (document.activeElement?.closest('[data-row]') as HTMLElement | null)?.dataset.row
    const tick = async (name: string) => {
      const box = boxOf(page, `Tick it: ${name}`)
      box.focus()
      await page.click(box)
    }
    await tick('Two')
    expect(at()).toBe('0 Three 0')
    await tick('Three')
    expect(at()).toBe('0 One 0')
    await tick('One')
    expect(at()).toBe('0 One 0')
    expect(document.activeElement?.matches(':disabled')).toBe(false)
  })
  it('moves a task to tomorrow by the key of its row', async () => {
    const page = await show({ [`POST ${AT}/tasks/${ID}/update`]: { title: FIGURES, due: '2026-12-23', repeats: null, ...undoneBy() } })
    nth(page.all('[data-rows=due] a').filter((one) => one.textContent === FIGURES)).focus()
    await page.press('Alt+O')
    expect(posted(page, '/update')).toEqual([{ due: '2026-12-23' }])
    expect(page.text).toContain(`“${FIGURES}” is due tomorrow (work.update).`)
  })
})

describe('today’s log', () => {
  it('shows its plan with what the tasks are at, and what was written', async () => {
    const page = await show()
    expect(rows(page, LOG)[0]).toContain('Load the <b>ledger</b> before ten open due Sun 20 Dec')
    expect(said(page, LOG)).toContain('Restarted the slot')
    expect(page.all('.is-plan.ticked').map((one) => one.textContent?.trim())).toEqual(['Coffee'])
    expect(page.all('.is-plan.deep-1')).toHaveLength(1)
  })
  it('is made when it is opened from here, and offers what the last one left on its own page', async () => {
    day.log = copy(EMPTY.log)
    day.log.log.offer = { day: '2026-12-21', lines: 3 }
    let made = false
    const page = await show({
      [`POST ${AT}/daily/start`]: () => { made = true; return { ...REAL.daily.started, ...undoneBy() } },
      [`${AT}/daily/today`]: () => (made ? REAL.daily.offered : REAL.daily.before),
    })
    expect(said(page, LOG)).toContain('and offers the 3 unticked lines of your last log, Mon 21 Dec.')
    await page.press('Alt+N')
    expect(posted(page, '/daily/start')).toEqual([{}])
    expect(location.pathname).toBe('/l/acme/daily')
    expect(page.text).toContain('Started today’s log from the daily log template (docs.daily).')
    expect(page.text).toContain('3 unticked lines in your last log, Fri 11 Dec')
  })
  it('takes a line, says so, and has one that was refused again', async () => {
    const page = await show()
    await page.press('Alt+N')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('A line for the log')
    await page.fill('A line for the log', 'Called the <b>DBA</b>')
    await page.press('Enter')
    expect(posted(page, '/today/line')).toEqual([{ text: 'Called the <b>DBA</b>' }])
    expect(said(page, LOG)).toContain('Called the <b>DBA</b>')
    page.answers[`POST ${AT}/today/line`] = refused(409, 'LEVEL_BUSY', 'it is busy', 'Try again.')
    await page.fill('A line for the log', 'Second')
    await page.press('Enter')
    expect((page.all('.day-add input')[0] as HTMLInputElement).value).toBe('Second')
  })
  it('in the trash leads to its page', async () => {
    day.log.log = { ...day.log.log, status: 'trashed' }
    const page = await show()
    expect(said(page, LOG)).toContain('Today’s log is in the trash.')
    expect(rows(page, LOG)).toEqual([])
  })
})

describe('what runs', () => {
  const RUN = nth(WHOLE.running.running.runs)
  it('shows its live log, and asks before it is cancelled', async () => {
    const log = { log: 'reading orders\nreading lines\n', start: 0, end: 30, size: 30, live: true }
    const page = await show({
      [`${AT}/runs/${RUN.run_id}/log`]: ({ query }: Asked) => (query.after ? { ...log, log: 'done\n', start: 30, end: 35, size: 35 } : log),
      [`POST ${AT}/runs/${RUN.run_id}/cancel`]: () => { day.running.running = { runs: [], total: 0 }; return { operation: 'echo.register', status: 'cancelled', ...undoneBy(undefined, { undoable: false }) } },
    })
    expect(said(page, 'Running jobs')).toContain('reading orders')
    expect(said(page, 'Running jobs')).toMatch(/began (today|yesterday) \d\d:00, for 1h00m/)
    await later(2000)
    expect(page.all('.day-tail')[0]?.textContent).toBe('reading orders\nreading lines\ndone')
    nth(page.all('[data-rows=running] a')).focus()
    await page.press('Alt+C')
    expect(posted(page, '/cancel')).toEqual([])
    await later(500)
    await later(60_000)
    expect(said(page, 'Running jobs')).toContain(', for 1h01m')
    await page.press('Enter')
    expect(posted(page, '/cancel')).toHaveLength(1)
    expect(page.text).toContain('Cancelled echo.register.')
    expect(said(page, 'Running jobs')).toContain('Nothing is running.')
  })
  it('asks no more once that was said, though it still runs', async () => {
    let cancelled: () => void = () => undefined
    const page = await show({
      [`${AT}/runs/${RUN.run_id}/log`]: { log: '', start: 0, end: 0, size: 0, live: true, note: null },
      [`POST ${AT}/runs/${RUN.run_id}/cancel`]: () => new Promise((done) => { cancelled = () => done({ operation: 'echo.register', status: 'running', ...undoneBy(undefined, { undoable: false }) }) }),
    })
    nth(page.all('[data-rows=running] a')).focus()
    await page.press('Alt+C')
    await later(500)
    expect(card(page, 'Running jobs').querySelectorAll('[role=group], .cancel-box, .confirm').length).toBeGreaterThan(0)
    await page.press('Enter')
    expect(card(page, 'Running jobs').querySelectorAll('[role=group], .cancel-box, .confirm')).toHaveLength(0)
    expect(said(page, 'Running jobs')).toContain('It is being cancelled')
    cancelled()
    await settled()
    expect(said(page, 'Running jobs')).not.toContain('It is being cancelled')
  })
  it('goes on in the line of its log that was not ended yet', async () => {
    const part = { note: null, live: true }
    const page = await show({
      [`${AT}/runs/${RUN.run_id}/log`]: ({ query }: Asked) => (query.after ? { ...part, log: '% done\n', start: 2, end: 9, size: 9 } : { ...part, log: '42', start: 0, end: 2, size: 2 }),
    })
    await later(2000)
    expect(page.all('.day-tail')[0]?.textContent).toBe('42% done')
  })
  it('shows a progress bar as it stands, and not all that it was', async () => {
    const parts = ['reading\r\n 0%|  |\r 10%|#|', '\r 20%|##|\r', ' 30%|###|', '\r100%|####|\r\n\n\nwritten\n']
    const page = await show({
      [`${AT}/runs/${RUN.run_id}/log`]: ({ query }: Asked) => {
        const at = Number(query.after || 0)
        return { note: null, live: true, log: parts[at] ?? '', start: at, end: Math.min(at + 1, parts.length), size: 9 }
      },
    })
    const tail = () => page.all('.day-tail')[0]?.textContent
    expect(tail()).toBe('reading\n 10%|#|')
    await later(2000)
    expect(tail()).toBe('reading\n 20%|##|')
    await later(2000)
    expect(tail()).toBe('reading\n 30%|###|')
    await later(2000)
    expect(tail()).toBe('reading\n100%|####|\nwritten')
  })
  it('keeps the end of a line that goes on for good, and the last four lines', async () => {
    const page = await show({
      [`${AT}/runs/${RUN.run_id}/log`]: ({ query }: Asked) => {
        const at = Number(query.after || 0)
        return { note: null, live: true, log: at < 3 ? '.'.repeat(1500) : `${at}\n`, start: at, end: at + 1, size: 9 }
      },
    })
    const tail = () => page.all('.day-tail')[0]?.textContent ?? ''
    await later(2000)
    await later(2000)
    expect(tail()).toBe('.'.repeat(2000))
    for (let more = 0; more < 6; more++) await later(2000)
    expect(tail().split('\n').at(-1)).toMatch(/^\d$/)
    expect(tail().split('\n')).toHaveLength(4)
  })
  it('shows the last four of its lines, and the one that goes on is one of them', async () => {
    const page = await show({ [`${AT}/runs/${RUN.run_id}/log`]: { log: 'one\ntwo\nthree\n\nfour\nfive', live: true, note: null, start: 0, end: 25, size: 25 } })
    expect(page.all('.day-tail')[0]?.textContent).toBe('two\nthree\nfour\nfive')
  })
  it('whose log can’t be read any more says so beside the lines that it has', async () => {
    let broken = false
    const log = { log: 'reading page 1\n', live: true, note: null, start: 0, end: 15, size: 15 }
    const page = await show({ [`${AT}/runs/${RUN.run_id}/log`]: () => (broken ? refused(503, 'LOG_UNREADABLE', 'the log can’t be read', 'Try again.') : log) })
    expect(said(page, 'Running jobs')).toContain('reading page 1')
    expect(said(page, 'Running jobs')).not.toContain('can’t be read')
    broken = true
    await later(2500)
    expect(said(page, 'Running jobs')).toContain('reading page 1')
    expect(said(page, 'Running jobs')).toContain('Its log can’t be read now: this is what it said before.')
    broken = false
    await later(12_000)
    expect(said(page, 'Running jobs')).not.toContain('can’t be read')
  })
  it('that can’t be cancelled here says where it is stopped, and nothing when that is not known', async () => {
    day.running.running = { runs: [{ ...RUN, can_cancel: false }, { ...RUN, run_id: 'OTHER', can_cancel: null }], total: 2 }
    const page = await show()
    const [here, unknown] = rows(page, 'Running jobs')
    expect(here).toContain('It runs in main: stop it where it was started.')
    expect(unknown).not.toContain('stop it')
    expect(said(page, 'Running jobs')).not.toContain('Cancel')
  })
  it('that ended has the failures asked for at once', async () => {
    const page = await show()
    const before = page.of('/today/failures').length
    day.running.running = { runs: [], total: 0 }
    await later(5000)
    expect(page.of('/today/failures').length).toBe(before + 1)
  })
  it('says how far it is, and how long it takes', async () => {
    const run: Going = { ...RUN, progress: { steps: [{}, {}] }, usually_takes: '8m02s' }
    day.running.running = { runs: [run], total: 1 }
    expect(said(await show(), 'Running jobs')).toContain('2 steps done. It usually takes 8m02s.')
  })
})

describe('what failed', () => {
  const RUNS = WHOLE.failures.failures.runs
  /** With the moments that the answers settle: the last of them ended before the last three days. */
  function dated(): Failed[] {
    const [last, missed] = [nth(RUNS), nth(RUNS, 1)]
    return [{ ...last, ended_at: '2026-12-22T14:00:07.000+00:00' }, { ...missed, ended_at: '2026-12-16T12:00:00.000+00:00', older: true }]
  }
  const MENDED = nth(WHOLE.failures.failures.mended_runs)
  const BACK_TO = '2026-12-14T12:00:00.000+00:00'
  beforeEach(() => {
    day.failures.failures = { runs: dated(), total: 2, since: '2026-12-14T11:59:00.000+00:00', back_to: BACK_TO, older: 1, mended: 1, mended_runs: [MENDED] }
  })
  it('goes back to the last visit, says since when, and has none that ran well since', async () => {
    const page = await show()
    expect(said(page, 'Recent failures')).toMatch(/since your visit, 14 Dec \d\d:\d\d/)
    expect(said(page, 'Recent failures')).not.toMatch(/Ran well since/)
    expect(rows(page, 'Recent failures')).toHaveLength(2)
  })
  describe('and ran well since', () => {
    const opener = (page: ShownPage) => page.button('1 failed and ran well since')
    it('is counted under the title, which shows it in the card and puts it away again', async () => {
      const page = await show()
      expect(opener(page).getAttribute('aria-expanded')).toBe('false')
      opener(page).focus()
      await page.click(opener(page))
      expect(opener(page).getAttribute('aria-expanded')).toBe('true')
      expect(rows(page, 'Recent failures')).toHaveLength(3)
      expect(rows(page, 'Recent failures')[2]).toMatch(/storage\.show raw.*Ran well since, \w/)
      expect(page.the('a', 'storage.show raw')).toBe(document.activeElement)
      expect([...card(page, 'Recent failures').querySelectorAll(`[data-row="${MENDED.run_id}"] a`)].map((a) => a.getAttribute('href'))).toEqual([`/l/acme/runs/${MENDED.run_id}`, `/l/acme/runs/${MENDED.ran_well_run}`])
      opener(page).focus()
      await page.click(opener(page))
      expect(rows(page, 'Recent failures')).toHaveLength(2)
      expect(opener(page)).toBe(document.activeElement)
    })
    it('has nobody look at it when nothing else failed, and nothing says that none did', async () => {
      day.failures.failures = { ...day.failures.failures, runs: [], total: 0, older: 0 }
      day.tasks = copy(EMPTY.tasks)
      day.running = copy(EMPTY.running)
      const page = await show()
      expect(headline(page)).toBe('Tuesday 22 December 2026 · week 52 · 1 failed and ran well sinceEnter')
      expect(said(page, 'Recent failures')).toContain('Nothing is left to look at: 1 failed and ran well since.')
      expect(said(page, 'Recent failures')).not.toContain('Nothing failed')
    })
    it('is not spoken of when there is none, or when it is not known', async () => {
      day.failures.failures = { ...day.failures.failures, mended: undefined, mended_runs: undefined }
      expect((await show()).text).not.toContain('ran well since')
      close()
      expect((await show({ [`${AT}/today/failures`]: gone })).text).not.toContain('ran well since')
    })
    it('is out of that number once it was seen, and is there again with the Undo', async () => {
      const page = await show()
      await page.click(opener(page))
      await page.click(page.button('Seen: storage.show raw'))
      expect(posted(page, '/today/seen')).toEqual([{ runs: [MENDED.run_id], back_to: BACK_TO }])
      expect(headline(page)).toContain('2 failures to look at · 1 job running')
      await page.press('Ctrl+Z')
      expect(opener(page).getAttribute('aria-expanded')).toBe('true')
      expect(rows(page, 'Recent failures')).toHaveLength(3)
    })
    describe('of a time away, which the look at them ended', () => {
      const old = { ...MENDED, ended_at: '2026-12-16T12:00:00.000+00:00', older: true }
      /** As the server has them: the time away ends with the visit, and a page gets what it asks for. */
      function away(): Answers {
        const began = { ...day.failures.failures, runs: [], total: 0, older: 0, mended_runs: [old] }
        const over = { runs: [], total: 0, older: 0, since: '2026-12-19T15:00:00.000+00:00', back_to: null }
        let looked = false
        return {
          [`${AT}/today/failures`]: ({ query }: Asked) => ({ ...day.failures, failures: !looked || query.back_to === BACK_TO ? began : over }),
          [`POST ${AT}/today/visit`]: () => { looked = true; return {} },
        }
      }
      it('stays with its open rows as long as the page does, and is not there the next time', async () => {
        const answers = away()
        const page = await show(answers)
        await page.click(opener(page))
        await later(100_000)
        expect(page.of('/today/failures').length).toBeGreaterThan(2)
        expect(rows(page, 'Recent failures')).toHaveLength(1)
        expect(page.the('a', 'storage.show raw')).toBe(document.activeElement)
        expect(headline(page)).toContain('1 failed and ran well since')
        await page.click(page.button('Seen: storage.show raw'))
        expect(posted(page, '/today/seen')).toEqual([{ runs: [old.run_id], back_to: BACK_TO }])
        close()
        expect((await show(answers)).text).not.toContain('ran well since')
      })
      it('has the card say from when on they are', async () => {
        const page = await show(away())
        expect(said(page, 'Recent failures')).toMatch(/since your visit, 14 Dec \d\d:\d\d/)
        expect(said(page, 'Recent failures')).not.toContain('last 3 days')
      })
    })
    it('is none of those that “All seen” is for, and more of them than are sent are counted', async () => {
      day.failures.failures = { ...day.failures.failures, total: 90, mended: 1200, mended_runs: [{ ...MENDED, older: true }] }
      const page = await show()
      await page.click(page.button('1,200 failed and ran well since'))
      expect(said(page, 'Recent failures')).toContain('And 1,199 more that ran well since, among the failed runs.')
      // the last row says how many more there are of its own kind
      expect([...card(page, 'Recent failures').querySelectorAll('[data-rest]')].map((one) => one.textContent)).toEqual(['And 1,199 more that ran well since, among the failed runs.'])
      await page.click(page.button('All seen'))
      expect(posted(page, '/today/seen')).toEqual([{ runs: [nth(RUNS, 1).run_id], back_to: BACK_TO }])
    })
  })
  it('says that it was a dry run, when it was', async () => {
    const [last, old] = dated() as [Failed, Failed]
    day.failures.failures = { ...day.failures.failures, runs: [{ ...last, dry_run: true }, old] }
    const page = await show()
    expect(rows(page, 'Recent failures').map((row) => row.includes('dry run'))).toEqual([true, false])
  })
  it('goes by “All seen” only for those that stood there, and never for one that came meanwhile', async () => {
    const page = await show()
    const late: Failed = { ...nth(dated(), 1), run_id: 'LATE' }
    day.failures.failures = { ...day.failures.failures, runs: [...dated(), late], total: 3, older: 2 } // the page has not asked since
    await page.click(page.button('All seen'))
    expect(posted(page, '/today/seen')).toEqual([{ runs: [nth(RUNS, 1).run_id], back_to: BACK_TO }])
    expect(page.text).toContain('Marked 1 failure as seen (day.seen).')
    expect(rows(page, 'Recent failures')).toHaveLength(2)
    expect(page.all('[data-row=LATE]')).toHaveLength(1)
  })
  it('goes one by one too, one of today as well, with an Undo that brings it back', async () => {
    const page = await show()
    const { run_id: id, operation, about } = nth(RUNS)
    expect(page.text).toContain('2 failures to look at')
    await page.click(page.button(`Seen: ${operation}${about ? ` ${about}` : ''}`))
    expect(posted(page, '/today/seen')).toEqual([{ runs: [id], back_to: BACK_TO }])
    expect(page.text).toContain('Marked 1 failure as seen (day.seen).')
    expect(page.text).toContain('1 failure to look at')
    expect(page.all(`[data-row=${id}]`)).toHaveLength(0)
    await page.press('Ctrl+Z')
    expect(page.all(`[data-row=${id}]`)).toHaveLength(1)
  })
  it('says that some from a time away are behind “Show more”, where nobody sees them yet', async () => {
    const [last, old] = [nth(dated()), nth(dated(), 1)]
    const news = Array.from({ length: 6 }, (_, at) => ({ ...last, run_id: `N${at}` }))
    day.failures.failures = { ...day.failures.failures, runs: [...news, old], total: 80, older: 1 }
    const page = await show()
    expect(said(page, 'Recent failures')).toContain('1 failure from before the last 3 days is further down.')
    expect(page.all('button').some((button) => button.textContent?.trim() === 'All seen')).toBe(false)
    await page.click(page.button('Show 1 more'))
    expect(said(page, 'Recent failures')).not.toContain('further down')
    await page.click(page.button('All seen'))
    expect(posted(page, '/today/seen')).toEqual([{ runs: [old.run_id], back_to: BACK_TO }])
  })
  it('marks none as seen that is behind “Show more”', async () => {
    const old = nth(dated(), 1)
    day.failures.failures = { ...day.failures.failures, runs: Array.from({ length: 9 }, (_, at) => ({ ...old, run_id: `R${at}` })), total: 9, older: 9 }
    const page = await show()
    await page.click(page.button('All seen'))
    expect(posted(page, '/today/seen')).toEqual([{ runs: [0, 1, 2, 3, 4, 5].map((at) => `R${at}`), back_to: BACK_TO }])
  })
  it('counts as looked at when the page opens or is used, and not while it is only open', async () => {
    const page = await show()
    const visits = () => posted(page, '/today/visit').map((body) => (body as { at: string }).at)
    expect(visits()).toEqual([WHOLE.failures.at])
    day.failures = { ...day.failures, at: '2026-12-22T15:01:00.000+00:00' }
    await later(60_000)
    expect(visits()).toHaveLength(1)
    nth(page.all('.day-card a')).focus()
    await settled()
    expect(visits()).toEqual([WHOLE.failures.at, '2026-12-22T15:01:00.000+00:00'])
    for (const link of page.all('.day-card a').slice(1, 4)) link.focus()
    await settled()
    expect(visits()).toHaveLength(2) // of one answer it is told once
  })
  it('can’t be said to be seen in an archived tenant', async () => {
    const page = await show({ '/api/start': { ...START, levels: [nth(START.levels), level('acme', 2, 'blue', { status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' })] } })
    expect(page.button('All seen').getAttribute('aria-disabled')).toBe('true')
  })
  it('is no visit while nobody sees the page, and one as its reader is back', async () => {
    let hidden = true
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
    const page = await show()
    expect(posted(page, '/today/visit')).toEqual([])
    hidden = false
    day.failures = { ...day.failures, at: '2026-12-22T15:01:00.000+00:00' }
    document.dispatchEvent(new Event('visibilitychange'))
    await later(60_000)
    expect(posted(page, '/today/visit')).toEqual([{ at: '2026-12-22T15:01:00.000+00:00' }])
  })
  it('is no visit when it could not be read', async () => {
    const page = await show({ [`${AT}/today/failures`]: gone })
    expect(posted(page, '/today/visit')).toEqual([])
  })
  it('is run again by the key of its row, and noted in the log by hand', async () => {
    const page = await show({ [`${AT}/runs/${nth(RUNS).run_id}/rerun`]: REAL.again.whole })
    nth(page.all('[data-rows=failures] a')).focus()
    await page.press('Alt+R')
    expect(page.of(`/runs/${nth(RUNS).run_id}/rerun`)).toHaveLength(1)
    await page.click(nth(page.all('.day-card button').filter((one) => one.textContent?.includes('Note in log'))))
    expect((page.all('.day-add input')[0] as HTMLInputElement).value).toBe('storage.show nowhere failed: ')
    expect(posted(page, '/today/line')).toEqual([])
  })
  it.each([
    ['is not known', { [`${AT}/today/log`]: gone }, 'Whether today has a log is not known now'],
    ['is not there', { [`${AT}/today/log`]: () => ({ ...day.log, log: { ...day.log.log, id: null } }) }, 'There is no log for today to write in yet'],
  ])('can’t be noted in a log that %s, and says which of the two it is', async (_, log, why) => {
    const page = await show(log)
    const note = nth([...card(page, 'Recent failures').querySelectorAll('button')].filter((one) => one.textContent?.includes('Note in log')))
    expect(note.textContent).toContain(why)
  })
})

describe('a task about something that runs', () => {
  const ABOUT = 'See the scopes'
  const rowOf = (page: ShownPage, name: string) => nth(page.all('[data-rows=due] .day-row').filter((one) => one.textContent?.includes(name)))
  /** The console, which starts the preset and says how it went. */
  function runs(ended: object): Answers {
    const run_id = 'RUN9'
    const now = { operation: 'storage.list', run_id, progress: null, can_cancel: false, warnings: [] }
    return {
      [`${AT}/presets/scopes/run`]: madeOf('whole'),
      [`POST ${AT}/presets/scopes/run`]: { started: 'C1', asks: [], problems: [] },
      [`${AT}/started/C1`]: { ...now, ended: true, status: 'success', report: {}, errors: [], ...ended },
    }
  }
  async function start(page: ShownPage): Promise<void> {
    rowOf(page, ABOUT).querySelector('a')?.focus()
    await page.press('Alt+R')
    await later(500)
    expect(posted(page, '/presets/scopes/run')).toEqual([]) // the form is open, and nothing runs yet
    await page.click(page.the('.form-box button', 'Run'))
    await later(1000)
  }
  it('says how that ran last', async () => {
    const page = await show()
    expect(rowOf(page, ABOUT).textContent).toContain('preset')
    expect(rowOf(page, ABOUT).textContent).toMatch(/succeeded today \d\d:\d\d/)
    expect(rowOf(page, 'ledger').textContent).toContain('it never ran here')
  })
  it('says so when that is not known, and never that it did not run', async () => {
    nth(nth(day.tasks.tasks.due).runs).known = false
    nth(day.tasks.tasks.due, 3).runs = null
    const page = await show()
    expect(rowOf(page, 'ledger').textContent).toContain('its last run is not known now')
    expect(rowOf(page, ABOUT).textContent).toContain('What it links to can’t be told now.')
  })
  it('opens the form to run it; once that went well it offers to mark the task done, and marks none by itself', async () => {
    const page = await show(runs({}))
    await start(page)
    expect(posted(page, '/presets/scopes/run')).toHaveLength(1)
    expect(page.text).toContain('The preset scopes ran well. Is “See the scopes” done?')
    expect(posted(page, '/tasks/status')).toEqual([])
    await later(60_000)
    await page.press('Alt+D')
    expect(posted(page, '/tasks/status')).toEqual([{ status: 'done', tasks: [nth(WHOLE.tasks.tasks.due, 3).id] }])
    expect(rows(page, TASKS)).toHaveLength(3)
  })
  it('asks for what came of the run once it ended', async () => {
    const page = await show(runs({}))
    const before = { ...Object.fromEntries((['running', 'tasks', 'pipelines', 'failures'] as const).map((part) => [part, page.of(`/today/${part}`).length])) }
    await start(page)
    for (const [part, asked] of Object.entries(before)) expect(page.of(`/today/${part}`).length, part).toBeGreaterThan(asked)
  })
  it('says so when the run can’t be followed', async () => {
    const page = await show({ ...runs({}), [`${AT}/started/C1`]: () => refused(404, 'CALL_NOT_FOUND', 'the console knows no such call', 'See the runs.') })
    await start(page)
    expect(page.text).toContain('the console knows no such call')
    expect(page.text).not.toContain('done?')
  })
  it.each([
    ['runs now', { last_status: 'running' }, 'It is running now'],
    ['is Personal’s', { name: 'personal:scopes' }, 'It is Personal’s: take a copy of it here to run it'],
  ])('can’t run one that %s, and says why', async (_, of, why) => {
    Object.assign(nth(nth(day.tasks.tasks.due, 3).runs), of)
    const page = await show(runs({}))
    const run = nth([...rowOf(page, ABOUT).querySelectorAll('button')].filter((one) => one.textContent?.includes('Run…')))
    expect(run.getAttribute('aria-disabled')).toBe('true')
    expect(run.textContent).toContain(why)
  })
  it('offers it on another page too', async () => {
    let over = false
    const answers = runs({})
    const ended = answers[`${AT}/started/C1`] as object
    const calls = () => ({ calls: over ? [] : [callOf('C1', { operation: 'storage.list' })] })
    const page = await show({ ...answers, '/api/calls': calls, [`${AT}/started/C1`]: () => (over ? ended : { operation: 'storage.list', run_id: 'RUN9', ended: false, progress: null, can_cancel: false, warnings: [] }) })
    await start(page)
    await page.click(page.the('nav a', 'Tasks'))
    expect(location.pathname).toBe('/l/acme/tasks')
    over = true
    await later(3000)
    expect(page.text).toContain('Is “See the scopes” done?')
    await page.press('Alt+D')
    expect(posted(page, '/tasks/status')).toHaveLength(1)
  })
  /** The page is left while it runs; `meanwhile` something happens, and then it ends. */
  async function leftBehind(more: Answers, meanwhile: () => void): Promise<ShownPage> {
    let over = false
    const answers = runs({})
    const ended = answers[`${AT}/started/C1`] as object
    const page = await show({
      ...answers, '/api/calls': () => ({ calls: over ? [] : [callOf('C1', { operation: 'storage.list' })] }), ...more,
      [`${AT}/started/C1`]: () => (over ? ended : { operation: 'storage.list', run_id: 'RUN9', ended: false, progress: null, can_cancel: false, warnings: [] }),
    })
    await start(page)
    await page.click(page.the('nav a', 'Tasks'))
    meanwhile()
    over = true
    await later(3000)
    return page
  }
  const ID = nth(WHOLE.tasks.tasks.due, 3).id
  const ITS = `${AT}/tasks/${ID}`
  it('ticks the line of the plan as that is by then, and has the page that shows ask again', async () => {
    const line = { ...nth(day.log.log.plan), says: [{ text: ABOUT, to: { id: ID, type: 'task', kind: null, name: ABOUT, status: 'active' } }], more: false, closes: ID, links: 1, alike: 0, ticked: false }
    day.log.log.plan = [{ ...line, line: 5, key: 'before' }]
    const page = await leftBehind({}, () => { day.log.log.plan = [{ ...line, line: 8, key: 'by then' }] })
    expect(page.text).toContain('Is “See the scopes” done?')
    const before = page.of(`${AT}/tasks`).length
    await page.press('Alt+D')
    expect(posted(page, '/today/tick')).toEqual([{ line: 8, day: '2026-12-22', key: 'by then', closes: ID }])
    expect(posted(page, '/tasks/status')).toEqual([])
    expect(page.of(`${AT}/tasks`).length).toBeGreaterThan(before)
  })
  it.each([
    ['done', { ...taskOf('waiting'), status: 'done' }], ['dropped', { ...taskOf('waiting'), status: 'dropped' }], ['archived', { ...taskOf('waiting'), status: 'open', archived: true }],
    ['gone', () => refused(404, 'ARTIFACT_NOT_FOUND', 'there is no such task', 'See them.')],
  ])('offers nothing for a task that is %s by then', async (_, answer) => {
    const page = await leftBehind({ [ITS]: answer }, () => undefined)
    expect(page.text).toContain('The preset scopes ran well.')
    expect(page.text).not.toContain('done?')
  })
  it('offers it when nobody can say what the task is at', async () => {
    expect((await leftBehind({ [ITS]: gone }, () => undefined)).text).toContain('Is “See the scopes” done?')
  })
  it('says that the task may be marked done when the answer got lost, and offers it again', async () => {
    const page = await show(runs({}))
    page.answers[`POST ${AT}/tasks/status`] = () => { throw new TypeError('Failed to fetch') }
    await start(page)
    await page.press('Alt+D')
    expect(page.text).toContain('“See the scopes” may be marked done or not: the connection broke before the console said what came of this')
    expect(page.button('Mark it done')).toBeTruthy()
  })
  it('offers it again when it was refused, with why', async () => {
    const page = await show(runs({}))
    const answer = page.answers[`POST ${AT}/tasks/status`]
    page.answers[`POST ${AT}/tasks/status`] = () => refused(409, 'CATALOG_BUSY', 'another program holds the tasks', 'Try again.')
    await start(page)
    await page.press('Alt+D')
    expect(page.text).toContain('“See the scopes” is not marked done: another program holds the tasks')
    if (answer) page.answers[`POST ${AT}/tasks/status`] = answer
    await later(60_000)
    await page.press('Alt+D')
    expect(posted(page, '/tasks/status')).toHaveLength(2)
    expect(rows(page, TASKS)).toHaveLength(3)
  })
  it.each([
    ['failed', { status: 'failed', errors: [{ code: 'NO_SUCH_THING', message: 'it is gone', hint: 'Look.' }] }, 'The preset scopes failed: it is gone'],
    ['was done in part', { status: 'partial' }, 'The preset scopes ended: partial.'],
  ])('offers nothing after one that %s', async (_, ended, words) => {
    const page = await show(runs(ended))
    await start(page)
    expect(page.text).toContain(words)
    expect(page.text).not.toContain('done?')
  })
  it('has the form of a pipeline from its latest revision', async () => {
    const page = await show({ [`${AT}/pipelines/pipeline/load`]: { ...REAL.pipelines.one.nightly, name: 'load' } })
    rowOf(page, 'ledger').querySelector('a')?.focus()
    await page.press('Alt+R')
    expect(page.the('.form-box', 'Run load').textContent).toContain('Rev ')
  })
})

describe('the pipelines whose inputs are newer', () => {
  const behind = { id: 'P1', name: 'nightly', rev: 3, last_run: 'R1', last_status: 'success', last_started: '2026-12-21T01:00:00+00:00', problem: null, newer: [{ table: 'sales.orders', at: '2026-12-22T13:00:00+00:00' }], after: ['load'] }
  it('can’t be run while they run', async () => {
    day.pipelines.pipelines = { behind: [{ ...behind, last_status: 'running' }], total: 4, not_known: 0 }
    const run = (await show()).button('Run…: pipeline nightly')
    expect(run.getAttribute('aria-disabled')).toBe('true')
    expect(run.textContent).toContain('It is running now')
  })
  it('are named with what is newer, which runs first, and a button', async () => {
    day.pipelines.pipelines = { behind: [behind, { ...behind, id: 'P2', name: 'torn', problem: 'its document can’t be read', after: [] }], total: 4, not_known: 0 }
    const page = await show({ [`${AT}/pipelines/pipeline/nightly`]: REAL.pipelines.one.nightly })
    const [first, torn] = rows(page, 'Pipelines to run again')
    expect(first).toMatch(/Newer: sales\.orders \(today \d\d:\d\d\)\. Run load first: it writes what this one reads\./)
    expect(torn).toContain('its document can’t be read')
    await page.click(page.button('Run…: pipeline nightly'))
    expect(page.the('.form-box', 'Run nightly')).toBeTruthy()
  })
})

describe('the last backup', () => {
  it('is only said when it is old, or can’t be told', async () => {
    const page = await show()
    expect(page.link('Back up…').getAttribute('href')).toBe('/l/acme/storage/backups')
    close()
    day.backup = copy(EMPTY.backup)
    day.backup.backup = { newest: '2026-12-21T15:00:00.000+00:00', old: false, problems: [] }
    expect((await show()).all('.day-side h2').map((one) => one.textContent)).toEqual(['Schedule', 'Inbox', 'This week’s review'])
    close()
    const failing = await show({ [`${AT}/today/backup`]: gone })
    expect(said(failing, 'Last backup')).toContain('its catalog can’t be read')
  })
})

describe('a task that is moved to tomorrow', () => {
  it('says so on its own button while that is on its way, and the others can be moved', async () => {
    let say: ((answer: unknown) => void) | undefined
    const [one, other] = [nth(day.tasks.tasks.due), nth(day.tasks.tasks.due, 1)]
    const page = await show({ [`POST ${AT}/tasks/${one.id}/update`]: () => new Promise((then) => { say = then }) })
    const buttons = [one, other].map(({ id }) => nth(page.all(`[data-row="${id}"] button`).filter((each) => each.textContent?.includes('Tomorrow'))))
    const taken = () => buttons.map((each) => each.getAttribute('aria-disabled'))
    await page.click(nth(buttons))
    expect(taken()).toEqual(['true', null])
    say?.(refused(409, 'X', 'It was not moved', 'Look.'))
    await later(1000)
    expect(taken()).toEqual([null, null])
  })
})

describe('Personal’s tasks in a tenant', () => {
  it('stand with the others, and are read-only', async () => {
    const one = nth(day.tasks.tasks.due)
    day.tasks.tasks = { due: [{ ...one, id: 'personal:T1', title: 'personal:Dentist', level: 'personal', read_only: true, runs: [] }], total: 1, late: 1, to_chase: 0 }
    const page = await show()
    expect(page.link('Dentist').textContent).toBe('Dentist')
    expect((boxOf(page, 'Mark done: Dentist') as HTMLInputElement).disabled).toBe(true)
    expect(page.button('Tomorrow').getAttribute('aria-disabled')).toBe('true')
  })
})

describe('in Global', () => {
  it('says counts of each level, what is not known, and no word of what is there', async () => {
    const page = await open('/global/today', {
      '/api/levels/acme/today/counts': { ...REAL.today.counts, failures: null },
      '/api/levels/borealis/today/counts': { due: 0, late: 0, running: 0, failures: 0, waiting: 0 },
      '/api/levels/personal/today/counts': gone(),
    })
    await vi.dynamicImportSettled()
    await settled()
    expect(page.all('.levels a').map((one) => one.textContent)).toEqual([
      'Personalcan’t say now: its page says why', 'acme4 tasks due · 1 late · 1 job running · 2 unsorted · not known: its failures', 'borealisnothing due, running, failed or unsorted',
    ])
  })
})

it('calls no level clear in Global of which nothing is known', async () => {
  const none = { due: null, late: null, running: null, failures: null, waiting: null }
  const page = await open('/global/today', {
    '/api/levels/acme/today/counts': none,
    '/api/levels/borealis/today/counts': { ...none, due: 0, late: 0 },
    '/api/levels/personal/today/counts': gone(),
  })
  await vi.dynamicImportSettled()
  await settled()
  expect(page.all('.levels a').map((one) => one.textContent).slice(1)).toEqual([
    'acmenot known: its tasks, its jobs, its failures, its Inbox', 'borealisnot known: its jobs, its failures, its Inbox',
  ])
})

it('is what the console opens on, and an address that was typed stays', async () => {
  const page = await open('/', served())
  await vi.dynamicImportSettled()
  await settled()
  expect(location.pathname).toBe('/l/acme/today')
  expect(page.all('h1')[0]?.textContent).toBe('Today')
})

describe('in Ctrl+K, which lists what a page can do by its own words alone', () => {
  const listed = () => pageActs().map(({ does }) => does)
  it('each says what it is of', async () => {
    const page = await show()
    nth(page.all('[data-rows=due] .day-row').filter((one) => one.textContent?.includes('See the scopes'))).querySelector('a')?.focus()
    expect(listed()).toEqual(['To the first row', 'Run…: preset scopes', 'Add a line to the log', 'Pin this page', 'To what is late or due today', 'Tomorrow: move See the scopes to tomorrow', 'Copy as update…'])
    nth(page.all('[data-rows=running] a')).focus()
    expect(listed()).toEqual(['To the first row', 'Add a line to the log', 'Pin this page', 'Cancel…: echo.register', 'To what is late or due today', 'Copy as update…'])
    nth(page.all('[data-rows=failures] a')).focus()
    expect(listed()).toEqual(['To the first row', 'Re-run: storage.show nowhere', 'Add a line to the log', 'Pin this page', 'To what is late or due today', 'Copy as update…'])
  })
  it('also of a day that has no log', async () => {
    day = copy(EMPTY)
    await show()
    expect(listed()).toEqual(['Start today’s log', 'Pin this page', 'Copy as update…'])
  })
})

describe('the weekly review that waits', () => {
  it('says how many entries of it are left, and leads there', async () => {
    const page = await show()
    expect(said(page, 'This week’s review')).toContain('Week 52 is not finished: 3 entries are left to plan or drop.')
    expect(card(page, 'This week’s review').querySelector('a')?.getAttribute('href')).toBe('/l/acme/review')
  })
  it('names the week that is over, and that nothing is left', async () => {
    day.review.review = { week: '2026-W51', over: true, left: 1 }
    const page = await show()
    expect(said(page, 'Last week’s review')).toContain('Week 51 is not finished: 1 entry is left to plan or drop.')
    expect(card(page, 'Last week’s review').querySelector('a')?.getAttribute('href')).toBe('/l/acme/review/2026-W51')
    close()
    day.review.review = { week: '2026-W51', over: true, left: 0 }
    const other = await show()
    expect(said(other, 'Last week’s review')).toContain('Week 51 is not finished: nothing is left to plan or drop.')
    expect(said(other, 'Last week’s review')).toContain('Finish it')
  })
  it('doesn’t say that nothing is left when not all could be read', async () => {
    day.review = { ...day.review, review: { week: '2026-W52', over: false, left: 0 }, not_whole: ['review'] }
    const page = await show()
    expect(said(page, 'This week’s review')).toContain('Not all of it could be read: there may be more.')
    expect(said(page, 'This week’s review')).toContain('Week 52 is not finished.')
    expect(said(page, 'This week’s review')).not.toMatch(/nothing is left|Finish it/)
  })
  it('has no card while none waits, nor in a level that takes no changes, and is never told as none when it can’t be read', async () => {
    const cards = (page: ShownPage) => page.all('section.day-card h2').map((one) => one.textContent).filter((title) => title?.includes('eview'))
    day = copy(EMPTY)
    expect(cards(await show())).toEqual([])
    close()
    day = copy(WHOLE)
    expect(cards(await show({ '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) } }))).toEqual([])
    close()
    const page = await show({ [`${AT}/today/review`]: gone() })
    expect(cards(page)).toEqual(['Weekly review'])
    expect(said(page, 'Weekly review')).toContain('its catalog can’t be read')
  })
})

describe('what is told to others', () => {
  const UPDATE = REAL.today.update
  const clipboard = (writeText: (text: string) => Promise<void>) => vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
  afterEach(() => vi.unstubAllGlobals())
  const told = (page: ShownPage) => page.the('.form-box', 'Copy as update')
  const ask = async (page: ShownPage) => {
    await page.press('Alt+B')
    await settled()
    return told(page)
  }
  /** Its reader has read it: a box takes no yes before. */
  const read = () => later(MOMENT)

  it('is the same text as a terminal prints, with nothing left out', async () => {
    const copied = vi.fn(() => Promise.resolve())
    clipboard(copied)
    const page = await show({ [`${AT}/today/update`]: UPDATE })
    const box = await ask(page)
    expect([...box.querySelectorAll('[role=group]')].map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim())).toEqual([
      'WaitingGrants on the slot', 'NextLoad the <b>ledger</b>Send the figuresSee the scopes',
    ])
    await read()
    await page.press('Enter')
    await settled()
    expect(copied.mock.calls).toEqual([[UPDATE.update.text]])
    expect(page.the('.notice', 'Copied').textContent).toContain('Copied 4 lines as an update.')
    expect(page.all('.form-box')).toEqual([])
  })
  it('lacks what was left out, and a head with nothing', async () => {
    const copied = vi.fn(() => Promise.resolve())
    clipboard(copied)
    const page = await show({ [`${AT}/today/update`]: UPDATE })
    await ask(page)
    for (const line of ['Grants on the slot', 'Send the figures']) page.the('.form-box label', line).click()
    await settled()
    page.the('.form-box button', 'Copy 2 lines').click()
    await settled()
    expect(copied.mock.calls).toEqual([['Next\n- Load the <b>ledger</b>\n- See the scopes']])
  })
  it('shows a mark in a title that turns what follows round, and copies the title as it is written', async () => {
    const copied = vi.fn(() => Promise.resolve())
    clipboard(copied)
    const next = UPDATE.update.next.slice(0, 1).map((one) => ({ ...one, title: 'Pay \u202eten' }))
    const page = await show({ [`${AT}/today/update`]: { ...UPDATE, update: { ...UPDATE.update, waiting: [], next } } })
    const box = await ask(page)
    expect(box.querySelector('label')?.textContent).toBe('Pay ⟨202E⟩ten')
    expect(box.textContent).not.toContain('\u202e')
    await read()
    page.the('.form-box button', 'Copy 1 line').click()
    await settled()
    expect(copied.mock.calls).toEqual([['Next\n- Pay \u202eten']])
  })
  it('is nothing to copy when every line is left out, or while it is asked for', async () => {
    const copied = vi.fn(() => Promise.resolve())
    clipboard(copied)
    let answer = (is: unknown): void => { throw new Error(String(is)) }
    const page = await show({ [`${AT}/today/update`]: () => new Promise((resolve) => { answer = resolve }) })
    await ask(page)
    expect(told(page).textContent).toContain('Asking for the tasks…')
    await read()
    await page.press('Enter')
    answer(UPDATE)
    await settled()
    for (const box of page.all('.form-box input')) box.click()
    await settled()
    await page.press('Enter')
    expect(page.the('.form-box button', 'Copy 0 lines').getAttribute('aria-disabled')).toBe('true')
    expect(copied).not.toHaveBeenCalled()
    await page.press('Escape')
    expect(page.all('.form-box')).toEqual([])
  })
  it('says when not all of it could be read, and why it can’t be at all', async () => {
    const issue = { category: 'conflict', code: 'TASK_UNREGISTERED', message: '1 task(s) are left out', hint: 'toft work doctor --repair', details: {} }
    const page = await show({ [`${AT}/today/update`]: { ...UPDATE, not_whole: ['update'], warnings: [issue] } })
    expect((await ask(page)).textContent).toContain('1 task(s) are left out')
    expect(told(page).textContent).toContain('Not all of it could be read: there may be more.')
    close()
    const nothing = { ...UPDATE.update, waiting: [], next: [] }
    const none = await show({ [`${AT}/today/update`]: { ...UPDATE, update: nothing, not_whole: ['update'], warnings: [issue] } })
    expect((await ask(none)).textContent).not.toContain('Nothing got done')
    close()
    const clear = await show({ [`${AT}/today/update`]: { ...UPDATE, update: nothing } })
    expect((await ask(clear)).textContent).toContain('Nothing got done since Mon 21 Dec')
    close()
    const other = await show({ [`${AT}/today/update`]: gone() })
    expect((await ask(other)).textContent).toContain('its catalog can’t be read')
  })
  it('stays when the browser refuses the clipboard', async () => {
    clipboard(() => Promise.reject(new Error('no')))
    const page = await show({ [`${AT}/today/update`]: UPDATE })
    await ask(page)
    await read()
    await page.press('Enter')
    await settled()
    expect(page.the('.notice', 'did not let the page copy the update').textContent).toContain('Allow the clipboard')
    expect(page.all('.form-box')).toHaveLength(1)
  })
})
