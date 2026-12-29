// The weekly review (screen 5), with the server's own answers of a week. What must never be: that it
// says all is planned or dropped while something is not, or that a day or a drop is of another task than
// the one on its row.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Finished } from '../src/screens/weekly/shapes'
import { FINISHED, REAL, type WeekTold, WEEKS } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage, START, undoneBy } from './page'
import { DraftServer } from './typing'

const AT = '/api/levels/acme'
const copy = <T>(one: T): T => structuredClone(one)
type Part = keyof WeekTold
const PARTS = Object.keys(WEEKS.whole) as Part[]
let week: WeekTold
beforeEach(() => { week = copy(WEEKS.whole) })
afterEach(close)

/** The rows of what is to decide: the tasks, and the captures below them. */
const OPEN = '[data-rows=open] .week-row'
const plain = (text: string | null | undefined) => (text ?? '').replace(/\s+/g, ' ').trim()
const said = (page: ShownPage, title: string) => plain(card(page, title).textContent)
const card = (page: ShownPage, title: string) => page.the('main section.card', title)
const rowOf = (page: ShownPage, title: string): HTMLElement => {
  const row = page.all(OPEN).find((one) => one.textContent?.includes(title))
  if (!row) throw new Error(`no row of ${title}`)
  return row
}
const has = (page: ShownPage, title: string) => page.all(OPEN).some((one) => one.textContent?.includes(title))
const inRowOf = (page: ShownPage, title: string, button: string): HTMLElement => {
  const found = [...rowOf(page, title).querySelectorAll('button')].find((one) => one.textContent?.startsWith(button))
  if (!found) throw new Error(`no ${button} for ${title}`)
  return found
}
const rows = (page: ShownPage, name: string) => page.all(`[data-rows=${name}] .week-row`).map((one) => plain(one.textContent))
const posted = (page: ShownPage, what: string) => page.of(what, 'POST').map(({ body }) => body)
const tiles = (page: ShownPage) => page.all('.week-tile').map((one) => [...one.querySelectorAll('span, b')].filter((part) => !part.closest('.combo')).map((part) => plain(part.textContent)).slice(0, 3))
const TASK = 'Ask for the grant'
const WHOLE = 'Load the <b>ledger</b>'
/** The task or the capture whose title has `part`, as the page was given it. */
const one = (part: string): { id: string; edit: number } => {
  const { tasks, captures } = WEEKS.whole.open.open
  const its = tasks.find(({ title }) => title.includes(part)) ?? captures.find(({ name }) => name.includes(part))
  if (!its) throw new Error(`no ${part}`)
  return { id: its.id, edit: 'edit' in its ? its.edit : 0 }
}
const inBox = (page: ShownPage, button: string) => page.the('.form-box button', button)
/** What the question that is open is called. */
const asked = (page: ShownPage) => plain(page.all('.form-box h2')[0]?.textContent)
/** A server of that week: what is decided on the page is so the next time it is asked. */
function served(more: Answers = {}): Answers {
  const without = (ids: string[]) => {
    const { open } = week.open
    const [tasks, captures] = [open.tasks.filter(({ id }) => !ids.includes(id)), open.captures.filter(({ id }) => !ids.includes(id))]
    week.open.open = { ...open, tasks, captures, to_decide: tasks.length + captures.length }
  }
  const back = (before: WeekTold) => undoneBy(() => { week = before; return {} })
  const tasksOf = (body: unknown) => (body as { tasks: string[] }).tasks
  const captured = (answer: object) => ({ body }: Asked) => {
    const before = copy(week)
    without((body as { captures: string[] }).captures)
    return { ...answer, ...back(before) }
  }
  return {
    ...Object.fromEntries(PARTS.map((part) => [`${AT}/review/this/${part}`, () => week[part]])),
    ...Object.fromEntries(PARTS.map((part) => [`${AT}/review/2026-W51/${part}`, () => WEEKS.last[part]])),
    [`POST ${AT}/tasks/due`]: ({ body }: Asked) => {
      const before = copy(week)
      const its = before.open.open.tasks.filter(({ id }) => tasksOf(body).includes(id))
      without(tasksOf(body))
      return { ...REAL.weekly.planned, changed: its.length, tasks: its.map(({ id, title, due }) => ({ id, title, was: due, due: '2026-12-28', changes: true, why: null, repeats: null })), ...back(before) }
    },
    [`POST ${AT}/tasks/status`]: ({ body }: Asked) => {
      const before = copy(week)
      without(tasksOf(body))
      return { ...REAL.weekly.dropped, ...back(before) }
    },
    [`POST ${AT}/inbox/sort`]: captured(REAL.weekly.filed),
    [`POST ${AT}/inbox/delete`]: captured(REAL.inbox.deleted),
    [`POST ${AT}/review/2026-W52/finish`]: () => {
      const before = copy(week)
      if (week.open.open.to_decide) return refused(409, REAL.weekly.refused.error.code, REAL.weekly.refused.error.message, REAL.weekly.refused.error.hint ?? '')
      finishes(FINISHED.there)
      return { ...REAL.weekly.finish, ...back(before) }
    },
    ...more,
  }
}
const show = async (more?: Answers, at = '/l/acme/review', drafts?: DraftServer): Promise<ShownPage> => {
  const page = await open(at, served(more), {}, drafts)
  await vi.dynamicImportSettled()
  await settled()
  return page
}
/** Every part says that the week is finished so. */
function finishes(finished: Finished): void {
  for (const part of PARTS) week[part].finished = finished
}
const gone = () => refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')
const ENOUGH = 500 // ms: a change rests until the next can be made

describe('what a week holds', () => {
  it('shows with every part of it, and changes nothing', async () => {
    const page = await show()
    expect(page.all('h1')[0]?.textContent).toBe('Weekly review · week 52')
    expect(page.all('main .page .muted')[0]?.textContent).toBe('Mon 21 Dec to Sun 27 Dec, so far · Personal’s are reviewed in Personal')
    expect(tiles(page)).toEqual([['Done', '2', 'and 1 dropped'], ['Still open', '5', 'to plan or drop'], ['Written', '4', 'and 1 daily log'], ['Failed', '2', '1 not run well since']])
    expect(rows(page, 'done')).toHaveLength(2)
    expect(rows(page, 'open')).toHaveLength(5)
    expect(said(page, 'What was written')).toContain('Runbook <b>slots</b>')
    expect(said(page, 'What was written')).toContain('1 daily log: Tue 22')
    expect(said(page, 'What failed')).toContain('Ran well since')
    expect(page.asked.filter(({ method }) => method === 'POST')).toEqual([])
    expect(document.title).toBe('Weekly review, week 52 · acme · toft')
  })
  it('opens each thing where it is shown', async () => {
    const page = await show()
    const links = (name: string) => page.all(`[data-rows=${name}] .week-row a`).map((one) => one.getAttribute('href'))
    expect(links('done')).toEqual(week.done.done.tasks.map(({ id }) => `/l/acme/tasks/${id}`))
    expect(links('written')).toEqual(week.written.written.documents.map(({ id }) => `/l/acme/documents/${id}`))
    expect(links('failed')).toContain(`/l/acme/runs/${week.failed.failed.runs[0]?.run_id ?? ''}`)
    expect(page.the('main a', 'Tue 22').getAttribute('href')).toBe('/l/acme/daily/2026-12-22')
  })
  it('draws what a person wrote as text', async () => {
    const page = await show()
    expect(page.all('main .week-parts b, main i')).toEqual([])
    expect(said(page, 'Still open')).toContain('waiting for the <i>DBA</i> team')
  })
  it('says that nothing was, and only when that was the answer', async () => {
    week = copy(WEEKS.empty)
    const page = await show()
    expect(tiles(page)).toEqual([['Done', '0', 'tasks'], ['Still open', '0', 'all decided'], ['Written', '0', 'documents'], ['Failed', '0', 'runs']])
    expect(said(page, 'What got done')).toContain('No task was marked done in this week.')
    expect(said(page, 'Still open')).toContain('Nothing is left to plan or to drop.')
    expect(said(page, 'What was written')).toContain('No document was made or changed in this week.')
    expect(said(page, 'What failed')).toContain('Nothing failed in this week.')
  })
  it('says how many calls were refused as they were typed', async () => {
    week = copy(WEEKS.empty)
    week.failed.failed.refused = 2
    const page = await show()
    expect(said(page, 'What failed')).toContain('Nothing failed in this week.2 calls were refused as they were typed: among the failed runs.')
    expect(page.the('a', 'failed runs').getAttribute('href')).toBe('/l/acme/runs?status=failed')
  })
  it('says that runs of it were deleted, and never that nothing failed then', async () => {
    const deleted = 'The runs from before 2026-12-23 14:03:00 were deleted on 2026-12-28 15:20:00 (toft runs gc).'
    week = copy(WEEKS.empty)
    week.failed.failed.deleted = deleted
    let page = await show()
    expect(tiles(page).at(-1)).toEqual(['Failed', '–', 'not all known'])
    expect(said(page, 'What failed')).toContain(deleted)
    expect(said(page, 'What failed')).not.toContain('Nothing failed')
    close()
    week = copy(WEEKS.whole)
    week.failed.failed.deleted = deleted
    page = await show()
    expect(rows(page, 'failed').length).toBeGreaterThan(0)
    expect(said(page, 'What failed')).toContain(deleted)
  })
  it('goes to a list from its number, or to its card when it has no rows', async () => {
    week.written = copy(WEEKS.empty.written)
    const page = await show()
    await page.click(page.the('.week-tile', 'Failed'))
    expect(document.activeElement?.closest('[data-rows]')?.getAttribute('data-rows')).toBe('failed')
    await page.click(page.the('.week-tile', 'Written'))
    expect(document.activeElement).toBe(card(page, 'What was written'))
  })
  it('says how many more there are than it names', async () => {
    week.done.done.total = 1_700
    week.open.open.planned.total = 40
    const page = await show()
    expect(said(page, 'What got done')).toContain('And 1,698 more in Tasks.')
    expect(said(page, 'Planned until Sun 3 Jan')).toContain('And 37 more after that.')
  })
})

describe('what is planned', () => {
  it('is there with its own day, or with that of a time block', async () => {
    const page = await show()
    const planned = page.all('[data-rows=planned] .week-row').map((one) => [...one.children].map((part) => (part.textContent ?? '').trim()))
    expect(planned).toEqual([['Write it up', 'time block tomorrow'], ['Cut over', 'Mon 28 Dec'], ['Send the figures', 'Tue 29 Dec']])
    expect(rows(page, 'open').join()).not.toContain('Write it up')
  })
  it('may be more, when the schedule can’t say: nothing is called planned that may not be', async () => {
    week.open.open.planned.tasks = week.open.open.planned.tasks.filter((one) => !one.time_block)
    Object.assign(week.open, { warnings: [{ code: 'CATALOG_BROKEN', message: 'whether a time block plans more of the open tasks is not known: it is damaged', hint: 'Restore it.' }] })
    const page = await show()
    expect(said(page, 'Still open')).toContain('whether a time block plans more of the open tasks is not known')
    expect(tiles(page)[1]).toEqual(['Still open', '5', 'to plan or drop'])
  })
})

describe('a part that has no answer', () => {
  it('is never said to be decided', async () => {
    const page = await show({ [`${AT}/review/this/open`]: () => new Promise(() => undefined) })
    expect(tiles(page)[1]).toEqual(['Still open', '–', 'asking…'])
    expect(said(page, 'Still open')).toContain('Asking for the tasks still open…')
    expect(page.text).not.toMatch(/all decided|Nothing is left/)
    expect(rows(page, 'done')).toHaveLength(2) // it holds up no other
  })
  it('says why it can’t be read, once for one reason', async () => {
    const page = await show({ [`${AT}/review/this/open`]: gone, [`${AT}/review/this/written`]: gone })
    expect(card(page, 'Still open').querySelectorAll('.error')).toHaveLength(1)
    expect(said(page, 'What was written')).toContain('Not known, for the same reason as the tasks still open.')
    expect(tiles(page)[1]).toEqual(['Still open', '–', 'not known'])
    expect(page.text).not.toMatch(/all decided|Nothing is left/)
  })
  it('is not said to be decided by what it said on an earlier visit', async () => {
    week = copy(WEEKS.empty)
    const page = await show()
    expect(tiles(page)[1]).toEqual(['Still open', '0', 'all decided'])
    await page.click(page.the('nav a', 'Inbox'))
    await settled()
    page.answers[`${AT}/review/this/open`] = () => new Promise(() => undefined)
    window.history.back()
    await later(2000)
    expect(said(page, 'Still open')).toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    expect(tiles(page)[1]).toEqual(['Still open', '–', 'asking…'])
    expect(page.text).not.toMatch(/all decided|Nothing is left/)
  })
  it('is no empty one when not all of it could be read', async () => {
    week = copy(WEEKS.empty)
    for (const part of PARTS) Object.assign(week[part], { not_whole: [part], warnings: [{ code: 'LEFT_OUT', message: `2 of ${part} are left out`, hint: null }] })
    const page = await show()
    expect(tiles(page).map(([, many, under]) => [many, under])).toEqual(Array(4).fill(['–', 'not all known']))
    for (const title of ['Still open', 'What got done', 'What was written', 'What failed']) expect(said(page, title)).toContain('there may be more')
    expect(page.text).not.toMatch(/all decided|Nothing is left|No task was|No document|Nothing failed|Nothing has a day/)
    expect(said(page, 'Notes for next week')).toContain('Not all of what is still open could be read')
  })
  it('does not say that all ran well since when some of what failed is not known', async () => {
    const { failed } = week.failed
    Object.assign(failed, { still: 0 })
    const page = await show()
    expect(tiles(page)[3]).toEqual(['Failed', String(failed.total), 'all ran well since'])
    Object.assign(week.failed, { not_whole: ['failed'] })
    await later(60_000)
    expect(tiles(page)[3]).toEqual(['Failed', String(failed.total), 'runs'])
  })
  it('counts one as one', async () => {
    Object.assign(week.done.done, { total: 1, dropped: 0 })
    Object.assign(week.written.written, { total: 1, logs: [] })
    Object.assign(week.failed, { not_whole: ['failed'] })
    Object.assign(week.failed.failed, { total: 1, still: 0 })
    const page = await show()
    expect(tiles(page).filter(([, many]) => many === '1')).toEqual([['Done', '1', 'task'], ['Written', '1', 'document'], ['Failed', '1', 'run']])
  })
  it('of which something is left out still says what it has', async () => {
    Object.assign(week.open, { not_whole: ['open'] })
    const page = await show()
    expect(tiles(page)[1]?.[2]).toBe('to plan or drop')
    expect(said(page, 'Notes for next week')).toContain('left to plan or drop')
  })
  it('says once what every part says besides', async () => {
    const same = { code: 'CATALOG_BUSY', message: 'whether the week is finished is not known: it is busy', hint: null }
    for (const part of PARTS) Object.assign(week[part], { finished: undefined, before: undefined, warnings: [same] })
    const page = await show()
    expect(page.text?.split('whether the week is finished is not known')).toHaveLength(2)
    expect(page.all('textarea')).toHaveLength(1) // the server knows it as it finishes
  })
  it('keeps what it said before, and says of when', async () => {
    week = copy(WEEKS.empty)
    const page = await show()
    page.answers[`${AT}/review/this/open`] = gone
    await later(60_000)
    expect(said(page, 'Still open')).toMatch(/As it was (today|yesterday) \d\d:\d\d\./)
    expect(tiles(page)[1]).toEqual(['Still open', '–', 'not known'])
    expect(said(page, 'Still open')).not.toContain('Nothing is left')
  })
})

describe('what is still open', () => {
  it('is planned for the day that is picked, as it stood on its row', async () => {
    const page = await show()
    const { id, edit } = one(TASK)
    await page.click(inRowOf(page, TASK, 'Plan…'))
    expect(asked(page)).toBe(`Give “${TASK}” a day`)
    await page.click(inBox(page, 'Next Monday'))
    expect(posted(page, 'due')).toEqual([{ due: 'next week', tasks: [id], seen: { [id]: edit } }])
    expect(has(page, TASK)).toBe(false)
    expect(tiles(page)[1]).toEqual(['Still open', '4', 'to plan or drop'])
    await page.click(page.button('Undo'))
    expect(has(page, TASK)).toBe(true)
  })
  it('is given the day that its own box asks for, whichever row stands first or has the focus by then', async () => {
    const page = await show()
    const { id, edit } = one('owner')
    await page.click(inRowOf(page, 'owner', 'Plan…'))
    expect(asked(page)).toBe('Give “The slot’s owner” a day')
    week.open.open.tasks = [...week.open.open.tasks].reverse()
    await later(60_000)
    rowOf(page, TASK).querySelector('a')?.focus()
    await page.click(inBox(page, 'Tomorrow'))
    expect(posted(page, 'due')).toEqual([{ due: 'tomorrow', tasks: [id], seen: { [id]: edit } }])
    expect(has(page, 'owner')).toBe(false)
    expect(has(page, TASK)).toBe(true)
  })
  it('is not decided again while a change of it is made, and one of another row waits for that', async () => {
    const answers: ((done: object) => void)[] = []
    const page = await show({ [`POST ${AT}/tasks/status`]: () => new Promise((resolve) => { answers.push(resolve) }) })
    await page.click(inRowOf(page, TASK, 'Drop'))
    for (const button of ['Plan…', 'Drop']) {
      expect(inRowOf(page, TASK, button).getAttribute('aria-disabled')).toBe('true')
      await page.click(inRowOf(page, TASK, button))
    }
    expect(page.all('.form-box')).toEqual([])
    expect(inRowOf(page, 'owner', 'Drop').getAttribute('aria-disabled')).toBeNull()
    await page.click(inRowOf(page, 'owner', 'Drop'))
    expect(posted(page, 'status')).toHaveLength(1)
    answers[0]?.({ ...REAL.weekly.dropped, ...undoneBy() })
    await settled()
    expect(posted(page, 'status').map((body) => (body as { tasks: string[] }).tasks[0])).toEqual([one(TASK).id, one('owner').id])
    answers[1]?.({ ...REAL.weekly.dropped, ...undoneBy() })
    await later(ENOUGH)
    expect(posted(page, 'status')).toHaveLength(2)
    expect(inRowOf(page, 'owner', 'Drop').getAttribute('aria-disabled')).toBeNull()
  })
  it('is dropped with its subtasks that are still to do, in one change', async () => {
    const page = await show()
    const { id, edit } = one(WHOLE)
    const [step] = week.open.open.tasks.find((one) => one.id === id)?.steps ?? []
    if (!step) throw new Error('it has no subtask')
    expect(plain(rowOf(page, WHOLE).textContent)).toContain('with 1 open subtask')
    await page.click(inRowOf(page, WHOLE, 'Drop'))
    expect(posted(page, 'status')).toEqual([{ status: 'dropped', tasks: [id, step.id], seen: { [id]: edit, [step.id]: step.edit } }])
    expect(has(page, WHOLE)).toBe(false)
    await page.click(page.button('Undo'))
    expect(has(page, WHOLE)).toBe(true)
  })
  it('is decided by the keys of its row, which has the focus', async () => {
    const page = await show()
    rowOf(page, 'owner').querySelector('a')?.focus()
    await page.press('Alt+G')
    expect(asked(page)).toBe('Give “The slot’s owner” a day')
    await page.press('Escape')
    await page.press('Delete') // a task is not deleted
    expect(posted(page, 'status')).toEqual([])
    await page.press('Alt+L')
    await page.press('Alt+L') // the second of two quick ones is for no other row
    await later(300)
    await page.press('Alt+L')
    expect(posted(page, 'status')).toEqual([expect.objectContaining({ tasks: [one('owner').id] })])
    expect(has(page, TASK)).toBe(true)
  })
  /** The buttons for several at once. */
  const several = (page: ShownPage) => page.all('[aria-label="Several at once"] button').map((one) => plain(one.textContent))
  const tickOf = (page: ShownPage, title: string) => page.the('input[type=checkbox]', title)
  /** Enter where the focus is: a browser presses the button that has it. */
  const enter = async (page: ShownPage) => {
    const at = document.activeElement
    await page.press('Enter')
    if (at instanceof HTMLButtonElement) await page.click(at)
  }
  /** The focus is there, and on nothing that a press does something with. */
  const isAtTheList = () => {
    expect(document.activeElement?.closest('section')?.getAttribute('aria-label')).toBe('Still open')
    expect(document.activeElement?.matches('a, button, input')).toBe(false)
  }
  const givenTo = (page: ShownPage) => posted(page, 'due').map((said) => new Set((said as { tasks: string[] }).tasks))
  it('is given a day at once where it is ticked', async () => {
    const page = await show()
    expect(several(page)).toEqual(['Give all 3 a day…Enter'])
    await page.click(tickOf(page, TASK))
    await page.click(tickOf(page, 'owner'))
    expect(said(page, 'Still open')).toContain('The 2 ticked to')
    await page.fill('The 2 ticked to: another day', '24 Dec')
    await page.press('Enter')
    expect(givenTo(page)).toEqual([new Set([one(TASK).id, one('owner').id])])
    expect(posted(page, 'due')[0]).toMatchObject({ due: '24 Dec' })
  })
  it('is given a day, all of it, by a press of its own, which says how many', async () => {
    const page = await show()
    const its = week.open.open.tasks.map(({ id, edit }) => [id, edit])
    await page.click(page.button('Give all 3 a day…'))
    expect(posted(page, 'due')).toEqual([])
    expect(asked(page)).toBe('Give all 3 tasks a day')
    await page.click(inBox(page, 'Tomorrow'))
    expect(posted(page, 'due')).toEqual([{ due: 'tomorrow', tasks: its.map(([id]) => id), seen: Object.fromEntries(its) }])
    expect(said(page, 'Still open')).not.toContain('Several at once')
  })
  it('counts among all of it what the list does not show', async () => {
    const [first] = week.open.open.tasks
    if (!first) throw new Error('nothing is open')
    week.open.open.tasks = Array.from({ length: 14 }, (_, at) => ({ ...first, id: `T${at}`, title: `Task ${at}` }))
    const page = await show()
    expect(rows(page, 'open').length).toBeLessThan(14)
    await page.click(page.button('Give all 14 a day…'))
    expect(asked(page)).toBe('Give all 14 tasks a day')
    expect(plain(page.all('.form-box')[0]?.textContent ?? '')).toContain('also those that the list does not show')
    await page.click(inBox(page, 'Tomorrow'))
    expect(givenTo(page)[0]?.size).toBe(14)
  })
  it('never goes from what was ticked to all of it: by the same press again', async () => {
    const page = await show()
    await page.click(tickOf(page, TASK))
    page.the('[aria-label="Several at once"] button', 'Tomorrow').focus()
    await enter(page)
    expect(givenTo(page)).toEqual([new Set([one(TASK).id])])
    isAtTheList()
    for (let n = 0; n < 3; n += 1) {
      await later(ENOUGH)
      await enter(page)
    }
    expect(givenTo(page)).toHaveLength(1)
    expect(page.all('.form-box')).toEqual([])
  })
  it('never goes from what was ticked to all of it: as another window took the ticked one', async () => {
    const page = await show()
    await page.click(tickOf(page, TASK))
    page.the('[aria-label="Several at once"] button', 'Tomorrow').focus()
    week.open.open.tasks = week.open.open.tasks.filter(({ title }) => title !== TASK)
    await later(60_000)
    expect(has(page, TASK)).toBe(false)
    isAtTheList()
    await enter(page)
    expect(posted(page, 'due')).toEqual([])
  })
  it('takes a press for none right after the ticks went', async () => {
    const page = await show()
    await page.click(tickOf(page, TASK))
    await page.click(tickOf(page, TASK))
    await page.click(page.button('Give all 3 a day…')) // it stands where the buttons of the ticked one were
    expect(page.all('.form-box')).toEqual([])
    await later(ENOUGH)
    await page.click(page.button('Give all 3 a day…'))
    expect(asked(page)).toBe('Give all 3 tasks a day')
  })
  it('is dropped at once only where it was ticked', async () => {
    const page = await show()
    expect(several(page).some((name) => name.startsWith('Drop'))).toBe(false)
    await page.click(page.the('input[type=checkbox]', TASK))
    await page.click(page.the('[aria-label="Several at once"] button', 'Drop it'))
    expect((posted(page, 'status')[0] as { tasks: string[] }).tasks).toEqual([one(TASK).id])
  })
  it('is dropped at once with the subtasks of each', async () => {
    const page = await show()
    const steps = week.open.open.tasks.find(({ id }) => id === one(WHOLE).id)?.steps.map(({ id }) => id) ?? []
    expect(steps).toHaveLength(1)
    for (const title of [TASK, WHOLE]) await page.click(tickOf(page, title))
    await page.click(page.the('[aria-label="Several at once"] button', 'Drop them'))
    expect(new Set((posted(page, 'status')[0] as { tasks: string[] }).tasks)).toEqual(new Set([one(TASK).id, one(WHOLE).id, ...steps]))
  })
  it('is given a day 500 at a time, which is said', async () => {
    const [first] = week.open.open.tasks
    if (!first) throw new Error('nothing is open')
    week.open.open.tasks = Array.from({ length: 503 }, (_, at) => ({ ...first, id: `T${at}`, title: `Task ${at}` }))
    const page = await show()
    await page.click(page.button('Give the first 500 a day…'))
    expect(asked(page)).toBe('Give the first 500 tasks a day')
    await page.click(inBox(page, 'Tomorrow'))
    expect(givenTo(page).map(({ size }) => size)).toEqual([500])
    await later(ENOUGH)
    await page.click(page.button('Undo'))
    await later(ENOUGH)
    await page.click(page.button('Show 493 more'))
    for (const tick of page.all('[data-rows=open] input[type=checkbox]')) tick.click()
    await settled()
    expect(said(page, 'Still open')).toContain('The first 500 ticked to')
    await page.click(page.the('[aria-label="Several at once"] button', 'Drop them'))
    expect(posted(page, 'status')).toEqual([]) // at most 500, and which would that be
    await page.click(page.the('[aria-label="Several at once"] button', 'Tomorrow'))
    expect(givenTo(page).map(({ size }) => size)).toEqual([500, 500])
  })
  it('is left as it is where it changed meanwhile, and that is said', async () => {
    const page = await show({ [`POST ${AT}/tasks/status`]: { ...REAL.weekly.dropped, changed: 0, left: 1, tasks: [], undo: undefined, runs_made: undefined, warnings: [{ code: 'CHANGED_SINCE', message: `${TASK} changed since it was shown`, hint: 'Look again.' }] } })
    await page.click(inRowOf(page, TASK, 'Drop'))
    expect(has(page, TASK)).toBe(true)
    expect(page.text).toContain('changed since it was shown')
    expect(tiles(page)[1]).toEqual(['Still open', '5', 'to plan or drop'])
  })
  it('has the reason of a day that was refused beside its field', async () => {
    const page = await show({ [`POST ${AT}/tasks/due`]: refused(400, 'INVALID_PARAMS', 'no day is called “soon”', 'Type 24 Dec, or fri.') })
    await page.click(inRowOf(page, TASK, 'Plan…'))
    await page.fill('The day it is due: another day', 'soon')
    await page.press('Enter')
    expect(page.all('.form-box')[0]?.textContent).toContain('no day is called “soon”')
    expect(has(page, TASK)).toBe(true)
  })
  it('takes no change in a level that is archived, and says so', async () => {
    const page = await show({ '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' } : one)) } })
    expect(inRowOf(page, TASK, 'Drop').getAttribute('aria-disabled')).toBe('true')
    expect(page.all('[aria-label="Several at once"]')).toEqual([])
    await page.click(inRowOf(page, TASK, 'Drop'))
    expect(page.asked.filter(({ method }) => method === 'POST')).toEqual([])
  })
})
describe('what was captured and is not sorted', () => {
  it('becomes a task of a day, or goes', async () => {
    const page = await show()
    const thought = one('raw').id
    await page.click(inRowOf(page, 'raw', 'Plan…'))
    expect(asked(page)).toBe('Make “Why is <b>raw</b> so large” a task for a day')
    await page.click(inBox(page, 'Tomorrow'))
    expect(posted(page, 'sort')).toEqual([{ captures: [thought], as_: 'task', due: 'tomorrow' }])
    await later(ENOUGH)
    rowOf(page, 'example.com/scn').querySelector('a')?.focus()
    await page.press('Tab') // on purpose, as a real click is
    await page.press('Delete')
    expect(posted(page, 'delete')).toEqual([{ captures: [one('scn').id] }])
    expect(tiles(page)[1]).toEqual(['Still open', '3', 'to plan or drop'])
  })
  it('stays a file when it is one', async () => {
    week.open.open.captures = week.open.open.captures.map((one) => ({ ...one, type: 'library_file', kind: 'file' }))
    const page = await show()
    expect(inRowOf(page, 'raw', 'Plan…').getAttribute('aria-disabled')).toBe('true')
    expect(inRowOf(page, 'raw', 'Delete').getAttribute('aria-disabled')).not.toBe('true')
  })
})

describe('which week', () => {
  it('is another by its buttons, and no coming one', async () => {
    const page = await show()
    expect(['Next', 'This week'].map((name) => page.the('main .page > .row button', name).getAttribute('aria-disabled'))).toEqual(['true', 'true'])
    await page.press('Alt+P')
    await vi.dynamicImportSettled()
    await settled()
    expect(location.pathname).toBe('/l/acme/review/2026-W51')
    expect(page.all('h1')[0]?.textContent).toBe('Weekly review · week 51')
    expect(page.all('main .page .muted')[0]?.textContent).toContain('Mon 14 Dec to Sun 20 Dec · ')
    await page.press('Alt+F')
    await settled()
    expect(location.pathname).toBe('/l/acme/review')
    await page.press('Alt+P')
    await settled()
    await page.click(page.button('This week'))
    expect(location.pathname).toBe('/l/acme/review')
  })
  it('is called by the year its Thursday is in', async () => {
    const first = { week: '2027-W01', first: '2027-01-04', last: '2027-01-10', over: true, day: '2027-01-12' }
    const page = await show(Object.fromEntries(PARTS.map((part) => [`${AT}/review/2027-W01/${part}`, () => ({ ...WEEKS.last[part], ...first })])), '/l/acme/review/2027-W01')
    await page.press('Alt+P')
    expect(location.pathname).toBe('/l/acme/review/2026-W53')
  })
  it('is called by that year, too, when it began in the one before', async () => {
    const second = { week: '2026-W02', first: '2026-01-05', last: '2026-01-11', over: true, day: '2026-01-13' }
    const page = await show(Object.fromEntries(PARTS.map((part) => [`${AT}/review/2026-W02/${part}`, () => ({ ...WEEKS.last[part], ...second })])), '/l/acme/review/2026-W02')
    await page.press('Alt+P')
    expect(location.pathname).toBe('/l/acme/review/2026-W01') // from Monday 29 December 2025
  })
  it('is left by no button while it is not known which one shows', async () => {
    const page = await show(Object.fromEntries(PARTS.map((part) => [`${AT}/review/this/${part}`, () => new Promise(() => undefined)])))
    for (const name of ['Previous', 'Next']) {
      const button = page.the('main .page > .row button', name)
      expect(button.getAttribute('aria-disabled')).toBe('true')
      await page.click(button)
    }
    expect(location.pathname).toBe('/l/acme/review')
  })
  it('that is not one is refused with what to do', async () => {
    const coming = Object.fromEntries(PARTS.map((part) => [`${AT}/review/2027-W20/${part}`, refused(400, 'WEEK_NOT_BEGUN', REAL.weekly.coming.error.message, REAL.weekly.coming.error.hint ?? '')]))
    const page = await show(coming, '/l/acme/review/2027-W20')
    expect(page.text).toContain('week 2027-W20 has not begun')
    expect(page.text).not.toMatch(/all decided|Nothing is left|asking…/)
  })
  it('is the new one once it began, in every part', async () => {
    const page = await show()
    const next = { week: '2026-W53', first: '2026-12-28', last: '2027-01-03', over: false, day: '2026-12-28', at: '2026-12-28T00:01:00.000+00:00' }
    for (const part of PARTS) week[part] = { ...copy(WEEKS.empty[part]), ...next } as never
    await later(60_000)
    expect(page.all('h1')[0]?.textContent).toBe('Weekly review · week 53')
    expect(tiles(page).map(([, count]) => count)).toEqual(['0', '0', '0', '0'])
  })
  it('is the new one in every part as soon as one says so', async () => {
    const page = await show()
    const next = { week: '2026-W53', first: '2026-12-28', last: '2027-01-03', over: false, day: '2026-12-28', at: '2026-12-28T00:01:00.000+00:00' }
    page.answers[`POST ${AT}/tasks/status`] = () => {
      for (const part of PARTS) week[part] = { ...copy(WEEKS.empty[part]), ...next } as never
      return { ...REAL.weekly.dropped, ...undoneBy() }
    }
    await page.click(inRowOf(page, TASK, 'Drop')) // which asks again for what is open and done alone
    await settled()
    expect(tiles(page).map(([, count]) => count)).toEqual(['0', '0', '0', '0'])
  })
})

describe('its finish', () => {
  const NOTES = 'day.week_finish:2026-W52'
  const box = (page: ShownPage) => page.the('textarea', 'Notes for next week') as HTMLTextAreaElement
  const finish = (page: ShownPage) => page.button('Finish the review')
  const sent = (page: ShownPage) => page.of('/finish', 'POST')
  /** A week with nothing left to decide. */
  const decided = () => { week.open = { ...week.open, open: { ...week.open.open, tasks: [], captures: [], to_decide: 0 } } }

  it('waits while anything is left, and says how much', async () => {
    const page = await show()
    expect(finish(page).getAttribute('aria-disabled')).toBe('true')
    expect(said(page, 'Notes for next week')).toContain('5 entries are left to plan or drop.')
    await page.click(finish(page))
    await page.press('Alt+K')
    expect(sent(page)).toEqual([])
  })
  it('waits while nobody knows whether anything is left', async () => {
    decided()
    const page = await show({ [`${AT}/review/this/open`]: () => new Promise(() => undefined) })
    expect(said(page, 'Notes for next week')).toContain('What is still open is being asked for.')
    await page.click(finish(page))
    expect(sent(page)).toEqual([])
  })
  it('has its notes in it, and is said with its document', async () => {
    decided()
    const page = await show()
    await page.fill('Notes for next week', 'Ask <b>Bo</b>')
    await later(2000)
    expect(page.drafts.texts(NOTES)).toEqual({ notes: 'Ask <b>Bo</b>' })
    expect(said(page, 'Notes for next week')).toContain('Kept as its draft')
    await page.press('Alt+K')
    await later(ENOUGH)
    expect(sent(page).map(({ path, body }) => [path, (body as { notes: string }).notes])).toEqual([[`${AT}/review/2026-W52/finish`, 'Ask <b>Bo</b>']])
    expect(page.drafts.texts(NOTES)).toBeNull()
    expect(page.text).toContain('Finished week 52: its review is “Weekly review 2026-W52” (day.week_finish).')
    const its = card(page, 'Week 52 is finished')
    expect(its.querySelector('a')?.getAttribute('href')).toBe(`/l/acme/documents/${REAL.weekly.finish.id}`)
    expect(its.querySelector('.draft-line')).toBeNull()
    expect(document.activeElement).toBe(its) // the button is gone
  })
  it('shows no list of what is open then, and no way to finish it twice', async () => {
    finishes(FINISHED.there)
    const page = await show()
    expect(page.all('[data-rows=open], [data-rows=planned], textarea')).toEqual([])
    expect(tiles(page)[1]?.slice(0, 2)).toEqual(['Review', 'Finished'])
    expect(page.text).not.toContain('to plan or drop')
    expect(rows(page, 'done')).toHaveLength(2)
    await page.click(page.the('.week-tile', 'Finished'))
    expect(document.activeElement).toBe(card(page, 'Week 52 is finished'))
  })
  it('is taken back with its notes, which are typed again', async () => {
    decided()
    const drafts = new DraftServer()
    const page = await show({}, undefined, drafts)
    await page.fill('Notes for next week', 'Ask Bo')
    await page.click(finish(page))
    await later(ENOUGH)
    drafts.other({ notes: 'Ask Bo' }, NOTES) // the console has them typed again
    await page.click(page.button('Undo'))
    await later(ENOUGH)
    expect(box(page).value).toBe('Ask Bo')
    expect(finish(page).getAttribute('aria-disabled')).toBeNull()
    expect(page.text).not.toMatch(/is finished|typed since|typed elsewhere/)
  })
  it.each(['Ctrl+Z', 'its button'])('is taken back, by %s, and the reader is at the notes then', async (how) => {
    decided()
    const page = await show()
    await page.fill('Notes for next week', 'Ask Bo')
    await page.press('Alt+K')
    await later(ENOUGH)
    expect(document.activeElement).toBe(card(page, 'Week 52 is finished'))
    if (how === 'Ctrl+Z') await page.press('Ctrl+Z')
    else {
      page.button('Undo').focus()
      await page.click(page.button('Undo'))
    }
    await later(ENOUGH)
    expect(page.text).not.toContain('Week 52 is finished')
    expect(document.activeElement).toBe(card(page, 'Notes for next week'))
  })
  it('takes the notes of another window when none are typed here', async () => {
    decided()
    const page = await show()
    await page.click(finish(page))
    expect(sent(page).map(({ body }) => body)).toEqual([{}])
  })
  it('that is refused shows why, and what is left by now', async () => {
    decided()
    const page = await show()
    await page.fill('Notes for next week', 'Ask Bo')
    week.open = copy(WEEKS.whole.open) // a task lost its day meanwhile
    await page.click(finish(page))
    await later(ENOUGH)
    expect(card(page, 'Notes for next week').querySelector('.error')?.textContent).toContain('2 open entries are neither planned nor dropped')
    expect(rows(page, 'open')).toHaveLength(5)
    expect(finish(page).getAttribute('aria-disabled')).toBe('true')
    expect(box(page).value).toBe('Ask Bo')
    await later(3000)
    expect(page.drafts.texts(NOTES)).toEqual({ notes: 'Ask Bo' })
    expect(page.text).not.toContain('Week 52 is finished')
  })
  it('has nothing refused any more once all that was left is decided', async () => {
    decided()
    const page = await show()
    week.open = copy(WEEKS.whole.open)
    await page.click(finish(page))
    await later(ENOUGH)
    const error = () => card(page, 'Notes for next week').querySelector('.error')
    expect(error()).not.toBeNull()
    decided()
    await later(60_000)
    expect(error()).toBeNull()
    expect(finish(page).getAttribute('aria-disabled')).toBeNull()
  })
  it('says what the server warned of', async () => {
    decided()
    const page = await show()
    const warning = { code: 'REVIEW_STAYS', message: '“Weekly review 2026-W52” stays: it has other notes', hint: 'Read it: toft docs show D1' }
    page.answers[`POST ${AT}/review/2026-W52/finish`] = () => {
      finishes(FINISHED.there)
      return { ...REAL.weekly.finish, ...undoneBy(), warnings: [warning] }
    }
    await page.click(finish(page))
    await later(ENOUGH)
    expect(page.text).toContain('Finished week 52')
    expect(page.text).toContain(warning.message)
    expect(page.text).toContain('toft docs show D1')
  })
  it('whose answer was lost is not said to have failed', async () => {
    decided()
    const page = await show({ [`POST ${AT}/review/2026-W52/finish`]: () => {
      finishes(FINISHED.there)
      return Promise.reject(new TypeError('no connection'))
    } })
    await page.click(finish(page))
    await later(ENOUGH)
    expect(page.text).toContain('Week 52 is finished, though the answer that said so was lost.')
    expect(card(page, 'Week 52 is finished')).toBeTruthy()
  })
  it('that the browser sent twice, as the answer was lost, is this page’s own: its notes are saved', async () => {
    decided()
    const drafts = new DraftServer()
    const page = await show({ [`POST ${AT}/review/2026-W52/finish`]: ({ body }: Asked) => {
      finishes(FINISHED.there)
      drafts.saved('day.week_finish', (body as { draft: object }).draft)
      return refused(409, 'WEEK_FINISHED', 'week 2026-W52 was finished already', 'Its review: toft docs show D1')
    } }, undefined, drafts)
    await page.fill('Notes for next week', 'Mine')
    await page.click(finish(page))
    await later(3000)
    expect(page.text).toContain('Week 52 is finished, though the answer that said so was lost.')
    expect(page.text).not.toMatch(/not saved|was not finished/)
    expect(drafts.texts(NOTES)).toBeNull()
  })
  it('that another window did is told, and what was typed here is still there', async () => {
    decided()
    const page = await show({ [`POST ${AT}/review/2026-W52/finish`]: () => {
      finishes(FINISHED.there)
      return refused(409, 'WEEK_FINISHED', 'week 2026-W52 was finished already', 'Its review: toft docs show D1')
    } })
    await page.fill('Notes for next week', 'Mine')
    await page.click(finish(page))
    await later(ENOUGH)
    expect(page.text).toContain('week 2026-W52 was finished already')
    expect(page.text).not.toContain('the answer that said so')
    expect(said(page, 'Week 52 is finished')).toContain('What you typed for the notes of week 52 is not saved: “Mine”')
  })
  it('is of the week that shows, not of the one that began since', async () => {
    decided()
    const page = await show()
    const next = { week: '2026-W53', first: '2026-12-28', last: '2027-01-03', over: false, day: '2026-12-28', at: '2026-12-28T00:01:00.000+00:00' }
    await page.fill('Notes for next week', 'Of week 52')
    for (const part of PARTS) week[part] = { ...copy(WEEKS.empty[part]), ...next } as never
    await later(60_000)
    expect(page.drafts.texts(NOTES)).toEqual({ notes: 'Of week 52' })
    expect(box(page).value).toBe('')
    page.answers[`POST ${AT}/review/2026-W53/finish`] = { ...REAL.weekly.finish, ...undoneBy() }
    await page.click(finish(page))
    expect(sent(page).map(({ path, body }) => [path, body])).toEqual([[`${AT}/review/2026-W53/finish`, {}]])
  })
  it('waits until one of two notes that were typed at once goes on', async () => {
    decided()
    const drafts = new DraftServer()
    const page = await show({}, undefined, drafts)
    drafts.other({ notes: 'Theirs' }, NOTES)
    await page.fill('Notes for next week', 'Mine')
    await later(2500)
    expect(finish(page).title + said(page, 'Notes for next week')).toContain('Theirs')
    await page.click(finish(page))
    expect(sent(page)).toEqual([])
    await page.click(page.button('Go on with mine'))
    await later(ENOUGH)
    await page.click(finish(page))
    expect(sent(page).map(({ body }) => (body as { notes: string }).notes)).toEqual(['Mine'])
  })
  it('stays, whatever became of its document', async () => {
    finishes(FINISHED.trash)
    const page = await show()
    const its = () => said(page, 'Week 52 is finished')
    expect(its()).toMatch(/Weekly review 2026-W52, which is in the trash until 29 Dec \d\d:\d\d: its page has Restore\. The week stays finished\./)
    finishes(FINISHED.gone)
    await later(60_000)
    expect(its()).toContain('was deleted for good, and the week stays finished')
    expect(card(page, 'Week 52 is finished').querySelector('a')).toBeNull()
    finishes({ ...FINISHED.gone, state: null })
    await later(60_000)
    expect(its()).toContain('Its review is a document.')
    expect(page.all('textarea')).toEqual([])
  })
  it('is no task’s that has no row: it says how many there are, and what brings them back', async () => {
    decided()
    Object.assign(week.open.open, { to_decide: 2, unlisted: 2 })
    const page = await show()
    expect(said(page, 'Still open')).toContain('2 tasks of which a half is lost count too, and have no row here.')
    expect(said(page, 'Still open')).toContain('work doctor --repair')
    expect(said(page, 'Still open')).not.toContain('Nothing is left')
    expect(tiles(page)[1]).toEqual(['Still open', '2', 'to plan or drop'])
    expect(finish(page).getAttribute('aria-disabled')).toBe('true')
  })
  it('says of a week long ago how many came after it, which are not there to plan', async () => {
    decided()
    const page = await show()
    expect(said(page, 'Still open')).not.toContain('after this week')
    Object.assign(week.open.open, { later: 1204 })
    await later(60_000)
    expect(said(page, 'Still open')).toContain('What was made after this week is not here (1,204)')
    expect(said(page, 'Still open')).toContain('Nothing is left to plan or to drop.')
  })
  it('is nothing for a level that is archived', async () => {
    decided()
    const page = await show({ '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' } : one)) } })
    expect(box(page).disabled).toBe(true)
    await page.click(finish(page))
    expect(sent(page)).toEqual([])
  })
  it('of the week before is asked for, until it is there', async () => {
    const page = await show()
    const its = () => page.all('main .page a').find((one) => one.textContent === 'look back at it')
    expect(page.text).toContain('Week 51 is not finished yet: look back at it.')
    expect(its()?.getAttribute('href')).toBe('/l/acme/review/2026-W51')
    for (const part of PARTS) week[part].before = { week: '2026-W51', finished: true, hint: '' }
    await later(60_000)
    expect(its()).toBeUndefined()
  })
})

it('Global says that a week is finished, or that nobody knows it', async () => {
  const counts = REAL.weekly.counts
  const page = await open('/global/review', { '/api/levels/acme/review/counts': { ...counts, finished: true }, '/api/levels/borealis/review/counts': { ...counts, finished: null } })
  await vi.dynamicImportSettled()
  await settled()
  const levels = page.all('.levels .level').map((one) => plain(one.textContent))
  expect(levels[1]).toContain('finished · 2 done · 4 written · 2 failed')
  expect(levels[2]).toContain('not known: whether it is finished')
})
it('Global has a count for each level, and no name', async () => {
  const page = await open('/global/review', { '/api/levels/acme/review/counts': REAL.weekly.counts, '/api/levels/borealis/review/counts': { ...REAL.weekly.counts, to_decide: null } })
  await vi.dynamicImportSettled()
  await settled()
  const levels = page.all('.levels .level').map((one) => plain(one.textContent))
  expect(levels[1]).toContain('2 done · 5 to plan or drop · 4 written · 2 failed')
  expect(levels[2]).toContain('not known: what is still open')
  expect(levels[0]).toContain('nothing done, open, written or failed')
})

it('gives what is to be told to others of the week that shows', async () => {
  const copied = vi.fn(async () => undefined)
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copied } })
  try {
    const page = await show({ [`${AT}/review/2026-W51/update`]: REAL.weekly.update }, '/l/acme/review/2026-W51')
    await page.press('Alt+B')
    await settled()
    expect(plain(page.the('.form-box', 'Copy as update').textContent)).toContain('What got done from Mon 14 Dec to Sun 20 Dec, and what is due by Sun 3 Jan')
    await later(ENOUGH)
    await page.press('Enter')
    await settled()
    expect(copied.mock.calls).toEqual([[REAL.weekly.update.update.text]])
  } finally {
    vi.unstubAllGlobals()
  }
})
