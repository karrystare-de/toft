// Screen 6: what is to do, on a board and in a list; cards moved with the mouse and with the keys;
// and a change of several at once. The page's clock says Tuesday 22 December 2026.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { longDay, monday, monthDay, monthsOf, near, plus, shortDay, stripDay, wholeDay } from '../src/days'
import { chase, dueText, type DueSet, dueWords, kindOf, partsOf, type PrioritySet, ruleOf, saidOfMany, saidOfOne, saidOfStatus, type Status, type StatusSet, type Task } from '../src/screens/tasks/tasks'
import { keysNow } from '../src/keys'
import { REAL } from './answers'
import { type Answers, type Asked, close, focused, later, madeBy, open, refused, settled, START, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const TASKS = `${LEVEL}/tasks`
const RUN = '01JF3ZK8Q2N4V6W8Y0A2C4E6G9'
const TODAY = '2026-12-22'

const task = (id: string, more: Partial<Task> = {}): Task => ({
  id, title: `Task ${id}`, status: 'open', due: null, late: false, priority: 'normal', repeats: null, waiting_for: null, subtasks: 0, subtasks_done: 0,
  part_of: null, parent_id: null, initiatives: [], initiative_ids: [], tags: [], closed_at: null, edit: 1, level: 'tenant', read_only: false, ...more,
})
const mine = (id: string, more: Partial<Task> = {}) => task(`personal:${id}`, { title: `personal:Task ${id}`, level: 'personal', read_only: true, ...more })
const over = (id: string, status: Status, closed_at: string, more: Partial<Task> = {}) => task(id, { status, closed_at: `${closed_at}T03:00:00.000+00:00`, ...more })
const SOME = [
  task('late', { due: '2026-12-18', priority: 'high' }), task('today', { due: TODAY, repeats: 'every Tue' }), task('soon', { due: '2026-12-24' }),
  task('sub', { due: '2026-12-21', part_of: 'Task none', parent_id: 'none' }), task('none', { subtasks: 2, subtasks_done: 1, priority: 'low' }),
  task('doing', { status: 'in_progress', due: '2027-01-04' }), task('waits', { status: 'waiting', due: '2026-12-30', waiting_for: 'the DBA team' }),
  mine('gift', { due: '2026-12-21' }), over('ended', 'done', '2026-12-21'),
]
const EACH = ['open', 'in_progress', 'waiting', 'done', 'dropped'] as const
function countsOf(tasks: Task[], more: Partial<Record<Status, number>> = {}) {
  const count = (status: string) => tasks.filter((one) => one.status === status && !one.parent_id).length + (more[status as Status] ?? 0)
  return { ...Object.fromEntries(EACH.map((status) => [status, count(status)])), late: 0, today: 0, to_chase: 0 }
}
const found = (tasks: Task[], more = {}) => ({
  tasks, total: tasks.length, counts: { acme: countsOf(tasks.filter((one) => !one.read_only), more), personal: countsOf(tasks.filter((one) => one.read_only)) },
})
const setTo = (status: Status, ids: string[], more: Partial<StatusSet['tasks'][number]> = {}): StatusSet => ({
  status, changed: ids.length, unchanged: 0, left: 0, made: more.next_due ? 1 : 0, ...madeBy(RUN),
  tasks: ids.map((id) => ({ id, title: `Task ${id}`, was: 'open' as const, status, changes: true, why: null, next_id: null, next_due: null, subtasks_open: 0, ...more })),
})
/** A server that keeps the tasks it is told of: what is changed shows the next time it is asked. */
function server(tasks: Task[], more: Answers = {}): Answers {
  let now = tasks
  const put = (ids: string[], change: Partial<Task>) => { now = now.map((one) => (ids.includes(one.id) ? { ...one, ...change } : one)) }
  return {
    [TASKS]: () => found(now),
    [`POST ${TASKS}/status`]: ({ body }: Asked) => {
      const { status, tasks: ids, dry_run } = body as { status: Status; tasks: string[]; dry_run?: boolean }
      if (!dry_run) put(ids, { status })
      return setTo(status, ids)
    },
    ...Object.fromEntries(tasks.map(({ id }) => [`POST ${TASKS}/${encodeURIComponent(id)}/update`, ({ body }: Asked) => {
      put([id], body as Partial<Task>)
      return { title: `Task ${id}`, due: null, repeats: null, ...body as object, ...madeBy(RUN) }
    }])),
    ...more,
  }
}
const dueTo = (due: string | null, ids: string[], more: Partial<DueSet> = {}): DueSet => ({
  due, changed: ids.length, unchanged: 0, left: 0, ...madeBy(RUN),
  tasks: ids.map((id) => ({ id, title: `Task ${id}`, was: null, due, repeats: null, changes: true, why: null })), ...more,
})
type Page = Awaited<ReturnType<typeof open>>
const show = (tasks: Task[] = SOME, more: Answers = {}, query = '', typed = {}) => open(`/l/acme/tasks${query}`, server(tasks, more), typed)
const did = (page: Page) => page.asked.filter((a) => a.method === 'POST' && !/\/visit$|\/drafts\//.test(a.path)).map((a) => [a.path.replace(`${LEVEL}/`, ''), a.body])
const notice = (page: Page) => page.all('.notice').map((e) => e.textContent).join()
const column = (page: Page, name: string) => page.the('.column', name)
const inColumn = (page: Page, name: string) => [...column(page, name).querySelectorAll<HTMLElement>('.task-card')].map((e) => e.dataset.row)
const card = (page: Page, id: string) => page.the(`.task-card[data-row="${id}"]`, '')
const at = () => (document.activeElement as HTMLElement).dataset.row
const rows = (page: Page) => page.all('table.tasks tbody tr').map((e) => e.dataset.row)
const tick = async (page: Page, name: string) => page.click(page.the('input[type=checkbox]', name))

describe('days', () => {
  it('are said by how near they are', () => {
    const said = ['2026-12-21', TODAY, '2026-12-23', '2026-12-24', '2027-01-04', '2025-12-30'].map((day) => near(day, TODAY))
    expect(said).toEqual(['yesterday', 'today', 'tomorrow', 'Thu 24 Dec', 'Mon 4 Jan 2027', 'Tue 30 Dec 2025'])
    expect(monthDay('2031-01-06', TODAY)).toBe('6 Jan 2031')
  })
  it('have a week, which is of the year its Thursday is in', () => {
    const said = ['2026-12-21', '2027-01-03', '2027-01-04', '2024-12-30', '2026-01-01'].map(wholeDay)
    expect(said).toEqual(['Monday 21 Dec, week 52', 'Sunday 3 Jan, week 53', 'Monday 4 Jan, week 1', 'Monday 30 Dec, week 1', 'Thursday 1 Jan, week 1'])
  })
  it('are said whole, in short, and by the month they are in', () => {
    expect([longDay('2026-12-04'), shortDay('2026-12-04', TODAY), shortDay('2025-12-04', TODAY), stripDay('2026-12-04')]).toEqual(['Friday 4 December 2026', 'Fri 4 Dec', 'Thu 4 Dec 2025', 'Fri 4'])
    expect([monthsOf(['2026-12-30', '2026-12-31']), monthsOf(['2026-11-30', '2026-12-01'])]).toEqual(['December', 'November – December'])
  })
  it('go on over a month, a year and an hour that is left out', () => {
    expect([plus('2026-12-31', 1), plus('2028-02-28', 1), plus('2026-03-28', 2), monday('2027-01-03')]).toEqual(['2027-01-01', '2028-02-29', '2026-03-30', '2026-12-28'])
  })
  it('say what is late, but of nothing that is over', () => {
    const of = (due: string | null, status: Status = 'open') => [kindOf({ due, status }, TODAY), dueText({ due, status }, TODAY)]
    expect([of('2026-12-21'), of('2026-12-01'), of(TODAY), of('2026-12-27'), of('2026-12-28'), of(null), of('2026-12-01', 'done')]).toEqual([
      ['late', '1 day late'], ['late', '21 days late'], ['today', 'today'], ['week', 'Sun 27 Dec'], ['later', 'Mon 28 Dec'], ['none', 'no date'], ['', 'Tue 1 Dec'],
    ])
  })
  it('and one that waits is never late: it is to chase since its day', () => {
    const of = (due: string | null) => {
      const waits = { due, status: 'waiting' as const, waiting_for: 'Bo' }
      return [kindOf(waits, TODAY), dueText(waits, TODAY), dueWords(waits, TODAY), chase(waits, TODAY)]
    }
    expect(['2026-12-21', '2026-12-01', TODAY, '2026-12-23', null].map(of)).toEqual([
      ['chase', 'to chase since yesterday', 'to chase since yesterday', 'Chase: Bo'], ['chase', 'to chase since Tue 1 Dec', 'to chase since Tue 1 Dec', 'Chase: Bo'],
      ['today', 'today', 'due today', 'Chase: Bo'], ['week', 'tomorrow', 'due tomorrow', ''], ['none', 'no date', 'due no date', ''],
    ])
  })
  it('say late and to chase of the same tasks as the server', () => {
    type Told = { status: Status; due: string | null; late: boolean; to_chase: boolean; waiting_for?: string | null }
    const all = (value: unknown): Told[] => {
      if (typeof value !== 'object' || value === null) return []
      return [...('to_chase' in value && 'status' in value ? [value as Told] : []), ...Object.values(value).flatMap(all)]
    }
    // Only days that are long over or far ahead: the server answered on another day than this one.
    const told = all(REAL).filter(({ due }) => due !== null && Math.abs(Date.parse(due) - Date.parse(TODAY)) > 14 * 86_400_000)
    const said = (one: Told) => ({ late: kindOf(one, TODAY) === 'late', to_chase: !!chase({ waiting_for: null, ...one }, TODAY) })
    expect(told.map(said)).toEqual(told.map(({ late, to_chase }) => ({ late, to_chase })))
    expect([told.some(({ late }) => late), told.some(({ to_chase }) => to_chase)]).toEqual([true, true])
  })
  it('and a rule is taken apart and put together again', () => {
    const rule = 'FREQ=WEEKLY;BYDAY=MO,TH;COUNT=6'
    expect(partsOf(rule)).toEqual({ FREQ: 'WEEKLY', BYDAY: 'MO,TH', COUNT: '6' })
    expect([ruleOf(partsOf(rule)), ruleOf({ ...partsOf(rule), COUNT: '' }), ruleOf(partsOf(null))]).toEqual([rule, 'FREQ=WEEKLY;BYDAY=MO,TH', ''])
  })
  it('and a day for many says which repeats, and goes elsewhere', () => {
    expect(saidOfMany(REAL.many.day, TODAY)).toBe('1 task is due Tue 28 Jan 2031, and 1 repeating task is on the next day of its rule (work.set_due). Left as it is: “Order the disks”.')
    expect(saidOfMany(REAL.many.changed, TODAY)).toMatch(/^Nothing changed\. Left as they are: “.*”, “.*”, “.*”\.$/)
    const [, weekly] = REAL.many.day.tasks
    expect(saidOfMany({ ...REAL.many.day, left: 0, tasks: [weekly as DueSet['tasks'][number]] }, TODAY)).toBe('“Look at the alerts” is due Mon 3 Feb 2031, as it repeats every Mon (work.set_due).')
    const many = dueTo(null, ['a', 'b', 'c', 'd', 'e']).tasks.map((one) => ({ ...one, title: one.id === 'a' ? null : one.title, changes: false, why: 'gone' }))
    expect(saidOfMany({ ...REAL.many.day, tasks: many }, TODAY)).toBe('Nothing changed. Left as they are: one that is gone, “Task b”, “Task c” and 2 more.')
  })
  it('and a dry run says what becomes of each', () => {
    const [one] = dueTo(TODAY, ['a']).tasks as [DueSet['tasks'][number]]
    const said = [one, { ...one, changes: false }, { ...one, was: TODAY, due: null }, { ...one, due: null, changes: false }, { ...one, why: 'changed meanwhile' }].map((each) => saidOfOne(each, TODAY))
    expect(said).toEqual(['no date → today', 'stays: it is due today already', 'today → no date', 'stays: it has no date already', 'stays: changed meanwhile'])
    const priority = { id: 'a', title: 'A', was: 'low', priority: 'high', changes: true, why: null } as const
    expect([priority, { ...priority, was: 'high' as const, changes: false }].map((each) => saidOfOne(each, TODAY))).toEqual(['low → high', 'stays: it is high already'])
  })
  it('and a change of status says what it made and what it left', () => {
    expect(saidOfStatus(setTo('done', ['a'], { next_due: '2026-12-29' }), TODAY)).toBe('“Task a” is done. The next one is due Tue 29 Dec (work.set_status).')
    expect(saidOfStatus(setTo('done', ['a'], { subtasks_open: 2 }), TODAY)).toBe('“Task a” is done. 2 subtasks are still open (work.set_status).')
    expect(saidOfStatus(setTo('waiting', ['a', 'b']), TODAY)).toBe('2 tasks are waiting (work.set_status).')
    expect(saidOfStatus({ ...setTo('done', ['a', 'b']), made: 1 }, TODAY)).toBe('2 tasks are done. 1 of them repeats: its next one is made (work.set_status).')
  })
})

describe('the start of the page', () => {
  it('says how much is to do, here and in Personal', async () => {
    const page = await show()
    expect(page.text).toContain('Tuesday 22 Dec, week 52 · 6 open tasks in acme, and 1 of Personal’s, read-only here.')
  })
  it('has what is late or due today first, a subtask too, and what waits on others beside it', async () => {
    const page = await show()
    const next = page.the('section[aria-label=Next]', '')
    expect([...next.querySelectorAll('.next a')].map((e) => e.textContent)).toEqual(['Task late', 'Task sub', 'Task gift', 'Task today'])
    expect(next.textContent).toContain('3 late, 1 due today')
    expect(next.textContent).toContain('part of Task none')
    expect(next.textContent).toContain('repeats every Tue')
    expect(page.the('section[aria-label="Waiting on others"]', '').textContent).toContain('Task waitsfor the DBA team')
  })
  it('has a task that waits only once its day has come, and what waits by its day', async () => {
    const waiting = (id: string, due: string | null, whom: string | null) => task(id, { status: 'waiting', due, waiting_for: whom })
    const page = await show([waiting('no day', null, 'Bo'), waiting('later', '2026-12-30', 'Ana'), waiting('soon', '2026-12-23', 'Cy'), waiting('now', TODAY, null), waiting('past', '2026-12-20', 'the <b>DBA</b> team'), task('mine', { due: TODAY })])
    const next = page.the('section[aria-label=Next]', '')
    expect([...next.querySelectorAll('.next a')].map((e) => e.textContent)).toEqual(['Chase: the <b>DBA</b> team', 'Chase it', 'Task mine'])
    expect(next.querySelector('.next')?.textContent).toContain('Task past')
    expect(next.textContent).toContain('1 due today, 2 to chase')
    expect(page.all('.due-late')).toEqual([])
    expect(page.the('.choice', 'Late').textContent).toBe('Late0')
    expect(page.all('section[aria-label="Waiting on others"] .next').map((e) => e.textContent)).toEqual([
      'Task pastfor the <b>DBA</b> teamto chase since Sun 20 Dec', 'Task nowIt does not say for whom yet.today', 'Task soonfor Cytomorrow', 'Task laterfor AnaWed 30 Dec', 'Task no dayfor Bo'])
  })
  it('marks one done, says so, and gives the focus to the one that took its place', async () => {
    const page = await show()
    const box = page.the('input[type=checkbox]', 'Mark done: Task late')
    box.focus()
    await page.click(box)
    expect(did(page)).toEqual([['tasks/status', { status: 'done', tasks: ['late'] }]])
    expect(notice(page)).toContain('“Task late” is done (work.set_status).')
    expect((document.activeElement as HTMLElement).getAttribute('aria-label')).toBe('Mark done: Task sub')
    expect((document.activeElement as HTMLInputElement).checked).toBe(false)
  })
  it.each([['input[type=checkbox]', 'Mark done: Task late', 'Mark done: Task sub', 'Mark done: Task today'], ['button', 'move Task late to tomorrow', 'move Task sub to tomorrow', 'move Task today to tomorrow']])('changes no second one by a double click on %s, and two that are clicked are two', async (what, first, second, third) => {
    const page = await show()
    const click = async (name: string, clientY: number) => {
      page.the(what, name).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1, clientX: 20, clientY }))
      await settled()
    }
    await click(first, 200)
    await click(second, 201) // the next row is where that one was
    expect(did(page)).toHaveLength(1)
    await click(third, 240) // another place: it is meant
    expect(did(page)).toHaveLength(2)
    await later(500)
    await click(second, 240)
    expect(did(page)).toHaveLength(3)
  })
  it('moves one to tomorrow, and Undo takes that back', async () => {
    const page = await show(SOME, { [`POST ${LEVEL}/changes/${RUN}/undo`]: {} })
    await page.click(page.button('move Task late to tomorrow'))
    expect(notice(page)).toContain('“Task late” is due tomorrow (work.update).')
    await page.press('Alt+Z')
    expect(did(page)).toEqual([['tasks/late/update', { due: '2026-12-23' }], [`changes/${RUN}/undo`, {}]])
  })
  it('leaves the box of one that could not be marked done as it was', async () => {
    const page = await show(SOME, { [`POST ${TASKS}/status`]: refused(409, 'TASK_BUSY', 'busy', 'Try it again.') })
    await tick(page, 'Mark done: Task late')
    expect(notice(page)).toContain('Try it again.')
    expect((page.the('input[type=checkbox]', 'Mark done: Task late') as HTMLInputElement).checked).toBe(false)
  })
  it('says why nothing of Personal’s can be changed here', async () => {
    const page = await show()
    expect((page.the('input[type=checkbox]', 'Mark done: Task gift') as HTMLInputElement).disabled).toBe(true)
    await page.click(page.button('move Task gift to tomorrow'))
    expect(did(page)).toEqual([])
    expect(page.button('move Task gift to tomorrow').textContent).toContain('open it in Personal')
  })
  it('says that a subtask comes next too', async () => {
    const page = await show([task('whole', { due: '2026-12-29' }), task('part', { due: '2026-12-24', parent_id: 'whole', part_of: 'Task whole' })])
    expect(page.text).toContain('Next comes “Task part”, due Thu 24 Dec.')
  })
  it('says what comes next when nothing is due', async () => {
    const page = await show([task('soon', { due: '2026-12-24' }), task('none')])
    expect(page.the('section[aria-label=Next]', '').textContent).toContain('Nothing is late or due today. Next comes “Task soon”, due Thu 24 Dec.')
    expect(page.text).toContain('Nothing is waiting on anyone.')
  })
  it('shows the first of many late ones, and the others when it is asked', async () => {
    const page = await show(Array.from({ length: 12 }, (_, n) => task(`t${n}`, { due: '2026-12-01' })))
    const next = page.the('section[aria-label=Next]', '')
    expect(next.querySelectorAll('.next')).toHaveLength(8)
    await page.click(page.button('Show 4 more'))
    expect(next.querySelectorAll('.next')).toHaveLength(12)
  })
  it('moves all that is late to one day at a press, but not what waits or what can’t be changed here', async () => {
    const page = await show([...SOME, task('sick', { due: '2026-12-02', edit: 4 }), task('waited', { status: 'waiting', due: '2026-12-01' })], { [`POST ${TASKS}/due`]: dueTo('2026-12-23', ['late', 'sub', 'sick']) })
    const row = page.the('.all-late', '')
    expect(row.textContent).toContain('All late but Personal’s to')
    // no press takes the day from all that is late: nobody would look at them again
    expect([row.querySelectorAll('button').length, row.textContent?.includes('No date')]).toEqual([3, false])
    const press = [...row.querySelectorAll('button')].find((e) => e.textContent?.startsWith('Tomorrow')) as HTMLElement
    await page.click(press)
    expect(did(page)).toEqual([['tasks/due', { due: 'tomorrow', tasks: ['sick', 'late', 'sub'], seen: { sick: 4, late: 1, sub: 1 } }]])
    expect(notice(page)).toContain('3 tasks are due tomorrow (work.set_due).')
    await page.press('Alt+Z')
    expect(did(page).at(-1)?.[0]).toBe(`changes/${RUN}/undo`)
  })
  it('keeps the focus in Next when nothing is late any more', async () => {
    let now = [task('late', { due: '2026-12-18' }), task('today', { due: TODAY })]
    const page = await show(now, { [TASKS]: () => found(now), [`POST ${TASKS}/due`]: () => { now = now.map((one) => ({ ...one, due: TODAY })); return dueTo(TODAY, ['late']) } })
    const chip = page.the('.all-late button', 'Today')
    chip.focus()
    await page.click(chip)
    await settled()
    expect(page.all('.all-late')).toEqual([])
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Next')
  })
  it('takes a typed day for all that is late, and none that is empty', async () => {
    const page = await show([task('late', { due: '2026-12-18' })], { [`POST ${TASKS}/due`]: dueTo('2027-01-08', ['late']) })
    expect(page.the('.all-late', '').textContent).toContain('All late to')
    const field = page.the('.all-late input', '') as HTMLInputElement
    field.focus()
    await page.press('Enter')
    expect(did(page)).toEqual([])
    await page.fill('All late to: another day', ' 8 Jan ')
    await page.press('Enter')
    expect(did(page)).toEqual([['tasks/due', { due: '8 Jan', tasks: ['late'], seen: { late: 1 } }]])
  })
  it('moves them once, however often one presses', async () => {
    const page = await show([task('late', { due: '2026-12-18' })], { [`POST ${TASKS}/due`]: () => new Promise(() => undefined) })
    await page.click(page.the('.all-late button', 'Today'))
    await page.click(page.the('.all-late button', 'Tomorrow'))
    await page.fill('All late to: another day', '8 Jan')
    await page.press('Enter')
    expect(did(page)).toHaveLength(1)
    expect(page.the('.all-late button', 'Tomorrow').getAttribute('aria-disabled')).toBe('true') // and it says so
  })
  it('has nothing to move while nothing is late, or while none of it can be changed', async () => {
    const page = await show([task('today', { due: TODAY }), task('waits', { status: 'waiting', due: '2026-12-01' }), mine('gift', { due: '2026-12-01' })])
    expect(page.all('.all-late')).toEqual([])
  })
  it('moves five hundred late ones at once, and says that it is not all', async () => {
    const page = await show(Array.from({ length: 501 }, (_, n) => task(`t${n}`, { due: '2026-12-01' })), { [`POST ${TASKS}/due`]: dueTo(TODAY, ['t0']) })
    expect(page.the('.all-late', '').textContent).toContain('The first 500 late to')
    await page.click(page.the('.all-late button', 'Today'))
    expect((did(page)[0]?.[1] as { tasks: string[] }).tasks).toHaveLength(500)
  })
  it('of a level with no task says how to add one', async () => {
    const page = await show([])
    expect(page.the('.empty', '').textContent).toContain('No tasks in acme yet')
    expect(page.the('.empty code', '').textContent).toBe('toft --tenant acme work create "Reply to the DBA" --due fri')
  })
  it('shows a hidden mark in a title as what it is', async () => {
    const page = await show([task('x', { title: 'a\u202Eb<i>', due: '2026-12-01' })])
    expect(page.shown).not.toContain('\u202E')
    expect(page.text).toContain('a⟨202E⟩b<i>')
  })
})

describe('Next, with the keys', () => {
  const row = () => document.activeElement?.closest<HTMLElement>('[data-row]')?.dataset.row
  const inList = () => document.activeElement?.closest<HTMLElement>('[data-rows]')?.dataset.rows
  it('has the focus at its first on Alt+F, and only while there is one', async () => {
    const page = await show()
    await page.press('Alt+F')
    expect([inList(), row(), document.activeElement?.textContent]).toEqual(['next', 'late', 'Task late'])
    close()
    const none = await show([task('soon', { due: '2026-12-24' })])
    await none.press('Alt+F')
    expect(document.activeElement).toBe(document.body)
  })
  it('stands above the filter: the arrows go from one to the other', async () => {
    const page = await show(SOME, {}, '?show=list')
    page.the('input[type=search]', 'Find a task').focus()
    await page.press('ArrowUp')
    expect([inList(), row()]).toEqual(['waiting', 'waits'])
    await page.press('ArrowUp')
    expect([inList(), row()]).toEqual(['next', 'today'])
    for (const key of ['ArrowDown', 'ArrowDown']) await page.press(key)
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Find a task')
    await page.press('ArrowDown')
    expect([inList(), row()]).toEqual(['tasks', 'late'])
  })
  it('is one of the lists that a screen on goes through, and Home and End stay in', async () => {
    const page = await show(SOME, {}, '?show=list')
    await page.press('Alt+F')
    const went = []
    for (const key of ['End', 'PageDown', 'Home', 'PageUp']) {
      await page.press(key)
      went.push(`${inList()} ${row()}`)
    }
    const last = page.all('table.tasks tbody tr').at(-1)?.dataset.row
    const first = page.all('table.tasks tbody tr')[0]?.dataset.row
    expect(went).toEqual(['next today', `tasks ${last}`, `tasks ${first}`, 'next late'])
  })
  it('marks one done with Space, moves it to tomorrow with Alt+O, each with its Undo, and goes to the next one', async () => {
    let taken = 0
    const page = await show(SOME, { [`POST ${LEVEL}/changes/${RUN}/undo`]: () => { taken += 1; return {} } })
    await page.press('Alt+F')
    await page.press(' ')
    expect(did(page)).toEqual([['tasks/status', { status: 'done', tasks: ['late'] }]])
    expect(notice(page)).toContain('“Task late” is done (work.set_status).')
    expect([inList(), row(), document.activeElement?.matches('a')]).toEqual(['next', 'sub', true]) // not the card on the board, which is done
    await page.press('Alt+Z')
    await later(500)
    await page.press('Alt+O')
    expect(did(page).at(-1)).toEqual(['tasks/sub/update', { due: '2026-12-23' }])
    expect(notice(page)).toContain('“Task sub” is due tomorrow (work.update).')
    expect(row()).toBe('personal:gift')
    await page.press('Alt+Z')
    expect(taken).toBe(2)
  })
  it.each([[' ', 'tasks/status'], ['Alt+O', 'tasks/late/update']])('%s twice in a hurry is one task, however soon the answer came', async (keys, path) => {
    const page = await show()
    await page.press('Alt+F')
    await page.press(keys)
    expect(row()).toBe('sub')
    await page.press(keys)
    await later(450) // the change is over and done with
    await page.press(keys)
    expect(did(page).map(([one]) => one)).toEqual([path])
    await later(100)
    await page.press(keys)
    expect(did(page)).toHaveLength(2)
  })
  it('twice while the first is on its way is one task too', async () => {
    let answer: (() => void) | undefined
    const page = await show(SOME, { [`POST ${TASKS}/status`]: () => new Promise((done) => { answer = () => done(setTo('done', ['late'])) }) })
    await page.press('Alt+F')
    for (const keys of [' ', ' ', 'Alt+O']) await page.press(keys)
    expect(did(page)).toHaveLength(1)
    answer?.()
    await settled()
    expect(did(page)).toHaveLength(1)
  })
  const marked = (page: Page) => did(page).map(([, body]) => (body as { tasks: string[] }).tasks)
  /** Press a key, and say whether something took it; `repeat`: it is held. */
  const press = async (init: KeyboardEventInit) => {
    const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init })
    document.activeElement?.dispatchEvent(event)
    await settled()
    return event.defaultPrevented
  }
  it.each(['a', 'input'])('one that is held down is one task, on its %s', async (what) => {
    const page = await show()
    page.the(`.next[data-row=late] ${what}`, '').focus()
    expect([await press({ key: ' ', repeat: true }), await press({ key: 'o', code: 'KeyO', altKey: true, repeat: true })]).toEqual([true, true]) // nor does the page scroll
    expect(did(page)).toEqual([])
  })
  it('Space and ↓ in turn mark those it was pressed on, and leave none out', async () => {
    const page = await show([1, 2, 3, 4].map((n) => task(`T${n}`, { due: '2026-12-18' })))
    await page.press('Alt+F')
    for (const keys of [' ', 'ArrowDown', ' ']) {
      await page.press(keys)
      await later(400)
    }
    expect(marked(page)).toEqual([['T1'], ['T2']])
  })
  it.each([[' ', 'tasks/status'], ['Alt+O', 'tasks/T2/update']])('%s, ↓ and that again at once is two tasks, however quick', async (keys, path) => {
    const page = await show([1, 2, 3, 4].map((n) => task(`T${n}`, { due: '2026-12-18' })))
    await page.press('Alt+F')
    for (const each of [keys, 'ArrowDown', keys]) await page.press(each)
    expect(did(page)).toHaveLength(2)
    expect(did(page)[1]?.[0]).toBe(path)
    await later(1000)
    expect(did(page)).toHaveLength(2)
  })
  it('one that is marked while another is on its way has its turn after that, and once', async () => {
    let answer: (() => void) | undefined
    const page = await show([1, 2, 3, 4].map((n) => task(`T${n}`, { due: '2026-12-18' })), {
      [`POST ${TASKS}/status`]: ({ body }: { body: unknown }) => new Promise((done) => { answer = () => done(setTo('done', (body as { tasks: string[] }).tasks)) }),
    })
    await page.press('Alt+F')
    for (const keys of [' ', 'ArrowDown', ' ', ' ']) await page.press(keys)
    expect(marked(page)).toEqual([['T1']])
    answer?.()
    await settled()
    expect(marked(page)).toEqual([['T1'], ['T2']])
    answer?.()
    await later(1000)
    expect(marked(page)).toEqual([['T1'], ['T2']])
  })
  it('while one is moved its own buttons say so and the others’ are free, and none is while all the late ones are moved', async () => {
    const answers: (() => void)[] = []
    const on = (answer: unknown) => () => new Promise((done) => { answers.push(() => done(answer)) })
    const page = await show([1, 2].map((n) => task(`T${n}`, { due: '2026-12-18' })), { [`POST ${TASKS}/T1/update`]: on({ id: 'T1', changed: ['due'], ...undoneBy() }), [`POST ${TASKS}/due`]: on(dueTo(TODAY, ['T1', 'T2'])) })
    const why = () => ['T1', 'T2'].map((id) => page.the(`.next[data-row=${id}] button`, 'Tomorrow')).map((button) => [button.getAttribute('aria-disabled'), button.textContent?.includes('A change of it is being made') || button.title.includes('A change of it is being made')])
    const [free, taken] = [[null, false], ['true', true]]
    await page.click(page.the('.next[data-row=T1] button', 'Tomorrow'))
    expect(why()).toEqual([taken, free])
    answers.shift()?.()
    await later(1000)
    expect(why()).toEqual([free, free])
    await page.click(page.the('.all-late button', 'Today'))
    expect(why()).toEqual([taken, taken])
    answers.shift()?.()
    await later(1000)
    expect(why()).toEqual([free, free])
  })
  it('leaves Space to a button in a row, and shows the key of each', async () => {
    const page = await show()
    const button = page.the('.next[data-row=late] button', 'Tomorrow')
    button.focus()
    expect([await press({ key: ' ' }), button.getAttribute('aria-keyshortcuts')]).toEqual([false, 'Alt+O'])
    expect(did(page)).toEqual([])
  })
  it('goes on from the row that the reader was at last, whatever he pressed in a page beside', async () => {
    const page = await show([1, 2, 3].map((n) => task(`T${n}`, { due: '2026-12-18' })), { [`${TASKS}/T1`]: { ...REAL.tasks.page.with_subtasks, id: 'T1' } })
    await page.press('Alt+F')
    await page.press('Alt+Enter')
    await page.press('Alt+V')
    for (const key of ['ArrowDown', 'ArrowDown']) await page.press(key)
    expect(row()).toBe('T3')
    page.the('.beside-page', '').focus() // by the mouse
    await page.press('Alt+V')
    expect(row()).toBe('T3')
    await page.press(' ')
    expect(marked(page)).toEqual([['T3']])
  })
  it('gives one a day with Alt+G: what is typed is read by the server, and Undo takes it back', async () => {
    const page = await show()
    await page.press('Alt+F')
    await page.press('Alt+G')
    const box = page.the('dialog', 'Give “Task late” a day')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('The day it is due: another day')
    ;(document.activeElement as HTMLInputElement).value = 'fri'
    document.activeElement?.dispatchEvent(new Event('input', { bubbles: true }))
    await page.press('Enter')
    expect(did(page)).toEqual([['tasks/late/update', { due: 'fri' }]])
    expect(box.isConnected).toBe(false)
    expect(notice(page)).toContain('Undo')
    expect(inList()).toBe('next')
  })
  it('says beside the field why a day was refused, and Esc goes back to the row', async () => {
    const page = await show(SOME, { [`POST ${TASKS}/late/update`]: refused(422, 'DAY_UNREADABLE', '“xyz” is no day', 'Try 24 Dec or fri.') })
    await page.press('Alt+F')
    await page.press('Alt+G')
    await page.fill('The day it is due: another day', 'xyz')
    await page.press('Enter')
    expect(page.the('dialog', 'Give “Task late” a day').textContent).toContain('Try 24 Dec or fri.')
    expect((document.activeElement as HTMLInputElement).value).toBe('xyz')
    await page.press('Escape')
    expect([page.all('dialog').length, inList(), row()]).toEqual([0, 'next', 'late'])
  })
  it('gives a day at a press, and goes to the next one when that leaves', async () => {
    const page = await show()
    await page.press('Alt+F')
    await page.press('Alt+G')
    await page.click(page.the('dialog button', 'Tomorrow'))
    expect(did(page)).toEqual([['tasks/late/update', { due: 'tomorrow' }]])
    await later(100)
    expect([page.all('dialog').length, inList(), row()]).toEqual([0, 'next', 'sub'])
  })
  it('goes to the next one from the box of a task that left the list meanwhile', async () => {
    const page = await show()
    await page.press('Alt+F')
    await page.press('Alt+G')
    page.answers[TASKS] = found(SOME.filter(({ id }) => id !== 'late'))
    await later(31_000)
    expect(page.all('.next[data-row=late]')).toEqual([])
    await page.press('Escape')
    expect([page.all('dialog').length, inList(), row()]).toEqual([0, 'next', 'sub'])
    expect(await press({ key: 'Enter' })).toBe(true) // of a task that nobody saw yet
    await page.press(' ')
    expect(did(page)).toEqual([])
    await later(500)
    expect(await press({ key: 'Enter' })).toBe(false)
  })
  it('gives a day once, however often it is pressed', async () => {
    let answer: (() => void) | undefined
    const page = await show(SOME, { [`POST ${TASKS}/late/update`]: () => new Promise((done) => { answer = () => done({ title: 'Task late', due: '2026-12-23', repeats: null, ...madeBy(RUN) }) }) })
    await page.press('Alt+F')
    await page.press('Alt+G')
    await page.fill('The day it is due: another day', 'fri')
    await Promise.all([press({ key: 'Enter' }), press({ key: 'Enter' })]) // the second before the page shows anything of the first
    await page.press('Enter')
    answer?.()
    await later(100)
    expect(did(page)).toEqual([['tasks/late/update', { due: 'fri' }]])
  })
  it('changes nothing of Personal’s in a tenant, and says why', async () => {
    const page = await show()
    await page.press('Alt+F')
    for (const key of ['ArrowDown', 'ArrowDown']) await page.press(key)
    expect(row()).toBe('personal:gift')
    for (const keys of [' ', 'Alt+O', 'Alt+G']) await page.press(keys)
    expect([did(page), page.all('dialog')]).toEqual([[], []])
    expect(notice(page)).toContain('open it in Personal')
    expect(keysNow().flatMap(({ lines }) => lines.map(({ keys }) => keys)).filter((keys) => ['Alt+O', 'Alt+G'].includes(keys))).toEqual([]) // the sheet names none that does nothing
  })
  it('has those keys on its rows alone, and says them there', async () => {
    const page = await show(SOME, {}, '?show=list')
    for (const keys of ['Alt+O', 'Alt+G']) await page.press(keys)
    page.the('input[type=search]', 'Find a task').focus()
    await page.press('ArrowDown')
    for (const keys of ['Alt+O', 'Alt+G']) await page.press(keys)
    expect([did(page), page.all('dialog')]).toEqual([[], []])
    await page.press('Alt+F')
    const said = keysNow().flatMap(({ lines }) => lines.map(({ does, keys }) => `${keys}: ${does}`))
    expect(said).toEqual(expect.arrayContaining(['Space: Mark done: Task late', 'Alt+O: Tomorrow: move Task late to tomorrow', 'Alt+G: Day…: give Task late a day', 'Ctrl+Enter: Open it in a tab']))
  })
})

describe('the board', () => {
  it('has a column for each status, what is to do first at the top, and no subtask', async () => {
    const page = await show()
    expect(EACH.map((_, n) => page.all('.column')[n]?.getAttribute('aria-label'))).toEqual(['Open', 'In progress', 'Waiting', 'Done', 'Dropped'])
    expect(inColumn(page, 'Open')).toEqual(['late', 'personal:gift', 'today', 'soon', 'none'])
    expect(inColumn(page, 'Done')).toEqual(['ended'])
    expect(column(page, 'Dropped').textContent).toContain('Nothing dropped in the last 7 days.')
    expect(card(page, 'none').textContent).toContain('1 of 2 subtasks')
    expect(card(page, 'none').textContent).toContain('low priority')
    expect(card(page, 'waits').textContent).toContain('for the DBA team')
    expect(card(page, 'ended').textContent).toContain('done yesterday')
    expect(card(page, 'late').getAttribute('aria-label')).toBe('Task late, open, due 4 days late')
    expect(card(page, 'late').getAttribute('href')).toBe('/l/acme/tasks/late')
  })
  it('moves a card with the keys: Space, the arrows, Space', async () => {
    const page = await show()
    card(page, 'today').focus()
    await page.press(' ')
    expect(page.the('[role=status] .moving', '').textContent).toContain('Moving “Task today” from Open to Open.')
    await page.press('ArrowRight')
    await page.press('ArrowRight')
    expect(page.the('.moving', '').textContent).toContain('from Open to Waiting.')
    expect(inColumn(page, 'Waiting')).toEqual(['today', 'waits'])
    expect(card(page, 'today').getAttribute('aria-label')).toBe('Task today, waiting, due today, picked up')
    expect(at()).toBe('today')
    expect(did(page)).toEqual([])
    await page.press('ArrowLeft')
    await page.press(' ')
    expect(did(page)).toEqual([['tasks/status', { status: 'in_progress', tasks: ['today'] }]])
    expect(inColumn(page, 'In progress')).toEqual(['today', 'doing'])
    expect(page.all('.moving')).toEqual([])
    expect(at()).toBe('today')
    expect(notice(page)).toContain('“Task today” is in progress')
  })
  it('picks up no card that has the focus only because the one before it went', async () => {
    const page = await show()
    card(page, 'today').focus()
    page.answers[TASKS] = found(SOME.filter(({ id }) => id !== 'today'))
    while (page.all('.task-card[data-row=today]').length) await later(100)
    expect(at()).toBe('soon')
    await page.press(' ')
    expect(page.all('.moving')).toEqual([])
    await later(500)
    await page.press(' ')
    expect(page.the('.moving', '').textContent).toContain('Moving “Task soon”')
  })
  it('Esc puts a card back, and nothing was changed', async () => {
    const page = await show()
    card(page, 'today').focus()
    for (const key of [' ', 'ArrowRight', 'Escape']) await page.press(key)
    expect(inColumn(page, 'Open')).toContain('today')
    expect(at()).toBe('today')
    expect(did(page)).toEqual([])
    for (const key of [' ', ' ']) await page.press(key) // set down where it was
    expect(did(page)).toEqual([])
  })
  it('a card in the air goes back when something else is pressed with the mouse, and Tab does not leave it', async () => {
    const page = await show()
    card(page, 'today').focus()
    for (const key of [' ', 'ArrowRight', 'Tab']) await page.press(key)
    expect(page.all('.moving')).toHaveLength(1)
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await settled()
    expect(page.all('.moving')).toEqual([])
    expect(inColumn(page, 'Open')).toContain('today')
  })
  it('Esc puts a card back wherever the focus went meanwhile', async () => {
    const page = await show()
    card(page, 'today').focus()
    for (const key of [' ', 'ArrowRight']) await page.press(key)
    card(page, 'today').blur()
    await page.press('Escape')
    expect(page.all('.moving')).toEqual([])
    expect(inColumn(page, 'Open')).toContain('today')
    expect(did(page)).toEqual([])
  })
  it('a key that is held down picks a card up once, and does not set it down', async () => {
    const page = await show()
    card(page, 'today').focus()
    await page.press(' ')
    await page.press('ArrowRight')
    const held = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true, repeat: true })
    card(page, 'today').dispatchEvent(held)
    await settled()
    expect(held.defaultPrevented).toBe(true) // nor does the page scroll
    expect(page.all('.moving')).toHaveLength(1)
    expect(did(page)).toEqual([])
  })
  it('leaves the keys that are the browser’s or the page’s to them', async () => {
    const page = await show()
    card(page, 'late').focus()
    for (const keys of ['Ctrl+ArrowDown', 'Alt+ArrowRight', 'Shift+ArrowDown', 'Ctrl+ ']) await page.press(keys)
    expect(at()).toBe('late')
    expect(page.all('.moving')).toEqual([])
  })
  it('counts a card in the column it is over, also of those that do not all show', async () => {
    const old = over('new', 'done', '2026-12-20')
    const page = await show([], { [TASKS]: { ...found([task('x'), old]), counts: { acme: countsOf([task('x'), old], { open: 2, done: 5 }) } } })
    const heads = () => ['Open', 'In progress', 'Done'].map((name) => /\d+/.exec(column(page, name).textContent ?? '')?.[0])
    expect(heads()).toEqual(['3', '0', '6'])
    card(page, 'x').focus()
    for (const key of [' ', 'ArrowRight']) await page.press(key)
    expect(heads()).toEqual(['2', '1', '6'])
    for (const key of ['ArrowRight', 'ArrowRight']) await page.press(key)
    expect(heads()).toEqual(['2', '0', '7'])
  })
  it('is as it was left for a reader who comes back, before the server answers', async () => {
    const many = Array.from({ length: 9 }, (_, n) => task(`t${n}`, { due: `2027-01-0${n + 1}` }))
    const page = await show([...many, over('old', 'done', '2026-12-01')])
    await page.click(page.button('Show 4 more, due later'))
    await page.click(page.button('Show 1 from before'))
    await page.click(page.link('Task t3'))
    page.answers[TASKS] = () => new Promise(() => undefined)
    window.history.back()
    await vi.waitFor(async () => { await settled(); column(page, 'Open') })
    expect(inColumn(page, 'Open')).toHaveLength(9)
    expect(inColumn(page, 'Done')).toEqual(['old'])
    expect(page.of('/tasks').at(-1)?.query).toEqual({ closed: 'all' })
  })
  it('goes from card to card with the arrows, over an empty column', async () => {
    const page = await show(SOME.filter((one) => one.id !== 'waits'))
    card(page, 'late').focus()
    const went = []
    for (const key of ['ArrowDown', 'ArrowDown', 'ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowLeft', 'ArrowUp']) {
      await page.press(key)
      went.push(at())
    }
    expect(went).toEqual(['personal:gift', 'today', 'doing', 'ended', 'ended', 'doing', undefined])
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Find a task') // above the first card
    await page.press('ArrowDown')
    expect(at()).toBe('late')
  })
  it('asks what a card that was moved to Waiting waits for, and keeps it', async () => {
    const page = await show()
    card(page, 'today').focus()
    for (const key of [' ', 'ArrowRight', 'ArrowRight', ' ']) await page.press(key)
    expect(page.the('.ask', '').textContent).toContain('Waiting for what?')
    expect((document.activeElement as HTMLInputElement).placeholder).toBe('who, since when')
    await page.fill('Waiting for what?', 'the vendor')
    await page.press('Enter')
    expect(did(page).at(-1)).toEqual(['tasks/today/update', { waiting_for: 'the vendor' }])
    expect(page.all('.ask')).toEqual([])
    expect(at()).toBe('today')
    expect(card(page, 'today').textContent).toContain('for the vendor')
  })
  it('Esc leaves it empty, and one that says it already is not asked', async () => {
    const page = await show([task('a'), task('b', { waiting_for: 'x' })])
    card(page, 'a').focus()
    for (const key of [' ', 'ArrowRight', 'ArrowRight', ' ', 'Escape']) await page.press(key)
    expect(page.all('.ask')).toEqual([])
    expect(at()).toBe('a')
    card(page, 'b').focus()
    for (const key of [' ', 'ArrowRight', 'ArrowRight', ' ']) await page.press(key)
    expect(page.all('.ask')).toEqual([])
    expect(did(page)).toHaveLength(2)
  })
  it('does not lose what was typed for one when another is moved to Waiting, or the page is left', async () => {
    const page = await show([task('a'), task('b')])
    card(page, 'a').focus()
    for (const key of [' ', 'ArrowRight', 'ArrowRight', ' ']) await page.press(key)
    await page.fill('Waiting for what?', 'the vendor')
    card(page, 'b').focus()
    for (const key of [' ', 'ArrowRight', 'ArrowRight', ' ']) await page.press(key)
    expect(did(page)).toContainEqual(['tasks/a/update', { waiting_for: 'the vendor' }])
    await page.fill('Waiting for what?', 'the bank')
    await page.click(page.link('Artifacts'))
    expect(did(page)).toContainEqual(['tasks/b/update', { waiting_for: 'the bank' }])
  })
  it('moves a card with the mouse, and marks where it would go', async () => {
    const page = await show()
    const drag = async (element: HTMLElement, name: string) => {
      const event = new Event(name, { bubbles: true, cancelable: true })
      element.dispatchEvent(event)
      await settled()
      return event.defaultPrevented
    }
    expect(await drag(column(page, 'Done'), 'dragover')).toBe(false) // a file from elsewhere is none of its business
    await drag(card(page, 'today'), 'dragstart')
    expect(await drag(column(page, 'Done'), 'dragover')).toBe(true)
    expect(column(page, 'Done').classList.contains('over')).toBe(true)
    expect(inColumn(page, 'Open')).toContain('today') // until it is let go
    await drag(column(page, 'Done'), 'drop')
    await drag(card(page, 'today'), 'dragend')
    expect(did(page)).toEqual([['tasks/status', { status: 'done', tasks: ['today'] }]])
    expect(inColumn(page, 'Done')).toContain('today')
    expect(page.all('.over')).toEqual([])
    await drag(card(page, 'late'), 'dragstart')
    await drag(card(page, 'late'), 'dragend') // let go outside every column
    await drag(column(page, 'Done'), 'drop')
    expect(did(page)).toHaveLength(1)
  })
  it('puts a card back that could not be moved, and says why', async () => {
    const page = await show(SOME, { [`POST ${TASKS}/status`]: refused(409, 'TASK_BUSY', 'another change is being made', 'Try it again.') })
    card(page, 'today').focus()
    for (const key of [' ', 'ArrowRight', ' ']) await page.press(key)
    expect(notice(page)).toContain('Try it again.')
    expect(inColumn(page, 'Open')).toContain('today')
    expect(at()).toBe('today')
  })
  it('shows a card where it was put while that is being done, and does the next move after it', async () => {
    const waiting: ((answer: StatusSet) => void)[] = []
    const page = await show(SOME, { [`POST ${TASKS}/status`]: () => new Promise((done) => { waiting.push(done) }) })
    card(page, 'today').focus()
    for (const key of [' ', 'ArrowRight', ' ']) await page.press(key)
    expect(inColumn(page, 'In progress')).toContain('today')
    card(page, 'soon').focus()
    for (const key of [' ', 'ArrowRight', ' ']) await page.press(key)
    expect(inColumn(page, 'In progress')).toEqual(['today', 'soon', 'doing'])
    expect(did(page)).toHaveLength(1)
    waiting[0]?.(setTo('in_progress', ['today']))
    await settled()
    expect(did(page).map(([, body]) => (body as { tasks: string[] }).tasks)).toEqual([['today'], ['soon']])
    waiting[1]?.(setTo('in_progress', ['soon']))
    await settled()
    expect(at()).toBe('soon')
  })
  it('one of Personal’s is not picked up in a tenant', async () => {
    const page = await show()
    card(page, 'personal:gift').focus()
    await page.press(' ')
    expect(page.all('.moving')).toEqual([])
    expect(notice(page)).toContain('Personal’s is read-only in acme: open it in Personal.')
    expect(card(page, 'personal:gift').getAttribute('draggable')).toBe('false')
    expect(card(page, 'personal:gift').getAttribute('aria-label')).toContain('can’t be moved here')
  })
  it('shows the first of many, and the others when its reader asks', async () => {
    const page = await show(Array.from({ length: 9 }, (_, n) => task(`t${n}`, { due: `2027-01-0${n + 1}` })))
    expect(inColumn(page, 'Open')).toEqual(['t0', 't1', 't2', 't3', 't4'])
    expect(column(page, 'Open').textContent).toContain('Open9')
    await page.click(page.button('Show 4 more, due later'))
    expect(inColumn(page, 'Open')).toHaveLength(9)
  })
  it('a card set down among many still shows, with the focus', async () => {
    const page = await show([task('x', { status: 'in_progress' }), ...Array.from({ length: 9 }, (_, n) => task(`t${n}`, { due: `2027-01-0${n + 1}` }))])
    card(page, 'x').focus()
    for (const key of [' ', 'ArrowLeft', ' ']) await page.press(key)
    expect(inColumn(page, 'Open')).toEqual(['t0', 't1', 't2', 't3', 't4', 'x'])
    expect(at()).toBe('x')
  })
  it('shows what was closed in the last seven days, and asks for the others when its reader does', async () => {
    const old = [over('new', 'done', '2026-12-16'), over('old', 'done', '2026-12-01')]
    const page = await show([], { [TASKS]: ({ query }: Asked) => ({ ...found(query.closed ? old : old.slice(0, 1)), counts: { acme: countsOf(old) } }) })
    expect(inColumn(page, 'Done')).toEqual(['new'])
    expect(column(page, 'Done').textContent).toContain('Done2')
    await page.click(page.button('Show 1 from before'))
    expect(page.of('/tasks').at(-1)?.query).toEqual({ closed: 'all' })
    expect(inColumn(page, 'Done')).toEqual(['new', 'old'])
    expect(page.all('.column button')).toEqual([])
  })
  it('keeps the focus and what is typed when the server is asked again', async () => {
    const page = await show()
    card(page, 'today').focus()
    await later(10_000)
    expect(page.of('/tasks')).toHaveLength(2)
    expect(at()).toBe('today')
    for (const key of [' ', 'ArrowRight']) await page.press(key)
    await later(10_000)
    expect(inColumn(page, 'In progress')).toContain('today')
    expect(at()).toBe('today')
  })
  it('of an archived tenant has its own tasks beside Personal’s, moves none, and says so', async () => {
    const { found: said } = REAL.archived_tasks
    const [own, gift] = ['Hand over the ledger', 'Buy a gift'].map((title) => said.tasks.find((one) => one.title.endsWith(title))?.id ?? '')
    if (!own || !gift) throw new Error('it has both')
    const levels = [...START.levels, { ...START.levels[1], name: 'gamma', number: 4, status: 'archived' }]
    const page = await open('/l/gamma/tasks', { '/api/start': { ...START, levels }, '/api/levels/gamma/tasks': said })
    expect(page.text).toContain('gamma is archived: nothing in it can be changed until you run toft tenant unarchive gamma')
    expect(page.text).not.toContain('Drag a card')
    const next = page.the('section[aria-label=Next]', '')
    expect(next.textContent).toContain('Hand over the ledger')
    expect([...next.querySelectorAll('.lock')]).toEqual([])
    expect(next.querySelector('input')?.title).toContain('gamma is archived')
    const locked = () => page.all('main .lock').map((e) => e.closest('[data-row]')?.getAttribute('data-row'))
    expect(locked()).toEqual([gift])
    card(page, own).focus()
    await page.press(' ')
    expect(page.all('.moving')).toEqual([])
    await page.press('Alt+N')
    expect(page.all('dialog')).toEqual([])
    await page.click(page.the('button', 'List'))
    expect(locked()).toEqual([gift])
    await page.click(page.the('label.check', 'Personal').querySelector('input') as HTMLElement)
    expect(rows(page)).toEqual([own])
    expect(page.asked.filter((a) => a.method === 'POST' && !a.path.endsWith('/visit'))).toEqual([])
  })
})

describe('the filters', () => {
  it('leave the tasks they say, on the board and in the list, and the way back to all', async () => {
    const page = await show()
    await page.type('Find a task', 'SOO task')
    expect(page.all('.task-card').map((e) => e.dataset.row)).toEqual(['soon'])
    await page.press('Alt+X')
    expect(page.all('.task-card')).toHaveLength(8)
    await page.fill('Priority', 'high')
    expect(page.all('.task-card').map((e) => e.dataset.row)).toEqual(['late'])
    await page.press('Alt+X')
    await page.click(page.the('.choice', 'Late').querySelector('input') as HTMLElement)
    expect(page.all('.task-card').map((e) => e.dataset.row)).toEqual(['late', 'sub', 'personal:gift']) // a subtask too
    await page.press('Alt+B')
    expect(rows(page)).toEqual(['late', 'sub', 'personal:gift'])
    expect(window.location.search).toBe('?due=late&show=list')
    await page.press('Alt+X')
    expect(window.location.search).toBe('?show=list')
  })
  it('have a task that waits until today not among those due today, as Next has it, but in this week', async () => {
    const page = await show([task('mine', { due: TODAY }), task('waits', { status: 'waiting', due: TODAY, waiting_for: 'Bo' })], {}, '?show=list')
    const pick = (name: string) => page.click(page.the('.choice', name).querySelector('input') as HTMLElement)
    expect(page.the('section[aria-label=Next]', '').textContent).toContain('1 due today, 1 to chase')
    expect([page.the('.choice', 'Today').textContent, page.the('.choice', 'This week').textContent]).toEqual(['Today1', 'This week2'])
    await pick('Today')
    expect(rows(page)).toEqual(['mine'])
    await pick('This week')
    expect(rows(page)).toEqual(['mine', 'waits'])
  })
  it('have a task that waits among the late in no list, and its card says since when it is to chase', async () => {
    const waits = task('past', { status: 'waiting', due: '2026-12-18', waiting_for: 'Bo' })
    const page = await show([...SOME, waits])
    expect(card(page, 'past').getAttribute('aria-label')).toBe('Task past, waiting, to chase since Fri 18 Dec')
    expect(card(page, 'past').querySelector('.due-today')?.textContent).toBe('to chase since Fri 18 Dec')
    await page.press('Alt+B')
    expect(page.the('tr[data-row=past]', '').textContent).toContain('to chase since Fri 18 Dec')
    expect(page.all('td.high').map((e) => e.textContent)).toEqual(['4 days late', '1 day late'])
    await page.click(page.the('.choice', 'Late').querySelector('input') as HTMLElement)
    expect(rows(page)).toEqual(['late', 'sub', 'personal:gift'])
  })
  it('leave each column the count of what it shows', async () => {
    const page = await show(SOME, { [TASKS]: found(SOME, { done: 40 }) })
    expect(column(page, 'Done').textContent).toContain('Done41')
    await page.fill('Priority', 'high')
    expect(column(page, 'Open').textContent).toContain('Open1')
    expect(column(page, 'Done').textContent).toContain('Done0None matches.')
    expect(page.all('.column button')).toEqual([])
  })
  it('say how many each leaves', async () => {
    const page = await show()
    expect(page.all('.choices .choice').map((e) => (e.textContent ?? '').trim())).toEqual(['All7', 'Late3', 'Today1', 'This week2', 'No date1'])
  })
  it('that leave none say so', async () => {
    const page = await show([task('a')], {}, '?due=late')
    expect(page.the('.empty', '').textContent).toBe('Nothing is late')
    await page.type('Find a task', 'zz')
    expect(page.the('.empty', '').textContent).toBe('No task matches these filters')
  })
  it('by a text look at every task there ever was', async () => {
    const page = await show()
    expect(page.of('/tasks').at(-1)?.query).toEqual({})
    await page.type('Find a task', 'x')
    expect(page.of('/tasks').at(-1)?.query).toEqual({ closed: 'all' })
  })
  it('lead with ↓ to a task that was closed long ago, once the server has said it', async () => {
    const old = over('zebra', 'done', '2025-01-02')
    const page = await show([task('a')], { [TASKS]: async ({ query }: Asked) => { await new Promise((ok) => setTimeout(ok, 200)); return found(query.closed ? [task('a'), old] : [task('a')]) } }, '?show=list')
    await later(300)
    await page.fill('Find a task', 'zebra')
    await page.press('ArrowDown')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Find a task')
    await later(300)
    expect(document.activeElement?.closest<HTMLElement>('[data-row]')?.dataset.row).toBe('zebra')
  })
  it('that leave many show the first of them', async () => {
    const page = await show(Array.from({ length: 60 }, (_, n) => task(`t${n}`)), {}, '', { text: 'task' })
    expect(inColumn(page, 'Open')).toHaveLength(50)
    await page.click(page.button('Show 10 more'))
    expect(inColumn(page, 'Open')).toHaveLength(60)
  })
  it('hide Personal’s, also from the counts', async () => {
    const page = await show()
    expect(column(page, 'Open').textContent).toContain('Open5')
    await page.click(page.the('.check', 'Personal’s').querySelector('input') as HTMLElement)
    expect(inColumn(page, 'Open')).not.toContain('personal:gift')
    expect(column(page, 'Open').textContent).toContain('Open4')
  })
  it('of tasks that are more than one answer holds say so', async () => {
    const page = await show(SOME, { [TASKS]: { ...found(SOME), total: 2500 } })
    expect(page.text).toContain('These are the first 9 of 2,500')
    expect(page.text).toContain('toft --tenant acme work list --status all --title WORDS')
  })
})

describe('the list', () => {
  const list = (tasks = SOME, more: Answers = {}) => show(tasks, more, '?show=list')
  it('has a row for each, what is to do first', async () => {
    const page = await list()
    expect(rows(page)).toEqual(['late', 'personal:gift', 'today', 'soon', 'waits', 'doing', 'none', 'ended'])
    const cells = [...page.the('table.tasks tbody tr[data-row=today]', '').querySelectorAll('td')].map((e) => e.textContent?.trim())
    expect(cells).toEqual(['', 'Task today', 'open', 'today', 'normal', 'every Tue'])
    expect(page.text).toContain('8 tasks shown.')
  })
  it('gives several one status: first what it would change, then the change', async () => {
    const dry = { ...setTo('done', ['today']), unchanged: 1 }
    dry.tasks = [...setTo('done', ['today'], { next_due: '2026-12-29' }).tasks, { ...setTo('done', ['ended'], { was: 'done', changes: false }).tasks[0] as StatusSet['tasks'][number] }]
    const answers = server(SOME)
    const real = answers[`POST ${TASKS}/status`] as (asked: Asked) => unknown
    const page = await list(SOME, { ...answers, [`POST ${TASKS}/status`]: (asked: Asked) => ((asked.body as { dry_run?: boolean }).dry_run ? dry : real(asked)) })
    await tick(page, 'Select Task today')
    await tick(page, 'Select Task ended')
    expect(page.the('.picked', '').textContent).toContain('2 tasks selected')
    const to = page.the('.picked select', '') as HTMLSelectElement
    to.value = 'done'
    to.dispatchEvent(new Event('change', { bubbles: true }))
    await page.press('Alt+W')
    expect(did(page)).toEqual([['tasks/status', { status: 'done', tasks: ['today', 'ended'], seen: { today: 1, ended: 1 }, dry_run: true }]])
    expect(page.the('.picked', '').textContent).toContain('1 task would change, 1 would not. Nothing is changed yet.')
    expect(page.all('.would li').map((e) => e.textContent)).toEqual(['Task todayopen → done, and makes the next one, due Tue 29 Dec', 'Task endedstays: it is done already'])
    expect(page.button('Change 1 task')).toBeTruthy()
    await page.press('Alt+K')
    expect(did(page).at(-1)).toEqual(['tasks/status', { status: 'done', tasks: ['today'], seen: { today: 1 } }])
    expect(page.all('.picked')).toEqual([])
    expect((document.activeElement as HTMLElement).getAttribute('aria-label')).toBe('Select every task shown')
  })
  const turnTo = async (page: Page, what: string) => page.click(page.the('.picked .segments button', what))
  const press = async (page: Page, name: string) => page.click([...page.the('.picked', '').querySelectorAll('button')].find((e) => e.textContent?.startsWith(name)) as HTMLElement)
  it('gives several a day that is pressed or typed, and says first what it would change', async () => {
    const answer = REAL.many.dry
    const page = await list(SOME, { [`POST ${TASKS}/due`]: ({ body }: Asked) => ((body as { dry_run?: boolean }).dry_run ? answer : dueTo('2026-12-28', ['today', 'late'])) })
    for (const name of ['late', 'today', 'ended']) await tick(page, `Select Task ${name}`)
    await turnTo(page, 'Day')
    for (const keys of ['Alt+W', 'Alt+K']) await page.press(keys)
    expect(did(page)).toEqual([])
    expect(page.the('.picked button', 'See what would change').textContent).toContain('Say which day first')
    await press(page, 'Next Monday')
    expect(page.all('.picked .chip[aria-current=true]').map((e) => e.textContent?.slice(0, 11))).toEqual(['Next Monday'])
    await page.press('Alt+W')
    const seen = { today: 1, late: 1, ended: 1 }
    expect(did(page)).toEqual([['tasks/due', { due: 'next week', tasks: ['late', 'today', 'ended'], seen, dry_run: true }]])
    expect(page.the('.picked', '').textContent).toContain('2 tasks would change, 1 would not. Nothing is changed yet.')
    expect(page.all('.would li').map((e) => e.textContent)).toEqual([
      'Time a full loadFri 24 Jan 2031 → Tue 28 Jan 2031', 'Look at the alertsMon 6 Jan 2031 → Mon 3 Feb 2031, as it repeats every Mon', 'Order the disksstays: done',
    ])
    expect(page.the('.picked button', 'Change 2 tasks')).toBeTruthy() // as the dry run says
    await page.fill('Set the day to: another day', '28 Dec')
    expect(page.all('.would')).toEqual([]) // it was of another day
    expect(page.all('.picked .chip[aria-current=true]')).toEqual([])
    expect(page.button('Change 2 tasks')).toBeTruthy() // the one that is done takes none
    await page.press('Enter')
    expect(did(page).at(-1)).toEqual(['tasks/due', { due: '28 Dec', tasks: ['late', 'today'], seen: { today: 1, late: 1 } }])
    expect(notice(page)).toContain('2 tasks are due Mon 28 Dec (work.set_due).')
    expect(page.all('.picked')).toEqual([])
  })
  it('changes none when the dry run says that none would change', async () => {
    const none = { ...dueTo('2026-12-18', ['late']), changed: 0, unchanged: 1, undo: null, runs_made: [] }
    const page = await list(SOME, { [`POST ${TASKS}/due`]: none })
    await tick(page, 'Select Task late')
    await turnTo(page, 'Day')
    await page.fill('Set the day to: another day', '18 Dec 2026')
    expect(page.the('.picked button', 'Change 1 task').textContent).not.toContain('None of them')
    await page.press('Alt+W')
    expect(page.the('.picked button', 'Change 0 tasks').textContent).toContain('None of them would change')
    await page.press('Alt+K')
    ;(page.the('.picked input', '') as HTMLInputElement).focus()
    await page.press('Enter') // no way around what the button says
    expect(did(page)).toHaveLength(1)
  })
  it('says of a dry run nothing more once another thing is to be set', async () => {
    const page = await list()
    await tick(page, 'Select Task late')
    await page.press('Alt+W')
    expect(page.all('.would')).toHaveLength(1)
    await turnTo(page, 'Priority')
    expect(page.all('.would')).toEqual([])
  })
  it('still shows the day it would give after a look at another thing to set', async () => {
    const page = await list()
    await tick(page, 'Select Task late')
    await turnTo(page, 'Day')
    await page.fill('Set the day to: another day', '28 Dec')
    await page.fill('Set the day to: another day', '') // it is taken back
    expect(page.the('.picked button', 'Change 0 tasks').textContent).toContain('Say which day first')
    await page.fill('Set the day to: another day', '28 Dec')
    await press(page, 'Tomorrow') // it is one or the other
    expect((page.the('.picked input', '') as HTMLInputElement).value).toBe('')
    await page.fill('Set the day to: another day', '28 Dec')
    await turnTo(page, 'Priority')
    await turnTo(page, 'Day')
    expect((page.the('.picked input', '') as HTMLInputElement).value).toBe('28 Dec')
    await press(page, 'Today')
    await turnTo(page, 'Status')
    await turnTo(page, 'Day')
    expect((page.the('.picked input', '') as HTMLInputElement).value).toBe('')
    expect(page.the('.picked .chip[aria-current=true]', '').textContent).toContain('Today')
  })
  it('takes the day from several', async () => {
    const page = await list(SOME, { [`POST ${TASKS}/due`]: dueTo(null, ['late', 'today']) })
    for (const name of ['late', 'today']) await tick(page, `Select Task ${name}`)
    await turnTo(page, 'Day')
    await press(page, 'No date')
    await page.press('Alt+K')
    expect(did(page).at(-1)?.[1]).toMatchObject({ due: 'none' })
    expect(notice(page)).toContain('2 tasks have no due date now (work.set_due).')
  })
  it('gives several a priority, but for those that have it', async () => {
    const answer: PrioritySet = { priority: 'high', changed: 1, unchanged: 0, left: 0, ...madeBy(RUN), tasks: [{ id: 'today', title: 'Task today', was: 'normal', priority: 'high', changes: true, why: null }] }
    const page = await list(SOME, { [`POST ${TASKS}/priority`]: answer })
    await tick(page, 'Select Task late')
    await turnTo(page, 'Priority')
    expect(page.the('.picked button', 'Change 0 tasks').textContent).toContain('Each is high already')
    await tick(page, 'Select Task today')
    await page.press('Alt+K')
    expect(did(page)).toEqual([['tasks/priority', { priority: 'high', tasks: ['today'], seen: { today: 1 } }]])
    expect(notice(page)).toContain('The priority of “Task today” is high (work.set_priority).')
    const both = { ...answer, changed: 2, tasks: [...answer.tasks, ...answer.tasks] }
    expect(saidOfMany(both, TODAY)).toBe('2 tasks have the priority high (work.set_priority).')
  })
  it('tells which changed meanwhile, as they were ticked, and keeps them ticked as they are now', async () => {
    let now = SOME
    const left = { ...dueTo('2026-12-28', ['today']), left: 2, warnings: [{ code: 'TASKS_LEFT', message: '2 tasks were left as they are: changed meanwhile', hint: 'See them.' }] }
    left.tasks = [...left.tasks, ...['late', 'soon'].map((id) => ({ id, title: `Task ${id}`, was: '2027-01-04', due: '2027-01-04', repeats: null, changes: false, why: 'changed meanwhile' }))]
    const page = await list(SOME, { [TASKS]: () => found(now), [`POST ${TASKS}/due`]: left })
    for (const name of ['late', 'today', 'soon']) await tick(page, `Select Task ${name}`)
    now = SOME.map((one) => (one.id === 'late' ? { ...one, due: '2027-01-04', edit: 7 } : one.id === 'soon' ? { ...one, status: 'done', closed_at: '2026-12-22T03:00:00.000+00:00', edit: 3 } : one))
    await later(10_500) // the list is asked again: what was ticked is what was seen then
    await turnTo(page, 'Day')
    await press(page, 'Today')
    await page.press('Alt+K')
    expect(did(page).at(-1)?.[1]).toMatchObject({ seen: { late: 1, today: 1 } })
    expect(notice(page)).toContain('“Task today” is due Mon 28 Dec (work.set_due). Left as they are: “Task late”, “Task soon”.')
    expect(notice(page)).toContain('changed meanwhile')
    await later(7000)
    expect(notice(page)).toContain('Left as they are') // it stays until it is read
    expect(notice(page)).toContain('Undo')
    expect(page.the('.picked', '').textContent).toContain('1 task selected')
    await later(500)
    await page.press('Alt+K')
    expect(did(page).at(-1)?.[1]).toMatchObject({ tasks: ['late'], seen: { late: 7 } })
  })
  it('says that nothing changed when each was left, and offers no Undo', async () => {
    const none = { ...dueTo('2026-12-28', []), left: 1, undo: null, runs_made: [] }
    none.tasks = [{ id: 'late', title: 'Task late', was: null, due: null, repeats: null, changes: false, why: 'changed meanwhile' }]
    const page = await list(SOME, { [`POST ${TASKS}/due`]: none })
    await tick(page, 'Select Task late')
    await turnTo(page, 'Day')
    await press(page, 'Today')
    await page.press('Alt+K')
    expect(notice(page)).toContain('Nothing changed. Left as it is: “Task late”.')
    expect(notice(page)).not.toContain('Undo')
    expect(notice(page)).not.toContain('so already')
  })
  it('a dry run says nothing of others that were picked since', async () => {
    let done: (answer: StatusSet) => void = () => undefined
    const page = await list(SOME, { [`POST ${TASKS}/status`]: () => new Promise<StatusSet>((answer) => { done = answer }) })
    await tick(page, 'Select Task today')
    await page.press('Alt+W')
    await tick(page, 'Select Task late')
    done(setTo('waiting', ['today']))
    await settled()
    expect(page.all('.would')).toEqual([])
  })
  it('keeps those ticked that a filter hides, and changes them not', async () => {
    const page = await list()
    const isTicked = (name: string) => (page.the('input[type=checkbox]', `Select Task ${name}`) as HTMLInputElement).checked
    for (const name of ['late', 'today']) await tick(page, `Select Task ${name}`)
    await page.fill('Priority', 'high')
    expect(page.the('.picked', '').textContent).toContain('1 task selected') // what shows is what a change is for
    expect(page.the('.picked', '').textContent).toContain('1 more stays ticked, but does not show: it is not changed.')
    await page.press('Alt+K')
    expect(did(page).at(-1)?.[1]).toMatchObject({ tasks: ['late'] })
    expect(page.all('.picked')).toEqual([])
    expect((document.activeElement as HTMLElement).getAttribute('aria-label')).toBe('Select every task shown')
    for (let i = 0; i < 2; i += 1) await tick(page, 'Select every task shown') // it is of what shows, too
    await page.press('Alt+X')
    expect([isTicked('late'), isTicked('today')]).toEqual([false, true])
    expect(page.the('.picked', '').textContent).toContain('1 task selected')
    await page.fill('Priority', 'high')
    await tick(page, 'Select Task late')
    await page.press('Alt+C')
    await page.press('Alt+X')
    expect(page.all('.picked')).toEqual([]) // none is none
  })
  it('keeps one ticked that was left, also when it goes behind the rows that show', async () => {
    const many = Array.from({ length: 201 }, (_, n) => task(`t${n}`))
    let now = many
    const left = { ...dueTo('2026-12-28', []), left: 1, undo: null, tasks: [{ id: 't0', title: 'Task t0', was: null, due: null, repeats: null, changes: false, why: 'changed meanwhile' }] }
    const page = await list(many, { [TASKS]: () => found(now), [`POST ${TASKS}/due`]: () => { now = many.map((one) => (one.id === 't0' ? { ...one, priority: 'low', edit: 5 } : one)); return left } })
    await tick(page, 'Select Task t0')
    await turnTo(page, 'Day')
    await press(page, 'Today')
    await page.press('Alt+K')
    await later(500)
    expect(rows(page)).not.toContain('t0')
    await page.click(page.button('Show more'))
    expect((page.the('input[type=checkbox]', 'Select Task t0') as HTMLInputElement).checked).toBe(true)
    await page.press('Alt+K')
    expect(did(page).at(-1)?.[1]).toMatchObject({ tasks: ['t0'], seen: { t0: 5 } })
  })
  it('says of each how it was when all were picked', async () => {
    const page = await list([task('late', { due: '2026-12-18', edit: 4 }), task('none', { edit: 9 })])
    await tick(page, 'Select every task shown')
    await page.press('Alt+K')
    expect(did(page).at(-1)?.[1]).toMatchObject({ seen: { late: 4, none: 9 } })
  })
  it('picks all it may change, and none again', async () => {
    const page = await list()
    await tick(page, 'Select every task shown')
    expect(page.the('.picked', '').textContent).toContain('7 tasks selected') // Personal's can't be
    await page.press('Alt+C')
    expect(page.all('.picked')).toEqual([])
    expect((page.the('input[type=checkbox]', 'Select Task gift') as HTMLInputElement).disabled).toBe(true)
  })
  it('a refused change keeps what was picked', async () => {
    const page = await list(SOME, { [`POST ${TASKS}/status`]: refused(409, 'TASK_BUSY', 'busy', 'Try it again.') })
    await tick(page, 'Select Task today')
    await page.press('Alt+K')
    expect(page.the('.picked', '').textContent).toContain('1 task selected')
    expect(notice(page)).toContain('Try it again.')
  })
  it('shows the first two hundred, and more when it is asked', async () => {
    const page = await list(Array.from({ length: 250 }, (_, n) => task(`t${n}`)))
    expect(rows(page)).toHaveLength(200)
    expect(page.text).toContain('The first 200 tasks of 250.')
    await page.click(page.button('Show more'))
    expect(rows(page)).toHaveLength(250)
  })
  it('changes no more at once than one call takes, and says so', async () => {
    const page = await list(Array.from({ length: 501 }, (_, n) => task(`t${n}`)))
    await page.click(page.button('Show more'))
    await page.click(page.button('Show more'))
    await tick(page, 'Select every task shown')
    for (const name of ['See what would change', 'Change 501 tasks']) expect(page.the('.picked button', name).textContent).toContain('At most 500 at once')
    for (const keys of ['Alt+W', 'Alt+K']) await page.press(keys)
    expect(did(page)).toEqual([])
    await tick(page, 'Select Task t0')
    await page.press('Alt+W')
    expect(did(page)).toHaveLength(1)
  })
  it('has those closed before when they are asked for', async () => {
    const old = [over('new', 'done', '2026-12-16'), over('old', 'dropped', '2026-12-01')]
    const page = await list([], { [TASKS]: ({ query }: Asked) => ({ ...found(query.closed ? old : old.slice(0, 1)), counts: { acme: countsOf(old) } }) })
    expect(rows(page)).toEqual(['new'])
    await page.click(page.button('Show 1 closed before'))
    expect(rows(page)).toEqual(['new', 'old'])
  })
})

describe('a new task', () => {
  const FIELD = { flag: '', required: false, default: null, help: '', choices: [], secret: false, confirm: false, asked: false, names: false, names_need: [], names_typed: false, kind: 'text' }
  const FORM = {
    name: 'work.create', usage: '', help: 'Make a task.', about: '', tier: 'S1', does: 'changes', in: 'main', dry_run: false,
    fields: [{ ...FIELD, name: 'title', required: true, asked: true }, { ...FIELD, name: 'due' }, { ...FIELD, name: 'priority' }, { ...FIELD, name: 'parent' }],
  }
  it('needs its title, shows its day and priority too, and says what was added', async () => {
    const page = await show(SOME, {
      [`${LEVEL}/commands/work.create`]: FORM,
      [`POST ${LEVEL}/commands/work.create/start`]: { problems: [], asks: [], started: 'S1' },
      [`${LEVEL}/started/S1`]: { operation: 'work.create', ended: true, run_id: RUN, status: 'success', errors: [], warnings: [], report: { title: 'Reply', due: '2026-12-25' }, ...madeBy(RUN) },
    })
    page.button('New task…').focus()
    await page.press('Alt+N')
    expect(page.all('dialog .param').map((e) => e.querySelector('b')?.textContent)).toEqual(['title', 'due', 'priority'])
    await page.fill('title', 'Reply')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(did(page)[0]?.[1]).toMatchObject({ params: { title: 'Reply' } })
    expect(notice(page)).toContain('Added “Reply”, due Fri 25 Dec (work.create).')
    expect(notice(page)).toContain('Undo')
    expect(focused()).toContain('New task')
  })
})

describe('the initiatives of tasks', () => {
  const IN = { initiatives: ['Billing'], initiative_ids: ['I'] }
  const some = [
    task('a', IN), task('b', { initiatives: ['Billing', 'Audit'], initiative_ids: ['I', 'J'] }), task('c'),
    task('sub', { ...IN, part_of: 'Task c', parent_id: 'c' }), mine('d', { initiatives: ['personal:Garden'], initiative_ids: ['personal:G'] }),
  ]
  const options = (page: Page) => [...page.the('select', 'Initiative').querySelectorAll('option')].map((e) => e.textContent)
  it('are on a card, and in a line of the list', async () => {
    const page = await show(some)
    expect(card(page, 'b').textContent).toContain('Billing, Audit')
    expect(card(page, 'personal:d').textContent).toContain('Garden')
    expect(card(page, 'personal:d').textContent).not.toContain('personal:')
    await page.press('Alt+B')
    expect(page.the('table.tasks tr[data-row=b]', '').textContent).toContain('Billing, Audit')
  })
  it('are a filter, which shows a subtask that belongs to one itself, and asks for the closed ones too', async () => {
    const page = await show(some)
    expect(options(page)).toEqual(['Any initiative', 'Audit', 'Billing', 'Garden'])
    await page.fill('Initiative', 'I')
    expect(inColumn(page, 'Open')).toEqual(['a', 'b', 'sub'])
    expect(window.location.search).toBe('?initiative=I')
    await page.click(page.the('.choice', 'Late').querySelector('input') as HTMLElement)
    expect(page.text).toContain('No task matches these filters') // another one may have some that are
    expect(page.the('.empty', '').textContent).not.toContain('Nothing is late')
    expect(page.of('/tasks').at(-1)?.query).toEqual({ closed: 'all' })
    await page.press('Alt+X')
    expect(inColumn(page, 'Open')).toEqual(['a', 'b', 'c', 'personal:d'])
  })
  it('stay picked while no task is in it, and are no filter where there is none', async () => {
    const page = await show([task('a')], {}, '?initiative=GONE')
    expect(options(page)).toEqual(['Any initiative', 'One that has no task here'])
    expect(page.text).toContain('No task matches these filters')
    close()
    const none = await show([task('a')])
    expect(none.all('select[aria-label=Initiative]')).toEqual([])
  })
})

it('Global says how many are open, late and to chase in each level, and no title', async () => {
  const page = await open('/global/tasks', {
    [`${LEVEL}/tasks/counts`]: { open: 1200, in_progress: 1, waiting: 2, done: 9, dropped: 0, late: 2, today: 1, to_chase: 1000 },
  })
  expect(page.the('.level', 'acme').textContent).toMatch(/1,203 open, 2 late, 1,000 to chase$/)
  expect(page.the('.level', 'borealis').textContent).toMatch(/0 open$/)
  expect(page.the('.level', 'acme').getAttribute('href')).toBe('/l/acme/tasks')
  expect(page.asked.filter((a) => /\/tasks$/.test(a.path))).toEqual([])
})
