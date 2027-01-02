// Screen 22, Pipelines: a level's pipelines with how their last runs went, and the page of one.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import type { Answer, Line, Listed, Pipeline, Revision, Revisions, Run, Runs, Step, Went } from '../src/screens/pipelines/shapes'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, callOf, callsTold, close, later, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const said = REAL.pipelines
const AT = '/api/levels/acme'
const { by_region: REGIONS, nightly: NIGHTLY, new_one: NEW, spoilt: SPOILT, 'personal:year': YEAR } = said.one
const pathOf = (name: string, ...more: string[]) => [`${AT}/pipelines/pipeline/${encodeURIComponent(name)}`, ...more].join('/')
const addressOf = (name: string, query = '') => `/l/acme/pipelines/${encodeURIComponent(name)}${query}`
const runsOf = (name: string): Runs => said.runs[name as keyof typeof said.runs]
const pageOf = (page: Pipeline, more: Answers = {}): Answers => ({
  [pathOf(page.name)]: ({ query }: Asked) => (query.rev === '1' && page.name === 'by_region' ? said.earlier : page),
  [pathOf(page.name, 'runs')]: runsOf(page.name), [pathOf(page.name, 'revisions')]: said.revisions, [pathOf(page.name, 'diff')]: said.diff, [pathOf(page.name, 'sql')]: said.sql, ...more,
})
const show = (page: Pipeline, more: Answers = {}, query = '') => open(addressOf(page.name, query), pageOf(page, more))
/** What an element says, but for the key that each button shows with the focus; TIME for the moment of every run. */
const textOf = (element: Element | undefined | null) => {
  const copy = element?.cloneNode(true) as Element | undefined
  for (const key of copy?.querySelectorAll('.focused, .keys, .found-under') ?? []) key.remove()
  for (const cell of copy?.querySelectorAll('td, th, dt, dd, div, p, li, .pill, code, h2, h3, button, .strong') ?? []) cell.append(' ')
  return (copy?.textContent ?? '').replace(/today \d\d:00/g, 'TIME').replace(/\s+/g, ' ').trim()
}
const editorOf = async (page: ShownPage) => {
  const found = () => EditorView.findFromDOM(page.all('.sql').at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  return found() as EditorView
}
const cellsOf = (page: ShownPage, grid: string) => page.all(`[role=grid][aria-label="${grid}"] .grid-row`).map((row) => [...row.querySelectorAll('[role=gridcell]')].map((cell) => cell.textContent?.trim()))
const tipOf = (button: HTMLElement) => button.querySelector('.tip')?.textContent?.trim()
const rowsOf = (page: ShownPage, table: string) => page.all(`table[aria-label="${table}"] tbody tr`).map(textOf)
const stepsOf = (page: ShownPage) => page.all('.diagram-step').map((step) => `${step.className.match(/is-(\w+)/)?.[1]}: ${step.getAttribute('aria-label')}`)
const toldOf = (page: ShownPage) => textOf(page.all('.run-told')[0])
const cardOf = (page: ShownPage) => textOf(page.all('.step-card')[0])
const lastOf = (page: ShownPage, path: string) => page.of(path).at(-1)?.query
const idOf = (name: string, at = 0) => runsOf(name).runs[at]?.run_id ?? ''
/** What was started, each in the only shapes that the server takes: a text, some texts, or yes. */
const starts = (page: ShownPage) => page.of('/commands/pipeline.run/start', 'POST').map(({ body }) => {
  const { params } = body as { params: Record<string, unknown> }
  for (const one of Object.values(params).flat()) expect(one === true || typeof one === 'string', JSON.stringify(params)).toBe(true)
  return params
})
const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }

// -- the list ------------------------------------------------------------------------------------

describe('the list', () => {
  const LIST: Answers = { [`${AT}/pipelines`]: said.list }
  const listOf = (...pipelines: Line[]): Answers => ({ [`${AT}/pipelines`]: { pipelines, more: 0 } satisfies Listed })
  const lineOf = (name: string, more: Partial<Line> = {}): Line => ({ ...said.list.pipelines.find((line) => line.name === name) as Line, ...more })

  it('has each pipeline with its latest revision, its last run and what it writes, what failed first and personal’s last', async () => {
    const page = await open('/l/acme/pipelines', LIST)
    expect(page.text).toContain('4 pipelines in acme, and 1 of Personal’s, read-only here.')
    const rows = rowsOf(page, 'Pipelines')
    expect(rows.map((row) => /(personal:)?(nightly|\w+_\w+|spoilt|year) rev \d/.exec(row)?.[0])).toEqual(['nightly rev 1', 'by_region rev 2', 'new_one rev 1', 'spoilt rev 1', 'personal:year rev 1'])
    expect(rows[0]).toMatch(/failed\s*TIME · 7\.0 s\s*in step sane: 1 rule broken/)
    expect(rows[1]).toMatch(/The web shop's <b>orders<\/b>, by region\. succeeded.*1 warning in step sane.*sales\.by_region/)
    expect(rows[2]).toContain('never run')
    expect(rows.join(' ')).not.toMatch(/\bnull\b|undefined|NaN/)
    expect(page.link('sales.by_region').getAttribute('href')).toBe('/l/acme/lakes/sales.by_region')
    expect(page.link('personal:year').getAttribute('href')).toBe('/l/acme/pipelines/personal%3Ayear')
    expect(page.all('.ran-bar')).toHaveLength(1)
    expect(page.asked.every(({ method, path }) => method === 'GET' || path.endsWith('/visit'))).toBe(true) // looking starts nothing
  })
  it('says first which of the level’s own failed, where, and what it had written, and opens it by a key', async () => {
    const page = await open('/l/acme/pipelines', { ...LIST, ...pageOf(NIGHTLY) })
    expect(toldOf(page)).toMatch(/^nightly failed TIME in step sane ?step `sane` \(check\): 1 rule failed: rule 1 \(not_null\): 1 violation ?Already written: sales\.copy version 0/)
    await page.press('Alt+O')
    expect(location.pathname).toBe('/l/acme/pipelines/nightly')
    close()
    const bad = lineOf('nightly')
    const crashed = await open('/l/acme/pipelines', listOf({ ...bad, last: bad.last && { ...bad.last, failed: null, done: 2 } }))
    expect(toldOf(crashed)).toMatch(/^nightly failed TIME after 2 steps.*Already written: sales\.copy version 0/) // no step told why
    close()
    const theirs = await open('/l/acme/pipelines', listOf(lineOf('new_one'), { ...bad, name: 'personal:x' }))
    expect(theirs.all('.run-told')).toEqual([]) // that is for Personal to mend
  })
  it('shows the runs before the last with the newest at the right, and what stopped when something did', async () => {
    const before = ['success', 'failed', 'success'].map((status, at) => ({ run_id: `R${at}`, status, started_at: '2025-03-04T05:06:07+00:00' }))
    const page = await open('/l/acme/pipelines', listOf(lineOf('by_region', { before })))
    expect(page.all('.ran-bar').map((bar) => bar.className)).toEqual(['ran-bar ran-success', 'ran-bar ran-failed', 'ran-bar ran-success'])
    page.answers[`${AT}/pipelines`] = { pipelines: [lineOf('by_region', { before: before.slice(1) })], more: 0 }
    await later(16_000)
    expect(page.all('.ran-bar').map((bar) => bar.className)).toEqual(['ran-bar ran-success', 'ran-bar ran-failed'])
    expect(page.all('button.chip').map(textOf).join()).not.toContain('Stopped')
    close()
    const { last } = lineOf('nightly')
    const stopped = await open('/l/acme/pipelines', listOf(lineOf('nightly', { last: last && { ...last, status: 'cancelled' } })))
    expect(textOf(stopped.the('button.chip', 'Stopped'))).toBe('Stopped1')
    close()
    const none = await open('/l/acme/pipelines?show=stopped', LIST) // its chip is there to be taken back
    expect(none.the('button.chip', 'Stopped').getAttribute('aria-current')).toBe('true')
  })
  it('is filtered by a word of its name, its text or a table, and by how the last run went', async () => {
    const page = await open('/l/acme/pipelines', LIST)
    const names = () => rowsOf(page, 'Pipelines').map((row) => row.split(' ')[0])
    await page.press('Alt+Q')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Filter pipelines')
    await page.type('Filter pipelines', 'SHOP')
    expect(names()).toEqual(['by_region'])
    await page.type('Filter pipelines', 'sales.copy')
    expect(names()).toEqual(['nightly'])
    await page.type('Filter pipelines', 'diary.days')
    expect(rowsOf(page, 'Pipelines')[0]).toContain('reads personal:diary.days')
    expect(page.all('.run-told')).toEqual([]) // the reader looks for another thing
    await page.press('Alt+X')
    expect(names()).toHaveLength(5)
    await page.click(page.the('button.chip', 'Never run'))
    expect(names()).toEqual(['new_one', 'spoilt'])
    expect(location.search).toBe('?show=never')
    await page.click(page.the('button.chip', 'Running'))
    expect(page.text).toContain('No pipelines match these filters')
  })
  it('says which inputs are newer than the last good run read, and filters by that', async () => {
    const page = await open('/l/acme/pipelines', LIST)
    const inputsOf = (name: string) => textOf(page.the('table[aria-label="Pipelines"] tbody tr', `${name}rev`).children[2])
    expect(inputsOf('by_region')).toMatch(/^Inputs newer: sales\.orders, TIME$/)
    expect(['new_one', 'nightly', 'personal:year'].map(inputsOf)).toEqual(['Never ran', 'No run ended well', 'Shown in Personal'])
    const chip = page.the('button.chip', 'Inputs newer')
    expect(textOf(chip)).toBe('Inputs newer1')
    await page.click(chip)
    expect(location.search).toBe('?show=newer')
    expect(rowsOf(page, 'Pipelines')).toHaveLength(1)
    expect(page.text).toContain('Not among these: 3 that never ran well.')
    page.answers[`${AT}/pipelines`] = { pipelines: [lineOf('by_region', { inputs: { state: 'not_known', last_good_at: null, last_good_rev: null, newer: [], not_known: [{ kind: 'database', name: 'erp', version: null }], after: [] } })], more: 0 }
    await later(16_000)
    expect(page.text).toContain('No pipelines match these filters') // which is no word on this one
    expect(page.text).toContain('Not among these: 1 with an input that is not known.')
    expect(page.asked.every(({ method, path }) => method === 'GET' || path.endsWith('/visit') || path.endsWith('/screens/pipelines'))).toBe(true)
  })
  it('asks again soon while a run goes on, and shows how it goes', async () => {
    const last = lineOf('by_region').last
    const going = lineOf('by_region', { last: last && { ...last, status: 'running', finished_at: null, done: 2, warned: [], writes: [] } })
    const page = await open('/l/acme/pipelines', listOf(going))
    expect(rowsOf(page, 'Pipelines')[0]).toMatch(/running.*TIME · now/)
    page.answers[`${AT}/pipelines`] = said.list
    await later(3100)
    expect(rowsOf(page, 'Pipelines')).toHaveLength(5)
  })
  it('without any, says what one is and what makes one', async () => {
    const page = await open('/l/acme/pipelines', listOf(lineOf('personal:year')))
    expect(page.text).toContain('No pipelines in acme yet')
    expect(page.text).toContain('toft makes a notebook with those steps.') // tests/newpipeline.test.ts goes on with it
    expect(rowsOf(page, 'Pipelines')).toHaveLength(1) // personal's stay
  })
  it('of very many, says how many are left out and what lists them all', async () => {
    const page = await open('/l/acme/pipelines', { [`${AT}/pipelines`]: { ...said.list, more: 1200 } })
    expect(page.text).toContain('1,200 more pipelines are not on this page')
    expect(page.text).toContain('toft --tenant acme pipeline list')
  })
  it('is counted in each level on the Global page', async () => {
    const page = await open('/global/pipelines', Object.fromEntries(['personal', 'acme', 'borealis'].map((level) => [`/api/levels/${level}/pipelines/count`, said.count])))
    expect(page.text).toContain('4 pipelines')
    expect(page.text).toContain('1 failed')
  })
})

// -- the steps -----------------------------------------------------------------------------------

describe('the page of a pipeline', () => {
  it('draws the steps as the last real run left them, a dry one being known only by how it ended', async () => {
    const page = await show(REGIONS)
    expect(page.the('h1', '').textContent).toBe('by_region')
    expect(stepsOf(page)).toEqual([
      'done: orders, lake, 3 rows, 1.5 s', 'done: big, filter, 3 rows, 1.5 s', 'warned: sane, check, 3 rows, 1 warning', 'done: regions, sql, 2 rows, 1.5 s', 'done: store, write, 2 rows, 1.5 s',
    ])
    expect(toldOf(page)).toContain('succeeded Every step ended well. Started TIME, took 7.0 s. Wrote sales.by_region version 0.')
    expect(toldOf(page)).toContain('CHECK_WARNING') // which the run index has of its steps
    expect(rowsOf(page, 'Every step')).toEqual(['orders lake 3 1.5 s', 'big filter 3 1.5 s', 'sane check 3 1.5 s 1 rule broken, only a warning', 'regions sql 2 1.5 s', 'store write 2 1.5 s sales.by_region version 0'])
    expect(page.all('.step-line').length).toBe(4)
    expect(document.title).toContain('by_region')
    expect(page.text).not.toMatch(/\bnull\b|undefined|NaN/)
    expect(page.asked.every(({ method, path }) => method === 'GET' || path.endsWith('/visit'))).toBe(true)
  })
  it('opens the step that failed, with its error, its rules and how often each was broken', async () => {
    const page = await show(NIGHTLY)
    expect(stepsOf(page)).toEqual(['done: orders, lake, 3 rows, 1.5 s', 'done: copy, write, 3 rows, 1.5 s', 'failed: sane, check, failed, 1.5 s', 'skipped: done, write, did not run'])
    expect(toldOf(page)).toContain('failed Step sane failed. Started TIME, took 7.0 s. Already written, and kept: sales.copy version 0.')
    expect(toldOf(page)).toContain('How to fix')
    expect(cardOf(page)).toContain('sane check failed')
    expect(cardOf(page)).toMatch(/CHECK_FAILED ?step `sane` \(check\): 1 rule failed: rule 1 \(not_null\): 1 violation/)
    expect(rowsOf(page, 'Findings')).toEqual(['1 not_null error 1', '2 not_null warn 1'])
    expect(page.all('.diagram-step[aria-current=true]').map((step) => step.title)).toEqual(['sane'])
    // every step instead, which stays so on a reload
    await page.press('Alt+E')
    expect(rowsOf(page, 'Every step')).toHaveLength(4)
    expect(location.search).toBe('?step=-')
  })
  it('shows a step’s facts, its links and its SQL, and goes to what it takes', async () => {
    const page = await show(REGIONS, {}, '?step=regions')
    expect(cardOf(page)).toContain('Rows 2')
    expect(lastOf(page, '/sql')).toEqual({ rev: '2', step: 'regions', sha256: REGIONS.steps.find(({ id }) => id === 'regions')?.sql_sha256 })
    const editor = await editorOf(page)
    expect(editor.state.doc.toString()).toBe(said.sql.sql)
    expect(editor.state.readOnly).toBe(true)
    await page.click(page.the('.step-card dd button', 'sane'))
    expect(location.search).toBe('?step=sane')
    await page.click(page.the('.diagram-step', 'store'))
    expect(page.the('.step-card dd a', 'sales.by_region version 0').getAttribute('href')).toBe('/l/acme/lakes/sales.by_region')
    expect(cardOf(page)).toContain('mode overwrite')
    expect(cardOf(page)).not.toContain('table') // the link beside it names the table
    await page.click(page.the('.diagram-step', 'store')) // again: every step
    expect(rowsOf(page, 'Every step')).toHaveLength(5)
  })
  it('goes from a step to the slice whose table it takes, and says what a slice and a constant make', async () => {
    const bare = { inputs: [], sql_sha256: null, args: [], reads: null, writes: null, query: null, makes: null }
    const steps = [
      { ...bare, id: 's1', op: 'slice', makes: 'big', reads: 'sales.orders' }, { ...bare, id: 's2', op: 'var', makes: ':least' },
      { ...bare, id: 's3', op: 'slice', inputs: ['s4'], makes: ':ids' }, { ...bare, id: 's4', op: 'filter', inputs: ['big'] },
    ]
    const page = await show({ ...REGIONS, steps }, {}, '?step=s4')
    await page.click(page.the('.step-card dd button', 'big'))
    expect(location.search).toBe('?step=s1')
    expect(cardOf(page)).toContain('Takes nothing: its rows come from outside Reads sales.orders Makes big, a table for the steps after it')
    expect(page.the('.step-card dd a', 'sales.orders').getAttribute('href')).toBe('/l/acme/lakes/sales.orders')
    await page.click(page.the('.diagram-step', 's2'))
    expect(cardOf(page)).toContain('Takes nothing: its value is written in it Makes :least, a variable')
    await page.click(page.the('.diagram-step', 's3'))
    expect(cardOf(page)).toContain('Makes :ids, a variable')
  })
  it('shows a step’s SQL only as its own: not that of the step before it, nor why that failed', async () => {
    const two = { ...REGIONS, steps: REGIONS.steps.map((step) => (step.id === 'big' ? { ...step, sql_sha256: 'of-big' } : step)) }
    let tell: (sql: object) => void = () => undefined
    const SQL = pathOf('by_region', 'sql')
    const page = await show(two, { [SQL]: ({ query }: Asked) => (query.step === 'big' ? new Promise((ok) => { tell = ok }) : said.sql) }, '?step=regions')
    const nameOf = (editor: EditorView) => editor.contentDOM.getAttribute('aria-label')
    expect(nameOf(await editorOf(page))).toBe('The SQL of step regions')
    await page.click(page.the('.diagram-step', 'big'))
    expect(page.the('h2.mono', '').textContent).toBe('big')
    expect(page.all('.sql')).toEqual([])
    expect(cardOf(page)).toContain('Asking for its SQL…')
    tell({ sql: 'select 7 as big', more: 1200 })
    await settled()
    const big = await editorOf(page)
    expect([big.state.doc.toString(), nameOf(big)]).toEqual(['select 7 as big', 'The SQL of step big'])
    expect(cardOf(page)).toContain('1,200 more characters are not shown.')
    expect(page.of('/sql').map(({ query }) => query.step)).toEqual(['regions', 'big'])
    await later(60_000) // the page asks for the pipeline and its runs meanwhile
    expect(page.of('/sql')).toHaveLength(2)
    // one that can't be had is said of its own step alone
    page.answers[SQL] = ({ query }: Asked) => (query.step === 'big' ? refused(500, 'LOST', 'no SQL of big', '') : new Promise(() => undefined))
    await page.click(page.the('.diagram-step', 'orders'))
    await page.click(page.the('.diagram-step', 'big'))
    expect(cardOf(page)).toContain('no SQL of big')
    await page.click(page.the('.diagram-step', 'regions'))
    expect(cardOf(page)).not.toContain('no SQL of big')
    expect(cardOf(page)).toContain('Asking for its SQL…')
  })
  it('is all in the diagram by the arrows, which is one stop of the Tab key', async () => {
    const page = await show(NIGHTLY, {}, '?step=-')
    const on = () => (document.activeElement as HTMLElement).title
    const stops = () => page.all('.diagram-step').filter((step) => step.tabIndex === 0).map((step) => step.title)
    expect(stops()).toEqual(['orders'])
    page.all('.diagram-step')[0]?.focus()
    await page.press('ArrowDown')
    expect(on()).toBe('copy')
    await page.press('ArrowRight')
    expect(on()).toBe('sane')
    await page.press('ArrowRight')
    expect(on()).toBe('sane')
    await page.press('ArrowDown')
    expect(on()).toBe('done')
    expect(stops()).toEqual(['done'])
    await page.press('ArrowUp')
    await page.press('ArrowLeft')
    expect(on()).toBe('copy')
    await page.press('End')
    expect(on()).toBe('done')
    await page.press('Home')
    expect(on()).toBe('orders')
    await page.press('Ctrl+End') // the browser's own
    expect(on()).toBe('orders')
  })
  it('of an earlier run draws the revision that it ran, and says so', async () => {
    const page = await show(REGIONS)
    await page.click(page.all('.chip')[2] as HTMLElement)
    expect(lastOf(page, 'pipeline/by_region')).toEqual({ rev: '1' })
    expect(stepsOf(page)).toEqual(['done: orders, lake, 3 rows, 1.5 s', 'done: big, filter, 3 rows, 1.5 s', 'done: store, write, 3 rows, 1.5 s'])
    expect(page.text).toContain('This is rev 1; rev 2 is the latest, and what Run runs.')
    expect(location.search).toBe(`?run=${idOf('by_region', 2)}`)
    await page.click(page.link('Draw rev 2'))
    expect(stepsOf(page)).toHaveLength(5)
  })
  it('never draws a run on another revision while the right one is on its way', async () => {
    let answer: (page: Pipeline) => void = () => undefined
    const page = await show(REGIONS, { [pathOf('by_region')]: ({ query }: Asked) => (query.rev === '1' ? new Promise((ok) => { answer = ok }) : REGIONS) })
    await page.click(page.all('.chip')[2] as HTMLElement)
    expect(page.all('.diagram-step')).toEqual([])
    expect(page.text).toContain('Asking for rev 1…')
    answer(said.earlier)
    await settled()
    expect(stepsOf(page)).toHaveLength(3)
  })
  it('of a dry run from history says how it went, and that history has neither its steps nor its rows', async () => {
    const id = idOf('nightly')
    const history = { ...REAL.run.failed, run_id: id, result: { ...REAL.run.failed.result, report: { rev: 1, failed: 'sane', dry_run: true }, errors: said.dry.failed.errors, warnings: [] } }
    const page = await show(NIGHTLY, { [`${AT}/runs/${id}`]: history }, `?run=${id}`)
    expect(toldOf(page)).toContain('Step sane failed. Dry run of TIME')
    expect(toldOf(page)).toContain('1 rule failed')
    expect(stepsOf(page)[2]).toBe('failed: sane, check, failed')
    expect(page.of(`/runs/${id}`)).toHaveLength(1)
  })
  it('takes what history says of a run for that run alone', async () => {
    const [one, two] = [idOf('nightly'), 'ANOTHER']
    const runs = [...runsOf('nightly').runs, { ...runsOf('nightly').runs[0] as Run, run_id: two }]
    const of = (id: string) => ({ ...REAL.run.failed, run_id: id, result: { ...REAL.run.failed.result, report: { rev: 1, failed: 'sane', dry_run: true } } })
    const page = await show(NIGHTLY, {
      [pathOf('nightly', 'runs')]: { runs, more: false }, [`${AT}/runs/${one}`]: of(one), [`${AT}/runs/${two}`]: () => new Promise(() => undefined),
    }, `?run=${one}`)
    expect(toldOf(page)).toContain('Step sane failed.')
    await page.click(page.all('.chip').at(-1) as HTMLElement)
    expect(location.search).toBe(`?run=${two}`)
    expect(toldOf(page)).toContain('It failed.')
    expect(stepsOf(page).join()).not.toContain('failed')
  })
  it('of a dry run does not say where it failed until history does, nor when history can’t', async () => {
    const id = idOf('nightly')
    let tell: (run: object) => void = () => undefined
    const HISTORY = `${AT}/runs/${id}`
    const page = await show(NIGHTLY, { [HISTORY]: () => new Promise((ok) => { tell = ok }) }, `?run=${id}`)
    expect(toldOf(page)).toMatch(/^failed It failed\. Dry run of TIME.* Nothing was written\. Open the run$/)
    tell({ ...REAL.run.failed, run_id: id, result: { ...REAL.run.failed.result, report: { rev: 1, failed: 'sane', dry_run: true } } })
    await settled()
    expect(toldOf(page)).toContain('Step sane failed. Dry run of TIME')
    close()
    const lost = await show(NIGHTLY, { [HISTORY]: refused(500, 'LOST', 'no answer', '') }, `?run=${id}`)
    expect(toldOf(lost)).toContain('failed It failed. Dry run of TIME')
    expect(lost.text).toContain('LOST') // the shell says why, and asks again by a key
  })
  it('of a run from long ago says whether it was a dry one once history does', async () => {
    const id = idOf('nightly')
    const old = runsOf('nightly').runs.map((each) => ({ ...each, dry_run: null }))
    const HISTORY = `${AT}/runs/${id}`
    const more = { [pathOf('nightly', 'runs')]: { runs: old, more: false } }
    const lost = await show(NIGHTLY, { ...more, [HISTORY]: refused(500, 'LOST', 'no answer', '') }, `?run=${id}`)
    expect(toldOf(lost)).toContain('It failed. Started TIME')
    expect(toldOf(lost)).toContain('Whether it was a dry run, which writes nothing, is not known here.')
    close()
    const page = await show(NIGHTLY, { ...more, [HISTORY]: { ...REAL.run.failed, run_id: id, params: { dry_run: true }, result: null } }, `?run=${id}`)
    expect(toldOf(page)).toMatch(/It failed\. Dry run of TIME.* Nothing was written\./)
    expect(page.all('.chip').map((chip) => chip.hasAttribute('aria-current'))).toEqual(old.map((_, at) => at === 0))
  })
  it('says of a step what it can’t tell: an op this toft lacks, a rule that could not run, only the first rows', async () => {
    const [orders, big, ...others] = REGIONS.steps as [Step, Step, ...Step[]]
    const steps = [{ ...orders, reads: null, query: 'orders_of' }, { ...big, op: 'teleport', args: null }, ...others]
    const [dry, last] = runsOf('by_region').runs as [Run, Run]
    const findings = [{ rule: 1, type: 'range', level: 'warn', violations: null }, { rule: 2, type: 'unique', level: 'warn', violations: 0 }]
    const ran = { ...last, steps: (last.steps ?? []).map((step) => (step.id === 'orders' ? { ...step, rows: 1000, first_rows: 1000 } : step.id === 'sane' ? { ...step, findings } : step)) }
    const page = await show({ ...REGIONS, steps }, { [pathOf('by_region', 'runs')]: { runs: [dry, ran], more: false } }, '?step=orders')
    expect(page.link('orders_of').getAttribute('href')).toBe('/l/acme/queries/orders_of')
    expect(cardOf(page)).toContain('Rows 1,000 (from the first 1,000 of a source)')
    await page.click(page.the('.diagram-step', 'big'))
    expect(cardOf(page)).toContain('This toft has no op teleport, so it can’t tell them.')
    await page.click(page.the('.diagram-step', 'sane'))
    expect(rowsOf(page, 'Findings')).toEqual(['1 range warn could not run', '2 unique warn 0'])
  })
  it('lights up the lines of the step that is picked, and scrolls the diagram to it, not the page', async () => {
    const page = await show(REGIONS)
    expect(page.all('.is-lit')).toHaveLength(0)
    const box = page.the('.steps-box', '')
    Object.defineProperty(page.the('.diagram-step', 'store'), 'offsetTop', { value: 900 })
    await page.click(page.the('button.head', 'store'))
    expect(page.all('.is-lit')).toHaveLength(1)
    expect(box.scrollTop).toBe(912)
    await page.click(page.the('.diagram-step', 'sane'))
    expect(page.all('.is-lit')).toHaveLength(2)
  })
  it('that never ran draws what its document says, and how to begin', async () => {
    const page = await show(NEW)
    expect(toldOf(page)).toContain('It has never run in acme. Start with a dry run')
    expect(stepsOf(page)).toEqual(['waiting: orders, lake, sales.orders', 'waiting: store, write, sales.new'])
    expect(rowsOf(page, 'Every step')[1]).toContain('table: sales.new')
  })
  it('that this toft can’t run says why, and runs nothing', async () => {
    const page = await show(SPOILT)
    expect(page.text).toContain('step `store`: `teleport` is no op')
    expect(tipOf(page.button('Dry run'))).toBe('Its document can’t be run by this toft')
    for (const keys of ['Alt+R', 'Alt+W']) await page.press(keys)
    expect(page.all('dialog')).toEqual([])
  })
  it('follows a run that goes on, step by step, with its log', async () => {
    const [, done] = runsOf('by_region').runs as [Run, Run]
    const going: Run = { ...done, status: 'running', finished_at: null, writes: [], steps: (done.steps ?? []).slice(0, 2) }
    const page = await show(REGIONS, { [pathOf('by_region', 'runs')]: { runs: [going], more: false }, [`${AT}/runs/${going.run_id}`]: { usually_takes: '8m02s' }, [`${AT}/runs/${going.run_id}/log`]: { log: 'step 2 of 5\n', start: 0, end: 12, size: 12, live: true } })
    expect(toldOf(page)).toMatch(/running Running since TIME\. Step 3 of 5: sane\./)
    expect(stepsOf(page).slice(1, 4)).toEqual(['done: big, filter, 3 rows, 1.5 s', 'running: sane, check, running', 'waiting: regions, sql'])
    expect(page.text).toContain('step 2 of 5')
    await later(2000)
    expect(toldOf(page)).toMatch(/Running since TIME\. It usually takes 8m02s\. Step 3 of 5: sane\./)
    page.answers[pathOf('by_region', 'runs')] = runsOf('by_region')
    await later(1500)
    expect(toldOf(page)).toContain('Every step ended well.')
  })
  it('of a run that was stopped shows the step it stopped in, and no error of that step’s engine', async () => {
    const [, done] = runsOf('by_region').runs as [Run, Run]
    const [first, second, third] = done.steps as [Went, Went, Went]
    const cut: Run = { ...done, status: 'interrupted', writes: [], steps: [first, second, { ...third, rows: null, error: { code: 'SQL_ERROR' } }] }
    const page = await show(REGIONS, { [pathOf('by_region', 'runs')]: { runs: [cut], more: false } })
    expect(toldOf(page)).toMatch(/interrupted It was cut off: .* Nothing was written\./)
    expect(stepsOf(page).slice(2, 4)).toEqual([expect.stringMatching(/^skipped: sane, check, stopped, /), 'skipped: regions, sql, did not run'])
    expect(cardOf(page)).toMatch(/^sane check stopped /)
    expect(page.text).not.toContain('SQL_ERROR')
  })
  it('has the last five runs above the steps, and the one that shows when it is older', async () => {
    const [first] = runsOf('by_region').runs.slice(1) as [Run]
    const runs = Array.from({ length: 8 }, (_, at) => ({ ...first, run_id: `R${at}` }))
    const page = await show(REGIONS, { [pathOf('by_region', 'runs')]: { runs, more: false } }, '?run=R6')
    expect(page.all('.chip').map((chip) => chip.hasAttribute('aria-current'))).toEqual([false, false, false, false, false, true])
    await page.click(page.all('.chip')[1] as HTMLElement)
    expect(page.all('.chip')).toHaveLength(5)
    // the link to the older ones is gone as its tab opens: that tab has the focus then
    page.link('Older runs').focus()
    await page.click(page.link('Older runs'))
    expect(textOf(document.activeElement)).toBe('Runs 8')
    // what is shown stays from tab to tab
    await page.click(page.link('Steps 5'))
    expect(location.search).toBe('?run=R1')
    expect(page.all('.chip')[1]?.getAttribute('aria-current')).toBe('true')
  })
  it('is there at once for who comes back to it, as it was left', async () => {
    const page = await show(REGIONS)
    const steps = stepsOf(page)
    await page.click(page.the('.crumbs a', 'Pipelines'))
    for (const what of [[], ['runs']]) page.answers[pathOf('by_region', ...what)] = () => new Promise(() => undefined)
    history.back()
    await later(50)
    expect(location.pathname).toBe('/l/acme/pipelines/by_region')
    expect([page.the('h1', '').textContent, stepsOf(page)]).toEqual(['by_region', steps])
    expect(document.title).toContain('by_region')
  })
  it('that can’t be had says why once', async () => {
    const page = await show(REGIONS, { [pathOf('by_region')]: refused(500, 'LOST', 'the catalog is away', 'Wait.') })
    expect(page.text.split('the catalog is away')).toHaveLength(2)
  })
  it('looks further back for the run that its address names, once, and says when it has none', async () => {
    const id = idOf('by_region', 2)
    const page = await show(REGIONS, { [pathOf('by_region', 'runs')]: ({ query }: Asked) => (query.limit === '20' ? { runs: runsOf('by_region').runs.slice(0, 1), more: true } : runsOf('by_region')) }, `?run=${id}`)
    await settled()
    expect(page.of('/runs').filter(({ path }) => path.includes('pipeline/')).map(({ query }) => query.limit)).toEqual(['20', '1000'])
    expect(stepsOf(page)).toHaveLength(3)
    close()
    const lost = await show(REGIONS, {}, '?run=01KXXXXXXXXXXXXXXXXXXXXXXX')
    expect(lost.text).toContain('This run is not among those of the pipeline')
    expect(lost.link('Open the run').getAttribute('href')).toBe('/l/acme/runs/01KXXXXXXXXXXXXXXXXXXXXXXX')
  })
  it('that is gone says so and leads back, and one whose revision is not there shows the latest', async () => {
    const page = await open(addressOf('by_regio'), { [pathOf('by_regio')]: refused(404, 'PIPELINE_NOT_FOUND', said.gone.error.message, said.gone.error.hint ?? ''), [pathOf('by_regio', 'runs')]: refused(404, 'PIPELINE_NOT_FOUND', 'x', 'y') })
    expect(page.text).toContain('This pipeline is not here any more')
    expect(page.text).toContain('Did you mean `by_region`?')
    expect(page.text).not.toContain('PIPELINE_NOT_FOUND') // said once, in words
    close()
    // it goes while its page is open: the runs are asked for more often, so they hear of it first
    const goes = await show(REGIONS)
    const gone = refused(404, 'PIPELINE_NOT_FOUND', said.gone.error.message, said.gone.error.hint ?? '')
    Object.assign(goes.answers, { [pathOf('by_region')]: gone, [pathOf('by_region', 'runs')]: gone.clone() })
    await later(11_000)
    expect(goes.text).toContain('This pipeline is not here any more')
    expect(goes.text).not.toContain('PIPELINE_NOT_FOUND')
    close()
    const { code, message, hint } = said.no_rev.error
    const no = await show(REGIONS, { [pathOf('by_region')]: ({ query }: Asked) => (query.rev === '9' ? refused(404, code, message, hint ?? '') : REGIONS) }, '?rev=9')
    expect(no.text).toContain('the pipeline `by_region` has no revision 9')
    expect(no.text).toContain('Its revisions: 1-2.')
    expect(no.text).not.toContain('not here any more')
    await no.click(no.link('Show its latest revision'))
    expect(location.pathname + location.search).toBe('/l/acme/pipelines/by_region')
    expect(stepsOf(no)).toHaveLength(5)
  })
  it('of Personal’s is read-only in a tenant: it runs and is changed there', async () => {
    const page = await show(YEAR)
    expect(page.the('h1', '').textContent).toBe('personal:year')
    // what Personal's run index lacks, Personal's own history has
    const theirs = runsOf('personal:year').runs.map((each) => ({ ...each, run_id: 'P', status: 'failed', steps: null, writes: null }))
    page.answers[pathOf('personal:year', 'runs')] = { runs: theirs, more: false }
    page.answers['/api/levels/personal/runs/P'] = { ...REAL.run.failed, run_id: 'P' }
    await later(11_000)
    expect([page.of('/personal/runs/P').length, page.of('/acme/runs/P').length]).toEqual([1, 0])
    page.answers[pathOf('personal:year', 'runs')] = runsOf('personal:year')
    await later(11_000)
    expect(page.text).toContain('Personal · read-only in acme.')
    expect(tipOf(page.button('Dry run'))).toBe('Personal’s runs in Personal: open it there')
    expect(page.button('Use here').getAttribute('aria-disabled')).toBeNull()
    for (const keys of ['Alt+R', 'Alt+W']) await page.press(keys)
    expect(page.all('dialog')).toEqual([])
    expect(page.link('Open in Personal').getAttribute('href')).toBe('/l/personal/pipelines/year')
    expect(toldOf(page)).toContain('personal:diary.year version 0')
    await page.press('Alt+O') // its run is in Personal's history
    expect(location.pathname).toBe(`/l/personal/runs/${idOf('personal:year')}`)
  })
  it('of Personal’s shows how a run of it goes, but not its log, which is in Personal', async () => {
    const [last] = runsOf('personal:year').runs
    const goes = { ...last, status: 'running', finished_at: null, steps: [] } as unknown as Run
    const page = await show(YEAR, { [pathOf('personal:year', 'runs')]: { runs: [goes], more: false } })
    expect(toldOf(page)).toContain('running')
    expect(page.all('.log-card')).toEqual([])
    expect(page.of('/log')).toEqual([])
  })
  it('of an archived tenant runs nothing', async () => {
    const page = await show(REGIONS, { '/api/start': archived })
    expect(tipOf(page.button('Dry run'))).toContain('archived')
  })
})

it('an artifact that is a pipeline leads to its page by its name, for as long as something has it', async () => {
  const one = REAL.artifact.linked
  const linkOf = async (more: object) => {
    const page = await open('/l/acme/artifacts/P', { [`${AT}/artifacts/P`]: { ...one, artifact: { ...one.artifact, id: 'P', type: 'pipeline', name: 'nightly', ...more } } })
    const [link] = page.all('a').filter((each) => textOf(each) === 'Open the pipeline')
    close()
    return link?.getAttribute('href')
  }
  expect(await linkOf({ status: 'active' })).toBe('/l/acme/pipelines/nightly')
  // its page would say that it is not here: another may have the name by now
  for (const status of ['superseded', 'archived']) expect(await linkOf({ status })).toBeUndefined()
})

// -- its runs and its revisions ------------------------------------------------------------------

const ALL = pathOf('by_region', 'revisions')
/** `count` revisions as the server lists them: the newest, up to the limit, and the `latest`. */
const revisionsOf = (count: number, latest = count) => ({ query }: Pick<Asked, 'query'>): Revisions => {
  const all = Array.from({ length: count }, (_, at) => count - at)
  const [first] = said.revisions.revisions as [Revision, Revision]
  return { count, revisions: all.filter((rev, at) => at < Number(query.limit) || rev === latest).map((rev) => ({ ...first, rev })) }
}
const rowsIn = (page: ShownPage) => rowsOf(page, 'Every revision').map((row) => Number(/rev (\d+)/.exec(row)?.[1]))

describe('the runs and the revisions', () => {
  it('lists every run, dry ones too, with who started it, its result and the way to its steps and its page', async () => {
    const page = await show(REGIONS, {}, '?tab=runs')
    const rows = rowsOf(page, 'Runs')
    expect(rows).toHaveLength(3)
    expect(rows[0]).toMatch(/^succeeded\s*dry run\s*TIME.*from a script.*nothing written/)
    expect(rows[1]).toMatch(/rev 2 wrote sales\.by_region version 0/)
    expect(page.link(idOf('by_region', 1)).getAttribute('href')).toBe(`/l/acme/runs/${idOf('by_region', 1)}`)
    await page.click(page.all('table .button.head')[2] as HTMLElement)
    expect(location.search).toBe(`?run=${idOf('by_region', 2)}`)
    expect(stepsOf(page)).toHaveLength(3)
  })
  it('asks for older runs by a key, and shows what failed in one', async () => {
    const page = await show(NIGHTLY, { [pathOf('nightly', 'runs')]: { ...runsOf('nightly'), more: true } }, '?tab=runs')
    expect(textOf(page.link('Runs 2+'))).toBe('Runs 2+')
    expect(rowsOf(page, 'Runs')[1]).toContain('failed in sane; wrote sales.copy version 0')
    await page.press('Alt+M')
    expect(lastOf(page, 'nightly/runs')).toEqual({ limit: '70' })
    close()
    expect((await show(NEW, {}, '?tab=runs')).text).toContain('It has never run in acme')
    close()
    const theirs = await show(YEAR, { [pathOf('personal:year', 'runs')]: { runs: [], more: false } })
    expect(toldOf(theirs)).toContain('It has never run in Personal.')
  })
  it('says what changed between two revisions, step by step, and draws either', async () => {
    const page = await show(REGIONS, {}, '?tab=revisions')
    expect(lastOf(page, '/diff')).toEqual({ a: '1', b: '2' })
    const boxes = page.all('.rev-change').map(textOf)
    expect(boxes).toHaveLength(6)
    expect(boxes[2]).toBe('store args.table −before: sales.big +after: sales.by_region')
    expect(boxes[4]).toContain('sane a new step')
    expect(boxes[0]).toBe('vars.since +after: null')
    await page.fill('From', '2')
    expect(page.text).toContain('Pick two different revisions to compare them.')
    expect(location.search).toBe('?tab=revisions&from=2')
    await page.click(page.link('Draw rev 1'))
    expect(location.search).toBe('?rev=1')
    expect(toldOf(page)).toContain('Started TIME') // the last run of that revision
    expect(page.all('.chip').map((chip) => chip.hasAttribute('aria-current'))).toEqual([false, false, true])
    expect(stepsOf(page)).toHaveLength(3)
  })
  it('says which id a step had, where one put in before it gave it another', async () => {
    const taken = { step: 's3', what: 'inputs', before: '["s1"]', after: '["s2"]', was: 's2' }
    const page = await show(REGIONS, { [pathOf('by_region', 'diff')]: { a: 1, b: 2, changes: [taken, { ...taken, step: 'big', was: null }] } }, '?tab=revisions')
    expect(page.all('.rev-change-what').map(textOf)).toEqual(['s3 (s2 before) inputs', 'big inputs'])
  })
  it('says what changed only of the two that are picked: not of those before them, nor an answer that comes late', async () => {
    const three = { ...REGIONS, rev: 3, latest: 3, count: 3 }
    const tell = new Map<string, (diff: object) => void>()
    const page = await show(three, { [pathOf('by_region', 'revisions')]: revisionsOf(3), [pathOf('by_region', 'diff')]: ({ query }: Asked) => new Promise((ok) => { tell.set(`${query.a}-${query.b}`, ok) }) }, '?tab=revisions')
    const answer = async (a: number, b: number) => {
      tell.get(`${a}-${b}`)?.({ a, b, changes: [{ step: `of-${a}-${b}`, what: 'op', before: 'x', after: 'y' }] })
      await settled()
    }
    const boxes = () => page.all('.rev-change').map((box) => textOf(box).split(' ')[0])
    await answer(2, 3)
    expect(boxes()).toEqual(['of-2-3'])
    await page.click(page.button('What rev 2 changed'))
    expect(location.search).toBe('?tab=revisions&from=1&to=2')
    expect(boxes()).toEqual([])
    expect(page.text).toContain('Comparing them…')
    await page.fill('To', '3')
    await answer(1, 2)
    expect(boxes()).toEqual([])
    await answer(1, 3)
    expect(boxes()).toEqual(['of-1-3'])
    page.answers[pathOf('by_region', 'diff')] = refused(500, 'LOST', 'no diff', '')
    await page.fill('From', '2')
    expect(boxes()).toEqual([])
    expect(page.the('.double .error', 'no diff')).toBeTruthy()
    // an address may hold any two
    close()
    const odd = await show(REGIONS, {}, '?tab=revisions&from=9&to=x')
    expect(lastOf(odd, '/diff')).toEqual({ a: '1', b: '2' })
  })
  it('asks for the revisions only where they show, and once for as long as none is saved', async () => {
    const page = await show(REGIONS)
    await later(31_000)
    expect(page.of(ALL)).toEqual([])
    await page.click(page.link('Revisions 2'))
    expect(lastOf(page, ALL)).toEqual({ limit: '21' })
    await later(31_000)
    expect([page.of(ALL).length, page.of('/diff').length]).toEqual([1, 1])
    page.answers[pathOf('by_region')] = { ...REGIONS, rev: 3, latest: 3, count: 3 }
    page.answers[ALL] = revisionsOf(3)
    await later(16_000)
    expect(rowsIn(page)).toEqual([3, 2, 1])
    expect(lastOf(page, '/diff')).toEqual({ a: '2', b: '3' })
  })
  it('has the older revisions behind a key, and says what the last that shows changed', async () => {
    const page = await show({ ...REGIONS, latest: 30, count: 30 }, { [ALL]: revisionsOf(30) }, '?tab=revisions')
    expect([rowsIn(page).length, rowsIn(page).at(-1)]).toEqual([20, 11])
    await page.click(page.button('What rev 11 changed'))
    expect(location.search).toBe('?tab=revisions&from=10&to=11')
    let tell: (all: object) => void = () => undefined
    page.answers[ALL] = () => new Promise((ok) => { tell = ok })
    page.button('10 older revisions').focus()
    await page.press('Alt+M')
    expect(tipOf(page.button('10 older revisions'))).toBe('They are on their way')
    tell(revisionsOf(30)({ query: { limit: '201' } }))
    await settled()
    expect(rowsIn(page)).toHaveLength(30)
    expect(document.activeElement).toBe(page.button('What rev 10 changed'))
    expect(page.text).not.toContain('older revisions')
    // who comes back has all of them at once, and they are asked for as they were
    await page.click(page.the('.crumbs a', 'Pipelines'))
    page.answers[ALL] = () => new Promise(() => undefined)
    window.history.back()
    await later(50)
    expect(rowsIn(page)).toHaveLength(30)
    expect(lastOf(page, '/revisions')).toEqual({ limit: '201' })
  })
  it('says that there are more than it lists, and lists the latest though it is an old one', async () => {
    const page = await show({ ...REGIONS, latest: 5, count: 300 }, { [ALL]: revisionsOf(300, 5) }, '?tab=revisions')
    expect([rowsIn(page).length, rowsIn(page).at(-1)]).toEqual([21, 5])
    await page.press('Alt+M')
    expect([rowsIn(page).length, rowsIn(page).at(-1)]).toEqual([201, 5])
    expect(page.text).toContain('These are the last 201 of 300.')
  })
  it('compares the two that an address names though they are among the older ones', async () => {
    let tell: (all: object) => void = () => undefined
    const old = ({ query }: Asked) => (query.limit === '201' ? new Promise((ok) => { tell = ok }) : revisionsOf(30)({ query }))
    const page = await show({ ...REGIONS, latest: 30, count: 30 }, { [ALL]: old }, '?tab=revisions&from=2&to=4')
    expect(page.text).toContain('Asking for the two…')
    expect(page.of('/diff')).toEqual([])
    tell(revisionsOf(30)({ query: { limit: '201' } }))
    await settled()
    expect(page.of('/diff').map(({ query }) => query)).toEqual([{ a: '2', b: '4' }])
    // one that is not there at all is asked for no further
    close()
    const none = await show(REGIONS, {}, '?tab=revisions&from=9')
    expect(none.of(ALL)).toHaveLength(1)
  })
})

// -- running it ----------------------------------------------------------------------------------

describe('running it', () => {
  const went = (id: string) => (runsOf('nightly').runs[1]?.steps ?? []).find((step) => step.id === id) as Went
  const START_AT = `POST ${AT}/commands/pipeline.run/start`
  const begun = { problems: [], asks: [], started: 'S1' }
  const going: Answer = { ...said.dry.well, ended: false, run_id: null, status: undefined, errors: [], warnings: [], steps: [], writes: [], samples: {}, verdicts: [] }
  const ANSWER = `${AT}/pipelines/answer/S1`
  const running = (more: Answers = {}): Answers => ({ [START_AT]: begun, [ANSWER]: going, [`POST ${AT}/started/S1/left`]: {}, ...more })
  /** What run history has of the run that a form is opened for. */
  const historyOf = (id: string, params: object): Answers => ({ [`${AT}/runs/${id}`]: { ...REAL.run.failed, run_id: id, params } })
  const fieldsOf = (page: ShownPage) => page.all('dialog .param b').map((b) => b.textContent)

  it('asks for its variables, says what it writes, and sends the pipeline and revision that was shown', async () => {
    const page = await show(REGIONS, running({ [ANSWER]: { ...going, run_id: 'NEW' } }))
    await page.press('Alt+R')
    expect(page.the('dialog', 'Run by_region').textContent).toContain('Rev 2. Writes sales.by_region.')
    expect(page.text).toContain('Values are used and never recorded')
    expect(fieldsOf(page)).toEqual(['low', 'since'])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([]) // `since` has no value in the document
    expect(page.text).toContain('This is required. The document has no value for it')
    await page.fill('since', '2026-12-01')
    const visited = history.length
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([{ name: 'by_region', id: REGIONS.id, seen: '2', vars: ['since=2026-12-01'] }])
    expect(page.all('dialog')).toEqual([])
    expect(notice.value?.text).toContain('Started a run of by_region.')
    expect(location.search).toBe('?run=NEW')
    expect(history.length).toBe(visited) // one step back leads to where the reader was
    expect(toldOf(page)).toContain('running')
    await page.press('Alt+O')
    expect(location.pathname).toBe('/l/acme/runs/NEW')
  })
  it('is told by no notice, neither while its page asks nor once that showed how it ended', async () => {
    const its = { operation: 'pipeline.run', run_id: 'NEW' }
    const { now, seen, answers } = callsTold(callOf('S1', its))
    const page = await show(NEW, running({ ...answers, [ANSWER]: { ...going, run_id: 'NEW' } }))
    await page.press('Alt+R')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page)).toHaveLength(1)
    await page.press('Alt+H')
    now.calls = [callOf('S1', { ...its, status: 'success' })] // one question may hear it before the other
    await later(8000)
    expect([page.all('.notice'), seen]).toEqual([[], []])
    page.answers[ANSWER] = { ...said.dry.well, run_id: 'NEW' }
    await later(6000)
    expect(seen).toEqual(['S1'])
    await page.click(page.all('nav a').find((one) => one.textContent?.includes('Pipelines')) as HTMLElement)
    await later(8000)
    expect(page.all('.notice')).toEqual([])
  })
  it('sends a text variable as text, a number as one, and an empty text as that', async () => {
    const [low, since] = REGIONS.variables
    const text = { ...low, name: 'region', value: '7', is_text: true, required: false } as Pipeline['variables'][0]
    const page = await show({ ...REGIONS, variables: [low, since, text, { ...text, name: 'note' }] as Pipeline['variables'] }, running())
    await page.press('Alt+R')
    await page.fill('low', 'ten')
    await page.fill('since', 'null')
    await page.fill('region', '12')
    await page.fill('note', "''")
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('This is a number in the document')
    await page.fill('low', '-1.5')
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([expect.objectContaining({ vars: ['low=-1.5', 'since=null', 'region="12"', 'note=""'] })])
  })
  it('has a variable that is called rows beside how many rows a dry run reads', async () => {
    const [low] = REGIONS.variables
    const page = await show({ ...REGIONS, variables: [{ ...low, name: 'rows' }] as Pipeline['variables'] }, running())
    await page.press('Alt+W')
    expect(fieldsOf(page)).toEqual([':rows', 'rows'])
    await page.fill(':rows', '7')
    await page.fill('rows', '50')
    await page.press('Ctrl+Enter')
    await page.press('Alt+R') // which has no other `rows`
    expect(fieldsOf(page)).toEqual(['rows'])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([expect.objectContaining({ vars: ['rows=7'], rows: '50' }), { name: 'by_region', id: REGIONS.id, seen: '2', vars: ['rows=7'] }])
  })
  it('has a field of its own for a variable, whatever the variable is called', async () => {
    const [low] = REGIONS.variables
    // each param of the call, which the form or the server has something of its own for, and what any object has
    const CALLED = ['name', 'rev', 'vars', 'dry_run', 'rows', 'document', 'allow_classification', 'id', ':rows', '__proto__', 'constructor', 'toString', 'field']
    const text = CALLED.map((name) => ({ ...low, name, value: 'x', is_text: true }))
    const page = await show({ ...REGIONS, variables: text as Pipeline['variables'] }, running({ [START_AT]: { problems: [{ field: 'name', message: 'of the call', hint: null }], asks: [], started: null } }))
    for (const [keys, own] of [['Alt+R', {}], ['Alt+W', { dry_run: true, rows: '50' }]] as const) {
      await page.press(keys)
      const fields = page.all<HTMLInputElement>('dialog .param input')
      expect(page.all('dialog .param code').map((flag) => flag.textContent)).toEqual([...CALLED.map((name) => `--var ${name}=`), ...('rows' in own ? ['--rows'] : [])])
      for (const [at, input] of fields.entries()) {
        input.value = at < CALLED.length ? `of ${CALLED[at] ?? ''}` : '50'
        input.dispatchEvent(new Event('input', { bubbles: true }))
      }
      await page.press('Ctrl+Enter')
      const started = starts(page).at(-1)
      expect(started).toEqual({ name: 'by_region', id: REGIONS.id, seen: '2', ...own, vars: CALLED.map((name) => `${name}="of ${name}"`) })
      // what the server says of a param of the call is not of the variable that is called the same
      expect(page.all('dialog .param.wrong')).toEqual([])
      expect(page.the('dialog .error', 'of the call')).toBeTruthy()
      expect(page.all<HTMLInputElement>('dialog .param input').map((input) => input.value)[9]).toBe('of __proto__')
      await page.press('Escape')
    }
  })
  it('says a date word that can’t be read at the field of its variable, and keeps a word as the word', async () => {
    const [low, since] = REGIONS.variables
    const [START_IT, DAYS] = [`POST ${AT}/commands/pipeline.run/start`, `POST ${AT}/commands/pipeline.run/start/days`]
    const none = { today: '2026-12-25', now: '2026-12-25', dates: [] }
    const days = { ...none, dates: [{ name: 'since', word: '@yesterday', day: '2026-12-24' }] }
    const wrong = { field: 'vars', key: 'since', message: 'the variable `since` is a date', hint: 'The date words are @yesterday' }
    const page = await show({ ...REGIONS, variables: [low, since] as Pipeline['variables'] }, running({
      [START_IT]: ({ body }) => (JSON.stringify(body).includes('@yesterdy') ? { problems: [wrong], asks: [], started: null } : { problems: [], asks: [], started: 'S1' }),
      [DAYS]: ({ body }) => (JSON.stringify(body).includes('@yesterday') ? days : none),
    }))
    await page.press('Alt+R')
    await page.fill('low', '3')
    await page.fill('since', '@yesterdy')
    await page.press('Ctrl+Enter')
    const field = page.the('dialog .param.wrong', '')
    expect(textOf(field)).toContain('the variable `since` is a date')
    expect(page.all('dialog .param.wrong, dialog .error')).toHaveLength(1)
    expect(document.activeElement).toBe(field.querySelector('input, textarea'))
    await page.fill('since', '@yesterday')
    await later(300)
    expect(page.the('dialog .days-said', '').textContent?.trim()).toBe('@yesterday is 24 Dec.')
    await page.press('Escape')
    await page.press('Alt+R') // it is there as it was typed, and not as the day it was
    expect(page.all<HTMLInputElement>('dialog .param :is(input, textarea)').map((one) => one.value)).toEqual(['3', '@yesterday'])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page).at(-1)?.vars).toEqual(['low=3', 'since=@yesterday'])
  })
  it('keeps what was typed for the next time, in the page alone, and never in an address', async () => {
    const page = await show(REGIONS, running())
    const seen = addressesSeen()
    await page.press('Alt+R')
    await page.fill('since', 'zq-marker')
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
    await page.press('Alt+W')
    expect(page.all<HTMLInputElement>('dialog input').map(({ value }) => value)).toEqual(['', 'zq-marker', ''])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page)).toHaveLength(1)
    await page.press('Alt+W')
    await page.fill('rows', '50')
    await page.press('Escape')
    await page.press('Alt+R') // which has no `rows`
    await page.click(page.button('Start over'))
    expect(page.the('dialog', '').textContent).not.toContain('Filled in as you left it')
    await page.press('Escape')
    await page.press('Alt+R')
    expect(page.the('dialog', '').textContent).not.toContain('Filled in as you left it')
    await page.press('Escape')
    await page.press('Alt+W')
    expect(page.all<HTMLInputElement>('dialog input').map(({ value }) => value)).toEqual(['', '', '50'])
    expect(seen()).not.toContain('zq-marker')
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toContain('zq-marker')
  })
  it('dry runs it on some rows: the rows show here, and the console is told to forget them', async () => {
    const page = await show(NIGHTLY, running())
    await page.press('Alt+W')
    expect(fieldsOf(page)).toEqual(['rows'])
    await page.fill('rows', '500')
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([{ name: 'nightly', id: NIGHTLY.id, seen: '1', dry_run: true, rows: '500' }])
    expect(toldOf(page)).toContain('running')
    expect(page.of('/started/S1/left', 'POST')).toEqual([])
    page.answers[ANSWER] = said.dry.failed
    await later(2100)
    window.dispatchEvent(new Event('pagehide')) // it is told once
    expect(page.of('/started/S1/left', 'POST')).toHaveLength(1)
    expect(toldOf(page)).toContain('Step sane failed. Dry run of')
    expect(page.text.split('CHECK_WARNING')).toHaveLength(2) // once, where the reader is
    expect(stepsOf(page)).toEqual(['done: orders, lake, 3 rows, 1.5 s', 'done: copy, write, 3 rows, 1.5 s', 'failed: sane, check, failed, 1.5 s', 'done: done, write, 3 rows, 1.5 s'])
    expect(cardOf(page)).toContain('Rows that break rule 1')
    expect(cellsOf(page, 'Rows that break rule 1')).toEqual([['2', 'null', 's']])
    expect(page.text).toContain('run history keeps none')
    expect(toldOf(page)).not.toContain('Run history keeps no rows')
    await page.click(page.the('.diagram-step', 'copy'))
    expect(cardOf(page)).toContain('nothing: a dry run writes nothing')
    expect(cardOf(page)).not.toContain('Rows that break rule') // those are another step's
    expect(cardOf(page)).toContain('The first 3 rows after it')
    expect(cardOf(page)).toContain('id BIGINT')
    expect(page.all('.step-card .grid-cell.is-number')).toHaveLength(4) // `id`: its name, and three rows
    // it asks no more, and has them still when the reader comes back; a reload has not
    const asked = page.of('/answer/S1').length
    await later(5000)
    expect(page.of('/answer/S1')).toHaveLength(asked)
    await page.click(page.all('.crumbs a')[0] as HTMLElement)
    window.history.back()
    await later(100)
    expect(cardOf(page)).toContain('The first 3 rows after it')
    await page.press('Alt+E')
    await page.click(page.all('.tabs a')[1] as HTMLElement)
    expect(rowsOf(page, 'Runs')[0]).toContain('failed in sane')
    expect(rowsOf(page, 'Runs')[0]).not.toContain('wrote')
  })
  it('says above the diagram that the rows are below, and takes the reader to the step that has them', async () => {
    const page = await show(NIGHTLY, running({ [ANSWER]: said.dry.failed }))
    await page.press('Alt+W')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(toldOf(page)).toContain('The rows that break them are below')
    expect(toldOf(page)).toMatch(/How to fix: Fix the rows, or take them out in a step before this one\..*How to fix: It stops no run\.$/)
    const goes = async () => {
      await page.click(page.button('The rows that break them are below'))
      await settled()
      return textOf(document.activeElement)
    }
    expect(await goes()).toBe('Rows that break rule 1 1')
    await page.click(page.the('.diagram-step', 'copy'))
    expect(cardOf(page)).not.toContain('Rows that break rule')
    expect(await goes()).toBe('Rows that break rule 1 1')
    expect(location.search).toContain('step=sane')
  })
  it('says how many rows broke a rule when it shows the first of them', async () => {
    const [verdict, ...others] = said.dry.failed.verdicts
    const page = await show(NIGHTLY, running({ [ANSWER]: { ...said.dry.failed, verdicts: [{ ...verdict, violations: 1200 }, ...others] } }))
    await page.press('Alt+W')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(cardOf(page)).toMatch(/Rows that break rule 1 ?the first 1 of 1,200/)
  })
  it('tells the console to keep no rows for a page that is closed while the dry run goes on', async () => {
    const page = await show(NIGHTLY, running())
    await page.press('Alt+W')
    await later(500)
    await page.press('Ctrl+Enter')
    await page.click(page.all('.crumbs a')[0] as HTMLElement) // whichever page is open by then
    window.dispatchEvent(new Event('pagehide'))
    await settled()
    expect(page.of('/started/S1/left', 'POST')).toHaveLength(1)
  })
  it('says so when the console tells no more of a dry run', async () => {
    const page = await show(NIGHTLY, running({ [ANSWER]: refused(500, 'LOST', 'no answer', '') }))
    await page.press('Alt+W')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.the('.page .error', 'LOST')).toBeTruthy()
    expect(stepsOf(page)).toHaveLength(4)
  })
  it('takes for the run it started last no answer that comes late from the one before', async () => {
    for (const late of [said.dry.failed, refused(404, 'STARTED_NOT_FOUND', 'forgotten', '')]) {
      let tell: (answer: object) => void = () => undefined
      const page = await show(NIGHTLY, running({ [ANSWER]: () => new Promise((ok) => { tell = ok }), [`${AT}/pipelines/answer/S2`]: { ...going, run_id: 'SECOND' } }))
      await page.press('Alt+W')
      await later(500)
      await page.press('Ctrl+Enter')
      page.answers[START_AT] = { ...begun, started: 'S2' }
      await page.press('Alt+W')
      await later(500)
      await page.press('Ctrl+Enter')
      expect(location.search).toBe('?run=SECOND')
      tell(late)
      await settled()
      expect(toldOf(page)).toContain('running')
      expect(toldOf(page)).not.toContain('sane')
      const asked = page.of('/answer/S2').length
      await later(2100)
      expect(page.of('/answer/S2').length).toBeGreaterThan(asked) // it is followed still
      close()
    }
  })
  it('of a call the console has forgotten shows what the lists have', async () => {
    const page = await show(NIGHTLY, running({ [ANSWER]: refused(404, 'STARTED_NOT_FOUND', said.forgotten.error.message, '') }))
    await page.press('Alt+W')
    await later(500)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(toldOf(page)).toContain('Step sane failed. Started')
    expect(page.all('.error, [role=alert]').filter((each) => /STARTED_NOT_FOUND/.test(each.textContent ?? ''))).toEqual([])
  })
  it('shows why a run was refused, which the lists may not have', async () => {
    const page = await show(REGIONS, running({ [ANSWER]: said.refused }))
    await page.press('Alt+R')
    await page.fill('since', '1')
    await page.press('Ctrl+Enter')
    await later(800)
    expect(toldOf(page)).toContain('It was refused before it began. Started TIME')
    expect(toldOf(page)).toContain('Nothing was written.')
    expect(toldOf(page)).toContain('VARIABLE_NOT_GIVEN')
    expect(stepsOf(page)[0]).toBe('skipped: orders, lake, did not run')
  })
  it('that was cancelled or killed after a write says what was written, whose answer has none of it', async () => {
    const [, done] = runsOf('nightly').runs as [Run, Run]
    const all = [went('orders'), went('copy')]
    const now: Run = { ...done, run_id: 'NEW', status: 'running', finished_at: null, steps: all, writes: done.writes, error: null }
    const RUNS = pathOf('nightly', 'runs')
    const page = await show(NIGHTLY, running({ [ANSWER]: { ...going, run_id: 'NEW' }, [RUNS]: { runs: [now], more: false }, [`${AT}/runs/NEW/log`]: { log: '', start: 0, end: 0, size: 0, live: true } }))
    await page.press('Alt+R')
    await later(500)
    await page.press('Ctrl+Enter')
    await later(100)
    expect(toldOf(page)).toMatch(/Step 3 of 4: sane\. Written so far: sales\.copy version 0/)
    let tell: (runs: Runs) => void = () => undefined
    page.answers[RUNS] = () => new Promise((ok) => { tell = ok })
    page.answers[ANSWER] = { ...said.refused, run_id: 'NEW', errors: [{ code: 'JOB_CANCELLED', message: 'it was cancelled while it ran', hint: 'Run it again.', field: null }] }
    await later(2100)
    expect(toldOf(page)).not.toContain('Nothing was written') // until the index says so
    tell({ runs: [{ ...now, status: 'cancelled', finished_at: done.finished_at }], more: false })
    await settled()
    expect(toldOf(page)).toContain('cancelled It was cancelled. Started TIME')
    expect(toldOf(page)).toContain('Already written, and kept: sales.copy version 0.')
    expect(toldOf(page)).toContain('JOB_CANCELLED')
    expect(toldOf(page)).not.toContain('Nothing was written')
    expect(stepsOf(page).map((step) => step.split(', ').at(-1))).toEqual(['1.5 s', '1.5 s', 'stopped', 'did not run'])
    // and when nobody can say it any more
    page.answers[RUNS] = refused(500, 'LOST', 'no answer', '')
    await later(20_000)
    expect(toldOf(page)).not.toContain('Nothing was written')
  })
  it('says that what a run wrote is not known, when the list of runs can’t be asked', async () => {
    const page = await show(NIGHTLY, running({ [ANSWER]: { ...said.refused, errors: [{ code: 'RUNTIME_CRASHED', message: 'its worker went away', hint: 'Run it again.', field: null }] } }))
    page.answers[pathOf('nightly', 'runs')] = refused(500, 'LOST', 'no answer', '')
    await page.press('Alt+R')
    await later(500)
    await page.press('Ctrl+Enter')
    await later(800)
    expect(toldOf(page)).toContain('It failed. Started TIME')
    expect(toldOf(page)).toContain('What it wrote is not known here.')
  })
  it('runs the revision that was picked, and says so; without one, the latest, whatever run shows', async () => {
    const page = await show(REGIONS, running(), '?rev=1')
    expect(page.button('Dry run rev 1')).toBeTruthy()
    await page.press('Alt+R')
    expect(page.the('dialog', '').textContent).toContain('Rev 1, not the latest (rev 2). Writes sales.big.')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([expect.objectContaining({ rev: '1' })])
    close()
    const other = await show(REGIONS, running(), `?run=${idOf('by_region', 2)}`)
    await other.press('Alt+R')
    expect(other.the('dialog', '').textContent).toContain('Rev 2. Writes sales.by_region.')
    expect(fieldsOf(other)).toEqual(['low', 'since']) // of rev 2, which was asked for
  })
  describe('goes on with what the form said as it was opened', () => {
    const PAGE = pathOf('by_region')
    /** What the pipeline is once it was saved again: another variable, and another table. */
    const [low, since] = REGIONS.variables as [Pipeline['variables'][0], Pipeline['variables'][0]]
    const rev3: Pipeline = {
      ...REGIONS, rev: 3, latest: 3, count: 3, variables: [since, { ...low, name: 'top' }],
      steps: REGIONS.steps.map((step) => (step.id === 'store' ? { ...step, writes: 'sales.elsewhere' } : step)),
    }
    const dialog = (page: ShownPage) => textOf(page.the('dialog', ''))
    /** The form, open and typed in; and then the page's look at the pipeline finds `now`. */
    const typedIn = async (now: Answers[string], more: Answers = {}) => {
      const page = await show(REGIONS, running(more))
      await page.press('Alt+R')
      await page.fill('since', '2026-12-01')
      page.answers[PAGE] = now
      await later(16_000)
      return page
    }

    it('though it was saved again: it says so, runs the revision it said, and takes the new one by a key', async () => {
      const page = await typedIn(rev3, { [`POST ${AT}/commands/pipeline.run/command`]: { problems: [], command: 'toft x' } })
      expect(page.the('.title-line', '').parentElement?.textContent).toContain('rev 3') // the page behind it goes on
      expect(dialog(page)).toContain('Rev 2, not the latest (rev 3). Writes sales.by_region.')
      expect(dialog(page)).toContain('Rev 3 was saved meanwhile')
      expect(dialog(page)).not.toContain('Filled in as you left it') // it is the same form still
      expect(document.activeElement).toBe(page.all('dialog .param input')[1])
      expect(page.all<HTMLInputElement>('dialog .param input').map(({ value }) => value)).toEqual(['', '2026-12-01'])
      expect(dialog(page)).toContain('toft --tenant acme pipeline run by_region --rev 2')
      await page.press('Alt+G')
      expect(page.of('/pipeline.run/command', 'POST').at(-1)?.body).toEqual({ params: { name: 'by_region', rev: '2', vars: ['since=2026-12-01'] } })
      page.answers[PAGE] = refused(500, 'LOST', 'no answer', '')
      await page.press('Alt+N')
      expect(dialog(page)).toMatch(/LOST.*Rev 2|Rev 2.*LOST/)
      page.answers[PAGE] = rev3
      await page.press('Alt+N') // again
      expect(dialog(page)).toContain('Rev 3. Writes sales.elsewhere.')
      expect(dialog(page)).not.toContain('meanwhile')
      expect(fieldsOf(page)).toEqual(['since', 'top'])
      expect(page.all<HTMLInputElement>('dialog .param input').map(({ value }) => value)).toEqual(['2026-12-01', ''])
      await page.press('Ctrl+Enter')
      expect(starts(page)).toEqual([{ name: 'by_region', id: REGIONS.id, seen: '3', vars: ['since=2026-12-01'] }])
    })
    it('and runs that, when nobody takes the new one', async () => {
      const page = await typedIn(rev3)
      await page.press('Ctrl+Enter')
      expect(starts(page)).toEqual([{ name: 'by_region', id: REGIONS.id, rev: '2', vars: ['since=2026-12-01'] }])
      expect(page.all('dialog')).toEqual([])
    })
    it('and makes one run of a press that is answered after it was saved again', async () => {
      let answer: (begun: object) => void = () => undefined
      const page = await show(REGIONS, running({ [START_AT]: () => new Promise((ok) => { answer = ok }) }))
      await page.press('Alt+R')
      await page.fill('since', '2026-12-01')
      await page.press('Ctrl+Enter')
      page.answers[PAGE] = rev3
      await later(16_000)
      await page.press('Ctrl+Enter')
      answer(begun)
      await settled()
      expect(starts(page)).toHaveLength(1)
      expect(page.all('dialog')).toEqual([])
      expect(page.of('/answer/S1').length).toBeGreaterThan(0) // the page follows it
    })
    it('and sends no other pipeline’s id, when another one has its name by now', async () => {
      const refusal = refused(409, 'PIPELINE_RENAMED', 'the pipeline that was saved or loaded here is no longer called `by_region`', 'See what there is.')
      const page = await typedIn({ ...rev3, id: 'ANOTHER', rev: 1, latest: 1, count: 1 }, { [START_AT]: refusal })
      expect(dialog(page)).toContain('Rev 2. Writes sales.by_region.')
      expect(page.all('dialog button').map(textOf).join()).not.toMatch(/Take rev/)
      await page.press('Ctrl+Enter')
      expect(starts(page)).toEqual([{ name: 'by_region', id: REGIONS.id, seen: '2', vars: ['since=2026-12-01'] }])
      expect(dialog(page)).toContain('PIPELINE_RENAMED')
      expect(page.all<HTMLInputElement>('dialog .param input')[1]?.value).toBe('2026-12-01')
    })
    it('and shows in the form what the server says, when it was renamed or archived', async () => {
      const gone = refused(404, 'PIPELINE_NOT_FOUND', 'the pipeline `by_region` is archived', 'Make it active again.')
      const page = await typedIn(gone, { [START_AT]: gone.clone() })
      expect(page.text).toContain('This pipeline is not here any more') // behind the form, which stays
      expect(page.all<HTMLInputElement>('dialog .param input')[1]?.value).toBe('2026-12-01')
      await page.press('Ctrl+Enter')
      expect(dialog(page)).toContain('is archived')
      expect(page.all<HTMLInputElement>('dialog .param input')[1]?.value).toBe('2026-12-01')
    })
    it('and takes no document of another pipeline for its own, when it has to ask for it', async () => {
      const answers = ({ query }: Asked) => (query.rev === '1' ? said.earlier : { ...REGIONS, id: 'ANOTHER' })
      const page = await show(REGIONS, running({ [PAGE]: answers }), `?run=${idOf('by_region', 2)}`)
      await page.press('Alt+R') // the latest, which the page has not
      expect(dialog(page)).toContain('another pipeline is called `by_region` by now')
      expect(page.all('dialog .param')).toEqual([])
      await page.press('Escape')
      expect(page.all('dialog')).toEqual([])
    })
  })
  it('copies as a command what is typed, without a revision when it is the latest', async () => {
    const page = await show(REGIONS, running({ [`POST ${AT}/commands/pipeline.run/command`]: { problems: [], command: 'toft --tenant acme pipeline run by_region' } }))
    await page.press('Alt+R')
    await page.fill('low', '1.2.3')
    await page.press('Alt+G')
    expect(page.of('/pipeline.run/command', 'POST')).toEqual([])
    expect(textOf(page.all('dialog .param.wrong')[0])).toContain('This is a number in the document')
    await page.fill('low', '3.50')
    await page.press('Alt+G') // `since` is still to be typed, in the terminal
    expect(page.of('/pipeline.run/command', 'POST').at(-1)?.body).toEqual({ params: { name: 'by_region', vars: ['low=3.5'] } })
  })
  it('offers true and false to pick, and says of a variable that it has none, or several values', async () => {
    const [low] = REGIONS.variables as [Pipeline['variables'][0]]
    const of = { ...low, required: false, is_text: true }
    const variables = [{ ...of, name: 'none', value: null, required: true, is_text: false }, { ...of, name: 'strict', value: 'true', is_text: false }, ...['north', 'south'].map((value) => ({ ...of, name: 'region', kind: 'bind', value }))] as Pipeline['variables']
    const page = await show({ ...REGIONS, variables }, running())
    await page.press('Alt+R')
    const [none, strict, region] = page.all('dialog .param') as [HTMLElement, HTMLElement, HTMLElement]
    expect(textOf(none)).toContain('The document has no value for it, so each run gives one. Typed as in the command line')
    expect([...strict.querySelectorAll('option')].map(({ value }) => value)).toEqual(expect.arrayContaining(['true', 'false']))
    expect(textOf(region)).toContain('A bind of its sources. The document gives it several values (north, south); one given here is for all of them.')
    expect(region.querySelector('input')?.placeholder).not.toContain('north')
  })
  it('has a field for what a slice cuts, which may stay empty', async () => {
    const cut = { name: 'ids', kind: 'list', required: false, value: null, is_text: false }
    const page = await show({ ...REGIONS, variables: [cut, { ...cut, name: 'top', kind: 'scalar' }] }, running())
    await page.press('Alt+R')
    const [ids, top] = page.all('dialog .param') as [HTMLElement, HTMLElement]
    expect(textOf(ids)).toContain('A slice of the pipeline cuts it; one given here is used instead. A list: [1, 2].')
    expect(textOf(top)).toContain('A slice of the pipeline cuts it; one given here is used instead. Typed as in the command line')
  })
  it('warns of a run that goes on, and offers a dry run to see the rows that broke a rule', async () => {
    const now = { ...runsOf('nightly').runs[1], run_id: 'NOW', status: 'running', finished_at: null, steps: [] }
    const page = await show({ ...NIGHTLY, variables: REGIONS.variables }, {
      [pathOf('nightly', 'runs')]: { runs: [now, ...runsOf('nightly').runs], more: false }, [`${AT}/runs/NOW/log`]: { log: 'one\n', start: 5, end: 9, size: 9, live: true },
    })
    await page.press('Alt+R')
    expect(page.the('dialog', '').textContent).toContain('A run of it goes on now.')
    await page.fill('low', '7')
    await page.press('Escape')
    await page.press('Alt+R')
    await page.click(page.button('Start over')) // the form's, not the log's behind it
    expect(page.all<HTMLInputElement>('dialog input')[0]?.value).toBe('')
    page.answers[pathOf('nightly', 'runs')] = { runs: [{ ...now, dry_run: true }], more: false }
    await later(1100) // a dry one writes nothing, so the two are in nobody's way
    expect(page.the('dialog', '').textContent).not.toContain('A run of it goes on now.')
  })
  it('gives the focus back to what had it, or to the button whose key opened the form', async () => {
    const page = await show(REGIONS)
    ;(document.activeElement as HTMLElement).blur()
    await page.press('Alt+R')
    expect(document.activeElement?.closest('dialog')).toBeTruthy()
    await page.press('Escape')
    expect(document.activeElement).toBe(page.button('RunAltR'))
    page.link('Runs 3').focus()
    await page.press('Alt+W')
    await page.press('Escape')
    expect(document.activeElement).toBe(page.link('Runs 3'))
  })
  it('to see the rows that broke a rule reads as many rows as the run did, and says that it may miss them', async () => {
    const id = idOf('nightly', 1)
    const broke = { ...runsOf('nightly').runs[1] as Run, steps: [{ ...went('orders'), rows: 5000 }, { ...went('copy'), rows: 9000 }, went('sane')] }
    const more = running({ ...historyOf(id, {}), [pathOf('nightly', 'runs')]: { runs: [broke], more: false } })
    const page = await show(NIGHTLY, more, `?run=${id}`)
    expect(toldOf(page)).toContain('Run history keeps no rows, so those that broke the rule are not here. Dry run to see them')
    await page.click(page.button('Dry run to see them'))
    expect(page.the('dialog', 'Dry run nightly')).toBeTruthy()
    const rows = () => page.all<HTMLInputElement>('dialog .param input').at(-1)
    expect(rows()?.value).toBe('5000')
    expect(textOf(page.the('dialog', ''))).toContain('rows has 5,000, as many as that run read of a source. Only the first rows are read, so it may still miss those that broke the rule.')
    expect(page.text).not.toContain('Filled in as you left it')
    // a dry run that is asked for by itself is none of that, and what is typed for it stays
    await page.press('Escape')
    await page.press('Alt+W')
    expect(rows()?.value).toBe('')
    expect(textOf(page.the('dialog', ''))).not.toContain('broke the rule')
    await page.fill('rows', '12')
    await page.press('Escape')
    await page.click(page.button('Dry run to see them'))
    expect(rows()?.value).toBe('5000')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([{ name: 'nightly', id: NIGHTLY.id, seen: '1', dry_run: true, rows: '5000' }])
    close()
    // nor is it there the next time as if it was typed, when something else was
    const other = await show({ ...NIGHTLY, variables: REGIONS.variables.slice(0, 1) }, more, `?run=${id}`)
    const values = () => other.all<HTMLInputElement>('dialog .param input').map(({ value }) => value)
    await other.click(other.button('Dry run to see them'))
    await other.fill('low', '7')
    expect(values()).toEqual(['7', '5000'])
    await other.press('Escape')
    await other.press('Alt+W')
    expect(values()).toEqual(['7', ''])
  })
  it('to see them has the day of that run, which its date words count from', async () => {
    const id = idOf('nightly', 1)
    const more = (today: string | null) => running({ ...historyOf(id, { today }), [`POST ${AT}/commands/pipeline.run/start/days`]: ({ body }: Asked) => {
      const from = (body as { params: { today?: string } }).params.today ?? '2026-12-27'
      return { today: from, now: '2026-12-27', dates: today ? [{ name: 'orders', word: '{date}', day: from }] : [] }
    } })
    const page = await show(NIGHTLY, more('2026-12-20'), `?run=${id}`)
    await page.click(page.button('Dry run to see them'))
    await later(300)
    expect(page.the('dialog .days-said', '').textContent?.trim()).toBe('{date} is 20 Dec. Counted from 20 Dec, the today that this call is given; it is 27 Dec now.')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(starts(page)).toEqual([expect.objectContaining({ dry_run: true, today: '2026-12-20' })])
    close()
    // one that is asked for by itself has the day it is, and so has a run whose history knows no day: it had no date word
    const other = await show(NIGHTLY, more('2026-12-20'), `?run=${id}`)
    await other.press('Alt+W')
    await later(500)
    await other.press('Ctrl+Enter')
    close()
    const none = await show(NIGHTLY, more(null), `?run=${id}`)
    await none.click(none.button('Dry run to see them'))
    await later(500)
    await none.press('Ctrl+Enter')
    for (const [one] of [starts(other), starts(none)]) {
      expect(one).toMatchObject({ dry_run: true })
      expect(one).not.toHaveProperty('today')
    }
  })
  it('to see them waits for the day of that run, which history has', async () => {
    const id = idOf('nightly', 1)
    const page = await show(NIGHTLY, running({ [`${AT}/runs/${id}`]: refused(503, 'CATALOG_BUSY', 'x', 'y') }), `?run=${id}`)
    await page.click(page.button('Dry run to see them'))
    expect(page.the('dialog .error', 'CATALOG_BUSY')).toBeTruthy()
    expect(page.all('dialog .param')).toEqual([])
    Object.assign(page.answers, historyOf(id, { today: '2026-12-20' }))
    await later(5500)
    expect(page.all('dialog .error')).toEqual([])
    expect(fieldsOf(page)).toEqual(['rows'])
  })
  it('to see them says so too when it is not known how many rows the run read', async () => {
    const id = idOf('nightly')
    const kept = (params: object) => ({ [`${AT}/runs/${id}`]: { ...REAL.run.failed, run_id: id, params, result: { ...REAL.run.failed.result, errors: [{ code: 'CHECK_FAILED', message: 'x' }], report: { rev: 1, failed: 'sane', dry_run: true } } } })
    const page = await show(NIGHTLY, kept({ dry_run: true }), `?run=${id}`)
    await page.click(page.button('Dry run to see them'))
    expect(page.all<HTMLInputElement>('dialog .param input').at(-1)?.value).toBe('')
    expect(textOf(page.the('dialog', ''))).toContain('Only the first rows are read, so it may miss those that broke the rule: a larger rows reads more.')
    close()
    const given = await show(NIGHTLY, kept({ dry_run: true, rows: 40 }), `?run=${id}`)
    await given.click(given.button('Dry run to see them'))
    expect(given.all<HTMLInputElement>('dialog .param input').at(-1)?.value).toBe('40')
  })
  it('asks first when the server says that the level is production', async () => {
    const page = await show(NIGHTLY, running({ [START_AT]: ({ body }: Asked) => ((body as { confirmed?: string[] }).confirmed ? begun : { problems: [], asks: ['ENVIRONMENT_NEEDS_CONFIRM'], started: null, environment: 'prod' }) }))
    await page.press('Alt+R')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.all('dialog').length).toBeGreaterThan(0)
    expect(starts(page)).toHaveLength(1)
  })
})
