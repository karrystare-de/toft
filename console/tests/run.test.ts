import { afterEach, describe, expect, it, vi } from 'vitest'
import { type Answers, type Asked, close, later, open, refused, row, settled } from './page'

afterEach(close)
const RUN = '/api/levels/acme/runs/R'
const run = (more = {}) => ({
  run_id: 'R', operation: 'dataset.load', about: 'sales.orders', status: 'success', module: 'dataset', caller: null,
  parent_run_id: null, tenant: 'acme', level: 'tenant', environment: 'prod', runs_in: 'spark',
  session_id: 'S', opened_by: 'notebook', notebook: 'D:\\work\\orders.ipynb', job: false, can_cancel: false,
  started_at: '2026-12-22T14:00:00.000+00:00', finished_at: '2026-12-22T14:00:07.000+00:00',
  duration: '7s', params: { table: 'sales.orders', columns: ['id', 'amount'] },
  result: { report: { rows: 1200, runtime: 'spark' }, warnings: [], errors: [], metrics: {} },
  artifacts: [], children: [], warnings: [], asks_for: [], dates: [], ...more,
})
const log = (text: string | null, more = {}) => ({
  run_id: 'R', operation: 'dataset.load', live: false, log: text, start: 0, end: text?.length ?? 0,
  size: text?.length ?? 0, warnings: [], ...more,
})
const show = (more: object, logged: object = log('done\n'), answers: Answers = {}) =>
  open('/l/acme/runs/R', { [RUN]: run(more), [`${RUN}/log`]: logged, ...answers })
const shownLog = (page: { the: (s: string, n: string) => HTMLElement }) =>
  page.the('[role=log]', '').textContent ?? ''

describe('a run’s page', () => {
  it('shows its params, result, child runs, artifacts and log', async () => {
    const page = await show({
      artifacts: [
        { id: '1', type: 'table', name: 'sales.orders', read_only: false },
        { id: '2', type: 'query', name: 'daily', read_only: true },
      ],
      children: [row('K', { operation: 'storage.write', about: 'lake/orders', runs_in: 'spark', status: 'failed' })],
    }, log('reading orders.csv\n'))
    expect(page.the('h1', '').textContent).toBe('dataset.load')
    expect(page.the('.title-line + *', '').textContent).toBe('sales.orders')
    expect(page.the('section.card', 'Params').textContent).toMatch(/table.*sales\.orders.*columns.*id.*amount/s)
    expect(page.the('section.card', 'Params').textContent).toContain('sanitized before it was kept')
    expect(page.the('section.card', 'Result').textContent).toMatch(/rows.*1200/s)
    expect(page.link('storage.write').getAttribute('href')).toBe('/l/acme/runs/K')
    expect(page.the('section.card', 'Child runs').textContent).toMatch(/storage\.write.*lake\/orders.*runtime spark/s)
    const [mine, personal] = page.all('[data-artifact]').map((a) => a.textContent)
    expect(mine).toContain('sales.orders')
    expect(mine).not.toContain('read-only')
    expect(personal).toMatch(/daily.*Personal read-only here/s)
    expect(shownLog(page)).toContain('reading orders.csv')
    expect(document.title).toBe('dataset.load · acme · toft')
  })
  it('says which day each date word of its params was', async () => {
    const params = () => page.the('section.card', 'Params').textContent
    let page = await show({ params: { binds: { d: '@yesterday' }, today: '2026-12-22' }, dates: [{ name: 'd', word: '@yesterday', day: '2026-12-21' }] })
    expect(params()).toContain('Its date words: @yesterday is 21 Dec 2026.')
    await close()
    page = await show({})
    expect(params()).not.toContain('date words')
  })
  it('sums it up: module, tenant, where it ran and what started it', async () => {
    const said = (page: Awaited<ReturnType<typeof show>>) => Object.fromEntries(
      page.all('dl dt').map((name) => [name.textContent, name.nextElementSibling?.textContent?.trim()]),
    )
    const page = await show({})
    expect(said(page)).toMatchObject({
      Run: 'R', Module: 'dataset', Tenant: 'acme', 'Runs in': 'runtime spark', Environment: 'prod', Took: '7s',
      'Started from': 'orders.ipynb', Session: 'S',
      Started: expect.stringMatching(/^today \d\d:00:00$/), Ended: expect.stringMatching(/^today \d\d:00:07$/), // this page alone has the seconds
    })
    expect(page.the('dd span', 'orders.ipynb').title).toBe('D:\\work\\orders.ipynb') // whole, in its tip
    expect(page.the('dd a', 'S').getAttribute('href')).toBe('/l/acme/sessions')
    close()
    const typed = await show({ level: 'personal', tenant: null, session_id: null, opened_by: 'cli', notebook: null })
    expect(said(typed)).toMatchObject({ Tenant: 'personal', 'Started from': 'the CLI', Session: 'none' })
  })
  it('shows why it failed and how to fix it', async () => {
    const page = await show({
      status: 'failed',
      result: { report: {}, warnings: [{ code: 'W', message: 'one row skipped', hint: 'Look.' }], errors: [{ code: 'SCHEMA_MISMATCH', message: 'amount is text', hint: 'Cast it first.' }] },
    })
    const result = page.the('section.card', 'Result').textContent
    expect(result).toMatch(/SCHEMA_MISMATCH.*amount is text.*How to fix:.*Cast it first\./s)
    expect(result).toContain('one row skipped')
  })
  it('takes its change back, whoever made it, for as long as that can be', async () => {
    let left = true
    const page = await show({ operation: 'artifacts.tag', about: 'raw' }, undefined, {
      [RUN]: () => run({ operation: 'artifacts.tag', about: 'raw', undo: left }),
      'POST /api/levels/acme/changes/R/undo': () => { left = false; return {} },
    })
    await page.click(page.button('Undo'))
    expect(page.of('/changes/R/undo', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toMatch(/Undone: artifacts\.tag of raw, today \d\d:00\./)
    expect(page.all('main button').map((one) => one.textContent)).not.toContainEqual(expect.stringContaining('Undo'))
  })
  it('is taken back once, however often its key is pressed meanwhile', async () => {
    let done: (answer: unknown) => void = () => undefined
    const page = await show({}, undefined, {
      [RUN]: () => run({ undo: true }),
      'POST /api/levels/acme/changes/R/undo': () => new Promise((answer) => { done = answer }),
    })
    await page.click(page.button('Undo'))
    expect(page.button('Undo').getAttribute('aria-disabled')).toBe('true')
    await page.click(page.button('Undo'))
    done({})
    await settled()
    expect(page.of('/changes/R/undo', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain('Undone')
  })
  it('says why its change can’t be taken back, and lets go of the button after the hour', async () => {
    let left = true
    const page = await show({}, undefined, {
      [RUN]: () => run({ undo: left }),
      'POST /api/levels/acme/changes/R/undo': () => refused(409, 'CHANGED_SINCE', 'its tags changed since', 'Tag it as you want it.'),
    })
    page.button('Undo').click()
    await settled()
    expect(page.the('.notice', '').textContent).toMatch(/Not undone: .*Its tags changed since\. Tag it as you want it\./)
    expect(page.button('Undo')).toBeTruthy()
    left = false
    await later(61_000)
    expect(page.all('main button').map((one) => one.textContent)).not.toContainEqual(expect.stringContaining('Undo'))
  })
  it('has no Undo for a run that nothing takes back', async () => {
    const page = await show({ undo: false })
    expect(page.all('main button').map((one) => one.textContent)).not.toContainEqual(expect.stringContaining('Undo'))
    expect(page.asked.filter(({ path }) => path.includes('/changes'))).toEqual([])
  })
  it('asks nothing more once the run ended', async () => {
    const page = await show({})
    page.asked.length = 0
    await later(60_000)
    expect(page.asked.filter((a) => a.path.startsWith(RUN))).toEqual([])
  })
  it('leads to the run it is part of, and says where a child’s log is', async () => {
    const page = await show({ parent_run_id: 'P' }, log(null, { note: 'kept with its first run', kept_in: 'P' }))
    expect(page.link('run it is part of').getAttribute('href')).toBe('/l/acme/runs/P')
    expect(shownLog(page)).toContain('kept with its first run')
    expect(page.link('Open that run').getAttribute('href')).toBe('/l/acme/runs/P')
  })
  it('says so when there is no such run', async () => {
    const page = await open('/l/acme/runs/R', { [RUN]: refused(404, 'RUN_NOT_FOUND', 'no run R in this tenant', 'See toft runs list.') })
    expect(page.the('[role=alert]', '').textContent).toMatch(/no run R in this tenant.*See toft runs list/s)
  })
  it('shows stored text as text, whatever is in it', async () => {
    const nasty = '<script>alert(1)</script>\x1b[2J\u2066x'
    const issue = { code: nasty, message: nasty, hint: nasty }
    const page = await show({
      operation: nasty, environment: nasty, runs_in: nasty, notebook: nasty, status: nasty, session_id: nasty,
      params: { [nasty]: nasty, deep: { [nasty]: [nasty] } },
      result: { report: { [nasty]: nasty }, errors: [issue], warnings: [issue] },
      artifacts: [{ id: '1', type: nasty, name: nasty, read_only: false }],
      children: [row('K', { operation: nasty, status: nasty, duration: nasty })],
    }, log(`${nasty}\n`, { note: nasty }))
    expect(page.all('script')).toEqual([])
    expect(shownLog(page)).toContain('<script>alert(1)</script>^[[2J⟨2066⟩x')
    expect(page.shown + document.title).not.toMatch(/[\x1b\u2066]/)
  })
})

describe('a running job', () => {
  const RUNNING = { status: 'running', job: true, can_cancel: true, result: null, finished_at: null }

  it('has its log followed as it writes, then shown as it was kept', async () => {
    let state: object = run(RUNNING)
    const lines = ['one\n', 'two\n', 'three\n']
    let written = 1
    const page = await open('/l/acme/runs/R', {
      [RUN]: () => state,
      [`${RUN}/log`]: ({ query }: Asked) => {
        const all = lines.slice(0, written).join('')
        const from = Number(query.after ?? 0)
        const live = (state as { status: string }).status === 'running'
        return live ? log(all.slice(from), { live, start: from, end: all.length, size: all.length })
          // what is kept is another text, cut and redacted: a place in the first means nothing
          : log(`kept: ${all}`.slice(from), { start: from, note: 'the first 3 MiB were cut' })
      },
    })
    expect(shownLog(page)).toContain('one')
    expect(page.the('section.card', 'Result').textContent).toContain('The result arrives when the job ends')
    written = 2
    await later(1000)
    expect(shownLog(page)).toContain('one\ntwo\n')
    expect(page.of('/R/log').at(-1)?.query).toEqual({ after: '4' })
    written = 3
    state = run({ status: 'success' })
    await later(3000)
    expect(shownLog(page)).toContain('kept: one\ntwo\nthree\n')
    expect(page.text).toContain('the first 3 MiB were cut')
    expect(page.text).toContain('succeeded')
  })
  it('stops following when asked, and goes on from there', async () => {
    const page = await show(RUNNING, ({ query }: Asked) =>
      query.after ? log('two\n', { live: true, start: 4, end: 8, size: 8 }) : log('one\n', { live: true }))
    await page.press('F')
    const before = page.of('/R/log').length
    await later(10_000)
    expect(page.of('/R/log').length).toBe(before)
    await page.press('F')
    expect(shownLog(page)).toContain('one\ntwo\n')
  })
  it('is read back a part at a time, and again from its end', async () => {
    const page = await show(RUNNING, ({ query }: Asked) =>
      query.before === '100' ? log('older\n', { live: true, start: 94, end: 100, size: 106 })
      : log('newer\n', { live: true, start: 100, end: 106, size: 106 }))
    await page.click(page.button('Earlier'))
    expect(shownLog(page)).toContain('older\nnewer\n')
  })
  it('is cancelled once that is confirmed, by keys alone', async () => {
    let state: object = run(RUNNING)
    const page = await open('/l/acme/runs/R', {
      [RUN]: () => state,
      [`${RUN}/log`]: log('one\n', { live: true }),
      [`POST ${RUN}/cancel`]: () => {
        state = run({ status: 'cancelled', result: null })
        return { run_id: 'R', operation: 'dataset.load', status: 'cancelled' }
      },
    })
    await page.press('Alt+C')
    expect(page.the('[role=alertdialog]', '').textContent).toMatch(/Cancel dataset\.load\?Its worker is told to stop, and is ended after 5 s.*applies nothing that it made.*Cancel job/s)
    await later(500) // the question takes no key before
    await page.press('Escape')
    expect(page.all('[role=alertdialog]')).toEqual([])
    expect(page.of('/cancel', 'POST')).toEqual([])
    await page.press('Alt+C')
    await later(500)
    await page.press('Enter')
    expect(page.of('/cancel', 'POST')).toHaveLength(1)
    expect(page.the('.title-line + *', '').textContent + page.text).toContain('cancelled')
    expect(page.the('.notice', '').textContent).toContain('This can\'t be undone')
    expect(page.all('button').some((b) => b.textContent?.includes('Cancel job'))).toBe(false)
  })
  it('is not cancelled by an Enter that comes before the question can be read', async () => {
    const page = await show(RUNNING, log('one\n', { live: true }), { [`POST ${RUN}/cancel`]: { run_id: 'R', operation: 'dataset.load', status: 'cancelled' } })
    await page.press('Alt+C')
    for (const ms of [0, 450]) {
      await later(ms)
      await page.press('Enter')
      expect(page.of('/cancel', 'POST'), `${ms} ms after it`).toEqual([])
    }
    await later(50)
    await page.press('Enter')
    expect(page.of('/cancel', 'POST')).toHaveLength(1)
  })
  it('says why when it can’t be cancelled', async () => {
    const page = await show(RUNNING, log('one\n', { live: true }), {
      [`POST ${RUN}/cancel`]: refused(409, 'JOB_ENDED', 'it ended just now', 'Look at its result.'),
    })
    await page.press('Alt+C')
    await later(500)
    await page.press('Enter')
    expect(page.the('.notice', 'it ended just now').textContent).toContain('Look at its result.')
  })
  it('says how far it got, when the job tells', async () => {
    const steps = [{ id: 'rates', op: 'file', rows: 2 }]
    const page = await show({ ...RUNNING, progress: { steps, writes: [] } }, log('reading\n', { live: true }))
    expect(page.the('section.card', 'Result').textContent).toMatch(/Running for.*So far.*steps.*rates/s)
    expect(page.text).not.toContain('usually') // history has too few runs like it to say so
    close()
    const result = (await show({ ...RUNNING, usually_takes: '8m02s' }, log('', { live: true }))).the('section.card', 'Result')
    expect(result.textContent).not.toContain('So far')
    expect(result.textContent).toMatch(/Running for \S+\. It usually takes 8m02s\./)
  })
  it('that began by a clock that was ahead says no time', async () => {
    const page = await show({ ...RUNNING, duration: null }, log('', { live: true }))
    expect(page.the('section.card', 'Result').textContent).toMatch(/It runs\.\s+The result arrives/)
  })
  it('that is no job has nothing to cancel here', async () => {
    const page = await show({ ...RUNNING, job: false, can_cancel: false, runs_in: 'main' }, log(null, { note: 'none yet' }))
    expect(page.all('button').some((b) => b.textContent?.includes('Cancel job'))).toBe(false)
    expect(page.text).toContain('It runs in main: stop it where it was started')
  })
  it('that is a call of the console’s own is cancelled too, while it waits for a program', async () => {
    const page = await show({ ...RUNNING, job: false, runs_in: 'main' }, log('one\n', { live: true }), {
      [`POST ${RUN}/cancel`]: { run_id: 'R', operation: 'storage.test', status: 'success' },
    })
    expect(page.the('section.card', 'Result').textContent).toContain('It waits for a program')
    await page.press('Alt+C')
    expect(page.the('[role=alertdialog]', '').textContent).toMatch(/The program it waits for is ended, with all that it started\. What it wrote stays, but toft puts .*pyproject\.toml.* back.*Cancel run/s)
    await later(500)
    await page.press('Enter')
    expect(page.of('/cancel', 'POST')).toHaveLength(1)
    // it had come to its end by then, and nobody is told that it was cancelled
    expect(page.the('.notice', '').textContent).toContain('storage.test ended before it could be cancelled: it succeeded.')
  })
  it('whose log let its start go offers nothing before what it holds', async () => {
    const page = await show(RUNNING, log('line 9\n', { live: true, start: 900, end: 907, size: 907, first: 900 }))
    expect(page.all('button').some((b) => b.textContent?.includes('Earlier'))).toBe(false)
    expect(shownLog(page)).toContain('no longer held')
  })
})

describe('copying the log', () => {
  it('copies what is shown, which does nothing in a terminal either', async () => {
    const copied: string[] = []
    vi.stubGlobal('navigator', { clipboard: { writeText: async (text: string) => { copied.push(text) } } })
    const page = await show({}, log('one\x1b[2J\n'))
    await page.press('Alt+Y')
    expect(copied).toEqual(['one^[[2J\n'])
    expect(page.button('Copied')).toBeTruthy()
  })
  it('says how to copy it when the browser does not allow that', async () => {
    vi.stubGlobal('navigator', { clipboard: { writeText: () => Promise.reject(new Error('denied')) } })
    const page = await show({})
    await page.press('Alt+Y')
    expect(page.the('.notice', '').textContent).toContain('Select the text and copy it')
  })
})
