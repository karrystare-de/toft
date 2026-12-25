// A line that adds a task, on a task's page and an initiative's: what the server reads at its end
// shows as chips while one types, and one press puts each back into the title. The clock says
// Tuesday 22 December 2026.
import { afterEach, describe, expect, it } from 'vitest'
import { dueText, saidOfAdded, saidOfRead } from '../src/screens/tasks/tasks'
import { initiativeOf, REAL, taskOf } from './answers'
import { type Answers, type Asked, close, focused, later, open, refused, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const RUN = '01JF3ZK8Q2N4V6W8Y0A2C4E6G9'
const TODAY = '2026-12-22'
const LINE = 'Time a full load 2031-01-24 !high #oracle'
const task = taskOf('with_subtasks')
const FIELD = 'Add a subtask'

type Page = Awaited<ReturnType<typeof open>>
/** What the server reads: `kept` when the day was put back. */
const read = ({ body }: Asked) => ((body as { keep: string[] }).keep.length ? REAL.many.kept : REAL.many.read)
const show = (more: Answers = {}) => open(`/l/acme/tasks/${task.id}`, {
  [`${LEVEL}/tasks/${task.id}`]: task, [`${LEVEL}/artifacts/words`]: REAL.words,
  [`POST ${LEVEL}/tasks/line`]: read, [`POST ${LEVEL}/tasks/add`]: { ...REAL.many.added, undo: RUN }, ...more,
})
const field = (page: Page, label = FIELD) => page.the(`input[aria-label="${label}"]`, '') as HTMLInputElement
const chips = (page: Page) => page.all('.read-chip .chip-name').map((e) => e.textContent)
const lines = (page: Page) => page.of('/tasks/line', 'POST').map((a) => a.body)
const added = (page: Page) => page.of('/tasks/add', 'POST').map((a) => a.body)
const notice = (page: Page) => page.all('.notice').map((e) => e.textContent).join()
/** Type, and stop for a moment. */
async function typed(page: Page, text: string, label = FIELD): Promise<void> {
  await page.fill(label, text)
  await later(200)
}

describe('the words', () => {
  it('say what was read, and what it came to', () => {
    expect(REAL.many.read.read.map((one) => saidOfRead(one as Parameters<typeof saidOfRead>[0], TODAY))).toEqual(['Due Fri 24 Jan 2031', 'High priority', '#oracle'])
    expect(saidOfAdded({ title: 'Ask', due: '2026-12-25', priority: 'low', tags: ['a', 'b/c'] }, TODAY)).toBe('Added “Ask”, due Fri 25 Dec, low priority, #a, #b/c (work.add).')
    const next = '2027-12-21' // a year is said when it is another one than today's
    expect([saidOfAdded({ title: 'Ask', due: next, priority: 'normal', tags: [] }, TODAY), dueText({ status: 'open', due: next }, TODAY)]).toEqual(['Added “Ask”, due Tue 21 Dec 2027 (work.add).', 'Tue 21 Dec 2027'])
    expect(saidOfAdded({ title: 'Ask', due: null, priority: 'normal', tags: [] }, TODAY)).toBe('Added “Ask” (work.add).')
  })
})

describe('a line that adds a task', () => {
  it('says what it reads before anything is typed, and shows it as one types', async () => {
    const page = await show()
    const place = page.the('.read-off', '')
    expect(place.textContent).toContain('A day, !high and #tags at the end of the line are read.')
    await page.fill(FIELD, LINE)
    expect(lines(page)).toEqual([]) // not at each letter
    await later(200)
    expect(lines(page)).toEqual([{ line: LINE, keep: [] }])
    expect(chips(page)).toEqual(['Due Fri 24 Jan 2031', 'High priority', '#oracle'])
    expect(page.the('.read-off [role=status]', '').textContent).toContain('Due Fri 24 Jan 2031, High priority, #oracle')
    expect(page.all('.read-chip.is-high')).toHaveLength(1)
    expect(page.the('.read-off', '')).toBe(place) // it stands where it stood: nothing moves
    expect(field(page).value).toBe(LINE)
    expect(added(page)).toEqual([])
  })
  it('puts one back at one press, and leaves the line and the cursor as they were', async () => {
    const page = await show()
    await typed(page, LINE)
    field(page).setSelectionRange(4, 7)
    const chip = page.the('.read-chip', 'Due Fri 24 Jan 2031')
    chip.focus()
    await page.click(chip)
    expect(lines(page).at(-1)).toEqual({ line: LINE, keep: ['2031-01-24'] })
    expect(chips(page)).toEqual(['High priority', '#oracle'])
    expect(document.activeElement).toBe(field(page))
    expect([field(page).value, field(page).selectionStart, field(page).selectionEnd]).toEqual([LINE, 4, 7])
    await page.press('Enter')
    expect(added(page)).toEqual([{ line: LINE, keep: ['2031-01-24'], parent: task.id }])
  })
  it('adds what it says, tells it, and is free for the next', async () => {
    const page = await show()
    await typed(page, LINE)
    await page.press('Enter')
    expect(added(page)).toEqual([{ line: LINE, keep: [], parent: task.id }])
    expect(notice(page)).toContain('Added “Time a full load”, due Fri 24 Jan 2031, high priority, #oracle (work.add).')
    expect(notice(page)).toContain('Undo')
    expect([field(page).value, chips(page)]).toEqual(['', []])
    expect(document.activeElement).toBe(field(page))
    await later(1000)
    expect(lines(page)).toHaveLength(1) // nothing is asked of an empty field
  })
  it('reads words again that were put back, taken out and typed again', async () => {
    const page = await show()
    await typed(page, LINE)
    await page.click(page.the('.read-chip', 'Due Fri 24 Jan 2031'))
    await typed(page, 'Time a full load !high')
    expect(lines(page).at(-1)).toEqual({ line: 'Time a full load !high', keep: [] })
    await typed(page, LINE)
    expect(chips(page)).toHaveLength(3)
  })
  it('asks nothing of one word, as that is a title', async () => {
    const page = await show()
    await typed(page, 'fri')
    await typed(page, 'fri ')
    expect(lines(page)).toEqual([])
    await typed(page, LINE)
    await typed(page, 'Time')
    expect(chips(page)).toEqual([])
  })
  it('takes no late answer for what was typed since', async () => {
    const wait: ((answer: object) => void)[] = []
    const page = await show({ [`POST ${LEVEL}/tasks/line`]: () => new Promise((give) => { wait.push(give) }) })
    await typed(page, LINE)
    await typed(page, 'Time a full load')
    wait[1]?.({ title: 'Time a full load', read: [] })
    await settled()
    wait[0]?.(REAL.many.read)
    await settled()
    expect(chips(page)).toEqual([])
    await typed(page, `${LINE} `)
    await page.press('Enter') // before its answer is there
    wait[2]?.(REAL.many.read)
    await settled()
    expect(chips(page)).toEqual([])
  })
  it('that can’t be read is still added, and says nothing of it before', async () => {
    const page = await show({ [`POST ${LEVEL}/tasks/line`]: refused(503, 'CATALOG_BUSY', 'busy', 'Again.') })
    await typed(page, LINE)
    expect([chips(page), notice(page)]).toEqual([[], ''])
    await page.press('Enter')
    expect(added(page)).toHaveLength(1)
  })
  it('that is refused comes back with what was put back', async () => {
    const page = await show({ [`POST ${LEVEL}/tasks/add`]: refused(400, 'INVALID_PARAMS', 'a title is one line', 'Shorten it.') })
    await typed(page, LINE)
    await page.click(page.the('.read-chip', 'Due Fri 24 Jan 2031'))
    await page.press('Enter')
    await later(200)
    expect(field(page).value).toBe(LINE)
    expect(chips(page)).toEqual(['High priority', '#oracle'])
    expect(notice(page)).toContain('Shorten it.')
    await page.press('Enter')
    expect(added(page).at(-1)).toEqual({ line: LINE, keep: ['2031-01-24'], parent: task.id })
  })
  it('that is refused comes back before what was typed since', async () => {
    let answer: (one: unknown) => void = () => undefined
    const page = await show({ [`POST ${LEVEL}/tasks/add`]: () => new Promise((give) => { answer = give }) })
    await typed(page, 'Order the disks')
    await page.press('Enter')
    expect(field(page).value).toBe('')
    await typed(page, 'Call the shop')
    answer(refused(409, 'TASK_BUSY', 'busy', 'Again.'))
    await settled()
    expect(field(page).value).toBe('Order the disks Call the shop')
  })
  it('takes a title of the full length with its words behind it', async () => {
    expect(field(await show()).maxLength).toBe(400)
  })
  it('is the same on an initiative’s page, and by keyboard alone', async () => {
    const billing = initiativeOf('moving')
    const page = await open(`/l/acme/initiatives/${billing.id}`, {
      [`${LEVEL}/initiatives/${billing.id}`]: billing, [`POST ${LEVEL}/tasks/line`]: read, [`POST ${LEVEL}/tasks/add`]: { ...REAL.many.added, undo: RUN },
    })
    await page.press('Alt+S')
    expect(document.activeElement).toBe(field(page, 'Add a task to it'))
    await typed(page, LINE, 'Add a task to it')
    const chip = page.the('.read-chip', '#oracle')
    chip.focus()
    expect(focused()).toContain('put it back into the title')
    await page.click(chip) // Enter on it: a browser's own click
    await page.press('Alt+S')
    expect(added(page)).toEqual([{ line: LINE, keep: ['#oracle'], initiative: billing.id }])
    expect(notice(page)).toContain('(work.add)')
  })
})
