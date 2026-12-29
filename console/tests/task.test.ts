// A task's page: what it is, and each thing its owner may change of it, which is a run that Undo
// takes back. What is typed is kept at once, and never lost. The clock says 22 December 2026.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Whole } from '../src/screens/tasks/tasks'
import { REAL, setOf, taskOf } from './answers'
import { type Answers, type Asked, close, focused, later, madeBy, open, refused, settled, START } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const RUN = '01JF3ZK8Q2N4V6W8Y0A2C4E6G9'
const waiting = taskOf('waiting')
const parent = taskOf('with_subtasks')
const AT = (id: string) => `${LEVEL}/tasks/${encodeURIComponent(id)}`
const NO_DAY = refused(400, 'INVALID_PARAMS', '`due` is no day', 'Write it as 24 Dec.')

type Page = Awaited<ReturnType<typeof open>>
/** The page of a task whose changes show the next time it is asked for. */
async function show(task: Whole = waiting, more: Answers = {}): Promise<Page> {
  let now = task
  return open(`/l/acme/tasks/${encodeURIComponent(task.id)}`, {
    [AT(task.id)]: () => now,
    [`${LEVEL}/artifacts/words`]: REAL.words,
    [`POST ${AT(task.id)}/update`]: ({ body }: Asked) => {
      const asked = body as Record<string, string>
      if (asked.title) now = { ...now, title: asked.title }
      if (asked.due) now = { ...now, due: asked.due === 'none' ? null : /^\d/.test(asked.due) ? asked.due : '2026-12-25' }
      if (asked.repeat) now = { ...now, repeat: asked.repeat === 'none' ? null : asked.repeat }
      return { ...REAL.tasks.renamed, title: now.title, due: now.due, repeats: now.repeat && 'every so often', ...madeBy(RUN) }
    },
    [`POST ${LEVEL}/tasks/status`]: ({ body }: Asked) => {
      const { status } = body as Pick<Whole, 'status'>
      now = { ...now, status }
      return { ...setOf('done'), status, tasks: setOf('done').tasks.map((one) => ({ ...one, title: now.title, status })) }
    },
    [`POST ${LEVEL}/tasks/add`]: ({ body }: Asked) => ({ title: (body as { line: string }).line, read: [], ...madeBy(RUN) }),
    [`POST ${LEVEL}/changes/${RUN}/undo`]: {},
    ...more,
  })
}
const did = (page: Page) => page.asked.filter((a) => a.method === 'POST' && !/\/visit$|\/drafts\//.test(a.path)).map((a) => [a.path.replace(`${LEVEL}/`, '').replace(/01K0*/, ''), a.body])
const notice = (page: Page) => page.all('.notice').map((e) => e.textContent).join()
const field = (page: Page, label: string) => page.the(`input[aria-label="${label}"]`, '') as HTMLInputElement
const part = (page: Page, name: string) => page.the(`.part[aria-label="${name}"]`, '')
/** What a button says, without its key and its tip. */
const said = (button: Element) => (button.textContent ?? '').replace(/Enter.*$/, '').trim()
const chip = (page: Page, of: string, name: string) => {
  const [found] = [...part(page, of).querySelectorAll('button')].filter((e) => said(e) === name)
  if (!found) throw new Error(`no ${name} in ${part(page, of).textContent}`)
  return found
}
const on = (page: Page, of: string) =>
  [...part(page, of).querySelectorAll('[aria-current=true], [aria-pressed=true]')].map(said)
const leave = async (input: HTMLElement) => {
  input.blur()
  await settled()
}

describe('a task’s page', () => {
  it('says what it is', async () => {
    const page = await show()
    expect(page.the('h1', '').textContent).toBe('Reply about <b>retention</b>')
    expect(page.all('h1 b')).toEqual([])
    expect(document.title).toBe('Reply about <b>retention</b> · acme · toft')
    expect(page.the('.crumbs', '').textContent).toBe('Tasks›Reply about <b>retention</b>')
    expect(page.the('section[aria-label=Description]', '').textContent).toContain('Waiting for the DBA team')
    expect([on(page, 'Status'), on(page, 'Priority'), on(page, 'Repeats')]).toEqual([['Waiting'], ['high'], ['does not repeat']])
    expect([field(page, 'Due').value, field(page, 'Waiting for').value]).toEqual(['1 Dec', 'the DBA team'])
    expect(page.the('main .row .due-today', '').textContent).toBe('to chase since Tue 1 Dec')
    expect(page.all('.due-late')).toEqual([])
  })
  it('of one that is due today is late once the day is over', async () => {
    const page = await show({ ...waiting, status: 'open', waiting_for: null, due: '2026-12-22' })
    expect(page.all('.due-late')).toEqual([])
    vi.setSystemTime(new Date('2026-12-23T15:00:00Z'))
    await later(10_000)
    expect(page.the('.due-late', '').textContent).toBe('1 day late')
  })
  it('is there at once for a reader who comes back', async () => {
    const page = await show()
    await page.click(page.the('main a', 'Tasks'))
    page.answers[AT(waiting.id)] = () => new Promise(() => undefined)
    window.history.back()
    await vi.waitFor(async () => { await settled(); part(page, 'Repeats') })
    expect(page.the('h1', '').textContent).toContain(waiting.title)
  })
  it('of one that repeats and is done leads to the next one, and that one back', async () => {
    const task = taskOf('repeats_and_is_done')
    const page = await show(task)
    expect(page.the('.done-note', '').textContent).toContain('It repeats every Mon, so the next one is made already: due Mon 13 Jan 2031.')
    expect(page.link('Open the next one').getAttribute('href')).toBe(`/l/acme/tasks/${task.next?.id}`)
    close()
    const next = await show({ ...task, id: 'N', status: 'open', next: null, previous: { id: 'P', title: 'x', due: '2026-12-21', status: 'done' } })
    expect(next.link('due yesterday').getAttribute('href')).toBe('/l/acme/tasks/P')
    expect(next.all('.done-note')).toEqual([])
    close()
    expect((await show({ ...task, status: 'dropped' })).the('.done-note', '').textContent).toContain('It was done once.')
  })
  it('says of a subtask that waits since when it is to chase, and of one’s own how late it is', async () => {
    const [one] = parent.subtasks as [typeof parent.subtasks[number]]
    const past = { ...one, due: '2026-12-18', repeats: null }
    const page = await show({ ...parent, subtasks: [{ ...past, id: 'A', status: 'waiting' }, { ...past, id: 'B', status: 'open' }] })
    expect(page.all('section[aria-label=Subtasks] .sub .small').map((e) => [e.textContent, e.className])).toEqual([
      ['waiting, to chase since Fri 18 Dec', 'small muted'], ['due 4 days late', 'small high'],
    ])
  })
  it('shows its subtasks, and a subtask the task it is part of', async () => {
    const page = await show(parent)
    const card = page.the('section[aria-label=Subtasks]', '')
    expect(card.textContent).toContain('1 of 2 done')
    expect([...card.querySelectorAll('input[type=checkbox]')].map((e) => [e.getAttribute('aria-label'), (e as HTMLInputElement).checked]))
      .toEqual([['Open again: Write the queries', true], ['Mark done: Run them', false]])
    close()
    const sub = await show(taskOf('subtask'))
    expect(sub.link('Compare the engines').getAttribute('href')).toBe(`/l/acme/tasks/${parent.id}`)
    expect(sub.text).toContain('Subtasks go one level deep. To split this one, add subtasks to “Compare the engines”.')
    expect(sub.all('input[aria-label="Add a subtask"]')).toEqual([])
  })
  it('shows its links both ways, a task’s to its page here', async () => {
    const [link] = parent.links
    if (!link) throw new Error('it has a link')
    const page = await show({ ...parent, links: [link, { ...link, link_id: 'L2', direction: '<-', id: 'T2', name: 'Other', end_type: 'task' }] })
    expect(page.link('sales').getAttribute('href')).toBe(`/l/acme/storage/scopes/${link.name}`)
    expect(page.link('Other').getAttribute('href')).toBe('/l/acme/tasks/T2')
  })
  it('of Personal’s is read-only in a tenant, and leads to the level it is in', async () => {
    const task = taskOf('personal')
    const page = await show(task)
    expect(page.the('h1', '').textContent).toBe('Buy a gift')
    expect(page.link('Open in Personal').getAttribute('href')).toBe(`/l/personal/tasks/${task.id.replace('personal:', '')}`)
    for (const keys of ['Alt+K', 'F2', 'Alt+E', 'Alt+L', 'Enter']) await page.press(keys)
    for (const button of page.all('.part button')) await page.click(button)
    expect(page.all('main form, main textarea, input[aria-label=Title]')).toEqual([])
    expect(field(page, 'Due').readOnly).toBe(true)
    expect(did(page)).toEqual([])
    const to = (id = '') => `/l/acme/tasks/${encodeURIComponent(id)}`
    expect(page.link('Wrap it').getAttribute('href')).toBe(to(task.subtasks[0]?.id))
    expect(task.subtasks[0]?.id).toMatch(/^personal:/)
    expect(page.all('main .lock')).toHaveLength(1)
    expect(page.all('main .sub').map((e) => e.textContent)).toEqual(['Wrap it'])
    close()
    const part = await show(taskOf('personal_subtask'))
    expect(part.link('Buy a gift').getAttribute('href')).toBe(to(task.id))
    expect(part.text).toContain('add subtasks to “Buy a gift”')
  })
  it('of an archived tenant is its own, changes nothing, and says how to', async () => {
    const { page: task } = REAL.archived_tasks
    const levels = [...START.levels, { ...START.levels[1], name: 'gamma', number: 4, status: 'archived' }]
    const page = await open(`/l/gamma/tasks/${task.id}`, { '/api/start': { ...START, levels }, [`/api/levels/gamma/tasks/${task.id}`]: task })
    expect(page.text).toContain('gamma is archived: nothing in it can be changed until you run toft tenant unarchive gamma')
    expect(page.the('main', '').textContent).not.toContain('Personal')
    expect(page.all('main .lock')).toEqual([])
    expect(page.the('dl', '').textContent).toContain('Levelgamma')
    expect(page.link('Write the letter').getAttribute('href')).toBe(`/l/gamma/tasks/${task.subtasks[0]?.id}`)
    for (const keys of ['Alt+K', 'F2', 'Alt+E', 'Alt+L', 'Enter']) await page.press(keys)
    expect(page.all('main form, main textarea, input[aria-label=Title]')).toEqual([])
    expect(page.asked.filter((a) => a.method === 'POST' && !a.path.endsWith('/visit'))).toEqual([])
  })
  it('that is archived itself says where it is made active again', async () => {
    const page = await show({ ...waiting, archived: true })
    expect(page.text).toContain('It shows in no list and takes no change until it is active again.')
    expect(page.all('.personal-note')).toHaveLength(1)
    expect(page.text).not.toContain('Archive it')
    for (const keys of ['Alt+K', 'F2', 'Alt+E', 'Alt+L', 'Enter']) await page.press(keys)
    for (const button of page.all('.part button')) await page.click(button)
    expect(page.all('main form, main textarea, input[aria-label=Title]')).toEqual([])
    expect(did(page)).toEqual([])
    expect(page.link('Open it in Artifacts').getAttribute('href')).toBe(`/l/acme/artifacts/${waiting.id}`)
  })
  it('that is gone says what to do next, and one that is no task what it is', async () => {
    const page = await show(waiting, { [AT(waiting.id)]: refused(404, 'TASK_NOT_FOUND', 'no task has that id', 'See them all: toft work list') })
    expect(page.the('.empty', '').textContent).toContain('This task is not here any more')
    expect(page.link('See the tasks of acme').getAttribute('href')).toBe('/l/acme/tasks')
    expect(page.all('main [role=alert]')).toEqual([])
    close()
    const other = await show(waiting, { [AT(waiting.id)]: refused(400, 'NOT_A_TASK', 'it is no task', 'Look at it.') })
    expect(other.link('See what it is').getAttribute('href')).toBe(`/l/acme/artifacts/${waiting.id}`)
  })
  it('has its tags, and puts one on or takes one off', async () => {
    const page = await show({ ...waiting, tags: ['erp', 'dba'] }, {
      [`${LEVEL}/artifacts/counts`]: { counts: [{ filter: 'tag', value: 'lake', artifacts: 2 }, { filter: 'tag', value: 'erp', artifacts: 1 }] },
      [`POST ${LEVEL}/artifacts/${waiting.id}/tag`]: madeBy(RUN), [`POST ${LEVEL}/artifacts/${waiting.id}/untag`]: madeBy(RUN),
    })
    const details = page.the('section[aria-label=Details]', '')
    expect([...details.querySelectorAll('.tag')].map((e) => said(e).split(/[\s×]/)[0])).toEqual(['#erp', '#dba'])
    await page.press('Alt+G')
    await page.press('ArrowDown') // those there are, but for the ones it has
    expect([...details.querySelectorAll('[role=option]')].map((e) => e.textContent)).toEqual(['#lake'])
    await page.fill('A tag; it may be nested: orders/daily', 'lake')
    await page.press('Enter')
    await later(1000) // a second press at once does nothing
    await page.click(page.the('button[aria-label="Remove the tag erp"]', ''))
    expect(did(page).map(([path, body]) => [String(path).split('/').at(-1), body])).toEqual([['tag', { tags: ['lake'] }], ['untag', { tags: ['erp'] }]])
    expect(notice(page)).toContain('Removed the tag #erp (artifacts.untag).')
  })
  it('of an artifact that is a task leads here', async () => {
    const [name] = ['linked'] as const
    const artifact = { ...REAL.artifact[name], artifact: { ...REAL.artifact[name].artifact, id: 'T', type: 'task' } }
    const page = await open('/l/acme/artifacts/T', { [`${LEVEL}/artifacts/T`]: artifact })
    expect(page.link('Open the task').getAttribute('href')).toBe('/l/acme/tasks/T')
  })
})

describe('a change of it', () => {
  it('marks it done, and open again', async () => {
    const page = await show()
    await page.press('Alt+K')
    expect(did(page)).toEqual([['tasks/status', { status: 'done', tasks: [waiting.id] }]])
    expect(notice(page)).toContain('“Reply about <b>retention</b>” is done. The next one is due Mon 13 Jan 2031 (work.set_status).')
    await later(500)
    expect(page.button('Open it again')).toBeTruthy()
    await page.press('Alt+K')
    expect(did(page).at(-1)).toEqual(['tasks/status', { status: 'open', tasks: [waiting.id] }])
  })
  it('gives it another status, and a press on the one it has is none', async () => {
    const page = await show()
    await page.click(chip(page, 'Status', 'Waiting'))
    expect(did(page)).toEqual([])
    await page.click(chip(page, 'Status', 'Dropped'))
    expect(did(page)).toEqual([['tasks/status', { status: 'dropped', tasks: [waiting.id] }]])
    expect(on(page, 'Status')).toEqual(['Dropped'])
    expect(page.all('input[aria-label="Waiting for"]')).toEqual([])
  })
  it('renames it, and a name that was refused stays to be put right', async () => {
    const page = await show()
    await page.press('F2')
    expect((document.activeElement as HTMLInputElement).value).toBe(waiting.title)
    await page.fill('Title', 'Reply')
    await page.press('Enter')
    expect(did(page)).toEqual([[`tasks/${waiting.id.replace(/01K0*/, '')}/update`, { title: 'Reply' }]])
    expect(notice(page)).toContain('Renamed to “Reply” (work.update).')
    expect(page.the('h1', '').textContent).toBe('Reply')
    expect(focused()).toContain('Rename')
    page.answers[`POST ${AT(waiting.id)}/update`] = refused(400, 'INVALID_PARAMS', 'no', 'Shorter.')
    await later(500)
    await page.press('F2')
    await page.fill('Title', 'Too long')
    await page.press('Enter')
    expect((document.activeElement as HTMLInputElement).value).toBe('Too long')
    await page.press('Escape')
    expect(page.the('h1', '').textContent).toBe('Reply')
  })
  it('describes it', async () => {
    const page = await show()
    expect(page.text).toContain('Nothing written yet.')
    await page.press('Alt+E')
    await page.fill('Description', 'Ask twice.')
    await page.press('Ctrl+Enter')
    const draft = expect.objectContaining({ texts: { description: 'Ask twice.' }, was: { description: '' } }) as unknown
    expect(did(page).at(-1)?.[1]).toEqual({ description: 'Ask twice.', was: '', draft })
    expect(notice(page)).toContain('Saved the description (work.update).')
    expect(page.all('textarea')).toEqual([])
    expect(focused()).toContain('Edit')
  })
  it('Undo takes it back, and shows what there is then', async () => {
    const page = await show()
    await page.click(chip(page, 'Priority', 'low'))
    expect(notice(page)).toContain('Its priority is low (work.update).')
    const asked = page.of(`tasks/${waiting.id}`).length
    await page.press('Alt+Z')
    expect(did(page).at(-1)).toEqual([`changes/${RUN}/undo`, {}])
    expect(page.of(`tasks/${waiting.id}`)).toHaveLength(asked + 1)
  })
  it('a second press does nothing while the first is being done', async () => {
    const page = await show()
    chip(page, 'Priority', 'low').click()
    chip(page, 'Priority', 'normal').click()
    await settled()
    expect(did(page).map(([, body]) => body)).toEqual([{ priority: 'low' }])
  })
  it('copies the way to it', async () => {
    const page = await show()
    const wrote = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    await page.press('Alt+C')
    expect(wrote).toHaveBeenCalledWith(`${window.location.origin}/l/acme/tasks/${waiting.id}`)
  })
  it('links it to something', async () => {
    const page = await show(waiting, { [`${LEVEL}/artifacts`]: REAL.artifacts, [`POST ${LEVEL}/artifacts/${waiting.id}/link`]: REAL.changed })
    await page.press('Alt+L')
    await page.press('Enter') // the first there is
    await page.press('Enter')
    expect(did(page).at(-1)?.[1]).toMatchObject({ type: 'related_to' })
    expect(page.all('.picker')).toEqual([])
    expect(focused()).toContain('Add link')
  })
})

describe('what is typed', () => {
  it('is kept by Enter, once, though the field is left right after', async () => {
    const page = await show()
    await page.fill('Due', 'fri')
    await page.press('Enter')
    await leave(field(page, 'Due'))
    expect(did(page).map(([, body]) => body)).toEqual([{ due: 'fri' }])
    expect(notice(page)).toContain('is due Fri 25 Dec (work.update).')
    expect(field(page, 'Due').value).toBe('25 Dec')
  })
  it('is kept by leaving the field; Esc puts back what it was, and the same again is no change', async () => {
    const page = await show()
    await page.fill('Due', 'fr')
    await page.press('Escape')
    expect(field(page, 'Due').value).toBe('1 Dec')
    await leave(field(page, 'Due'))
    await page.fill('Due', ' 1 Dec ')
    await page.press('Enter')
    expect(did(page)).toEqual([])
    await page.fill('Waiting for', 'the bank')
    await leave(field(page, 'Waiting for'))
    expect(did(page).map(([, body]) => body)).toEqual([{ waiting_for: 'the bank' }])
    expect(notice(page)).toContain('Waiting for the bank (work.update).')
  })
  it('says so when another value was there by then, which a terminal gave', async () => {
    const page = await show()
    const was = { title: waiting.title, due: '2026-12-01', waiting_for: 'the DBA team' } as Record<string, string>
    page.answers[`POST ${AT(waiting.id)}/update`] = ({ body }: Asked) => {
      const [what = ''] = Object.keys(body as object)
      return { ...REAL.tasks.renamed, title: waiting.title, due: '2026-12-25', repeats: null, was: { [what]: was[what] }, ...madeBy(RUN) }
    }
    await page.fill('Due', 'fri')
    await page.press('Enter')
    expect(notice(page)).not.toContain('meanwhile') // what the page showed
    was.due = '2027-02-01'
    await page.fill('Due', 'fri 25 Dec')
    await page.press('Enter')
    expect(notice(page)).toContain('is due Fri 25 Dec (work.update). It was changed meanwhile: it was due 1 Feb')
    was.waiting_for = 'the bank'
    await page.fill('Waiting for', 'Ann')
    await page.press('Enter')
    expect(notice(page)).toContain('Waiting for Ann (work.update). It was changed meanwhile: it waited for the bank.')
    was.title = 'As the terminal has it'
    await page.press('F2')
    await page.fill('Title', 'Reply')
    await page.press('Enter')
    expect(notice(page)).toContain('(work.update). It was changed meanwhile: it was “As the terminal has it”.')
  })
  it('an empty day takes it away', async () => {
    const page = await show()
    await page.fill('Due', '')
    await page.press('Enter')
    expect(did(page).map(([, body]) => body)).toEqual([{ due: 'none' }])
    expect(notice(page)).toContain('has no due date now')
    expect(on(page, 'Due')).toEqual(['No date'])
  })
  it('and refused stays in its field with why, and is asked for once', async () => {
    const page = await show(waiting, { [`POST ${AT(waiting.id)}/update`]: NO_DAY })
    await page.fill('Due', 'fryday')
    await page.press('Enter')
    expect(part(page, 'Due').querySelector('[role=alert]')?.textContent).toBe('`due` is no day. Write it as 24 Dec.')
    expect([field(page, 'Due').value, field(page, 'Due').getAttribute('aria-invalid')]).toEqual(['fryday', 'true'])
    expect(notice(page)).toBe('')
    await leave(field(page, 'Due'))
    expect(did(page)).toHaveLength(1)
    await page.fill('Due', 'fri')
    expect(part(page, 'Due').querySelector('[role=alert]')).toBeNull()
  })
  it('is not lost while the server is asked again, nor while another change is made', async () => {
    const page = await show()
    await page.fill('Due', 'fr')
    await later(10_000)
    expect(page.of(`tasks/${waiting.id}`).length).toBeGreaterThan(1)
    expect(field(page, 'Due').value).toBe('fr')
    chip(page, 'Priority', 'low').click()
    await page.press('Enter', field(page, 'Due'))
    expect(did(page).map(([, body]) => body)).toEqual([{ priority: 'low' }, { due: 'fr' }])
  })
  it('is kept when the page is left, and says it when it was refused then', async () => {
    const page = await show()
    page.answers[`POST ${AT(waiting.id)}/update`] = NO_DAY
    await page.fill('Due', 'fryday')
    await page.click(page.the('nav a', 'Artifacts'))
    expect(did(page).map(([, body]) => body)).toEqual([{ due: 'fryday' }])
    expect(notice(page)).toContain('Write it as 24 Dec.')
  })
  it('subtasks are added one after the other, and one that is refused comes back', async () => {
    const page = await show(parent)
    field(page, 'Add a subtask').focus()
    expect(document.activeElement).toBe(field(page, 'Add a subtask'))
    field(page, 'Add a subtask').value = 'One'
    field(page, 'Add a subtask').dispatchEvent(new Event('input'))
    document.activeElement?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await page.fill('Add a subtask', 'Two')
    await page.press('Enter')
    expect(did(page).map(([, body]) => body)).toEqual([{ line: 'One', keep: [], parent: parent.id }, { line: 'Two', keep: [], parent: parent.id }])
    expect(notice(page)).toContain('Added “Two” (work.add).')
    expect(field(page, 'Add a subtask').value).toBe('')
    page.answers[`POST ${LEVEL}/tasks/add`] = refused(400, 'INVALID_PARAMS', 'no', 'Shorter.')
    await page.fill('Add a subtask', 'Three')
    await page.press('Enter')
    expect(field(page, 'Add a subtask').value).toBe('Three')
    expect(notice(page)).toContain('Shorter.')
  })
  it('a subtask is marked done, and one that is done open again', async () => {
    const page = await show(parent)
    await page.click(page.the('.sub input', 'Mark done: Run them'))
    await later(500)
    await page.click(page.the('.sub input', 'Open again: Write the queries'))
    expect(did(page).map(([, body]) => body)).toEqual(parent.subtasks.map((sub) => ({ status: sub.status === 'done' ? 'open' : 'done', tasks: [sub.id] })).reverse())
  })
})

describe('how it repeats', () => {
  const rule = (repeat: string | null, more: Partial<Whole> = {}): Whole => ({ ...waiting, status: 'open', due: '2026-12-24', repeat, ...more })
  const asked = (page: Page) => did(page).map(([, body]) => (body as { repeat?: string }).repeat)
  it('is given and taken away by a press', async () => {
    const page = await show(rule(null))
    await page.click(chip(page, 'Repeats', 'every week'))
    await later(500)
    expect(notice(page)).toContain('It repeats every so often (work.update).')
    await page.click(chip(page, 'Repeats', 'does not repeat'))
    expect(notice(page)).toContain('It no longer repeats (work.update).')
    expect(asked(page)).toEqual(['FREQ=WEEKLY', 'none'])
  })
  it('a press on what it has already is no change', async () => {
    const page = await show(rule('FREQ=WEEKLY;BYDAY=TH'))
    await page.click(chip(page, 'Repeats', 'every week'))
    expect(asked(page)).toEqual([]) // it would lose its day
  })
  it('on which days of the week, one of them at least', async () => {
    const page = await show(rule('FREQ=WEEKLY;BYDAY=TH', { coming: ['2026-12-24', '2026-12-31', '2027-01-07'] }))
    expect(on(page, 'Repeats')).toEqual(['every week', 'Thu', 'never ends'])
    expect(part(page, 'Repeats').textContent).toContain('Then Thu 24 Dec, Thu 31 Dec, Thu 7 Jan 2027, …')
    await page.click(chip(page, 'Repeats', 'Thu'))
    expect(asked(page)).toEqual([])
    await page.click(chip(page, 'Repeats', 'Mon'))
    await later(500)
    await page.click(chip(page, 'Repeats', 'Thu'))
    expect(asked(page)).toEqual(['FREQ=WEEKLY;BYDAY=MO,TH', 'FREQ=WEEKLY;BYDAY=MO'])
  })
  it('on a day of the month, or its last', async () => {
    const page = await show(rule('FREQ=MONTHLY;BYMONTHDAY=24;COUNT=6'))
    expect(on(page, 'Repeats')).toEqual(['every month', 'on day 24', 'ends after some times'])
    await page.click(chip(page, 'Repeats', 'on the last day'))
    await later(500)
    await page.click(chip(page, 'Repeats', 'on day 24'))
    expect(asked(page)).toEqual(['FREQ=MONTHLY;BYMONTHDAY=-1;COUNT=6', 'FREQ=MONTHLY;BYMONTHDAY=24;COUNT=6'])
  })
  it('until a day, or a number of times: nothing is asked before it is typed', async () => {
    const page = await show(rule('FREQ=DAILY'))
    await page.click(chip(page, 'Repeats', 'ends on a day'))
    expect(asked(page)).toEqual([])
    await page.fill('The last day', '31 Mar')
    await page.press('Enter')
    expect(asked(page)).toEqual(['FREQ=DAILY;UNTIL=31 Mar'])
    close()
    const counted = await show(rule('FREQ=DAILY;UNTIL=20270331'))
    expect(field(counted, 'The last day').value).toBe('31 Mar 2027')
    await counted.click(chip(counted, 'Repeats', 'ends after some times'))
    await counted.fill('How many times', '6')
    await counted.press('Enter')
    expect(on(counted, 'Repeats')).toContain('ends after some times')
    await counted.click(chip(counted, 'Repeats', 'ends on a day'))
    counted.answers[AT(waiting.id)] = rule('FREQ=DAILY;COUNT=7') // changed elsewhere: it shows what there is
    await later(10_000)
    expect(on(counted, 'Repeats')).toContain('ends after some times')
    await counted.click(chip(counted, 'Repeats', 'never ends'))
    expect(asked(counted)).toEqual(['FREQ=DAILY;COUNT=6', 'FREQ=DAILY'])
  })
})
