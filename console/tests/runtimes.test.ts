// Screen 27, Runtimes: a level's runtimes, what the doctor finds, the package store, and one runtime.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Runtime, Line, Listed, Sizes } from '../src/screens/runtimes/shapes'
import { notice } from '../src/notices'
import { REAL, runtimeOf, RUNTIMES } from './answers'
import { Calls, linesOf, TWICE } from './calling'
import { type Answers, close, focused, later, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const AT = '/api/levels/acme'
const said = REAL.runtimes
const DEV = runtimeOf('dev')
const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
const LIST: Answers = { [`${AT}/runtimes`]: RUNTIMES, [`${AT}/runtimes/sizes`]: said.sizes }
const listOf = (...runtimes: Line[]): Answers => ({ [`${AT}/runtimes`]: { ...RUNTIMES, runtimes } satisfies Listed, [`${AT}/runtimes/sizes`]: said.sizes })
const lineOf = (name: string, more: Partial<Line> = {}): Line => ({ ...RUNTIMES.runtimes.find((line) => line.name === name) as Line, ...more })
/** The answers are of another level: its fixes, as this one's. */
const ours = (findings: Line['findings']): Line['findings'] => findings.map((finding) => ({ ...finding, fixes: finding.fixes.map((fix) => ({ ...fix, level: 'acme' })) }))
const textOf = (element: Element | undefined | null) => {
  const copy = element?.cloneNode(true) as Element | undefined
  for (const key of copy?.querySelectorAll('.focused, .keys, .tip') ?? []) key.remove()
  for (const part of copy?.querySelectorAll('td, th, dt, dd, div, p, li, a, .pill, code, h2, h3, button, span') ?? []) part.append(' ')
  return (copy?.textContent ?? '').replace(/\s+/g, ' ').trim()
}
const card = (page: ShownPage, name: string) => page.all(`section[aria-label="${name}"]`)[0]
const rowsOf = (page: ShownPage, table = 'Runtimes') => page.all(`table[aria-label="${table}"] tbody tr`).map(textOf)
const has = (text: string) => vi.waitFor(async () => { await settled(); if (!document.querySelector('dialog')?.textContent?.includes(text)) throw new Error(document.body.textContent ?? '') })
const off = (page: ShownPage, name: string) => page.all('button').filter((button) => textOf(button) === name).map((button) => button.getAttribute('aria-disabled'))[0]
const field = (name: string, more = {}) => ({ name, flag: `--${name}`, kind: 'text', required: false, default: null, help: '', choices: [], secret: false, confirm: false, asked: false, names: false, names_need: [], names_typed: false, ...more })
const formOf = (operation: string, ...fields: object[]) => ({ [`${AT}/commands/${operation}`]: { ...REAL.projects.form, name: operation, dry_run: true, fields: [...fields, field('dry_run', { kind: 'flag' })] } })

// -- the list ------------------------------------------------------------------------------------

describe('the list', () => {
  it('has each runtime with who made it, its features, how it is, its size, when it was used and when it expires', async () => {
    const page = await open('/l/acme/runtimes', LIST)
    expect(page.text).toMatch(/4 runtimes in acme · 201\.0 MiB · plus the package store/)
    const [first, dev] = rowsOf(page)
    expect(first).toMatch(/^default made by hand db ready 1\.0 MiB not yet never$/)
    expect(dev).toMatch(/^dev made by hand db 1 package by hand ready stale 200\.0 MiB not yet never$/)
    const own = rowsOf(page).find((row) => row.startsWith('pipeline-sales'))
    expect(own).toContain('made for sales, a pipeline that was only tried')
    expect(page.link('dev').getAttribute('href')).toBe('/l/acme/runtimes/dev')
    expect(page.shown).not.toMatch(/\bnull\b|undefined|NaN/)
    expect(page.asked.every(({ method }) => method === 'GET')).toBe(true) // looking makes nothing ready
  })
  it('shows before the sizes are counted, and counts on by itself', async () => {
    const some: Sizes = { runtimes: { 'runtimes/default': { bytes: 1024 ** 2, sized_at: null, size_problem: null } }, store: null, left: 3 }
    const page = await open('/l/acme/runtimes', { ...LIST, [`${AT}/runtimes/sizes`]: some })
    expect(page.text).toContain('1.0 MiB so far')
    expect(rowsOf(page)[1]).toContain('…')
    page.answers[`${AT}/runtimes/sizes`] = said.sizes
    await later(1600)
    expect(rowsOf(page)[1]).toContain('200.0 MiB')
    const asked = page.of('/runtimes/sizes').length
    await later(5000)
    expect(page.of('/runtimes/sizes').length).toBe(asked) // they are all there
  })
  it('says what the doctor finds, each with the command that fixes it', async () => {
    const page = await open('/l/acme/runtimes', LIST)
    const found = page.all('.finding').map(textOf)
    expect(found[0]).toMatch(/^RUNTIME_STALE dev plugins\/db changed How to fix: Rebuild it: toft runtimes reset dev/)
    expect(found.length).toBe(RUNTIMES.runtimes.flatMap(({ findings }) => findings).length)
    close()
    const fine = await open('/l/acme/runtimes', listOf(lineOf('default')))
    expect(textOf(card(fine, 'What Doctor finds'))).toContain('Nothing: each runtime is built')
  })
  it('a fix that rebuilds one shows first what it would do', async () => {
    const calls = new Calls()
    calls.says['runtimes.reset dry'] = { report: { name: 'dev', features: ['db'], packages: ['polars==1.9.0'], would_delete: ['.venv', 'uv.lock'] } }
    const page = await open('/l/acme/runtimes', { ...listOf(lineOf('dev', { findings: ours(lineOf('dev').findings) })), ...calls.answers('runtimes.reset') })
    await page.click(page.the('.finding button', 'Run…'))
    await has('.venv, uv.lock')
    expect(textOf(page.all('dialog')[0])).toContain('Reset dev?')
    await later(500)
    await page.press('Enter')
    expect(calls.started.map(({ params }) => params)).toEqual([{ name: 'dev', dry_run: true }, { name: 'dev' }])
    expect(linesOf(page)).toEqual(['running: Reset dev'])
  })
  it('is filtered by how each is, stale too, and by who made it', async () => {
    const page = await open('/l/acme/runtimes', LIST)
    const names = () => rowsOf(page).map((row) => row.split(' ')[0])
    await page.click(page.the('[aria-label="Status"] button', 'stale'))
    expect(names()).toEqual(['dev'])
    expect(location.search).toBe('?status=stale')
    await page.press('Alt+X')
    await page.click(page.the('[aria-label="Made"] button', 'for a pipeline'))
    expect(names()).toEqual(['pipeline-sales'])
    await page.click(page.the('[aria-label="Status"] button', 'ready'))
    await page.press('Alt+X')
    expect(names()).toHaveLength(4)
  })
  it('one past its expiry is expired, whatever its row says', async () => {
    const expired = { kind: 'warning', code: 'RUNTIME_EXPIRED', message: 'it expired', hint: null, fixes: [] }
    const page = await open('/l/acme/runtimes', listOf(lineOf('dev', { status: 'ready', findings: [expired], expires_at: '2026-12-19T15:00:00Z' }), lineOf('default', { expires_at: '2027-02-21T16:00:00Z' })))
    expect(rowsOf(page)[0]).toMatch(/expired .*19 Dec \d\d:00$/)
    expect(rowsOf(page)[1]).toMatch(/2[12] Feb \d\d:00$/)
  })
  it('Doctor is a run whose findings show with their fixes, and which can find nothing', async () => {
    const calls = new Calls()
    const page = await open('/l/acme/runtimes', { ...LIST, ...calls.answers('runtimes.doctor') })
    await page.press('Alt+R')
    expect(calls.of('runtimes.doctor')?.params).toEqual({})
    calls.end('runtimes.doctor', { report: { runtimes: 4, found: 1 }, warnings: [{ code: 'STORE_LARGE', message: 'the package store takes 3 GiB', hint: 'Free it: toft runtimes gc' }] })
    await later(1200)
    expect(page.the('.started-calls', '').textContent).toMatch(/STORE_LARGE.*toft runtimes gc/)
    await page.press('Alt+R')
    calls.end('runtimes.doctor', { report: { runtimes: 4, found: 0 } })
    await later(1200)
    expect(page.text).toContain('Doctor looked at 4 runtimes and at the package store, and found nothing.')
  })
  it('without any, says how the first is made', async () => {
    const page = await open('/l/acme/runtimes')
    expect(page.text).toContain('No runtimes in acme yet')
    expect(page.text).toContain('the first call that needs a driver makes the default runtime')
  })
  it('in Global, is counts and sizes', async () => {
    const page = await open('/global/runtimes', { [`${AT}/runtimes/count`]: { runtimes: 4, found: 2, bytes: 3 * 1024 ** 3, left: 0 } })
    expect(page.text).toContain('4 runtimes · 3.0 GiB · 2 to look at')
    expect(page.text).not.toContain('pipeline-sales')
  })
})

describe('the package store', () => {
  it('says how large it is against what Doctor finds large', async () => {
    const page = await open('/l/acme/runtimes', LIST)
    expect(textOf(card(page, 'Package store'))).toMatch(/runtimes\/store 3\.0 GiB .*Past 2\.0 GiB, so Doctor says STORE_LARGE/)
    expect(page.all('meter')[0]?.className).toContain('is-large')
    close()
    const small = await open('/l/acme/runtimes', { ...LIST, [`${AT}/runtimes/sizes`]: { ...said.sizes, store: { ...said.sizes.store, bytes: 5 } } })
    expect(textOf(card(small, 'Package store'))).toContain('Under the 2.0 GiB')
  })
  it('a clean-up lists what it would remove, each with why, and removes it on the second yes', async () => {
    const calls = new Calls()
    const wheels = Array.from({ length: 61 }, (_, at) => ({ kind: 'wheel', name: `w${at}.whl`, reason: 'no runtime uses it', bytes: 1024 ** 2 }))
    calls.says['runtimes.gc dry'] = { report: { dry_run: true, items: [{ kind: 'runtime', name: 'auto-1', reason: 'not used for 34 days', bytes: 1024 ** 2 }, ...wheels], kept: [], bytes: 62 * 1024 ** 2 } }
    calls.asks['runtimes.gc'] = ['Runtimes and wheels are removed.']
    const page = await open('/l/acme/runtimes', { ...LIST, ...calls.answers('runtimes.gc') })
    await page.press('Alt+W')
    await has('auto-1')
    const box = textOf(page.all('dialog')[0])
    expect(box).toContain('auto-1 not used for 34 days 1.0 MiB')
    expect(box).toMatch(/61 wheels w0\.whl.* and 56 more 61\.0 MiB/)
    await later(500)
    await page.press('Enter')
    expect(calls.of('runtimes.gc')).toMatchObject({ params: {}, confirmed: ['Runtimes and wheels are removed.'] })
  })
  it('with nothing to remove says so, and nothing can be pressed', async () => {
    const calls = new Calls()
    calls.says['runtimes.gc dry'] = { report: { items: [], kept: [], bytes: 0 } }
    const page = await open('/l/acme/runtimes', { ...LIST, ...calls.answers('runtimes.gc') })
    await page.press('Alt+W')
    await has('There is nothing to remove.')
    expect(page.all('dialog button').map(textOf)).toEqual(['Close'])
  })
  it('is filled ahead of time by a form, and says so', async () => {
    const calls = new Calls()
    const page = await open('/l/acme/runtimes', { ...LIST, ...calls.answers('runtimes.download'), ...formOf('runtimes.download', field('features', { kind: 'list' })) })
    await page.press('Alt+L')
    await page.fill('features', 'db[oracle]')
    await page.press('Ctrl+Enter')
    expect(calls.of('runtimes.download')?.params).toEqual({ features: ['db[oracle]'] })
    calls.end('runtimes.download', { report: { fetched: 3 } })
    await later(1200)
    expect(page.text).toContain('The package store has what they need')
  })
})

it('a new runtime is made by its form; what was typed stays for who closes it', async () => {
  const calls = new Calls()
  const page = await open('/l/acme/runtimes', { ...LIST, ...calls.answers('runtimes.create'), ...formOf('runtimes.create', field('name', { required: true, asked: true }), field('features', { kind: 'list' })) })
  await page.press('Alt+N')
  await page.fill('name', 'reports')
  for (const time of ['once', 'twice']) { // nothing in it is typed hidden, and no sentence says so
    await page.press('Escape')
    expect(notice.value?.text, time).toBe('What you typed for a new runtime is kept, and not saved. Open it again to go on.')
    await later(500)
    await page.press('Alt+N')
    expect(page.all<HTMLInputElement>('.param input')[0]?.value).toBe('reports')
    expect(page.the('dialog', '').textContent, time).toContain('Filled in as you left it.')
  }
  await later(500)
  await page.press('Ctrl+Enter')
  expect(calls.of('runtimes.create')?.params).toEqual({ name: 'reports' })
  expect(linesOf(page)).toEqual(['running: New runtime'])
  const before = page.of('/runtimes').length
  calls.end('runtimes.create')
  await later(1200)
  expect(page.of('/runtimes').length).toBe(before + 1) // it is in the list now
})

// -- the page of one -----------------------------------------------------------------------------

const DOES = ['reset', 'remove', 'doctor', 'install', 'uninstall', 'test'].map((name) => `runtimes.${name}`)
async function show(runtime: Runtime = DEV, more: Answers = {}) {
  const calls = new Calls()
  const page = await open(`/l/acme/runtimes/${runtime.name}`, { [`${AT}/runtimes/runtime/${runtime.name}`]: runtime, [`${AT}/runtimes/sizes`]: said.sizes, ...calls.answers(...DOES), ...more })
  return { page, calls }
}

describe('the page of a runtime', () => {
  it('shows its definition, what is installed, its last runs and what is wrong with it', async () => {
    const { page } = await show({ ...DEV, recent_runs: [{ run_id: 'R7', operation: 'db.fetch_all', status: 'success', started: '2026-12-22T14:00:00Z' }] })
    expect(card(page, 'Definition')?.querySelector('pre')?.textContent).toBe(DEV.definition)
    expect(rowsOf(page, 'Installed packages')).toEqual(['toft 1.2.3 by the lock', 'polars added by hand 1.2.3 by the lock'])
    expect(rowsOf(page, 'Recent runs')[0]).toMatch(/^db\.fetch_all succeeded/)
    expect(page.link('db.fetch_all').getAttribute('href')).toBe('/l/acme/runs/R7')
    expect(page.link('All of them in it').getAttribute('href')).toBe('/l/acme/runs?runtime=dev')
    expect(page.the('.finding', 'RUNTIME_STALE')).toBeTruthy()
    expect(page.text).toContain('It is stale: toft’s checkout changed since it was built')
    expect(page.text).toMatch(/200\.0 MiB · last used not yet · expires never/)
    expect(page.shown).not.toMatch(/\bnull\b|undefined|NaN/)
    expect(page.asked.every(({ method }) => method === 'GET')).toBe(true)
  })
  it.each([['open', '/l/acme/pipelines/sales'], ['archived', null], ['gone', null], ['draft', null]] as const)('of a pipeline that is %s says whose it is, and links to one that is there', async (state, href) => {
    const { page } = await show({ ...DEV, name: 'pipeline-sales', made_by: 'pipeline', owner: { name: 'sales', state } })
    expect(textOf(page.all('.query-head')[0])).toMatch(/made for /)
    expect(page.all('.query-head a').map((link) => link.getAttribute('href'))).toEqual(href ? [href] : [])
  })
  it('that is not there says so, and leads to the others', async () => {
    const page = await open('/l/acme/runtimes/devv', { [`${AT}/runtimes/runtime/devv`]: refused(404, 'RUNTIME_NOT_FOUND', said.gone.error.message, said.gone.error.hint ?? '') })
    expect(page.text).toContain('This runtime is not here')
    expect(page.link('See the runtimes').getAttribute('href')).toBe('/l/acme/runtimes')
  })
  it('Doctor runs the worker’s doctor in it, and shows each finding with its fix', async () => {
    const { page, calls } = await show()
    await page.press('Alt+R')
    expect(calls.of('runtimes.doctor')?.params).toEqual({ name: 'dev' })
    calls.logs = { R1: 'starting the worker\n' }
    await later(1100)
    expect(page.the('[role=log]', '').textContent).toContain('starting the worker')
    calls.end('runtimes.doctor', { report: { name: 'dev', ok: false }, warnings: [{ code: 'IMPORT_FAILED', message: 'polars does not import', hint: 'Reset it: toft runtimes reset dev' }] })
    await later(1200)
    expect(page.the('.started-calls', '').textContent).toMatch(/IMPORT_FAILED.*Reset it: toft runtimes reset dev/)
    await page.press('Alt+R')
    await later(1200)
    for (const name of ['Install…', 'Reset…', 'Remove…']) expect(off(page, name), name).toBeNull() // it changes nothing
    calls.end('runtimes.doctor', { report: { name: 'dev', ok: true } })
    await later(1200)
    expect(page.text).toContain('dev works:')
    await page.press('Alt+R')
    calls.end('runtimes.doctor', { status: 'cancelled', report: null })
    await later(1200)
    expect(textOf(page.all('.started-call')[0])).toContain('It was cancelled before its end.')
    expect(textOf(page.all('.started-call')[0])).not.toContain('dev works:')
  })
  it('Reset shows what it would rebuild, then does it as a run that is followed', async () => {
    const { page, calls } = await show()
    calls.going['runtimes.reset'] = said.resetting.now // the server's own word: no cancel ends it halfway
    calls.says['runtimes.reset dry'] = { report: { features: ['db'], packages: ['polars==1.9.0'], would_delete: ['.venv', 'pyproject.toml', 'uv.lock'] } }
    calls.asks['runtimes.reset'] = ['Everything in the runtime but its runtime.toml is deleted.']
    await page.press('Alt+W')
    await has('.venv, pyproject.toml, uv.lock')
    expect(textOf(page.all('dialog')[0])).toMatch(/Builds db, polars==1\.9\.0 Deletes/)
    await later(500)
    await page.press('Enter')
    expect(calls.of('runtimes.reset')).toMatchObject({ params: { name: 'dev' }, confirmed: ['Everything in the runtime but its runtime.toml is deleted.'] })
    calls.logs = { R2: 'waiting for a run in it\n' }
    await later(1100)
    expect(page.the('[role=log]', '').textContent).toContain('waiting for a run in it')
    expect(page.all('button').some((button) => button.textContent?.includes('Cancel…'))).toBe(false)
    expect(page.button('Install…').textContent).toMatch(/Reset dev goes on: wait for it\s*$/)
    // nothing else changes it meanwhile
    for (const name of ['Install…', 'Uninstall…', 'Remove…', 'Reset…']) expect(off(page, name), name).toBe('true')
    calls.end('runtimes.reset', { errors: [{ code: 'RUNTIME_BUSY', message: 'dev is in use', hint: 'Wait for its runs, then try again.', field: null }] })
    await later(1200)
    expect(page.text).toContain('RUNTIME_BUSY')
    expect(page.text).toContain('Wait for its runs, then try again.')
  })
  it('says before a reset that a run goes on in it', async () => {
    const { page, calls } = await show({ ...DEV, recent_runs: [{ run_id: 'R7', operation: 'db.fetch_all', status: 'running', started: '2026-12-22T14:00:00Z' }] })
    calls.says['runtimes.reset dry'] = { report: { would_delete: [] } }
    await page.press('Alt+W')
    await has('1 run in it goes on now')
  })
  it('Remove asks twice, the second time by another key', async () => {
    const { page, calls } = await show()
    calls.says['runtimes.remove dry'] = { report: { name: 'dev', bytes: 1, note: 'removing it moves its files (200 MiB) to the trash' } }
    calls.asks['runtimes.remove'] = ['It goes to the trash.']
    calls.twice.add('runtimes.remove')
    await page.press('Delete')
    await has('200 MiB')
    await later(500)
    void page.press('Enter') // twice, before the page has drawn that it is being started
    await page.press('Enter')
    expect(calls.of('runtimes.remove')?.params).toEqual({ name: 'dev', dry_run: true }) // it was not started yet
    expect(page.text).toContain(TWICE)
    await page.press('Enter')
    await page.press('Alt+Y') // that question can't be read yet
    await later(499)
    await page.press('Alt+Y')
    expect(calls.started).toHaveLength(1)
    await later(1)
    await page.press('Enter')
    expect(calls.started).toHaveLength(1)
    await page.press('Alt+Y')
    expect(calls.of('runtimes.remove')).toMatchObject({ params: { name: 'dev' }, confirmed: ['It goes to the trash.', TWICE] })
  })
  it('the default is never removed, and says why', async () => {
    const { page } = await show(runtimeOf('default'))
    expect(off(page, 'Remove…')).toBe('true')
    expect(page.button('Remove…').textContent).toContain('it can only be reset')
    expect(off(page, 'Reset…')).toBeNull()
  })
  it('a package that no lock pins is pinned by one press, at the version the doctor names', async () => {
    const [stale] = DEV.findings
    const unpinned = { ...stale, code: 'RUNTIME_UNPINNED', message: 'polars: no lock pins it', hint: null, kind: 'warning', fixes: [{ ...stale?.fixes[0], operation: 'runtimes.install', command: 'x', values: { name: 'dev', package: ['polars==1.2.3'] }, fill: [], level: 'acme' }] }
    const { page, calls } = await show({ ...DEV, packages: [{ package: 'Polars>=1', lock: 'not pinned' }], findings: [unpinned] } as Runtime)
    expect(rowsOf(page, 'Installed packages')[1]).toContain('not pinned')
    await page.click(page.button('Pin polars==1.2.3'))
    expect(calls.of('runtimes.install')?.params).toEqual({ name: 'dev', package: ['polars==1.2.3'] })
  })
  it('a form installs into it, with its name filled in', async () => {
    const { page, calls } = await show(DEV, formOf('runtimes.install', field('name', { required: true, asked: true }), field('features', { kind: 'list' })))
    await page.press('Alt+P')
    expect(page.all('.param')).toHaveLength(1)
    await page.fill('features', 'mail[ews]')
    await page.press('Ctrl+Enter')
    expect(calls.of('runtimes.install')?.params).toEqual({ name: 'dev', features: ['mail[ews]'] })
    expect(off(page, 'Reset…')).toBe('true')
  })
  it('in an archived level only Doctor starts', async () => {
    const { page } = await show(DEV, { '/api/start': archived })
    expect(off(page, 'Doctor')).toBeNull()
    for (const name of ['Install…', 'Uninstall…', 'Test a plugin…', 'Reset…', 'Remove…']) expect(off(page, name), name).toBe('true')
  })
  it('one that is not built says what builds it', async () => {
    const { page } = await show({ ...DEV, installed: [], built: false, definition: null, status: 'building', findings: [] })
    expect(page.text).toContain('It is not built yet')
    expect(page.text).toContain('It can’t be read.')
    expect(page.text).toContain('Calls wait for it.')
  })
})

it('a question gives the focus back to the button whose key opened it, when nothing had the focus', async () => {
  const { page } = await show(DEV, { [`${AT}/runs/about`]: { runs: [{ ...REAL.projects.runs.runs[0], run_id: 'R9', status: 'running', operation: 'runtimes.test' }], more: false }, [`${AT}/runs/R9`]: { ...REAL.run, run_id: 'R9', status: 'running', result: null, can_cancel: true } })
  ;(document.activeElement as HTMLElement | null)?.blur()
  await page.press('Alt+C')
  await later(600)
  await page.press('Escape')
  expect(focused()).toContain('Cancel…')
})
