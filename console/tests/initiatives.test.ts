// Screen 8: a level's initiatives by status, and the page of one: what comes next in it, what
// moved it and what belongs to it. The page's clock says Tuesday 22 December 2026.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { aboutThing, days, fixedAt, isEnded, type Line, quietFor, saidOfLink, saidOfStatus, type Whole } from '../src/screens/initiatives/initiatives'
import type { Form } from '../src/screens/search/form'
import { taskOf, INITIATIVES, initiativeOf, REAL } from './answers'
import { type Answers, close, focused, later, madeBy, open, refused, START } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const AT = `${LEVEL}/initiatives`
const RUN = '01JF3ZK8Q2N4V6W8Y0A2C4E6G9'
const TODAY = '2026-12-22'
const NO_COUNTS = { active: 0, paused: 0, done: 0, dropped: 0, archived: 0 }

const [own, theirs, audit] = INITIATIVES.initiatives as [Line, Line, Line]
const line = (id: string, more: Partial<Line> = {}): Line => ({ ...audit, id, name: `Work ${id}`, goal: `Goal of ${id}`, status: 'active', ...more })
const found = (initiatives: Line[], counts = {}) => ({ initiatives, total: initiatives.length, counts: { ...NO_COUNTS, ...counts } })
type Page = Awaited<ReturnType<typeof open>>
const list = (initiatives: Line[] = INITIATIVES.initiatives, more: Answers = {}, query = '') =>
  open(`/l/acme/initiatives${query}`, { [AT]: found(initiatives, { archived: 1 }), ...more })
const did = (page: Page) => page.asked.filter((a) => a.method === 'POST' && !/\/visit$|\/drafts\//.test(a.path)).map((a) => [a.path.replace(`${LEVEL}/`, ''), a.body])
const notice = (page: Page) => page.all('.notice').map((e) => e.textContent).join()
const groups = (page: Page) => Object.fromEntries(page.all('section.stack').map((e) => [e.getAttribute('aria-label'), [...e.querySelectorAll('.initiative .named a')].map((a) => a.textContent)]))
const rowOf = (page: Page, name: string) => page.the('.initiative', name).textContent?.replace(/\s+/g, ' ') ?? ''

describe('the words', () => {
  it('say its days', () => {
    const said = [['2026-12-01', null], ['2026-12-01', '2027-03-31'], ['2027-01-04', null], [null, '2026-12-31'], [null, null]] as const
    expect(said.map(([start, end]) => days({ start, end }, TODAY))).toEqual([
      'Since 1 Dec, no end set', '1 Dec to 31 Mar 2027', 'From 4 Jan 2027, no end set', 'Until 31 Dec', 'No days set',
    ])
  })
  it('say how long one is quiet, by the days the server counts, and nothing of one that moves or is over', () => {
    const said = [['active', true], ['paused', true], ['active', false], ['done', true]] as const
    expect(said.map(([status, quiet]) => quietFor({ status, quiet, quiet_days: 9 }))).toEqual(['nothing for 9 days', 'nothing for 9 days', '', ''])
  })
  it('say what its status is', () => {
    expect(saidOfStatus({ name: 'personal:A', status: 'paused' })).toBe('“A” is paused (work.initiative_set_status).')
  })
  it('say what came out of where, or how many', () => {
    expect(saidOfLink(REAL.initiatives.linked)).toBe('“Copy the invoices” belongs to “Audit” now: taken out of Move <b>billing</b> (work.initiative_link).')
    const thing = { id: 'a', type: 'task', name: 'A', changes: true, note: null }
    expect(saidOfLink({ id: 'x', name: 'X', changed: 2, things: [thing, { ...thing, id: 'b' }] })).toBe('“A” and 1 more belong to “X” now (work.initiative_link).')
  })
  it('tell one of personal’s from one of an archived tenant', async () => {
    await open('/l/acme/initiatives', { '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) } })
    expect(fixedAt('acme', theirs)).toContain('Personal’s is read-only in acme')
    expect(fixedAt('acme', { ...own, read_only: true })).toMatch(/archived/)
  })
  it('say of a thing what its group does not', () => {
    const thing = { id: 'a', name: 'A', type: 'document', kind: 'design', stage: 'in_review', status: 'active' }
    const said = [thing, { ...thing, kind: 'decision' }, { ...thing, type: 'project', kind: null, stage: null }, { ...thing, type: 'saved_filter', kind: null, stage: null, status: 'archived' }]
    expect(said.map(aboutThing)).toEqual(['in review', 'decision · in review', '', 'saved filter · archived'])
  })
  it('know which are over', () => {
    expect(['active', 'paused', 'done', 'dropped'].map((status) => isEnded({ status } as Line))).toEqual([false, false, true, true])
  })
})

describe('the list', () => {
  it('counts the active ones here and in Personal, and has them by status', async () => {
    const page = await list()
    expect(page.text).toContain('1 active initiative in acme, and 1 of Personal’s, read-only here.')
    expect(groups(page)).toEqual({ Active: ['Move <b>billing</b>', 'Learn Rust'], Paused: ['Audit'] })
    expect(page.the('section[aria-label=Paused]', '').textContent).toContain('nothing is expected of you')
    expect(page.the('.choices', 'Active').textContent).toMatch(/All3Active2Paused1Done0Dropped0/)
  })
  it('says when each moved last, what that was, and what comes next in it', async () => {
    const page = await list([
      line('a', { quiet: true, quiet_days: 9, moved_at: '2026-12-13T12:00:00.000+00:00', moved: '“Old” is done', next: 'Copy it', next_id: 'T', next_status: 'open', next_due: '2026-12-20', next_late: true, tasks_open: 3, tasks_waiting: 1, tasks_late: 2, things: 4 }),
      line('b', { quiet_days: 1, moved_at: '2026-12-21T12:00:00.000+00:00', next: 'Ask', next_id: 'U', next_status: 'waiting', waiting_for: 'Ana', tasks_open: 1, tasks_waiting: 1, things: 1 }),
      line('c', { things: 0 }), line('d', { things: 2 }),
      line('e', { status: 'done', closed_at: '2026-12-18T12:00:00.000+00:00', start: '2026-12-01', things: 2 }),
    ])
    expect(rowOf(page, 'Goal of a')).toMatch(/Moved last ?13 Dec \d\d:\d\d ?nothing for 9 days: “Old” is done ?Next ?Copy it ?2 days late 3 open tasks, 1 waiting, 2 late/)
    expect(page.all('.quiet').map((e) => e.textContent)).toEqual(['nothing for 9 days'])
    expect(page.link('Copy it').getAttribute('href')).toBe('/l/acme/tasks/T')
    expect(rowOf(page, 'Goal of b')).toMatch(/Moved last ?yesterday \d\d:\d\d.*Waiting ?Ask ?for Ana/)
    expect(rowOf(page, 'Goal of c')).toContain('Nothing is linked to it yet. Add its first task')
    expect(rowOf(page, 'Goal of d')).toContain('Nothing is open. Add its next task')
    expect(rowOf(page, 'Goal of e')).toMatch(/Done ?18 Dec \d\d:\d\d ?Since 1 Dec ?Next ?Nothing is open\.\s*$/)
    expect(page.the('section[aria-label=Done]', '').textContent).toContain('archive one to take it off this list')
  })
  it('offers nothing to add to one of Personal’s', async () => {
    const page = await list([theirs])
    expect(rowOf(page, 'Learn Rust')).toContain('Nothing is linked to it yet.')
    expect(rowOf(page, 'Learn Rust')).not.toContain('Add its')
    expect(page.link('Learn Rust').getAttribute('href')).toBe(`/l/acme/initiatives/${encodeURIComponent(theirs.id)}`)
  })
  it('shows those of one status, and all of them again', async () => {
    const page = await list()
    await page.press('Alt+U')
    await page.click(page.the('.choice', 'Paused').querySelector('input') as HTMLElement)
    expect(groups(page)).toEqual({ Paused: ['Audit'] })
    await page.click(page.the('.choice', 'Dropped').querySelector('input') as HTMLElement)
    expect(page.text).toContain('None is dropped.')
    await page.press('Alt+X')
    expect(Object.keys(groups(page))).toEqual(['Active', 'Paused'])
    expect(page.of('/initiatives')).toHaveLength(1)
  })
  it('leaves Personal’s out', async () => {
    const page = await list()
    await page.click(page.the('label', 'Personal’s').querySelector('input') as HTMLElement)
    expect(groups(page)).toEqual({ Active: ['Move <b>billing</b>'], Paused: ['Audit'] })
    expect(window.location.search).toBe('?personal=no')
  })
  it('shows the archived ones when they are asked for, apart', async () => {
    const page = await list(INITIATIVES.initiatives, { [AT]: ({ query }: { query: Record<string, string> }) => (query.archived === 'true' ? REAL.initiatives.with_archived : INITIATIVES) })
    expect(page.text).toContain('Archived ones, 1')
    await page.click(page.the('label', 'Archived ones').querySelector('input') as HTMLElement)
    expect(groups(page).Archived).toEqual(['New warehouse'])
    expect(groups(page).Active).not.toContain('New warehouse')
  })
  it('of a level that has none says how to make one, and nothing of the kind before the answer', async () => {
    const waits: ((said: unknown) => void)[] = []
    const page = await open('/l/acme/initiatives', { [AT]: () => new Promise((give) => { waits.push(give) }) })
    expect(page.text).toContain('Asking for the initiatives of acme…')
    expect(page.text).not.toMatch(/No (active )?initiative|New initiative and/)
    waits[0]?.(found([]))
    await later(0)
    expect(page.text).toContain('No initiative in acme yet')
    expect(page.text).toContain('toft --tenant acme work initiative-create "Migrate billing"')
  })
  it.each([[100, 20_000], [4000, 80_000], [60_000, 120_000]])('that took %i ms is asked again after %i', async (took, rest) => {
    const page = await open('/l/acme/initiatives', { [AT]: () => new Promise((give) => { window.setTimeout(() => { give(INITIATIVES) }, took) }) })
    await later(took)
    expect(page.of('/initiatives')).toHaveLength(1)
    await later(rest - 1000)
    expect(page.of('/initiatives')).toHaveLength(1)
    await later(2000)
    expect(page.of('/initiatives')).toHaveLength(2)
  })
  it('is read-only in an archived tenant', async () => {
    const page = await list([{ ...own, read_only: true }], { '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) } })
    expect(page.button('New initiative…').getAttribute('aria-disabled')).toBe('true')
    expect(page.all('.personal-note')).toHaveLength(1)
    expect(page.text).not.toContain('Add its')
    expect(page.all('.lock')).toEqual([])
  })
  it('makes one with a name and a goal, and opens it where its first task is typed', async () => {
    const report = { id: own.id, name: 'Audit 2027', undo: RUN }
    const empty = { ...initiativeOf('paused'), id: own.id, name: 'Audit 2027', status: 'active', tasks: [], things: [], runs: [] } as Whole
    const page = await list([], {
      [AT]: found([]), [`${LEVEL}/commands/work.initiative_create`]: REAL.initiatives.form.create, [`${AT}/${own.id}`]: empty,
      [`POST ${LEVEL}/commands/work.initiative_create/start`]: { problems: [], asks: [], started: 'S' },
      [`${LEVEL}/started/S`]: { operation: 'work.initiative_create', ended: true, run_id: RUN, status: 'success', report, errors: [], warnings: [], ...madeBy(RUN) },
    })
    await page.press('Alt+N')
    expect(page.all('dialog .param').map((e) => e.querySelector('b')?.textContent)).toEqual(['name', 'goal', 'start', 'end'])
    await page.fill('name', 'Audit 2027')
    await page.fill('goal', 'They find it.')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(did(page)[0]?.[1]).toMatchObject({ params: { name: 'Audit 2027', goal: 'They find it.' } })
    expect(notice(page)).toContain('Made “Audit 2027” (work.initiative_create).')
    expect(notice(page)).toContain('Undo')
    expect(window.location.pathname).toBe(`/l/acme/initiatives/${own.id}`)
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Add a task to it')
  })
  it('leaves its reader where they went while it was made', async () => {
    let ended = false
    const report = { id: own.id, name: 'Audit 2027', undo: RUN }
    const page = await list([], {
      [AT]: found([]), [`${LEVEL}/commands/work.initiative_create`]: REAL.initiatives.form.create,
      [`POST ${LEVEL}/commands/work.initiative_create/start`]: { problems: [], asks: [], started: 'S' },
      [`${LEVEL}/started/S`]: () => ({
        operation: 'work.initiative_create', ended, run_id: RUN, status: ended ? 'success' : 'running', report: ended ? report : null, errors: [], warnings: [],
      }),
    })
    await page.press('Alt+N')
    await page.fill('name', 'Audit 2027')
    await page.fill('goal', 'They find it.')
    await page.press('Ctrl+Enter')
    await page.click(page.the('nav a', 'Tasks'))
    const there = window.location.pathname
    expect(there).toContain('/tasks')
    ended = true
    await later(3000)
    expect(notice(page)).toContain('Made “Audit 2027”')
    expect(window.location.pathname).toBe(there)
  })
  it('keeps what was typed when the server refuses it', async () => {
    const error = { code: 'INITIATIVE_EXISTS', message: 'an active initiative has that name', hint: 'Pick another name.', field: null }
    const page = await list([], {
      [`${LEVEL}/commands/work.initiative_create`]: REAL.initiatives.form.create,
      [`POST ${LEVEL}/commands/work.initiative_create/start`]: { problems: [], asks: [], started: 'S' },
      [`${LEVEL}/started/S`]: { operation: 'work.initiative_create', ended: true, run_id: RUN, status: 'failed', report: null, errors: [error], warnings: [] },
    })
    await page.press('Alt+N')
    await page.fill('name', 'Audit')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.the('dialog', '').textContent).toContain('an active initiative has that name')
    expect(page.all<HTMLInputElement>('dialog :is(input, textarea)')[0]?.value).toBe('Audit')
    expect(window.location.pathname).toBe('/l/acme/initiatives')
  })
})

const billing = initiativeOf('moving')
const show = (one: Whole = billing, more: Answers = {}, level = 'acme') => open(`/l/${level}/initiatives/${encodeURIComponent(one.id)}`, { [`/api/levels/${level}/initiatives/${encodeURIComponent(one.id)}`]: one, ...more })
const its = (...path: string[]) => ['initiatives', billing.id, ...path].join('/')
const nexts = (page: Page) => page.all('section[aria-label=Next] .next').map((e) => e.textContent?.replace(/\s+/g, ' ').trim())
const chip = (page: Page, name: string) => page.the('[role=group][aria-label=Status] button', name)

describe('the page of one', () => {
  it('says of a task that waits since when it is to chase', async () => {
    const [, keys] = billing.tasks as [unknown, Whole['tasks'][number]]
    const page = await show({ ...billing, tasks: [{ ...keys, due: '2026-12-18' }], tasks_open: 1 })
    expect(nexts(page)).toEqual([expect.stringMatching(/^Ask for the keys ?waits for Ana ?to chase since Fri 18 Dec$/)])
    expect(page.all('.due-late')).toEqual([])
  })
  it('has its goal, what comes next, what moved, and what belongs to it by type', async () => {
    const page = await show()
    expect(page.the('h1', '').textContent).toBe('Move <b>billing</b>')
    expect(document.title).toContain('Move <b>billing</b>')
    expect(page.text).toContain('Every invoice comes from ORA7.')
    expect(nexts(page)).toEqual([expect.stringMatching(/^Copy the invoices ?Mon 6 Jan 2031$/), expect.stringMatching(/^Ask for the keys ?waits for Ana ?no date$/)])
    expect(page.the('section[aria-label=Next]', '').textContent).toContain('2 open tasks, 1 waiting')
    const moved = page.the('section[aria-label="What moved"]', '')
    expect(moved.textContent).toContain('last today')
    expect(moved.textContent).toContain('Billing on ORA7 and 2 more belong to it now')
    expect(moved.querySelector('a')?.getAttribute('href')).toBe(`/l/acme/runs/${billing.moves[0]?.run_id}`)
    expect(page.all('.linked-kind').map((e) => [e.getAttribute('aria-label'), e.querySelector('a')?.getAttribute('href')])).toEqual([
      ['Designs', `/l/acme/design/${billing.things[0]?.id}`], ['Pipelines and queries', `/l/acme/queries/${billing.things[1]?.name}`],
    ])
    expect(page.all('.linked-runs tbody tr')).toHaveLength(1)
    expect(page.text).toContain('Since 1 Dec, no end set')
  })
  it('shows the next five, then all with those that are closed', async () => {
    const [first] = billing.tasks
    const tasks = [...Array.from({ length: 7 }, (_, at) => ({ ...first, id: `T${at}`, title: `Step ${at}` })), { ...first, id: 'over', title: 'Old', status: 'done', closed_at: '2026-12-18T12:00:00.000+00:00' }]
    const page = await show({ ...billing, tasks, tasks_open: 7 } as Whole)
    expect(nexts(page)).toHaveLength(5)
    await page.click(page.button('Show 2 more and 1 done or dropped'))
    expect(nexts(page)).toHaveLength(8)
    expect(nexts(page).at(-1)).toMatch(/Old.*done 18 Dec \d\d:\d\d/)
    await page.click(page.button('Show only what is next'))
    expect(nexts(page)).toHaveLength(5)
  })
  it('marks a task of it done, and adds one after the other', async () => {
    const page = await show(billing, {
      [`POST ${LEVEL}/tasks/status`]: REAL.tasks.done, [`POST ${LEVEL}/tasks/add`]: { title: 'Pay', read: [], ...madeBy(RUN) },
    })
    await page.click(page.the('input[type=checkbox]', 'Mark done: Copy the invoices'))
    expect(did(page)).toEqual([['tasks/status', { status: 'done', tasks: [billing.tasks[0]?.id] }]])
    await page.fill('Add a task to it', 'Pay')
    await page.press('Enter')
    await page.fill('Add a task to it', 'Send')
    await page.press('Enter')
    expect(did(page).slice(1)).toEqual(['Pay', 'Send'].map((line) => ['tasks/add', { line, keep: [], initiative: billing.id }]))
    expect(notice(page)).toContain('Added “Pay” (work.add).')
    expect((document.activeElement as HTMLInputElement).value).toBe('')
  })
  it('gives a title that was refused back', async () => {
    const page = await show(billing, { [`POST ${LEVEL}/tasks/add`]: refused(400, 'INVALID_PARAMS', 'a title is one line', 'Shorten it.') })
    await page.fill('Add a task to it', 'Too long')
    await page.press('Enter')
    expect((document.activeElement as HTMLInputElement).value).toBe('Too long')
    expect(notice(page)).toContain('“Too long” was not added: a title is one line')
  })
  it('names a title that is refused once its reader has left', async () => {
    const page = await show(billing, {
      [`POST ${LEVEL}/tasks/add`]: () => new Promise((give) => { window.setTimeout(() => { give(refused(400, 'INVALID_PARAMS', 'a title is one line', 'Shorten it.')) }, 300) }),
    })
    await page.fill('Add a task to it', 'Pay the last one')
    await page.press('Enter')
    await page.click(page.the('.crumbs a', 'Initiatives'))
    await later(500)
    expect(window.location.pathname).toBe('/l/acme/initiatives')
    expect(notice(page)).toContain('“Pay the last one” was not added: a title is one line')
  })
  it('sets its status, says what stays open, and Undo takes it back', async () => {
    const page = await show(billing, { [`POST ${LEVEL}/${its('status')}`]: REAL.initiatives.ended, [`POST ${LEVEL}/changes/${REAL.initiatives.ended.undo}/undo`]: {} })
    expect(chip(page, 'Active').getAttribute('aria-current')).toBe('true')
    await page.click(chip(page, 'Active'))
    expect(did(page)).toEqual([])
    await page.click(chip(page, 'Done'))
    expect(did(page)).toEqual([[its('status'), { status: 'done' }]])
    expect(notice(page).match(/2 tasks of it are still open/g)).toHaveLength(1)
    expect(notice(page)).toContain('They stay open: toft work list --initiative')
    await page.press('Alt+Z')
    expect(did(page).at(-1)?.[0]).toBe(`changes/${REAL.initiatives.ended.undo}/undo`)
  })
  it('is put away, and brought back', async () => {
    const page = await show(billing, { [`POST ${LEVEL}/artifacts/${billing.id}/status`]: madeBy(RUN) })
    await page.press('Delete')
    expect(did(page)).toEqual([[`artifacts/${billing.id}/status`, { status: 'archived' }]])
    expect(notice(page)).toContain('its links stay')
    close()
    const old = initiativeOf('archived')
    const again = await show(old, { [`POST ${LEVEL}/artifacts/${old.id}/status`]: madeBy(RUN) })
    expect(again.text).toContain('This one is archived. It is out of the lists; what is linked to it stays as it is.')
    expect(again.button('Edit…').getAttribute('aria-disabled')).toBe('true')
    expect(again.all('[aria-label="Add a task to it"]')).toEqual([])
    await again.press('Alt+W')
    expect(did(again)).toEqual([[`artifacts/${old.id}/status`, { status: 'active' }]])
  })
  it('keeps the focus on what brings it back, and then on what puts it away', async () => {
    let now: Whole = billing
    const page = await show(billing, {
      [`${AT}/${billing.id}`]: () => now,
      [`POST ${LEVEL}/artifacts/${billing.id}/status`]: () => { now = { ...now, archived: !now.archived }; return { undo: RUN } },
    })
    page.button('Archive').focus()
    await page.press('Delete')
    expect(focused()).toContain('Bring it back')
    await later(500)
    await page.press('Alt+W')
    expect(focused()).toContain('Archive')
  })
  it('links what there is, but no initiative, and takes it out', async () => {
    const [thing] = REAL.artifacts.artifacts
    const other = { ...thing, id: 'X', type: 'initiative', name: 'Other' }
    const page = await show(billing, {
      [`${LEVEL}/artifacts`]: { artifacts: [other, thing], more: false },
      [`POST ${LEVEL}/${its('link')}`]: REAL.initiatives.linked, [`POST ${LEVEL}/${its('unlink')}`]: REAL.initiatives.unlinked,
    })
    await page.press('Alt+L')
    expect(page.all('.palette-pick')).toHaveLength(1)
    await page.press('Enter')
    await page.press('Enter')
    expect(did(page)).toEqual([[its('link'), { things: [thing?.id] }]])
    expect(notice(page)).toContain('belongs to “Audit” now')
    expect(page.all('.picker')).toEqual([])
    expect(focused()).toContain('Link something')
    await later(500)
    await page.click(page.button('Take Billing on ORA7 out of this initiative'))
    expect(did(page).at(-1)).toEqual([its('unlink'), { things: [billing.things[0]?.id] }])
    await later(500)
    await page.click(page.button('Take the run query.save out of this initiative'))
    expect(did(page).at(-1)).toEqual([its('unlink'), { things: [`run:${billing.runs[0]?.run_id}`] }])
  })
  it('keeps the focus on the card when the line of what is taken out goes', async () => {
    let now = billing
    const page = await show(billing, {
      [`${AT}/${billing.id}`]: () => now,
      [`POST ${LEVEL}/${its('unlink')}`]: () => { now = { ...now, things: now.things.slice(1) }; return REAL.initiatives.unlinked },
    })
    const button = page.button('Take Billing on ORA7 out of this initiative')
    button.focus()
    await page.click(button)
    await later(500)
    expect(button.isConnected).toBe(false)
    expect(document.activeElement?.getAttribute('aria-label')).toBe('What belongs to it')
  })
  it('leads to a run of Personal’s on Personal’s page of it', async () => {
    const move = { at: '2026-12-22T14:00:00.000+00:00', what: '“Read the book” is done' }
    const page = await show({ ...billing, moves: [{ ...move, run_id: `personal:${RUN}` }, { ...move, run_id: RUN }], runs: [{ ...billing.runs[0], run_id: `personal:${RUN}` }] } as Whole)
    expect(page.all('section[aria-label="What moved"] a').map((e) => e.getAttribute('href'))).toEqual([`/l/personal/runs/${RUN}`, `/l/acme/runs/${RUN}`])
    expect(page.the('.linked-runs a', '').getAttribute('href')).toBe(`/l/personal/runs/${RUN}`)
  })
  it('says how many things and runs belong to it', async () => {
    const said = (page: Page) => page.the('[aria-label="What belongs to it"] h2 + span', '').textContent
    const page = await show(billing)
    expect(said(page)).toBe(`${billing.things.length} things, 1 run`)
    close()
    expect(said(await show({ ...billing, things: billing.things.slice(0, 1), runs: [] }))).toBe('1 thing')
    close()
    expect(said(await show({ ...billing, things: [], runs: [] }))).toBe('')
  })
  it('finds things to link also where the newest are all initiatives', async () => {
    const [thing] = REAL.artifacts.artifacts
    const many = (count: number, type: string) => Array.from({ length: count }, (_, at) => ({ ...thing, id: `${type}${at}`, type, name: `${type} ${at}` }))
    const page = await show(billing, { [`${LEVEL}/artifacts`]: { artifacts: [...many(12, 'initiative'), ...many(12, 'document')], more: true } })
    await page.press('Alt+L')
    expect(Number(page.of('/artifacts').at(-1)?.query.limit)).toBeGreaterThan(21)
    expect(page.all('.palette-pick').map((e) => e.textContent?.includes('document'))).toEqual(Array(9).fill(true))
  })
  it('sends of an edit only what was changed, and nothing for what was emptied', async () => {
    const page = await show(billing, {
      [`${LEVEL}/commands/work.initiative_update`]: REAL.initiatives.form.update as Form,
      [`POST ${LEVEL}/commands/work.initiative_update/start`]: { problems: [], asks: [], started: 'S' },
      [`${LEVEL}/started/S`]: { operation: 'work.initiative_update', ended: true, run_id: RUN, status: 'success', report: { name: billing.name, changed: true, undo: RUN }, errors: [], warnings: [] },
    })
    await page.press('Alt+E')
    const fields = page.all<HTMLInputElement>('dialog :is(input, textarea)')
    expect(fields.map((e) => e.value)).toEqual([billing.name, billing.goal, '1 Dec', ''])
    expect(page.button('Save').getAttribute('aria-disabled')).toBe('true')
    expect(page.button('Save').textContent).toContain('Nothing is changed yet')
    await page.fill('start', '')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(did(page)[0]?.[1]).toMatchObject({ params: { initiative: billing.id, start: '' } })
    expect(Object.keys((did(page)[0]?.[1] as { params: object }).params).sort()).toEqual(['initiative', 'start', 'was'])
    expect(page.all('dialog')).toEqual([])
    expect(notice(page)).toContain('Saved “Move <b>billing</b>” (work.initiative_update).')
  })
  it('keeps what others changed meanwhile out of an edit', async () => {
    let now = billing
    const page = await show(billing, {
      [AT + '/' + billing.id]: () => now, [`${LEVEL}/commands/work.initiative_update`]: REAL.initiatives.form.update as Form,
      [`POST ${LEVEL}/commands/work.initiative_update/start`]: { problems: [], asks: [], started: null },
    })
    await page.press('Alt+E')
    now = { ...billing, goal: 'Another goal, from the command line.' }
    await later(11_000)
    expect(page.text).toContain('Another goal, from the command line.')
    expect(page.button('Save').getAttribute('aria-disabled')).toBe('true')
    await page.fill('end', '31 Mar')
    await page.press('Ctrl+Enter')
    expect((did(page)[0]?.[1] as { params: object }).params).toEqual({ initiative: billing.id, end: '31 Mar', was: 'Another goal, from the command line.' })
  })
  it('saves a goal over the one that it was typed over, and over another only when told to', async () => {
    let now = billing
    const page = await show(billing, {
      [AT + '/' + billing.id]: () => now, [`${LEVEL}/commands/work.initiative_update`]: REAL.initiatives.form.update as Form,
      [`POST ${LEVEL}/commands/work.initiative_update/start`]: { problems: [], asks: [], started: null },
    })
    const saved = () => (did(page).at(-1)?.[1] as { params: object }).params
    await page.press('Alt+E')
    await page.fill('goal', 'Mine')
    now = { ...billing, goal: 'Theirs' }
    await later(11_000)
    expect(page.the('[role=alert]', 'The goal was changed since you began').textContent).toContain('It says now: Theirs')
    await page.press('Ctrl+Enter')
    expect(saved()).toEqual({ initiative: billing.id, goal: 'Mine', was: billing.goal }) // which the server refuses
    await page.click(page.button('Go on with mine'))
    await page.press('Ctrl+Enter')
    expect(saved()).toEqual({ initiative: billing.id, goal: 'Mine', was: 'Theirs' })
    expect(page.text).not.toContain('was changed since you began')
  })
  it('of Personal’s is read-only in a tenant, and leads to it there', async () => {
    const one = initiativeOf('personal')
    const page = await show(one)
    expect(page.the('h1', '').textContent).toBe('Learn Rust')
    expect(page.text).toContain('Personal · read-only in acme.')
    expect(page.link('Open in Personal').getAttribute('href')).toBe(`/l/personal/initiatives/${one.id.replace('personal:', '')}`)
    for (const name of ['Edit…', 'Archive', 'Link something']) expect(page.button(name).getAttribute('aria-disabled')).toBe('true')
    expect(page.all('[aria-label="Add a task to it"]')).toEqual([])
    expect(page.text).toContain('It has no task yet.')
    expect(page.text).not.toContain('What is the first thing to do?')
  })
  it('of an archived tenant takes no change, and is not taken for Personal’s', async () => {
    const page = await show({ ...billing, read_only: true }, { '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) } })
    expect(page.text).not.toContain('Open in Personal')
    expect(page.all('.personal-note')).toHaveLength(1)
    expect(page.button('Archive').getAttribute('aria-disabled')).toBe('true')
    expect(page.all('section[aria-label=Next] input[type=checkbox]:not(:disabled)')).toEqual([])
  })
  it('that has one of Personal’s tasks can’t change that one', async () => {
    const [first] = billing.tasks
    const page = await show({ ...billing, tasks: [first, { ...first, id: 'personal:T', title: 'personal:Buy a gift' }] } as Whole)
    expect((page.the('input[type=checkbox]', 'Buy a gift') as HTMLInputElement).disabled).toBe(true)
    expect((page.the('input[type=checkbox]', 'Copy the invoices') as HTMLInputElement).disabled).toBe(false)
  })
  it('that is quiet says for how long; one that is over does not', async () => {
    const page = await show({ ...billing, quiet: true, quiet_days: 9 })
    expect(page.all('.when.quiet').map((e) => e.textContent)).toEqual(['nothing for 9 days'])
    close()
    const over = await show({ ...billing, status: 'done', quiet_days: 9 })
    expect(over.text).not.toContain('nothing for 9 days')
  })
  it('says a run is not in history any more, and which links say something else', async () => {
    const [run] = billing.runs
    const page = await show({ ...billing, runs: [{ ...run, operation: null, about: null, started_at: null } as Whole['runs'][number]], linked_otherwise: 1 })
    expect(page.the('.linked-runs', '').textContent).toContain('not in history')
    expect(page.all('.linked-runs a')).toEqual([])
    expect(page.text).toContain('1 other link of it says something else.')
    expect(page.link('See them in Artifacts').getAttribute('href')).toBe(`/l/acme/artifacts/${billing.id}`)
  })
  it('says of a run whose history can’t be read just that, and on top how to mend it', async () => {
    const [run] = billing.runs
    const left = { code: 'CATALOG_OUTDATED', message: 'personal\'s run history is left out: it is older', hint: 'Bring it up to date: toft --tenant personal runs list', field: null }
    const lost = { ...run, run_id: `personal:${RUN}`, operation: null, about: null, started_at: null, status: 'unread' } as Whole['runs'][number]
    const page = await show({ ...billing, runs: [lost], warnings: [left] } as Whole)
    expect(page.the('.linked-runs', '').textContent).toMatch(/history can’t be read(?!.*not in history)/)
    expect(page.text).toContain('personal\'s run history is left out')
    expect(page.text).toContain('toft --tenant personal runs list')
  })
  it('that is gone leads to the list, and what is none to what it is', async () => {
    const at = `${AT}/${billing.id}`
    const page = await show(billing, { [at]: refused(404, 'INITIATIVE_NOT_FOUND', 'no initiative has that name or id', 'List them.') })
    expect(page.text).toContain('This initiative is not here any more')
    close()
    const other = await show(billing, { [at]: refused(400, 'NOT_AN_INITIATIVE', 'that is a task', 'List them.') })
    expect(other.link('See what it is').getAttribute('href')).toBe(`/l/acme/artifacts/${billing.id}`)
  })
  it('copies the way to it', async () => {
    const page = await show()
    const wrote = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    await page.press('Alt+C')
    expect(wrote).toHaveBeenCalledWith(`${window.location.origin}/l/acme/initiatives/${billing.id}`)
  })
})

describe('the initiatives of a thing, on its own page', () => {
  const task = taskOf('waiting')
  const its = REAL.initiatives.of_a_task.initiatives
  const answers = (more: Answers = {}): Answers => ({ [`${LEVEL}/tasks/${task.id}`]: task, [`${AT}/of/${task.id}`]: { id: task.id, initiatives: its }, ...more })
  const field = (page: Page) => page.the('[role=group][aria-label=Initiative]', '')
  it('show on a task’s, and one is taken out', async () => {
    const page = await open(`/l/acme/tasks/${task.id}`, answers({ [`POST ${AT}/${its[0]?.id}/unlink`]: REAL.initiatives.unlinked }))
    expect(field(page).querySelector('a')?.getAttribute('href')).toBe(`/l/acme/initiatives/${its[0]?.id}`)
    await page.click(page.button('Take it out of Move <b>billing</b>'))
    expect(did(page)).toEqual([[`initiatives/${its[0]?.id}/unlink`, { things: [task.id] }]])
    expect(notice(page)).toContain('no longer belongs to')
  })
  it('offer no way out of one of Personal’s, and leave it out of what a pick takes the place of', async () => {
    const page = await open(`/l/acme/tasks/${task.id}`, answers({
      [`${AT}/of/${task.id}`]: { id: task.id, initiatives: [...its, { id: 'personal:G', name: 'personal:Garden', link_id: 'L' }] },
    }))
    expect([...field(page).querySelectorAll('a')].map((e) => e.textContent)).toEqual(['Move <b>billing</b>', 'Garden'])
    expect([...field(page).querySelectorAll('button[aria-label]')].map((e) => e.getAttribute('aria-label'))).toEqual(['Take it out of Move <b>billing</b>'])
    await page.press('Alt+N')
    expect(page.button('In place of Move <b>billing</b>').textContent).not.toContain('Garden')
  })
  it('keep the focus where the button went with its line, however late the answer is', async () => {
    let left = its
    const late = () => new Promise((give) => { window.setTimeout(() => give({ id: task.id, initiatives: left }), 300) })
    const page = await open(`/l/acme/tasks/${task.id}`, answers({
      [`${AT}/of/${task.id}`]: late, [`POST ${AT}/${its[0]?.id}/unlink`]: () => { left = []; return REAL.initiatives.unlinked },
    }))
    await later(400)
    const button = page.button('Take it out of Move <b>billing</b>')
    button.focus()
    await page.click(button)
    await later(1000)
    expect(field(page).textContent).toContain('none')
    expect(document.activeElement).toBe(field(page))
  })
  it('take another one in their place, of the level’s own', async () => {
    const page = await open(`/l/acme/tasks/${task.id}`, answers({
      [`${LEVEL}/artifacts`]: { artifacts: [{ ...REAL.artifacts.artifacts[0], id: audit.id, name: 'Audit', type: 'initiative' }], more: false },
      [`POST ${AT}/${audit.id}/link`]: REAL.initiatives.linked,
    }))
    await page.press('Alt+N')
    expect(page.of('/artifacts').at(-1)?.query).toMatchObject({ type: 'initiative', level: 'tenant' })
    await page.press('Enter')
    expect(page.button('In place of Move <b>billing</b>').getAttribute('aria-disabled')).toBeNull()
    await page.press('Enter')
    expect(did(page)).toEqual([[`initiatives/${audit.id}/link`, { things: [task.id], instead: true }]])
    expect(notice(page)).toContain('taken out of Move <b>billing</b>')
    expect(focused()).toContain('Another initiative…')
  })
  it('say before which ones it leaves, and take one beside them, by keyboard', async () => {
    const two = [...its, { id: 'B', name: 'Autumn', link_id: 'L' }]
    const page = await open(`/l/acme/tasks/${task.id}`, answers({
      [`${AT}/of/${task.id}`]: { id: task.id, initiatives: two },
      [`${LEVEL}/artifacts`]: { artifacts: [{ ...REAL.artifacts.artifacts[0], id: audit.id, name: 'Audit', type: 'initiative' }], more: false },
      [`POST ${AT}/${audit.id}/link`]: REAL.initiatives.linked,
    }))
    await page.press('Alt+N')
    for (const name of ['In place of Move <b>billing</b> and Autumn', 'Beside them']) expect(page.button(name).textContent).toContain('Pick an initiative')
    await page.press('Enter')
    await page.press('Alt+B')
    expect(did(page)).toEqual([[`initiatives/${audit.id}/link`, { things: [task.id], instead: false }]])
  })
  it('that one is in already takes it out of the others alone', async () => {
    const own = { ...REAL.artifacts.artifacts[0], id: its[0]?.id, name: its[0]?.name, type: 'initiative' }
    let now = [...its, { id: 'B', name: 'Autumn', link_id: 'L' }]
    const page = await open(`/l/acme/tasks/${task.id}`, answers({
      [`${AT}/of/${task.id}`]: () => ({ id: task.id, initiatives: now }), [`${LEVEL}/artifacts`]: { artifacts: [own], more: false },
      [`POST ${AT}/${own.id}/link`]: () => { now = its; return REAL.initiatives.linked },
    }))
    await page.press('Alt+N')
    await page.press('Enter')
    expect(page.button('Beside it').textContent).toContain('It belongs to it already')
    await page.click(page.button('In place of Autumn'))
    expect(did(page)).toHaveLength(1)
    await later(500)
    await page.press('Alt+N')
    await page.press('Enter')
    expect(page.button('Put it in').textContent).toContain('It belongs to it already')
    await page.press('Enter')
    expect(did(page)).toHaveLength(1)
  })
  it('stay to be picked again when the server refuses one', async () => {
    const page = await open(`/l/acme/tasks/${task.id}`, answers({
      [`${LEVEL}/artifacts`]: { artifacts: [{ ...REAL.artifacts.artifacts[0], id: audit.id, name: 'Audit', type: 'initiative' }], more: false },
      [`POST ${AT}/${audit.id}/link`]: refused(409, 'INITIATIVE_ARCHIVED', 'it was put away', 'Bring it back.'),
    }))
    await page.press('Alt+N')
    await page.press('Enter')
    await page.press('Enter')
    expect(notice(page)).toContain('it was put away')
    expect(page.all('.picker')).toHaveLength(1)
  })
  it('are none before the answer is there', async () => {
    const page = await open(`/l/acme/tasks/${task.id}`, answers({ [`${AT}/of/${task.id}`]: () => new Promise(() => undefined) }))
    expect(field(page).textContent).not.toMatch(/none|Put it in/)
  })
  it('show on an artifact’s page, but not on that of an initiative', async () => {
    const page = REAL.artifact.linked
    const at = `${LEVEL}/artifacts/${page.artifact.id}`
    const shown = await open(`/l/acme/artifacts/${page.artifact.id}`, { [at]: page })
    expect(field(shown).textContent).toContain('none')
    close()
    const other = await open(`/l/acme/artifacts/${page.artifact.id}`, { [at]: { ...page, artifact: { ...page.artifact, type: 'initiative' } } })
    expect(other.all('[role=group][aria-label=Initiative]')).toEqual([])
    expect(other.link('Open the initiative').getAttribute('href')).toBe(`/l/acme/initiatives/${page.artifact.id}`)
  })
})

it('Global says how many are active and paused in each level, and no name', async () => {
  const page = await open('/global/initiatives', { [`${AT}/counts`]: { ...NO_COUNTS, active: 2, paused: 1 } })
  expect(page.the('.level', 'acme').textContent).toContain('2 active, 1 paused')
  expect(page.the('.level', 'borealis').textContent).toContain('0 active')
  expect(page.the('.level', 'acme').getAttribute('href')).toBe('/l/acme/initiatives')
  expect(page.asked.filter((a) => /\/initiatives$/.test(a.path))).toEqual([])
})
