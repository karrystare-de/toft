// Screen 24, Projects: a level's projects, the form of a new one, and the page of one.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import type { Entry, Project } from '../src/screens/projects/shapes'
import { projectOf, REAL } from './answers'
import { Calls, linesOf } from './calling'
import { addressesSeen, type Answers, type Asked, close, focused, later, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const said = REAL.projects
const AT = '/api/levels/acme'
const [ONE, BARE, TORN] = [projectOf('one'), projectOf('bare'), projectOf('torn')]
const pathOf = (scope: string, ...more: string[]) => [`${AT}/projects/project/${encodeURIComponent(scope)}`, ...more].join('/')
const LIST: Answers = { [`${AT}/projects`]: said.list, [`${AT}/projects/git`]: said.git }
const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
/** What an element says, without the keys that its buttons show. */
const textOf = (element: Element | undefined | null) => {
  const copy = element?.cloneNode(true) as Element | undefined
  for (const key of copy?.querySelectorAll('.focused, .keys, .tip') ?? []) key.remove()
  for (const part of copy?.querySelectorAll('td, th, dt, dd, div, p, li, a, .pill, code, h2, h3, button, span') ?? []) part.append(' ')
  return (copy?.textContent ?? '').replace(/\s+/g, ' ').trim()
}
const card = (page: ShownPage, name: string) => page.all(`section[aria-label="${name}"]`)[0]
const rowsOf = (page: ShownPage) => page.all('table[aria-label="Projects"] tbody tr').map(textOf)
const has = (text: string) => vi.waitFor(async () => { await settled(); if (!document.querySelector('[role=dialog], dialog')?.textContent?.includes(text)) throw new Error(document.body.textContent ?? '') })

// -- the list ------------------------------------------------------------------------------------

describe('the list', () => {
  it('has each project with its kind, how the last lint and test went, git, its Python and what is behind', async () => {
    const page = await open('/l/acme/projects', LIST)
    expect(page.text).toContain('3 projects in acme · 1 failing its tests · 1 missing template parts')
    const [extract, torn, rates] = rowsOf(page)
    expect(extract).toMatch(/^scn-extract Tables by SCN, <b>only new<\/b> rows lacks agent files, VS Code library – passed today \d\d:\d\d failed today \d\d:\d\d main · 5 changed 3\.12 ?1 outdated$/)
    expect(torn).toMatch(/^torn the project's pyproject\.toml: is not valid TOML at its end: a bracket or a quote is never closed – – not run not run main · 1 changed/)
    expect(rates).toMatch(/^work\/rates experiment – not run not run main · clean 3\.12$/)
    expect(page.link('work/rates').getAttribute('href')).toBe('/l/acme/projects/work%2Frates')
    expect(page.shown).not.toMatch(/\bnull\b|undefined|NaN/)
    // looking starts nothing, and asks the index nothing
    expect(page.asked.every(({ method, path }) => method === 'GET' && !path.includes('outdated'))).toBe(true)
  })
  it('shows before git has answered, and says where git could not be read', async () => {
    let answer: (said: object) => void = () => undefined
    const slow = new Promise<object>((done) => { answer = done })
    const page = await open('/l/acme/projects', { ...LIST, [`${AT}/projects/git`]: () => slow })
    expect(rowsOf(page)[0]).toContain('…')
    const problem = { code: 'NOT_INSTALLED', message: 'git was not found', hint: 'Install it.' }
    answer({ projects: said.git.projects.map((one) => ({ ...one, branch: null, changed: null, problem })) })
    await settled()
    expect(rowsOf(page)[0]).toContain('can’t be read')
    expect(page.shown).toContain('git was not found')
    page.answers[`${AT}/projects/git`] = { projects: [{ ...said.git.projects[0], branch: null, doing: 'merge', changed: 0 }] }
    await later(31_000)
    expect(rowsOf(page)[0]).toContain('no branch · a merge goes on')
    expect(rowsOf(page)[0]).not.toContain('clean')
  })
  it('says when a submodule was not looked into, rather than that it is clean', async () => {
    const unseen = { code: 'GIT_NOT_ASKED', message: 'libs/shared runs a command of its own', hint: 'Look with git.' }
    const git = said.git.projects.map((one, at) => ({ ...one, changed: at === 1 ? 1 : 0, unseen: at ? unseen : null }))
    const page = await open('/l/acme/projects', { ...LIST, [`${AT}/projects/git`]: { projects: git } })
    expect(rowsOf(page).map((row) => row.match(/main · .*?(?= 3\.12| not run|$)/)?.[0])).toEqual(['main · clean', 'main · 1 changed · a submodule not looked into', 'main · a submodule not looked into'])
    expect(page.all('table [title]').find((one) => one.textContent?.includes('not looked into'))?.getAttribute('title')).toContain('libs/shared runs a command')
  })
  it('is asked for less often once an answer was slow, and git again once a project is new', async () => {
    const page = await open('/l/acme/projects', LIST)
    const asked = () => page.asked.filter(({ path }) => path === `${AT}/projects`).length
    const askedGit = () => page.of('/projects/git').length
    const git = askedGit()
    page.answers[`${AT}/projects`] = { ...said.list, projects: said.list.projects.slice(1) }
    await later(16_000)
    expect([asked(), askedGit()]).toEqual([2, git + 1])
    page.answers[`${AT}/projects`] = () => new Promise((done) => { setTimeout(() => done(said.list), 3000) })
    await later(19_000)
    expect(asked()).toBe(3)
    await later(50_000)
    expect(asked()).toBe(3)
    await later(15_000)
    expect(asked()).toBe(4)
  })
  it('is filtered by a word, a kind and a stage; the word is in no address', async () => {
    const lines = said.list.projects.map((line, at) => ({ ...line, stage: at ? null : 'building' }))
    const page = await open('/l/acme/projects', { ...LIST, [`${AT}/projects`]: { projects: lines, more: 0 } })
    const seen = addressesSeen()
    const names = () => rowsOf(page).map((row) => row.split(' ')[0])
    await page.press('Alt+Q')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Filter projects')
    await page.type('Filter projects', 'BY scn')
    expect(names()).toEqual(['scn-extract'])
    expect(seen()).not.toMatch(/scn(?!-extract)/i)
    await page.press('Alt+X')
    expect(names()).toHaveLength(3)
    await page.click(page.the('[aria-label="Kind"] button', 'not readable'))
    expect(names()).toEqual(['torn'])
    expect(location.search).toBe('?kind=unread')
    await page.click(page.the('[aria-label="Stage"] button', 'building'))
    expect(page.text).toContain('No projects match these filters')
    await page.press('Alt+X')
    await page.click(page.the('[aria-label="Stage"] button', 'none'))
    expect(names()).toEqual(['torn', 'work/rates'])
  })
  it('says how many more there are than it shows', async () => {
    const page = await open('/l/acme/projects', { ...LIST, [`${AT}/projects`]: { ...said.list, more: 40 } })
    expect(page.text).toMatch(/40 more projects are not on this page: .*storage list --kind project/)
  })
  it('without any, says what one is and what to do first', async () => {
    const page = await open('/l/acme/projects')
    expect(page.text).toContain('No projects in acme yet')
    expect(page.text).toContain('with its own venv, tests and git')
    expect(page.button('New project')).toBeTruthy()
  })
  it('is never said to be empty before it is known', async () => {
    const page = await open('/l/acme/projects', { [`${AT}/projects`]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') })
    expect(page.text).not.toContain('No projects')
    expect(page.text).toContain('LEVEL_BUSY')
  })
  it('in Global, is a count per level and no name', async () => {
    const page = await open('/global/projects', { [`${AT}/projects/count`]: said.count })
    expect(page.text).toContain('3 projects · 1 failing')
    expect(page.text).not.toContain('scn-extract')
  })
})

// -- a new one -----------------------------------------------------------------------------------

describe('a new project', () => {
  const form: Answers = { ...LIST, [`${AT}/projects/form`]: said.form }
  const fresh = async (more: Answers = {}) => {
    const calls = new Calls()
    const page = await open('/l/acme/projects', { ...form, ...calls.answers('storage.create'), ...more })
    await page.press('Alt+N')
    return { page, calls }
  }
  it('has a form made of its config, and sends that as one param', async () => {
    const { page, calls } = await fresh({ [pathOf('fx')]: { ...BARE, scope: 'fx' } })
    expect(page.text).toContain('A library is ready to build')
    await page.fill('scope', 'fx')
    await page.fill('kind', 'script')
    expect(page.text).toContain('A script gets a command of its own')
    await page.fill('python', '3.13')
    await page.fill('purpose', 'Daily rates')
    await page.press('Alt+O')
    await page.fill('dependencies', 'httpx>=0.27')
    await page.fill('tasks', 'load=python -m fx --a=b')
    await page.fill('secrets', 'DWH=erp')
    await page.press('Ctrl+Enter')
    const { params } = calls.of('storage.create') ?? {}
    expect(params).toMatchObject({ scope: 'fx', kind: 'project' })
    expect(Object.values(params ?? {}).every((value) => typeof value === 'string')).toBe(true) // what the server takes
    expect(JSON.parse(String(params?.project))).toEqual({
      kind: 'script', python: '3.13', purpose: 'Daily rates', dependencies: ['httpx>=0.27'], tasks: { load: 'python -m fx --a=b' }, secrets: { DWH: 'erp' },
    })
    expect(page.text).toContain('It is being made…')
    calls.end('storage.create', { report: { name: 'fx' } })
    await later(1200)
    expect(location.pathname).toBe('/l/acme/projects/fx')
    expect(notice.value?.text).toBe('Made the project fx (storage.create).')
  })
  it('keeps what was typed when toft refuses it, and when it is opened again', async () => {
    const { page, calls } = await fresh()
    calls.says['storage.create'] = { errors: [{ code: 'SCOPE_EXISTS', message: 'scope exists', hint: 'Pick a free name: fx-2.', field: null }] }
    await page.fill('scope', 'fx')
    await page.press('Ctrl+Enter')
    await later(1200)
    expect(page.text).toContain('SCOPE_EXISTS')
    expect(page.text).toContain('Pick a free name: fx-2.')
    expect(page.all<HTMLInputElement>('.param input')[0]?.value).toBe('fx')
    await page.press('Escape')
    expect(page.all('.param')).toEqual([])
    expect(focused()).toContain('New project')
    await page.press('Alt+N')
    expect(page.all<HTMLInputElement>('.param input')[0]?.value).toBe('fx')
  })
  it('says which pair is no pair before anything is sent', async () => {
    const { page, calls } = await fresh()
    await page.fill('scope', 'fx')
    await page.press('Alt+O')
    await page.fill('secrets', 'erp')
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('each is a name, `=` and what it stands for')
    expect(page.text).toContain('DWH=oracle-prod')
    expect(calls.started).toEqual([])
  })
  it('that ends after its form was closed is told by a notice, and nobody is moved', async () => {
    const { page, calls } = await fresh()
    await page.fill('scope', 'fx')
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    calls.end('storage.create', { report: { name: 'fx' } })
    await later(3000)
    expect(notice.value?.text).toBe('Made the project fx (storage.create).')
    expect(notice.value?.act?.label).toBe('Open it')
    expect(location.pathname).toBe('/l/acme/projects')
  })
  it('that was refused after its form was closed is not made, and may be when nobody can say how it ended', async () => {
    const { page, calls } = await fresh()
    const goes = async () => {
      await page.fill('scope', 'fx')
      await page.press('Ctrl+Enter')
      await page.press('Escape')
    }
    await goes()
    calls.end('storage.create', { status: 'failed', report: null, errors: [{ code: 'SCOPE_EXISTS', message: 'scope exists', hint: 'Pick a free name.', field: null }] })
    await later(3000)
    expect(notice.value).toMatchObject({ failed: true, text: 'No project was made: scope exists' })
    await page.press('Alt+N')
    await goes()
    page.answers[`${AT}/started/S2`] = refused(404, 'STARTED_UNKNOWN', 'no such call', 'Look at Runs.')
    calls.end('storage.create', { report: { name: 'fx' } })
    await later(3000)
    expect(notice.value).toMatchObject({ failed: true, text: 'The project may be made or not: no such call' })
  })
  it('says what is at its place before it is made: a folder it takes over, or why the name can’t be used', async () => {
    const at = ({ query: { scope } }: Asked) => (scope === 'torn' ? refused(409, 'SCOPE_EXISTS', said.place.torn.error.message, said.place.torn.error.hint ?? '') : { ...said.place.mine, scope, there: scope !== 'fx', git: scope === 'repo' })
    const { page, calls } = await fresh({ [`${AT}/projects/place`]: at })
    const says = () => page.all('dialog [role=status]').map(textOf).join()
    await page.fill('scope', 'mine')
    expect(says()).toBe('')
    await later(600)
    expect(says()).toBe('The folder mine is there already, with one file or folder in it. It becomes the project’s: toft adds what it lacks of the template, and changes nothing that is there.')
    await page.fill('scope', 'repo')
    await later(600)
    expect(says()).toContain('It is a git repository, so toft makes no commit in it.')
    await page.fill('scope', 'torn')
    await later(600)
    expect(says()).toContain(said.place.torn.error.message)
    await page.fill('scope', 'fx')
    await later(600)
    expect(says()).toBe('')
    expect(page.of('/projects/place').map(({ query }) => query.scope)).toEqual(['mine', 'repo', 'torn', 'fx']) // once a name has rested
    expect(calls.started).toEqual([])
  })
  it('whose making was stopped was not made, and what was typed stays', async () => {
    const { page, calls } = await fresh()
    await page.fill('scope', 'fx')
    await page.press('Ctrl+Enter')
    calls.end('storage.create', { status: 'interrupted', report: null })
    await later(1200)
    expect(page.the('dialog', 'New project').textContent).toMatch(/CALL_STOPPED.*storage\.create was interrupted before its end/s)
    expect(location.pathname).toBe('/l/acme/projects')
    expect(page.all('dialog .param input').map((field) => (field as HTMLInputElement).value)).toContain('fx')
  })
  it('is not made in an archived level', async () => {
    const page = await open('/l/acme/projects', { ...form, '/api/start': archived })
    expect(page.button('New project').getAttribute('aria-disabled')).toBe('true')
  })
})

// -- the page of one -----------------------------------------------------------------------------

const DOES = ['lint', 'format', 'test', 'run', 'debug', 'sync', 'lock', 'outdated', 'context', 'build', 'open', 'approve_secrets', 'project_reset', 'project_update', 'add', 'python_pin'].map((name) => `storage.${name}`)
async function show(project: Project = ONE, more: Answers = {}, query = '') {
  const calls = new Calls()
  const files = ({ query: { dir } }: Asked) => (dir ? said.inner : said.files)
  const answers = { [pathOf(project.scope)]: project, [pathOf(project.scope, 'files')]: files, ...calls.answers(...DOES), ...more }
  const page = await open(`/l/acme/projects/${encodeURIComponent(project.scope)}${query}`, answers)
  await vi.dynamicImportSettled()
  await settled()
  return { page, calls }
}

describe('the page of a project', () => {
  it('shows where it stands: its last lint and test with their runs, git, its Python, its packages and what is behind', async () => {
    const { page } = await show()
    const status = textOf(card(page, 'Status'))
    expect(status).toMatch(/Last lint passed today \d\d:\d\d · its run .*Last test failed today \d\d:\d\d/)
    expect(status).toContain('main · 5 changed')
    expect(status).toContain('3.12 its venv has 3.12.4 2 packages from uv.lock')
    expect(status).toContain('new src/scn_extract/mốc_nước.py')
    expect(status).toContain('Last commit a41c9e2')
    expect(status).toContain('Debug port 127.0.0.1:24817')
    expect(status).toMatch(/Newer releases: 1 outdated, asked today \d\d:\d\d.*httpx 0\.27\.0 → 0\.28\.1/)
    expect(status).toContain('It lacks parts of the template: agent files, VS Code')
    expect(page.link('its run (Last test)').getAttribute('href')).toBe(`/l/acme/runs/${ONE.last.test?.run_id}`)
    expect(page.asked.every(({ method, path }) => method === 'GET' || path.endsWith('/visit'))).toBe(true) // looking starts nothing, and asks no index
  })
  it('shows its README as text: a script in it is no script', async () => {
    const { page } = await show()
    const readme = card(page, 'README')
    await vi.waitFor(async () => { await settled(); expect(readme?.querySelector('.project-readme')?.shadowRoot?.textContent).toContain('alert(1)') }, { timeout: 5000 })
    expect(document.querySelectorAll('.project-readme script')).toHaveLength(0)
    expect(readme?.querySelector('.project-readme')?.shadowRoot?.querySelector('script')).toBeNull()
  })
  it('shows the README anew once it was changed', async () => {
    const { page } = await show()
    const text = () => card(page, 'README')?.querySelector('.project-readme')?.shadowRoot?.textContent
    await vi.waitFor(async () => { await settled(); expect(text()).toContain('alert(1)') }, { timeout: 5000 })
    page.answers[pathOf(ONE.scope)] = { ...ONE, readme: { name: 'README.md', text: '# Written anew\n', more: false } }
    await later(11_000)
    expect(text()).toContain('Written anew')
    expect(text()).not.toContain('alert(1)')
  })
  it('says what one without a venv, git or a lock has yet to have', async () => {
    const { page } = await show(BARE)
    const status = textOf(card(page, 'Status'))
    expect(status).toContain('not run by toft')
    expect(status).toContain('no venv yet: Sync makes it')
    expect(status).toContain('no uv.lock yet')
    expect(status).toContain('NOT_LOCKED')
    expect(status).toContain('Newer releases: never asked')
    expect(textOf(card(page, 'Secrets it asks for'))).toContain('It asks for none.')
    expect(page.shown).not.toMatch(/\bnull\b|undefined|NaN/)
    close()
    const torn = { code: 'BAD_PROJECT', message: "the project's uv.lock: is not valid TOML", hint: 'Mend it.' }
    const { page: other } = await show({ ...BARE, warnings: [torn] } as Project)
    expect(textOf(card(other, 'Status'))).toContain('its uv.lock can’t be read')
    expect(textOf(card(other, 'Status'))).not.toContain('no uv.lock yet')
    expect(other.shown).not.toMatch(/\bnull\b|undefined|NaN/)
  })
  it('whose pyproject.toml is broken still shows, with how to mend it, and what needs it says so', async () => {
    const { page } = await show(TORN)
    expect(textOf(card(page, 'Status'))).toContain('BAD_PROJECT')
    expect(page.the('button', 'Run a task').getAttribute('aria-disabled')).toBe('true')
    expect(page.shown).not.toMatch(/\bnull\b|undefined|NaN/)
  })
  it('that is not there says so, and leads to the others', async () => {
    const lost = await open('/l/acme/projects/scn', { [pathOf('scn')]: refused(409, 'SCOPE_FOLDER_MISSING', 'scn has no folder', 'Make it again.') })
    expect(lost.text).toContain('This project is not here')
    close()
    const page = await open('/l/acme/projects/scn', { [pathOf('scn')]: refused(404, 'SCOPE_NOT_FOUND', 'no scope ‘scn’', 'See them all.') })
    expect(page.text).toContain('This project is not here')
    expect(page.link('See the projects').getAttribute('href')).toBe('/l/acme/projects')
    expect(page.all('button').map((button) => button.textContent)).not.toContain('Lint')
  })
  it('shows what it is linked to by its artifact, the designs and the tasks first', async () => {
    const link = (id: string, more: object) => ({ link_id: `L${id}`, id, type: 'implements', direction: '->', end_type: 'document', kind: null, status: 'open', name: id, ...more })
    const { page } = await show(ONE, { [`${AT}/artifacts/${ONE.id}`]: { artifact: { ...REAL.artifact.linked.artifact, id: ONE.id, type: 'project', stage: 'building' }, links: [
      link('D1', { kind: 'design', name: 'Extract by SCN' }), link('T1', { end_type: 'task', name: 'Handle deletes', type: 'part_of', direction: '<-' }), link('Q1', { end_type: 'query', name: 'orders' }),
      link('Q2', { end_type: 'query', name: null, status: 'missing' }),
    ] } })
    const about = textOf(card(page, 'What it belongs to'))
    expect(about).toMatch(/Designs it implements ?1 Extract by SCN implements Tasks ?1 Handle deletes ← part of Linked to ?2 orders implements Q2 is gone implements/)
    expect(page.all('.project-link a').map(textOf)).toEqual(['Extract by SCN', 'Handle deletes', 'orders']) // what is gone opens nothing
    expect(page.link('Handle deletes').getAttribute('href')).toBe('/l/acme/tasks/T1')
    expect(textOf(page.all('.query-head')[0])).toContain('building')
  })
})

describe('its files', () => {
  const entry = (name: string, more: Partial<Entry> = {}): Entry => ({ name, kind: 'file', bytes: 12, entries: null, modified: null, why: null, ...more })
  it('open a folder at a time, are read-only, and say what is left out', async () => {
    const { page } = await show()
    const files = () => textOf(card(page, 'Files'))
    expect(files()).toContain('read-only here')
    expect(files()).toContain('3 left out: git ignores them, or toft made them.')
    const before = page.of('/files').length
    await page.click(page.the('.project-file button', 'src/'))
    expect(page.of('/files').at(-1)?.query).toMatchObject({ dir: 'src' })
    expect(page.the('.project-file button', 'src/').getAttribute('aria-expanded')).toBe('true')
    await page.click(page.the('.project-file button', 'src/'))
    expect(page.all('.project-files .project-files')).toEqual([])
    expect(page.of('/files').length).toBe(before + 1)
  })
  it('of a big folder show the first, with how many there are, and more when asked', async () => {
    const all = Array.from({ length: 1200 }, (_, at) => entry(`Tệp ${at}.csv`))
    const { page } = await show(ONE, { [pathOf(ONE.scope, 'files')]: ({ query }: Asked) => ({ ...said.files, entries: all.slice(0, Number(query.limit)), total: 1200, more: Number(query.limit) < 1200, left_out: 0 }) })
    expect(textOf(card(page, 'Files'))).toContain('200 of 1,200 shown.')
    await page.click(page.the('.project-files button', 'Show more'))
    expect(page.all('.project-file')).toHaveLength(1200)
    expect(textOf(card(page, 'Files'))).toContain('Tệp 1199.csv')
  })
  it('of a folder are as many for who comes back as they were', async () => {
    const all = Array.from({ length: 230 }, (_, at) => entry(`${at}.csv`))
    const { page } = await show(ONE, { ...LIST, [pathOf(ONE.scope, 'files')]: ({ query }: Asked) => ({ ...said.files, entries: all.slice(0, Number(query.limit)), total: 230, more: Number(query.limit) < 230, left_out: 0 }) })
    await page.click(page.the('.project-files button', 'Show more'))
    await page.click(page.the('.crumbs a', 'Projects'))
    history.back()
    await later(300)
    expect(page.of('/files').at(-1)?.query.limit).toBe('230')
    expect(page.all('.project-file')).toHaveLength(230)
  })
  it('a folder says how many are in it, as far as storage counts them', async () => {
    const folder = (name: string, entries: number | null) => entry(name, { kind: 'folder', bytes: null, entries })
    const { page } = await show(ONE, { [pathOf(ONE.scope, 'files')]: { ...said.files, entries: [folder('few', 999), folder('many', 1000), folder('shut', null)], total: 3, left_out: 0 } })
    expect(page.all('.project-file').map(textOf)).toEqual(['few/ 999 in it', 'many/ 1,000 or more in it', 'shut/'])
  })
  it('a link that leads out, or a folder that is not read, says why and does not open', async () => {
    const entries = [entry('data', { kind: 'link', bytes: null, why: 'a link that leads out of the project' }), entry('venv', { kind: 'folder', bytes: null, why: 'left out' })]
    const { page } = await show(ONE, { [pathOf(ONE.scope, 'files')]: { ...said.files, entries, total: 2, left_out: 0 } })
    expect(textOf(card(page, 'Files'))).toContain('data a link that leads out of the project')
    expect(page.all('.project-file button')).toEqual([])
  })
  it('are asked for again after a call ended, as it may have written some', async () => {
    const { page, calls } = await show()
    const before = page.of('/files').length
    await page.click(page.button('Format'))
    calls.end('storage.format')
    await later(1200)
    expect(page.of('/files').length).toBe(before + 1)
  })
})

// -- what its buttons do -------------------------------------------------------------------------

describe('its buttons', () => {
  it.each([
    ['Alt+L', 'storage.lint', {}], ['Alt+S', 'storage.test', {}], ['Alt+R', 'storage.run', { task: 'extract' }],
    ['Alt+O', 'storage.open', {}], ['Format', 'storage.format', {}], ['Build', 'storage.build', {}],
  ])('%s starts %s', async (how, operation, more) => {
    const { page, calls } = await show()
    // these two write files at one press, and no Undo brings those back that were there: no key does it
    const button = () => page.all('section[aria-label="What to do with it"] button').find((one) => one.textContent?.startsWith(how)) as HTMLElement
    const press = () => (/^Alt/.test(how) ? page.press(how) : page.click(button()))
    if (!/^Alt/.test(how)) expect(button().querySelector('.keys:not(.focused)'), how).toBeNull()
    void press() // both before the page has drawn that it is being started
    await press()
    expect(calls.started.map(({ operation: name, params }) => [name, params])).toEqual([[operation, { scope: 'scn-extract', ...more }]])
    expect(linesOf(page)[0]).toMatch(/^running: /)
    // a second press while it goes on starts nothing
    await press()
    expect(calls.started).toHaveLength(1)
    calls.end(operation)
    await later(1200)
    expect(linesOf(page)[0]).toMatch(/^succeeded: /)
    await press()
    expect(calls.started).toHaveLength(2)
  })
  it.each([['S', 'storage.sync'], ['L', 'storage.lock'], ['O', 'storage.outdated'], ['C', 'storage.context']])('More, then %s starts %s', async (letter, operation) => {
    const { page, calls } = await show()
    await page.press('Alt+U')
    expect(document.activeElement?.closest('.menu')).not.toBeNull()
    await page.press(letter)
    expect(calls.of(operation)?.params).toEqual({ scope: 'scn-extract' })
    expect(page.all('.menu')).toEqual([])
    expect(focused()).toContain('More')
  })
  it('the context package is written from More, and its line says what is in it', async () => {
    const { page, calls } = await show()
    calls.says['storage.context'] = { report: { folder: '.toft/docs', documents: 3, tasks: 1 } }
    await page.press('Alt+U')
    await page.press('C')
    await later(1200)
    expect(page.text).toContain('3 documents and 1 open task are in .toft/docs, for the coding agents that work in it.')
  })
  it('only the button asks the index what is newer', async () => {
    const { page, calls } = await show()
    await later(60_000)
    expect(page.asked.every(({ method, path }) => (method === 'GET' || path.endsWith('/visit')) && !path.includes('outdated'))).toBe(true)
    await page.press('Alt+U')
    await page.press('O')
    calls.end('storage.outdated', { report: { packages: [{ name: 'httpx' }, { name: 'six' }] } })
    await later(1200)
    expect(page.text).toContain('2 packages with a newer release.')
  })
  it('a test takes words as a shell does, and a format can only report', async () => {
    const { page, calls } = await show()
    await page.fill('Words for the test', '-k "two words" -x')
    await page.press('Alt+S')
    expect(calls.of('storage.test')?.params).toEqual({ scope: 'scn-extract', args: ['-k', 'two words', '-x'] })
    calls.end('storage.test')
    await later(1200)
    await page.fill('Words for the test', '-k "two')
    await page.press('Alt+S')
    expect(page.text).toContain('A quote in the words for the test is not closed')
    expect(calls.started).toHaveLength(1)
    await page.click(page.the('label', 'report only'))
    await page.click(page.button('Format'))
    expect(calls.of('storage.format')?.params).toEqual({ scope: 'scn-extract', check_: true })
  })
  it('a task is one of the project’s own', async () => {
    const tasks = [...ONE.tasks ?? [], { name: 'load', command: 'python -m load', default: false }]
    const { page, calls } = await show({ ...ONE, tasks })
    expect(page.all('select[aria-label="Task"] option').map((one) => one.textContent)).toEqual(['extract', 'load'])
    await page.fill('Task', 'load')
    await page.press('Alt+R')
    expect(calls.of('storage.run')?.params).toEqual({ scope: 'scn-extract', task: 'load' })
    close()
    const { page: none } = await show(BARE)
    expect(none.button('Run a task').getAttribute('aria-disabled')).toBe('true')
    expect(none.button('Run a task').textContent).toContain('[tool.toft.tasks]')
  })
  it('two at once each have their line, and the log is the last one’s until another is picked', async () => {
    const { page, calls } = await show()
    calls.logs = { R1: 'linting\n', R2: 'testing\n' }
    await page.press('Alt+L')
    await page.press('Alt+S')
    await later(1200)
    expect(linesOf(page)).toEqual(['running: Test', 'running: Lint'])
    expect(page.the('[role=log]', '').textContent).toContain('testing')
    await page.click(page.button('Log of Lint'))
    expect(page.the('[role=log]', '').textContent).toContain('linting')
    calls.end('storage.test', { errors: [{ code: 'TASK_FAILED', message: 'task test exited with code 1', hint: 'Its output is above.', field: null }] })
    await later(1200)
    expect(linesOf(page)).toEqual(['failed: Test', 'running: Lint'])
    expect(page.text).toContain('TASK_FAILED')
    expect(page.text).toContain('Its output is above.')
    expect(page.the('[role=log]', '').textContent).toContain('linting') // what the reader follows stays
  })
  it('a new one shows its own log, whichever was picked', async () => {
    const { page, calls } = await show()
    calls.logs = { R1: 'linting\n', R2: 'testing\n', R3: 'formatting\n' }
    await page.press('Alt+L')
    await page.press('Alt+S')
    await later(1200)
    await page.click(page.button('Log of Lint'))
    await page.click(page.button('Format'))
    await later(1200)
    expect(page.the('[role=log]', '').textContent).toContain('formatting')
  })
  it('keeps the last 20 that ended, and none that the console forgot before its run was known', async () => {
    const { page, calls } = await show()
    calls.says['storage.lint'] = {}
    for (let at = 0; at < 24; at += 1) {
      await page.press('Alt+L')
      await later(1200)
    }
    expect(calls.started).toHaveLength(24)
    expect(linesOf(page)).toHaveLength(21) // the last, and the 20 that had ended when it was started
    calls.forgets = true
    await page.press('Alt+S')
    await later(1200)
    expect(linesOf(page).filter((line) => line.includes('Test'))).toEqual([])
  })
  it('the key that cancels is of the one whose log shows, and of the one that goes on once that is over', async () => {
    const { page, calls } = await show()
    calls.logs = { R1: 'testing\n', R2: 'linting\n' }
    await page.press('Alt+S')
    await page.press('Alt+L')
    await later(1200)
    const keyed = () => page.all('.started-call').findIndex((line) => line.querySelector('[aria-keyshortcuts="Alt+C"]'))
    expect(keyed()).toBe(0)
    calls.end('storage.lint')
    await later(1200)
    expect(linesOf(page)).toEqual(['succeeded: Lint', 'running: Test'])
    expect(keyed()).toBe(1)
    expect(page.all('.started-call')[0]?.textContent).toContain('linting') // its log is under its own line
  })
  it.each([
    ['Alt+S', 'storage.test', said.failed], ['Alt+S', 'storage.test', said.refused],
  ])('a failure shows its code and its hint (%s, %s)', async (keys, operation, how) => {
    const { page, calls } = await show()
    await page.press(keys)
    calls.end(operation, { status: 'failed', errors: how.errors })
    await later(1200)
    const [error] = how.errors ?? []
    expect(page.text).toContain(error?.code)
    expect(page.text).toContain(error?.hint?.slice(0, 40))
  })
  it('one that toft refuses to start shows why, in the same place', async () => {
    const { page } = await show(ONE, { [`POST ${AT}/commands/storage.lint/start`]: refused(409, 'LEVEL_BUSY', 'the level is busy', 'Wait for its restore.') })
    await page.press('Alt+L')
    expect(linesOf(page)).toEqual(['failed: Lint'])
    expect(page.text).toContain('Wait for its restore.')
    expect(page.the('button', 'LintAlt').getAttribute('aria-disabled')).toBeNull()
  })
  it('Open in VS Code without its command says how to have it, and every other button works', async () => {
    const { page, calls } = await show()
    calls.says['storage.open'] = { errors: [{ code: 'NOT_INSTALLED', message: '`code` was not found', hint: 'Add it to PATH.', field: null }] }
    await page.press('Alt+O')
    await later(1200)
    expect(page.text).toContain('NOT_INSTALLED')
    expect(page.text).toContain('Add it to PATH.')
    expect(page.text).toContain('Its log: it wrote nothing to stderr.') // and no empty box
    expect(page.all('[role=log]')).toHaveLength(0)
    await page.press('Alt+L')
    expect(calls.of('storage.lint')).toBeTruthy()
  })
  it('one still running when the page is left is there, as it is by then, when it is opened again', async () => {
    const { page, calls } = await show(ONE, LIST)
    await page.press('Alt+S')
    await later(1200)
    await page.click(page.the('.crumbs a', 'Projects'))
    const asked = page.of('/started/S1').length
    await later(5000)
    expect(page.of('/started/S1').length).toBe(asked) // no page: nothing is asked
    calls.end('storage.test')
    await page.click(page.link('scn-extract'))
    await later(1200)
    expect(linesOf(page)).toEqual(['succeeded: Test'])
  })
  it('one that its card shows is asked for with all the others, and no notice says again how it ended', async () => {
    const { page, calls } = await show(ONE, LIST)
    await page.press('Alt+S')
    await page.press('Alt+L')
    await later(6000)
    expect(page.of('/started/S1')).toHaveLength(1) // as it began
    expect(page.of('/api/calls').length).toBeLessThanOrEqual(8) // once a second, of however many
    calls.end('storage.test', { errors: [{ code: 'TASK_FAILED', message: 'task test exited with code 1', hint: null, field: null }] })
    await later(6000)
    expect(page.of('/started/S1')).toHaveLength(2) // and as it ended
    expect(linesOf(page)).toEqual(['running: Lint', 'failed: Test'])
    expect(notice.value).toBeNull()
    expect(calls.seen).toEqual(['S1'])
  })
  it('one that ends when its page was left says so in a notice, and its line is there afterwards', async () => {
    const { page, calls } = await show(ONE, LIST)
    await page.press('Alt+S')
    await later(1200)
    await page.click(page.the('.crumbs a', 'Projects'))
    calls.end('storage.test', { errors: [{ code: 'TASK_FAILED', message: 'task test exited with code 1', hint: null, field: null }] })
    await later(6000)
    expect(notice.value?.text).toContain('storage.test')
    expect(calls.seen).toEqual([]) // it failed: the notice stays until it is hidden
    await page.click(page.link('scn-extract'))
    await later(1200)
    expect(linesOf(page)).toEqual(['failed: Test'])
    expect(calls.seen).toEqual(['S1'])
  })
  it('one that another page or the command line started shows too, and is followed by its run', async () => {
    const [run] = said.runs.runs
    const going = { ...run, run_id: 'R9', status: 'running', operation: 'storage.sync' }
    const { page } = await show(ONE, { [`${AT}/runs/about`]: { runs: [going], more: false }, [`${AT}/runs/R9`]: { ...REAL.run, run_id: 'R9', status: 'running', result: null }, [`${AT}/runs/R9/log`]: { log: 'syncing\n', start: 0, end: 8, size: 8, live: true } })
    expect(page.of('/runs/about')[0]?.query).toEqual({ module: 'storage', name: 'scn-extract' })
    expect(linesOf(page)).toEqual(['running: storage.sync'])
    expect(page.the('[role=log]', '').textContent).toContain('syncing')
    page.answers[`${AT}/runs/about`] = { runs: [], more: false }
    page.answers[`${AT}/runs/R9`] = { ...REAL.run, run_id: 'R9', status: 'failed', result: { errors: [{ code: 'UV_FAILED', message: 'uv failed', hint: 'See its log.' }], warnings: [], report: {} } }
    await later(2500)
    expect(linesOf(page)).toEqual(['failed: storage.sync'])
    expect(page.text).toContain('UV_FAILED')
  })
  it('a call can be cancelled after a question, by the keyboard alone', async () => {
    const { page, calls } = await show(ONE, { [`POST ${AT}/runs/R1/cancel`]: { run_id: 'R1', operation: 'storage.test', status: 'cancelled' } })
    await page.press('Alt+S')
    await later(1200)
    calls.going['storage.test'] = { can_cancel: false } // it is between two programs: a cancel holds for the whole call
    await later(1200)
    await page.press('Alt+C')
    expect(textOf(page.the('[role=alertdialog]', 'Cancel Test?'))).toMatch(/is ended, with all that it started\. What it wrote stays, but toft puts a project’s pyproject\.toml, uv\.lock and \.python-version back/)
    await later(600)
    await page.press('Enter')
    expect(page.of('/runs/R1/cancel', 'POST')).toHaveLength(1)
    calls.end('storage.test', { status: 'cancelled', errors: [{ code: 'CALL_CANCELLED', message: 'it was cancelled', hint: 'Start it again.', field: null }] })
    await later(1200)
    expect(linesOf(page)).toEqual(['cancelled: Test'])
  })
  it('one that was stopped, by a terminal say, is not said to have done what it does', async () => {
    const { page, calls } = await show()
    await page.press('Alt+K')
    await later(600)
    await page.press('Enter')
    calls.end('storage.approve_secrets', { status: 'cancelled', report: null })
    await page.click(page.button('Build'))
    calls.end('storage.build', { status: 'interrupted', report: null })
    await later(1200)
    expect(linesOf(page)).toEqual(['interrupted: Build', 'cancelled: Approve secrets'])
    const said = textOf(page.all('.started-calls')[0])
    expect(said).toContain('It was cancelled before its end. Its log says how far it came.')
    expect(said).toContain('It was stopped before its end.')
    expect(said).not.toContain('A run gets them')
  })
  it('More has neither git nor any command: those are on Tools, and in a terminal', async () => {
    const { page } = await show()
    await page.press('Alt+U')
    expect(page.all('.menu button').map(textOf).join()).not.toMatch(/git|any command/i)
  })
  it('a form has the project filled in, and starts its operation', async () => {
    const field = (name: string, more = {}) => ({ name, flag: `--${name}`, kind: 'text', required: false, default: null, help: '', choices: [], secret: false, confirm: false, asked: false, names: false, names_need: [], names_typed: false, ...more })
    const form = { ...said.form, name: 'storage.add', fields: [field('scope', { required: true }), field('packages', { kind: 'list', required: true }), field('dry_run', { kind: 'flag' })], dry_run: true }
    const { page, calls } = await show(ONE, { [`${AT}/commands/storage.add`]: form })
    await page.press('Alt+U')
    await page.press('A')
    await settled()
    expect(page.all('.param')).toHaveLength(1) // the project is filled in and does not show
    await page.fill('packages', 'polars')
    await page.press('Ctrl+Enter')
    expect(calls.of('storage.add')?.params).toEqual({ scope: 'scn-extract', packages: ['polars'] })
    expect(page.all('.param')).toEqual([])
    expect(linesOf(page)).toEqual(['running: Add a package'])
  })
  it('in an archived level only what changes nothing starts', async () => {
    const { page } = await show(ONE, { '/api/start': archived })
    const off = (name: string) => page.all('button').filter((button) => textOf(button) === name).map((button) => button.getAttribute('aria-disabled'))[0]
    expect(off('Open in VS Code')).toBeNull()
    for (const name of ['Lint', 'Test', 'Format', 'Run extract', 'Debug a task…', 'Build', 'Update from template…', 'Reset…', 'Approve secrets…']) expect(off(name), name).toBe('true')
  })
})

describe('what says first what it would do', () => {
  it('is no call of the page while it looks', async () => {
    const run = { ...said.runs.runs[0], run_id: 'R1', status: 'running', operation: 'storage.project_reset' }
    const { page } = await show()
    await page.press('Alt+W')
    page.answers[`${AT}/runs/about`] = { runs: [run], more: false } // its dry run, as run history has it
    await later(11_000)
    expect(page.of('/runs/about').length).toBeGreaterThan(1)
    expect(linesOf(page)).toEqual([])
  })
  it('Reset lists what it would remove, asks, and does it on the second yes', async () => {
    const { page, calls } = await show()
    calls.says['storage.project_reset dry'] = said.reset
    calls.asks['storage.project_reset'] = ['Its caches and its .venv are deleted.']
    await page.press('Alt+W')
    await has('.venv')
    expect(textOf(page.all('dialog')[0])).toContain('when that can’t be made, without a network say, the old one stays')
    expect(calls.started.map(({ params }) => params)).toEqual([{ scope: 'scn-extract', dry_run: true }])
    expect(linesOf(page)).toEqual([]) // a dry run is no call to follow
    await later(500)
    void page.press('Enter') // twice, before the page has drawn that it is being started
    await page.press('Enter')
    expect(calls.of('storage.project_reset')).toMatchObject({ params: { scope: 'scn-extract' }, confirmed: ['Its caches and its .venv are deleted.'] })
    expect(calls.started.filter(({ params }) => !params.dry_run)).toHaveLength(1)
    expect(linesOf(page)).toEqual(['running: Reset'])
    calls.end('storage.project_reset', { report: { removed: ['.ruff_cache', '.venv'] } })
    await later(1200)
    expect(page.text).toContain('Its venv was made again, and 1 cache removed.')
  })
  it('no yes counts before what it would do can be read, by its key or on the button', async () => {
    const { page, calls } = await show()
    const did = () => calls.started.filter(({ params }) => !params.dry_run).length
    calls.says['storage.project_reset dry'] = said.reset
    calls.asks['storage.project_reset'] = ['Its caches and its .venv are deleted.']
    await page.press('Alt+W')
    await later(2000) // however long the dry run took
    await has('.venv')
    await page.press('Escape')
    await page.press('Alt+W')
    expect(textOf(page.all('dialog')[0])).toContain('.venv')
    for (const ms of [0, 200, 150, 149]) { // 350 ms after it a hand that is used to Enter pressed again
      await later(ms)
      await page.press('Enter')
      await page.click(page.the('dialog button', 'Reset'))
      expect(did()).toBe(0)
    }
    await later(1)
    await page.press('Enter')
    expect(did()).toBe(1)
  })
  it('what the server asks beyond the box’s own words is shown, and answered by a yes of its own', async () => {
    const { page, calls } = await show()
    const asks = ['Its caches and its .venv are deleted.', 'This uses production: `erp` is a profile of prod.']
    calls.says['storage.project_reset dry'] = said.reset
    calls.asks['storage.project_reset'] = asks
    await page.press('Alt+W')
    await has('.venv')
    await later(500)
    await page.press('Enter')
    expect(calls.of('storage.project_reset')?.params).toMatchObject({ dry_run: true })
    expect(textOf(page.all('dialog')[0])).toContain(asks[1])
    await later(500)
    await page.press('Alt+Y')
    expect(calls.of('storage.project_reset')).toMatchObject({ params: { scope: 'scn-extract' }, confirmed: asks })
  })
  it('whatever is asked of an operation that asks nothing itself is shown before it is answered', async () => {
    const { page, calls } = await show()
    calls.says['storage.project_update dry'] = said.update
    calls.asks['storage.project_update'] = ['This uses production: `erp` is a profile of prod.']
    await page.click(page.button('Update from template'))
    await has('CLAUDE.md')
    await later(500)
    await page.press('Enter')
    expect(calls.started.filter(({ params }) => !params.dry_run)).toEqual([])
    expect(textOf(page.all('dialog')[0])).toContain('This uses production')
  })
  it('Esc leaves everything as it is, and gives the focus back', async () => {
    const { page, calls } = await show()
    calls.says['storage.project_reset dry'] = said.reset
    await page.press('Alt+W')
    await has('.venv')
    await page.press('Escape')
    expect(calls.started).toHaveLength(1)
    expect(focused()).toContain('Reset…')
  })
  it('an update lists what it would add and what is left to do by hand; without either it says so', async () => {
    const { page, calls } = await show()
    calls.says['storage.project_update dry'] = said.update
    await page.click(page.button('Update from template'))
    await has('CLAUDE.md')
    expect(page.text).toContain('UPDATE_BY_HAND')
    await later(500)
    await page.press('Enter')
    expect(calls.of('storage.project_update')?.params).toEqual({ scope: 'scn-extract' })
    close()
    const other = await show()
    other.calls.says['storage.project_update dry'] = { report: { added: [], by_hand: [] } }
    await other.page.click(other.page.button('Update from template'))
    await has('It has every part of the template.')
    await other.page.press('Enter')
    expect(other.calls.started).toHaveLength(1)
  })
  it('an update sets the project’s name in the buttons of VS Code, also when nothing else is to be done', async () => {
    const { page, calls } = await show()
    calls.says['storage.project_update dry'] = { report: { added: [], by_hand: [], buttons: ['toft: lint', 'toft: test'] } }
    calls.says['storage.project_update'] = { report: { added: [], by_hand: [], buttons: ['toft: lint', 'toft: test'] } }
    await page.click(page.button('Update from template'))
    await has('its name in toft: lint, toft: test')
    await later(500)
    await page.press('Enter')
    expect(calls.of('storage.project_update')?.params).toEqual({ scope: 'scn-extract' })
    await later(1200)
    expect(page.text).toContain('0 parts added, and its name set in 2 buttons of VS Code.')
  })
  it('a dry run that failed says why, and there is nothing to press but Close', async () => {
    const { page, calls } = await show()
    calls.says['storage.project_reset dry'] = { errors: [{ code: 'SCOPE_BUSY', message: 'the project is in use', hint: 'Wait for it.', field: null }] }
    await page.press('Alt+W')
    await has('SCOPE_BUSY')
    expect(page.all('dialog button').map(textOf)).toEqual(['Close'])
  })
  it('Reset waits while anything runs in the project', async () => {
    const { page } = await show()
    await page.press('Alt+S')
    expect(page.button('Reset…').getAttribute('aria-disabled')).toBe('true')
    expect(page.button('Reset…').textContent).toContain('Test runs in it')
  })
})

describe('the secrets it asks for', () => {
  it('are names and profiles, and are approved as they were shown, after a question', async () => {
    const { page, calls } = await show()
    expect(textOf(card(page, 'Secrets it asks for'))).toMatch(/DWH from erp approved SFTP from partner not approved/)
    await page.press('Alt+K')
    expect(calls.started).toEqual([])
    const asked = page.the('[role=alertdialog]', 'Approve secrets for scn-extract?')
    expect(textOf(asked)).toMatch(/DWH from the profile erp SFTP from the profile partner/)
    // what changes meanwhile changes nothing in the question
    page.answers[pathOf(ONE.scope)] = { ...ONE, secrets: [{ name: 'DWH', profile: 'other', approved: false }] }
    await later(11_000)
    expect(textOf(page.the('[role=alertdialog]', 'Approve secrets'))).toContain('the profile erp')
    await page.press('Enter')
    expect(calls.of('storage.approve_secrets')?.params).toEqual({ scope: 'scn-extract', confirm: true, seen: ['DWH=erp', 'SFTP=partner'] })
  })
  it('stay as they are when the question is closed; the focus goes back to its button', async () => {
    const { page, calls } = await show()
    await page.press('Alt+K')
    await later(600)
    await page.press('Escape')
    expect(calls.started).toEqual([])
    expect(focused()).toContain('Approve secrets…')
  })
  it('that are all approved need no button', async () => {
    const { page } = await show({ ...ONE, secrets: (ONE.secrets ?? []).map((secret) => ({ ...secret, approved: true })) })
    expect(page.button('Approve secrets…').getAttribute('aria-disabled')).toBe('true')
  })
})
