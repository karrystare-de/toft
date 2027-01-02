// The Tools screen (26): everything toft can do in one list, the presets to run, an operation's
// page, and what a form's params may be kept as.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Started } from '../src/screens/search/form'
import { ABOUT, grouped, groupOf } from '../src/screens/tools/groups'
import { matching, type Tool } from '../src/screens/tools/tools'
import { formOf, REAL } from './answers'
import { type Answers, type Asked, close, focused, later, level, open, refused, row, settled, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const TOOLS = REAL.tools.list.operations as Tool[]
const SECRET = 'hunter2-is-secret'
const BEGUN = { problems: [], asks: [], started: 'S1' }
type Page = Awaited<ReturnType<typeof open>>
const ALL: Answers = { [`${LEVEL}/tools`]: REAL.tools.list, [`${LEVEL}/presets`]: REAL.tools.presets }
const list = (more: Answers = {}, address = '/l/acme/tools') => open(address, { ...ALL, ...more })
const tool = (name: string, more: Partial<Tool> = {}): Tool =>
  ({ name, help: 'Does it.', tier: 'S0', does: 'reads', changes_with: [], in: 'main', kit: null, no_form: null, ...more })
const only = (...tools: Tool[]): Answers => ({ [`${LEVEL}/tools`]: { operations: tools } })
const notice = (page: Page) => page.all('.notice')[0]?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
const shown = (page: Page) => page.all('table.tools tbody tr').map((tr) => tr.querySelector('a')?.textContent)
const find = async (page: Page, text: string) => {
  const box = page.the('input[type=search]', 'Find an operation') as HTMLInputElement
  box.focus()
  box.value = text
  box.dispatchEvent(new Event('input', { bubbles: true }))
  await settled()
}

describe('the list', () => {
  it('has a line for each module, the kits first and those without a form last', async () => {
    const page = await list()
    const names = page.all('.tool-groups > section').map((group) => group.getAttribute('aria-label'))
    expect([names[0], names.at(-1)]).toEqual(['Kits', 'Standalone kits'])
    expect(names).toEqual(grouped(TOOLS).map(({ label }) => label))
    const kits = TOOLS.filter(({ kit }) => kit).length
    expect(page.text).toContain(`${TOOLS.length - kits} operations and ${kits} kits. Each run is recorded in acme.`)
    for (const { name } of TOOLS) expect(page.all(`.tool-groups a[href="/l/acme/commands/${name}"]`), name).toHaveLength(1)
    expect(page.text).not.toMatch(/null|undefined/)
  })
  it('says of each module what it is about', () => {
    // a module of the real server that has no words here: give it some in groups.ts
    expect(TOOLS.map(groupOf).filter((id) => !ABOUT[id])).toEqual([])
  })
  it('puts a module it has no words for before the kits without a form', () => {
    const alone = tool('toolkit.x', { kit: { title: '', tags: [] }, no_form: { why: '', where: 'alone', how: '' } })
    expect(grouped([alone, tool('newer.show'), tool('storage.list')]).map(({ id }) => id)).toEqual(['storage', 'newer', 'alone'])
  })
  it('marks what changes things, and what asks twice', async () => {
    const page = await list()
    const mark = (name: string) => page.all(`.tool-groups a[href$="/${name}"]`)[0]?.parentElement?.querySelector('.safety')?.textContent ?? null
    expect(mark('storage.list')).toBeNull()
    expect(mark('storage.create')).toBe('changes things')
    expect(mark('runtimes.remove')).toBe('asks twice')
    expect(mark('notebook.stop')).toBe('asks first') // S0, and what the kernels hold is gone
    expect(mark('toolkit.kafka')).toBeNull() // toft can't run it
    // for the eye: what asks twice says so in words, and what changes things has a pen
    const seen = (name: string) => [...page.all(`.tool-groups a[href$="/${name}"]`)[0]?.parentElement?.querySelector('.safety')?.childNodes ?? []].filter((one) => !(one instanceof HTMLElement && one.classList.contains('hidden'))).map((one) => (one instanceof Element ? one.tagName : one.textContent)).join()
    expect([seen('runtimes.remove'), seen('storage.create')]).toEqual(['asks twice', 'svg'])
    const line = (name: string) => page.all(`.tool-groups a[href$="/${name}"]`)[0]?.parentElement?.textContent.trim()
    expect([line('runtimes.remove'), line('storage.create'), line('storage.list')]).toEqual(['remove asks twice', 'create changes things', 'list']) // as it is read out, and copied
  })
  it('says of one that changes something when it is asked to what asks it, and counts it with those that change', async () => {
    const page = await list(only(tool('work.doctor', { does: 'changes', changes_with: ['--repair'] }), tool('db.list', { does: 'keeps' }), tool('storage.list')))
    const marks = page.all('.tool-groups li').map((li) => li.querySelector('.safety')?.textContent ?? '')
    expect(marks.sort()).toEqual(['', '', 'reads; --repair changes'])
    await page.click(page.the('[aria-label=Safety] label', 'Keep your data').querySelector('input') as HTMLElement)
    expect(page.all('.tool-groups li a').map((a) => a.textContent)).toEqual(['list', 'list'])
    await page.click(page.the('.tool-groups section[aria-label=db] a.strong', ''))
    expect(page.the('table.tools tbody tr', 'db.list').textContent).toContain('S0 · keeps your data')
  })
  it('asks for nothing but what it shows, so that no run is recorded', async () => {
    const page = await list({ [`${LEVEL}/runs`]: { runs: [row('A', { operation: 'storage.list' })], more: false } })
    await page.click(page.the('.lately a', 'storage.list'))
    expect(page.asked.filter(({ method }) => method !== 'GET')).toEqual([])
    const asked = page.of('/tools').length
    await later(6000)
    expect(page.of('/tools')).toHaveLength(asked) // what toft can do does not change while it runs
  })
  it('names a few of the kits without a form, and leads to the rest', async () => {
    const many = Array.from({ length: 40 }, (_, at) => tool(`toolkit.k${at}`, { kit: { title: '', tags: [] }, no_form: { why: '', where: 'alone', how: 'uv run' } }))
    const page = await list(only(...many))
    expect(page.all('.tool-groups li')).toHaveLength(37)
    await page.click(page.link('and 4 more'))
    expect(shown(page)).toHaveLength(40)
    expect(page.the('table.tools tbody tr', 'toolkit.k39').textContent).toContain('no form yet')
  })
  it('narrows to what only reads, or changes things, and a kit without a form does neither', async () => {
    const page = await list()
    const choice = (name: string) => page.the('[aria-label=Safety] label', name)
    const without = TOOLS.filter((one) => groupOf(one) === 'alone').length
    const count = (name: string) => Number(/\d+$/.exec(choice(name).textContent?.trim() ?? '')?.[0])
    expect(count('Keep your data') + count('Change things')).toBe(TOOLS.length - without)
    await page.click(choice('Change things').querySelector('input') as HTMLElement)
    expect(location.search).toBe('?does=changes')
    expect(page.all('.tool-groups a[href$="/storage.list"], .tool-groups a[href$="/toolkit.kafka"]')).toEqual([])
    expect(page.all('.tool-groups a[href$="/storage.trash"]')).toHaveLength(1)
  })
  it('says that an archived level can only be read', async () => {
    const page = await list({ '/api/start': { ...REAL.start, levels: [level('acme', 2, 'blue', { status: 'archived', current: true })] } })
    expect(page.text).toContain('acme is archived')
    expect(page.button('Use here').getAttribute('aria-disabled')).toBe('true')
  })
  it('shows why it has no answer', async () => {
    const page = await list({ [`${LEVEL}/tools`]: refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait.') })
    expect(page.the('[role=alert]', '').textContent).toContain('Wait.')
    expect(page.text).not.toContain('Asking for the operations')
  })
})

describe('finding one', () => {
  it('looks in the names, a kit’s subjects, what a module is about, and the help, the best first', () => {
    const kit = (name: string, tags: string[], more = {}) => tool(`toolkit.${name}`, { kit: { title: name, tags }, ...more })
    const tools = [
      tool('artifacts.csv_later', { help: 'Not this.' }), tool('docs.export', { help: 'Write a csv.' }), tool('files.show'),
      kit('avro', ['csv'], { no_form: { why: '', where: 'alone', how: '' } }), kit('csvdoctor', ['files']), kit('flatten', ['csv']), tool('storage.list'),
    ]
    expect(matching(tools, ['csv']).map(({ name }) => name)).toEqual([
      'artifacts.csv_later', 'toolkit.csvdoctor', 'toolkit.flatten', 'files.show', 'docs.export', 'toolkit.avro',
    ])
    expect(matching(tools, ['csv', 'doc']).map(({ name }) => name)).toEqual(['toolkit.csvdoctor', 'docs.export'])
    expect(matching(tools, ['sv'])).toHaveLength(2) // a part of a name; a word of a text from its start
  })
  it('starts at the search field with Alt+Q, and Enter opens the first', async () => {
    const page = await list()
    await page.press('Alt+Q')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Find an operation or a kit')
    await page.press('Enter')
    expect(location.pathname).toBe('/l/acme/tools') // nothing was typed
    await find(page, 'csv')
    expect(shown(page)[0]).toBe('toolkit.csvdoctor')
    expect(page.the('main .row [role=status]', '').textContent).toContain('for “csv”. Enter opens the first.')
    document.activeElement?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await settled()
    expect(location.pathname).toBe('/l/acme/commands/toolkit.csvdoctor')
    await page.press('Alt+ArrowLeft')
    expect((page.the('input[type=search]', 'Find') as HTMLInputElement).value).toBe('csv') // however soon Enter came
  })
  it('keeps what is typed out of the address, and gives it back to who comes back', async () => {
    const page = await list()
    await find(page, 'csv')
    await later(1000)
    expect(location.search).toBe('')
    await page.click(page.link('toolkit.csvdoctor'))
    await page.press('Alt+ArrowLeft')
    expect((page.the('input[type=search]', 'Find') as HTMLInputElement).value).toBe('csv')
    expect(shown(page)[0]).toBe('toolkit.csvdoctor')
  })
  it('gives who comes back the focus on the operation that was opened', async () => {
    const page = await list({ [`${LEVEL}/runs`]: { runs: [row('A', { operation: 'storage.show' })], more: false } })
    await find(page, 'list')
    await later(1000)
    // the same page at another address: what does not depend on it is there for who comes back too
    await page.click(page.the('[aria-label=Safety] label', 'Keep your data').querySelector('input') as HTMLElement)
    const link = page.link('storage.list')
    link.focus()
    page.answers[`${LEVEL}/tools`] = () => new Promise<object>(() => undefined) // no answer comes in time
    await page.click(link)
    expect(location.pathname).toBe('/l/acme/commands/storage.list')
    await page.press('Alt+ArrowLeft')
    expect(location.search).toBe('?does=reads')
    expect((page.the('input[type=search]', 'Find') as HTMLInputElement).value).toBe('list')
    expect(document.activeElement?.getAttribute('href')).toBe('/l/acme/commands/storage.list')
    await page.press('Alt+X')
    expect(page.all('.lately a, .preset-cards article').length).toBeGreaterThan(1)
  })
  it('is not remembered by the browser', async () => {
    expect((await list()).the('input[type=search]', 'Find').getAttribute('autocomplete')).toBe('one-time-code')
  })
  it('opens a module, says where else it shows, and goes back to all with the focus on the search', async () => {
    const page = await list()
    await page.click(page.the('.tool-groups a', 'storage '))
    expect(location.search).toBe('?of=storage')
    expect(shown(page)).toEqual(TOOLS.filter(({ name }) => name.startsWith('storage.')).map(({ name }) => name))
    expect(page.link('Open Storage, Doctor and backups').getAttribute('href')).toBe('/l/acme/storage')
    expect(page.the('tbody tr', 'storage.trash').textContent).toContain('S1 · asks first')
    await page.press('Alt+X')
    expect(location.search).toBe('')
    expect(page.all('.tool-groups')).toHaveLength(1)
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Find an operation or a kit')
  })
  it('says as long as a filter that was kept stands that it was left so, also in a module that is opened from there', async () => {
    const page = await list({ [`${LEVEL}/screens/tools`]: { kept: { does: 'changes' }, names: {}, gone: [] } })
    const says = () => page.all('.as-left').map((line) => line.textContent?.replace(/\s+/g, ' ').trim())
    const its = [expect.stringContaining('Opened as you left it: Safety Change things')]
    expect(says()).toEqual(its)
    await page.click(page.the('.tool-groups a', 'storage '))
    expect(location.search).toBe('?of=storage&does=changes')
    expect(says()).toEqual(its)
    await page.press('Alt+ArrowLeft')
    expect([location.search, says()]).toEqual(['?does=changes', its])
    await page.click(page.the('.tool-groups a', 'storage '))
    await later(1000)
    expect(page.of('/screens/tools', 'POST')).toEqual([]) // it is no pick
    await page.press('Alt+X') // the line's, while it stands, and then the button's of the page
    expect([says(), location.search]).toEqual([[], '?of=storage'])
    await page.press('Alt+X')
    expect(location.search).toBe('')
  })
  it('leads from the backups to their own page', async () => {
    const page = await list({}, '/l/acme/tools?of=backup')
    await page.click(page.link('Open Storage, Doctor and backups'))
    expect(location.pathname).toBe('/l/acme/storage/backups')
    expect(page.text).toContain('No backups of acme yet')
  })
  it('narrows the kits by subject', async () => {
    const page = await list({}, '/l/acme/tools?of=alone')
    const [subject] = TOOLS.find(({ name }) => name === 'toolkit.kafka')?.kit?.tags.filter((tag) => tag !== 'utility') ?? []
    await page.click(page.the('[aria-label=Subject] label', String(subject)).querySelector('input') as HTMLElement)
    expect(location.search).toBe(`?of=alone&about=${subject}`)
    expect(shown(page)).toContain('toolkit.kafka')
    expect(shown(page).length).toBeLessThan(TOOLS.filter((one) => groupOf(one) === 'alone').length)
  })
  it('shows many a page at a time', async () => {
    const page = await list(only(...Array.from({ length: 130 }, (_, at) => tool(`storage.op${at}`))), '/l/acme/tools?of=storage')
    expect(shown(page)).toHaveLength(60)
    await page.press('Alt+M')
    expect(shown(page)).toHaveLength(120)
    page.button('Show 10 more').focus()
    await page.press('Alt+M')
    expect(shown(page)).toHaveLength(130)
    expect(document.activeElement?.textContent).toBe('storage.op120') // the first of those that came
    await find(page, 'op')
    expect(shown(page)).toHaveLength(60) // another question starts anew
  })
  it('says so of a module there is none of, whatever its name', async () => {
    const page = await list({}, '/l/acme/tools?of=constructor&does=constructor')
    expect(page.text).toContain('Nothing here with these filters')
  })
  it('says that nothing matches', async () => {
    const page = await list()
    await find(page, 'zzz')
    expect(page.text).toContain('Nothing toft has does “zzz”')
    expect(page.all('table.tools')).toEqual([])
  })
})

describe('the presets to run', () => {
  const card = (page: Page, name: string) => page.the('.preset-cards article', name)
  it('say what each is for, what it asks for and how it went, the last one that ran first', async () => {
    const [folders, why, theirs] = REAL.tools.presets.presets
    const presets = [folders, { ...why, id: 'x', name: 'x-newer', last_run_at: '2026-12-23T08:00:00.000+00:00', last_run: 'X', last_status: 'failed' }, why, theirs]
    const page = await list({ [`${LEVEL}/presets`]: { presets } })
    expect(page.all('.preset-cards article a.strong').map((a) => a.textContent)).toEqual(['x-newer', 'folders', 'personal:folders', 'say-why'])
    const own = card(page, 'Where files land.')
    expect(own.textContent).toContain('storage.list · needs nothing more')
    expect(own.querySelector('.dot.ran-success')).not.toBeNull()
    expect(card(page, 'say-why').textContent).toContain('you give text')
    expect(card(page, 'say-why').textContent).toContain('never run here')
    expect(page.the('.preset-cards a.button', 'say-why').getAttribute('href')).toBe('/l/acme/presets/say-why')
  })
  it('that can’t run now say so, and what they ask for reads well', async () => {
    const [one] = REAL.tools.presets.presets
    const presets = [{ ...one, id: 'a', name: 'gone', asks_for: null }, { ...one, id: 'b', name: 'three', asks_for: ['x', 'y', 'z'] }, { ...one, id: 'c', name: 'half', operation: null, asks_for: null }]
    const page = await list({ [`${LEVEL}/presets`]: { presets } })
    expect(card(page, 'gone').textContent).toContain('can’t run now')
    expect(card(page, 'three').textContent).toContain('you give x, y and z')
    expect(card(page, 'half').textContent).toContain('not saved whole')
  })
  it('with a value that is taken no longer say which', async () => {
    const [one] = REAL.tools.presets.presets
    const page = await list({ [`${LEVEL}/presets`]: { presets: [{ ...one, asks_for: ['text'], wrong: { kind: 'attic', tags: ['a', 'b'] } }] } })
    expect(card(page, 'folders').textContent).toContain('you give text · kind: attic is taken no longer · tags: a, b is taken no longer')
    expect(card(page, 'folders').textContent).toContain('Fill in…')
    page.answers[`${LEVEL}/presets`] = { presets: [{ ...one, wrong: { kind: 'attic' } }] }
    await later(6000)
    expect(card(page, 'folders').textContent).not.toContain('needs nothing more')
    expect(card(page, 'folders').textContent).toContain('Fill in…')
  })
  it('of personal are copied from their card, which gives the focus back', async () => {
    const page = await list({ [`POST ${LEVEL}/use/look`]: { ...REAL.use.look, name: 'folders' }, [`POST ${LEVEL}/use`]: { ...REAL.use.copy, name: 'mine' } })
    page.button('Use here').focus()
    await page.click(page.button('Use here'))
    expect(page.all<HTMLInputElement>('dialog input').map(({ value }) => value)).toEqual(['folders'])
    await page.fill('Its name here', 'mine')
    const asked = page.of('/presets').length
    await page.press('Enter')
    expect(page.of('/use', 'POST').map(({ body }) => body)).toEqual([{ of: expect.stringMatching(/^personal:/), to: 'mine' }])
    expect(location.pathname).toBe('/l/acme/tools') // more may be taken from here
    expect(page.of('/presets').length).toBeGreaterThan(asked)
    expect(focused()).toContain('Use here')
    const undo = `/changes/${REAL.use.copy.runs_made?.[0]?.run_id}/undo`
    page.answers[`POST ${LEVEL}${undo}`] = {}
    const once = page.of('/presets').length
    await page.press('Alt+Z')
    expect(page.of(undo, 'POST')).toHaveLength(1)
    expect(page.of('/presets').length).toBeGreaterThan(once) // the copy is gone from the list
    expect(location.pathname).toBe('/l/acme/tools') // the reader was not on its page
  })
  it('say how to make the first', async () => {
    const page = await list({ [`${LEVEL}/presets`]: { presets: [] } })
    expect(page.text).toContain('No presets yet. Fill in a form below')
  })
  it('are a few, and the rest a press away', async () => {
    const presets = Array.from({ length: 12 }, (_, at) => ({ ...REAL.tools.presets.presets[0], id: `p${at}`, name: `p${at}` }))
    const page = await list({ [`${LEVEL}/presets`]: { presets } })
    expect(page.all('.preset-cards article')).toHaveLength(8)
    expect(page.link('All 12 presets').getAttribute('href')).toBe('/l/acme/presets')
  })
})

it('what ran lately is there once each, and nothing that no form here has', async () => {
  const runs = ['storage.list', 'tenant.archive', 'storage.list', 'storage.trash'].map((operation, at) => row(`R${at}`, { operation, status: at ? 'failed' : 'success' }))
  const page = await list({ [`${LEVEL}/runs`]: { runs, more: false } })
  expect(page.all('.lately a').map((a) => a.querySelector('.mono')?.textContent)).toEqual(['storage.list', 'storage.trash'])
  expect(page.the('.lately a', 'storage.list').textContent).toContain('succeeded')
  page.the('.lately a', 'storage.trash').focus()
  page.answers[`${LEVEL}/runs`] = { runs: runs.slice(0, 1), more: false }
  await later(6000)
  expect(document.activeElement?.textContent).toContain('storage.list')
})

it('in Global says how many presets each level keeps, never which', async () => {
  const page = await open('/global/tools', { [`${LEVEL}/artifacts/counts`]: { counts: [{ filter: 'total', value: null, artifacts: 3 }] } })
  expect(page.the('main a', 'acme').textContent).toContain('3 presets')
  expect(page.the('main a', 'borealis').textContent).toContain('no presets')
  expect(page.of(`${LEVEL}/artifacts/counts`).map(({ query }) => query)).toEqual([{ type: 'preset', status: 'active', level: 'tenant' }])
  expect(page.of('/personal/artifacts/counts').map(({ query }) => query.level)).toEqual(['personal'])
})

const at = (operation: string) => `${LEVEL}/commands/${operation}`
const show = (operation: 'storage.create' | 'storage.trash' | 'vault.export', more: Answers = {}) => open(`/l/acme/commands/${operation}`, {
  ...ALL, [at(operation)]: formOf(operation), [`POST ${at(operation)}/start`]: BEGUN, [`${LEVEL}/started/S1`]: REAL.ended.table, ...more,
})
const input = (page: Page, name: string) => page.the('.param', name).querySelector('input') as HTMLInputElement
const sent = (page: Page) => page.of('/start', 'POST').map(({ body }) => body as { params: object; confirmed?: string[] })

describe('a restore from its form', () => {
  const [ONE, TWO] = ['It takes the place of the level.', 'toft asks twice before this one.']
  const RESTORE = 'backup.restore'
  const restoring = (now: () => Partial<Started>, held: () => boolean): Answers => ({
    ...ALL, [at(RESTORE)]: formOf(RESTORE),
    [`POST ${at(RESTORE)}/start`]: ({ body }) => {
      const { params, confirmed } = body as { params: { dry_run?: true }; confirmed?: string[] }
      if (params.dry_run) return { ...BEGUN, started: 'R1' }
      return confirmed?.length === 2 ? { ...BEGUN, started: 'R1' } : { problems: [], asks: confirmed ? [ONE, TWO] : [ONE], started: null }
    },
    [`${LEVEL}/started/R1`]: () => ({ operation: RESTORE, ended: false, run_id: null, warnings: [], ...now() }),
    [`${LEVEL}/tools`]: () => (held() ? refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Wait.') : REAL.tools.list),
    [`${LEVEL}/presets`]: () => (held() ? refused(503, 'LEVEL_BUSY', 'backup.restore has this level to itself', 'Wait.') : REAL.tools.presets),
  })
  const PASSPHRASE = 'correct horse'
  const note = (page: Page) => page.all('.note').map(({ textContent }) => textContent).join()
  it('asks twice, says on each page of the level what they wait for, and leaves the passphrase nowhere', async () => {
    let [now, held]: [Partial<Started>, boolean] = [{}, false]
    const page = await open(`/l/acme/commands/${RESTORE}`, restoring(() => now, () => held))
    await page.fill('name', 'acme-1')
    await page.fill('passphrase', PASSPHRASE)
    await page.press('Ctrl+Enter')
    expect(page.the('.confirm', '').textContent).toContain(ONE)
    await later(700)
    await page.press('Enter')
    await page.press('Enter') // the second of two is no yes to what was not read
    expect(note(page)).toBe('')
    expect(page.the('.confirm', '').textContent).toContain(TWO)
    await later(700)
    held = true
    await page.press('Alt+Y')
    expect(note(page)).toMatch(/Restoring acme….*The pages of acme wait/)
    now = { progress: { done: 1024, total: 4096 } }
    await later(4000)
    expect(note(page)).toContain('Restoring acme: 1.0 KiB of 4.0 KiB (25%)')
    expect(page.the('[aria-label=Result]', '').textContent).toContain('1.0 KiB of 4.0 KiB (25%)')
    await page.click(page.the('.crumbs a', 'Tools'))
    await later(6000)
    expect(page.all('[role=alert]')).toEqual([]) // it waits for the reader's own restore: no error
    expect(note(page)).toContain('Restoring acme')
    held = false
    let answer: () => void = () => undefined
    page.answers[`${LEVEL}/tools`] = () => new Promise((ok) => { answer = () => ok(REAL.tools.list) }) // the level opens again
    now = { ended: true, status: 'success', errors: [], report: { name: 'acme-1' }, run_id: 'R' }
    for (let tries = 0; tries < 60 && note(page); tries += 1) await later(100)
    expect(note(page)).toBe('')
    expect(page.all('[role=alert]')).toEqual([]) // nor is what was not answered meanwhile one now
    answer()
    await later(100)
    expect(shown(page).length + page.all('.tool-groups li').length).toBeGreaterThan(5) // and shows what there is now
    expect(sent(page).at(-1)).toMatchObject({ params: { name: 'acme-1', passphrase: PASSPHRASE }, confirmed: [ONE, TWO] })
    expect(page.shown + new XMLSerializer().serializeToString(document.body) + JSON.stringify([{ ...localStorage }, { ...sessionStorage }, history.state]) + location.href).not.toContain(PASSPHRASE)
  })
  it('says one thing on its own page: the note and the result ask apart, and show the same', async () => {
    let [asked, over] = [0, false]
    const now = () => (over
      ? { ended: true, status: 'failed', errors: [{ code: 'EXPORT_NOT_DECRYPTED', message: 'no', hint: null, field: null }], run_id: 'R' }
      : { progress: { done: (asked += 1) * 1024, total: 1024 * 1000 } })
    const page = await open(`/l/acme/commands/${RESTORE}`, restoring(now, () => false))
    await page.fill('name', 'acme-1')
    await page.fill('passphrase', PASSPHRASE)
    await page.press('Ctrl+Enter')
    await later(700)
    await page.press('Enter')
    await later(700)
    await page.press('Alt+Y')
    const result = () => page.the('[aria-label=Result]', '').textContent ?? ''
    const far = (text: string) => /[\d.]+ \w+ of [\d.]+ \w+/.exec(text)?.[0]
    for (let step = 0; step < 200; step += 1) { // until the note's own watch asks but every 5 seconds
      await later(100)
      expect(far(result())).toBe(far(note(page)))
    }
    expect(asked).toBeGreaterThan(5)
    over = true
    for (let step = 0; step < 21 && !result().includes('EXPORT_NOT_DECRYPTED'); step += 1) await later(100)
    expect(result()).toContain('EXPORT_NOT_DECRYPTED') // soon
    expect(note(page)).toBe('')
    await later(6000)
    expect(note(page)).toBe('')
  })
  it('is no restore when it is a dry run', async () => {
    const page = await open(`/l/acme/commands/${RESTORE}`, restoring(() => ({}), () => false))
    await page.fill('name', 'acme-1')
    await page.press('Alt+W')
    await later(1000)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('running')
    expect(note(page)).toBe('')
  })
})

describe('an operation’s page', () => {
  it('has the form, the result under it with the way to its run, and its place in the list', async () => {
    const page = await show('storage.create')
    expect(page.the('.crumbs a', 'storage').getAttribute('href')).toBe('/l/acme/tools?of=storage')
    expect(page.the('nav a[aria-current=page]', '').textContent).toContain('Tools')
    expect(page.all('.pill').map((pill) => pill.textContent)).toEqual(expect.arrayContaining(['operation', 'S1 · changes things', 'runs in main']))
    expect(page.all('[aria-label=Result]')).toEqual([])
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    const result = page.the('[aria-label=Result]', 'succeeded')
    expect(page.the('.run-form', '').compareDocumentPosition(result) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(page.link('Open its run').getAttribute('href')).toBe(`/l/acme/runs/${REAL.ended.table.run_id}`)
  })
  it('that may turn out to be a job says so, here and in the list', async () => {
    const either = only(tool('storage.create', { in: 'either' }))
    const page = await show('storage.create', { ...either, [at('storage.create')]: { ...formOf('storage.create'), in: 'either' } })
    expect(page.all('.pill').map((pill) => pill.textContent)).toContain('runs in main, or as a job in a runtime')
    close()
    const listed = await list(either, '/l/acme/tools?of=storage')
    expect(listed.all('table.tools tbody td').map((cell) => cell.textContent)).toContain('main or a runtime')
  })
  it('shows a result soon after it is there, also when the level answered late before', async () => {
    let answer: object = { operation: 'storage.create', ended: false, run_id: null, warnings: [] }
    let takes = 900 // the level's session was busy with another question
    const page = await show('storage.create', { [`${LEVEL}/started/S1`]: () => new Promise((ok) => { setTimeout(() => ok(answer), takes) }) })
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    await later(900)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('is running')
    answer = REAL.ended.table
    takes = 10
    await later(3100)
    expect(page.the('[aria-label=Result]', '').textContent).toContain('succeeded')
    expect(page.the('[aria-label=Result]', '').textContent).not.toContain('is running')
  })
  it('starts at its first field, and leaves a reader where they are already', async () => {
    const page = await list({ [at('storage.create')]: formOf('storage.create') })
    await page.click(page.all('.tool-groups a[href$="/storage.create"]')[0] as HTMLElement)
    expect(document.activeElement).toBe(input(page, 'SCOPE'))
    // one that comes late takes the focus from nobody
    let answer: (form: unknown) => void = () => undefined
    await page.click(page.the('.crumbs a', 'Tools'))
    page.answers[at('storage.create')] = () => new Promise((ok) => { answer = ok })
    await page.click(page.all('.tool-groups a[href$="/storage.create"]')[0] as HTMLElement)
    page.the('.crumbs a', 'storage').focus()
    answer(formOf('storage.create'))
    await settled()
    expect(input(page, 'SCOPE')).toBeTruthy()
    expect(document.activeElement?.textContent).toBe('storage')
  })
  it('has the focus where the browser puts it, when the browser loaded it', async () => {
    await show('storage.create')
    expect(document.activeElement).toBe(document.body)
  })
  it('has its own presets and its own last runs beside the form', async () => {
    const [folders] = REAL.tools.presets.presets
    const presets = [{ ...folders, operation: 'storage.create' }, { ...folders, id: 'x', name: 'other', operation: 'storage.create_all' }]
    const runs = [row('A', { operation: 'storage.create', about: 'raw' }), ...Array.from({ length: 6 }, (_, at) => row(`C${at}`, { operation: 'storage.create' }))]
    const page = await show('storage.create', { [`${LEVEL}/presets`]: { presets }, [`${LEVEL}/runs`]: { runs, more: false } })
    expect(page.the('[aria-label="Presets of it"]', '').querySelectorAll('a.button')).toHaveLength(1)
    const last = page.the('[aria-label="Its last runs"]', '')
    expect([...last.querySelectorAll('li a')].map((a) => a.getAttribute('href'))).toEqual(['A', 'C0', 'C1', 'C2', 'C3'].map((id) => `/l/acme/runs/${id}`))
    expect(last.textContent).toContain('raw')
    expect(page.of('/acme/runs').at(-1)?.query).toEqual({ operation: 'storage.create', exact: 'true', all: 'true' })
    await page.click(page.link('All its runs'))
    expect(page.of('/acme/runs').at(-1)?.query).toEqual({ find: 'storage.create', all: 'true' })
  })
  it('asks for its last runs as it opens and is shown again, and not while it is only open', async () => {
    const page = await show('storage.create', { [`${LEVEL}/runs`]: { runs: [row('A', { operation: 'storage.create' })], more: false } })
    await later(60_000)
    expect(page.of('/acme/runs')).toHaveLength(1)
    document.dispatchEvent(new Event('visibilitychange'))
    await settled()
    expect(page.of('/acme/runs')).toHaveLength(2)
  })
  it('asks for them again once a run of the page is known, and once it ended', async () => {
    const [began, ended] = [{ ...REAL.ended.table, ended: false, status: undefined }, REAL.ended.table]
    const page = await show('storage.create', { [`${LEVEL}/started/S1`]: { ...began, run_id: null } })
    const times = () => page.of('/acme/runs').length
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    expect(times()).toBe(1) // history has no run of it yet
    page.answers[`${LEVEL}/started/S1`] = began
    await later(2100)
    expect(times()).toBe(2)
    await later(3000)
    expect(times()).toBe(2)
    page.answers[`${LEVEL}/started/S1`] = ended
    await later(2100)
    expect(times()).toBe(3)
    await later(60_000)
    expect(times()).toBe(3)
  })
  it('asks for them now and again while one runs, for its end', async () => {
    const runs = (status: string) => ({ runs: [row('A', { operation: 'storage.create', status })], more: false })
    const page = await show('storage.create', { [`${LEVEL}/runs`]: runs('running') })
    page.answers[`${LEVEL}/runs`] = runs('failed')
    await later(6000)
    expect(page.the('[aria-label="Its last runs"]', '').textContent).toContain('failed')
    await later(60_000)
    expect(page.of('/acme/runs')).toHaveLength(2)
  })
  it('says that it has no preset and has not run', async () => {
    const page = await show('storage.create', { [`${LEVEL}/presets`]: { presets: [] } })
    expect(page.text).toContain('None yet. Fill in the form and save it as one.')
    expect(page.text).toContain('It has not run in acme yet.')
  })
  it('of a kit without a form shows how to run it alone, and kits like it that have one', async () => {
    const kit = TOOLS.find(({ name }) => name === 'toolkit.avrodecode') as Tool
    const like = tool('toolkit.like', { kit: { title: '', tags: ['utility', ...kit.kit?.tags ?? []] } })
    const unlike = tool('toolkit.unlike', { kit: { title: '', tags: ['utility'] } })
    const copied: string[] = []
    vi.stubGlobal('navigator', { clipboard: { writeText: async (text: string) => void copied.push(text) } })
    const page = await open('/l/acme/commands/toolkit.avrodecode', {
      ...only(kit, like, unlike), [at('toolkit.avrodecode')]: refused(409, 'KIT_NOT_READY', 'it has no interface', 'Run it standalone.'),
    })
    const card = page.the('section.card', 'This kit has no form yet')
    expect(card.textContent).toContain('KIT_NOT_READY')
    expect(card.textContent).toContain(kit.no_form?.how)
    expect([...card.querySelectorAll('a')].map((a) => a.textContent)).toEqual(['toolkit.like'])
    expect(page.all('.run-form, [role=alert]')).toEqual([])
    expect(page.text).toContain('runs with uv')
    await page.press('Alt+G')
    expect(copied).toEqual([kit.no_form?.how])
  })
  it.each([
    ['dataset.write', 'This one starts in Python', 's.dataset.write(...)'],
    ['docs.edit', 'This one starts in a terminal', 'toft --tenant acme docs edit'],
    ['runs.rerun', 'This one starts from a run or a preset', 'press Re-run'],
  ])('of %s says where it starts instead', async (name, title, how) => {
    const page = await open(`/l/acme/commands/${name}`, { ...ALL, [at(name)]: refused(403, 'OPERATION_NOT_OFFERED', 'no', 'Elsewhere.') })
    expect(page.the('section.card', title).textContent).toContain(how)
    expect(page.all('.run-form, [role=alert]')).toEqual([])
  })
  it('of a saved query’s rows says where the console shows them', async () => {
    const no_form = { why: 'its answer is rows for code', where: 'python', how: 's.query.fetch_all(...)' }
    for (const [name, links] of [['query.fetch_all', ['/l/acme/queries']], ['db.fetch_all', []]] as const) {
      const page = await open(`/l/acme/commands/${name}`, { ...only(tool(name, { no_form })), [at(name)]: refused(403, 'OPERATION_NOT_OFFERED', 'no', 'Elsewhere.') })
      expect([...page.the('section.card', 'This one starts in Python').querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual(links)
      close()
    }
  })
  it('that toft has not says so, with the way back', async () => {
    const page = await open('/l/acme/commands/storage.lisst', { ...ALL, [at('storage.lisst')]: refused(404, 'UNKNOWN_OPERATION', 'no such operation', 'Did you mean storage.list?') })
    expect(page.the('[role=alert]', '').textContent).toContain('Did you mean storage.list?')
    expect(page.link('Find another operation').getAttribute('href')).toBe('/l/acme/tools')
  })
  it('has its form also when the list can’t be had', async () => {
    const page = await show('storage.create', { [`${LEVEL}/tools`]: refused(503, 'LEVEL_BUSY', 'busy', 'Wait.') })
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    expect(sent(page)).toHaveLength(1)
  })
})

it('one of tier S2 asks twice, and two Enters answer one question only', async () => {
  const asks = [['It goes.'], ['It goes.', 'toft asks twice before this one.']]
  const page = await show('storage.trash', {
    [`POST ${at('storage.trash')}/start`]: ({ body }: Asked) => {
      const said = (body as { confirmed?: string[] }).confirmed?.length ?? 0
      return said === 2 ? BEGUN : { ...BEGUN, asks: asks[said], started: null }
    },
  })
  await page.fill('scope', 'sales')
  await page.press('Ctrl+Enter')
  await later(600)
  await page.press('Enter')
  await later(600)
  await page.press('Enter')
  expect(sent(page).map(({ confirmed }) => confirmed)).toEqual([undefined, asks[0]])
  expect(page.the('[role=alertdialog]', '').textContent).toContain('toft asks twice')
  await page.press('Alt+Y')
  expect(sent(page).at(-1)?.confirmed).toEqual(asks[1])
  expect(page.all('[role=alertdialog]')).toEqual([])
})

describe('what is typed in a form', () => {
  const leaveAndComeBack = async (page: Page, name = 'storage.create') => {
    await page.click(page.the('.crumbs a', 'Tools'))
    await page.click(page.all(`.tool-groups a[href$="/${name}"]`)[0] as HTMLElement)
  }
  it('is there for who comes to it again by another way, and can be emptied', async () => {
    const page = await list({ [at('storage.create')]: formOf('storage.create') }, '/l/acme/commands/storage.create')
    expect(page.text).not.toContain('as you left it')
    await page.fill('scope', 'raw')
    await leaveAndComeBack(page)
    expect(input(page, 'SCOPE').value).toBe('raw')
    expect(page.text).toContain('Filled in as you left it.')
    await page.click(page.button('Empty the form'))
    expect(input(page, 'SCOPE').value).toBe('')
    expect(page.text).not.toContain('as you left it')
    expect(document.activeElement).toBe(input(page, 'SCOPE'))
    await leaveAndComeBack(page)
    expect(input(page, 'SCOPE').value).toBe('')
  })
  it('that is emptied takes back the question about it, and what was wrong with it', async () => {
    const page = await show('storage.create', { [`POST ${at('storage.create')}/start`]: { ...BEGUN, asks: ['It goes.'], started: null } })
    await page.fill('scope', 'raw')
    await leaveAndComeBack(page)
    await page.press('Ctrl+Enter')
    expect(page.all('[role=alertdialog]')).toHaveLength(1)
    await page.click(page.button('Empty the form'))
    expect(page.all('[role=alertdialog]')).toEqual([])
    await later(700)
    await page.press('Enter')
    expect(sent(page)).toHaveLength(1) // nothing was said yes to
    page.answers[`POST ${at('storage.create')}/start`] = REAL.begun.wrong
    await page.fill('scope', 'x y')
    await leaveAndComeBack(page)
    await page.press('Ctrl+Enter')
    expect(page.all('.param .problem').length).toBeGreaterThan(0)
    await page.click(page.button('Empty the form'))
    expect(page.all('.param .problem')).toEqual([])
  })
  it('of one level is not in the form of another', async () => {
    const page = await show('storage.create', { '/api/levels/borealis/commands/storage.create': formOf('storage.create'), '/api/levels/borealis/tools': REAL.tools.list })
    await page.fill('scope', 'raw')
    await page.press('Alt+3')
    await page.click(page.all('.tool-groups a[href="/l/borealis/commands/storage.create"]')[0] as HTMLElement)
    expect(input(page, 'SCOPE').value).toBe('')
  })
  it('is not in the form of another operation', async () => {
    const page = await list({
      [at('storage.create')]: formOf('storage.create'), [at('storage.trash')]: formOf('storage.trash'),
      [`${LEVEL}/tools`]: { operations: [tool('storage.create'), tool('storage.trash')] },
    }, '/l/acme/commands/storage.create')
    await page.fill('scope', 'raw')
    await leaveAndComeBack(page, 'storage.trash')
    expect(input(page, 'SCOPE').value).toBe('')
    expect(page.text).not.toContain('as you left it')
    await leaveAndComeBack(page)
    expect(input(page, 'SCOPE').value).toBe('raw')
  })
  it('is not in the form of a preset that was saved again since', async () => {
    const run = `${LEVEL}/presets/folders/run`
    const saved = (at: string, scope: string) => ({ ...formOf('storage.create'), values: { scope }, again: [], added: [], saved_at: at })
    const page = await list({ [`${LEVEL}/presets/folders`]: REAL.preset, [run]: saved('2026-12-01T00:00:00Z', 'raw') })
    const go = () => page.click(page.all('.preset-cards a[href="/l/acme/presets/folders"]')[0] as HTMLElement)
    const back = () => page.click(page.the('nav a', 'Tools'))
    await go()
    await page.fill('scope', 'typed')
    await back()
    await go()
    expect(input(page, 'SCOPE').value).toBe('typed')
    await back()
    page.answers[run] = saved('2026-12-02T00:00:00Z', 'landed')
    await go()
    expect(input(page, 'SCOPE').value).toBe('landed')
    expect(page.text).not.toContain('as you left it')
  })
  it('is not all there on the page of a preset that asks for something, which says so', async () => {
    const form = formOf('storage.create')
    const asked = { field: 'note', why: 'run history never records it', badge: 'not recorded', left: null, marked: false }
    const fields = [...form.fields, { ...form.fields.find(({ name }) => name === 'scope'), name: 'note', flag: 'NOTE' }]
    const page = await list({
      [`${LEVEL}/presets/folders`]: REAL.preset,
      [`${LEVEL}/presets/folders/run`]: { ...form, fields, values: { scope: 'raw' }, again: [asked], added: [], saved_at: '2026-12-01T00:00:00Z' },
    })
    const go = () => page.click(page.all('.preset-cards a[href="/l/acme/presets/folders"]')[0] as HTMLElement)
    const back = () => page.click(page.the('nav a', 'Tools'))
    await go()
    await page.fill('scope', 'typed')
    await back()
    await go()
    expect(page.text).toContain('Filled in as you left it.')
    await page.fill('note', 'this once')
    await back()
    await go()
    expect([input(page, 'SCOPE').value, input(page, 'NOTE').value]).toEqual(['typed', ''])
    expect(page.text).toContain('Filled in as you left it, but for what run history does not keep: type that again.')
  })
  it('under Options is seen by who comes back: it runs with the rest', async () => {
    const page = await list({ [at('storage.create')]: formOf('storage.create') }, '/l/acme/commands/storage.create')
    const options = () => page.button('Options')
    const kind = () => page.all('.param').find((one) => one.textContent?.includes('--kind'))?.querySelector('select')
    await page.fill('scope', 'raw')
    expect(options().getAttribute('aria-pressed') ?? options().getAttribute('aria-expanded')).toBe('false')
    await page.press('Alt+O')
    const pick = kind() as HTMLSelectElement
    pick.value = 'lake'
    pick.dispatchEvent(new Event('change', { bubbles: true }))
    await settled()
    await leaveAndComeBack(page)
    expect(kind()?.value).toBe('lake')
    await page.press('Alt+O') // closed by hand, it says what is in it
    expect(kind()).toBeUndefined()
    expect(page.the('.run-form .held', '').textContent).toContain('kind is lake')
    await page.press('Ctrl+Enter')
    expect(sent(page).at(-1)?.params).toEqual({ scope: 'raw', kind: 'lake' })
  })
  it('is kept no longer once it ran well, and is after a dry run or a failure', async () => {
    const answers = { [at('storage.create')]: { ...formOf('storage.create'), dry_run: true } }
    const page = await show('storage.create', { ...answers, [`${LEVEL}/started/S1`]: REAL.ended.refused })
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    await leaveAndComeBack(page)
    expect(input(page, 'SCOPE').value).toBe('raw')
    page.answers[`${LEVEL}/started/S1`] = REAL.ended.table
    await page.press('Alt+W')
    await leaveAndComeBack(page)
    expect(input(page, 'SCOPE').value).toBe('raw')
    await later(1000)
    await page.press('Ctrl+Enter')
    await leaveAndComeBack(page)
    expect(input(page, 'SCOPE').value).toBe('')
  })
  it('hidden is not kept, and the page says so', async () => {
    const page = await show('vault.export')
    await page.fill('path', '~/v')
    await page.fill('passphrase', SECRET)
    page.answers[`${LEVEL}/tools`] = { operations: [tool('vault.export')] }
    await leaveAndComeBack(page, 'vault.export')
    expect(input(page, '--path').value).toBe('~/v')
    expect(page.all<HTMLInputElement>('input[type=password]').map((field) => field.value)).toEqual(['', ''])
    expect(page.text).toContain('but for what is typed hidden')
  })
  it('hidden is not spoken of when nothing was', async () => {
    const page = await show('vault.export')
    await page.fill('path', '~/v')
    page.answers[`${LEVEL}/tools`] = { operations: [tool('vault.export')] }
    await leaveAndComeBack(page, 'vault.export')
    expect(input(page, '--path').value).toBe('~/v')
    expect(page.text).toContain('Filled in as you left it.')
  })
})

describe('a form', () => {
  const COMMAND = { command: 'toft --tenant acme storage create raw', lacks: [], folder: false }
  const SAVED = { name: 'raw', id: 'P1', operation: 'storage.create', asks_for: [] }
  const looked = `POST ${at('storage.create')}/command`
  const saves = (page: Page) => page.of('/presets', 'POST').map(({ body }) => body)
  it('is saved as a preset under a name, with what it is for', async () => {
    const page = await show('storage.create', { [looked]: COMMAND, [`POST ${LEVEL}/presets`]: () => ({ ...SAVED, ...undoneBy() }) })
    await page.fill('scope', 'raw')
    page.button('Save as preset').focus()
    await page.press('Alt+P')
    expect((page.the('dialog', '').querySelector('input') as HTMLInputElement).value).toBe('storage_create_raw')
    expect(page.the('dialog', '').textContent).toContain('scope')
    await page.fill('Name', 'raw')
    await page.fill('Description', 'Where files land.')
    const asked = page.of('/presets').length
    await page.press('Ctrl+Enter')
    expect(saves(page)).toEqual([{ name: 'raw', operation: 'storage.create', params: { scope: 'raw' }, description: 'Where files land.' }])
    expect(notice(page)).toContain('Saved the preset raw (runs.preset_save).')
    expect(page.of('/presets').length).toBeGreaterThan(asked) // it shows beside the form at once
    expect(focused()).toContain('Save as preset')
    expect(sent(page)).toEqual([]) // nothing ran
    await page.press('Alt+Z')
    expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
  })
  it('has the name typed for its preset again as long as it says the same, and no other', async () => {
    const page = await show('storage.create', { [looked]: COMMAND })
    const name = () => (page.the('dialog', '').querySelector('input') as HTMLInputElement).value
    await page.fill('scope', 'raw')
    await page.press('Alt+P')
    await page.fill('Name', 'mine')
    await page.press('Escape')
    await page.fill('scope', 'other')
    await page.press('Alt+P')
    expect(name()).toBe('storage_create_other')
    await page.press('Escape')
    await page.fill('scope', 'raw')
    await page.press('Alt+P')
    expect(name()).toBe('mine')
  })
  it('with something wrong in it says so on the field, and keeps nothing', async () => {
    const page = await show('storage.create', { [looked]: REAL.tools.wrong })
    for (const key of ['Alt+P', 'Alt+G']) {
      await page.press(key)
      expect(page.the('.param .problem', '').textContent).toContain('This is required. Type it here.')
      expect(document.activeElement?.closest('.param')?.textContent).toContain('SCOPE')
      await page.fill('scope', '')
    }
    expect(page.all('dialog')).toEqual([])
  })
  it('gives no preset and no command what is typed hidden, and says that it is asked for', async () => {
    const page = await show('vault.export', { [`POST ${at('vault.export')}/command`]: { ...COMMAND, lacks: ['passphrase', 'path'] }, [`POST ${LEVEL}/presets`]: SAVED })
    await page.fill('path', 'out')
    await page.fill('passphrase', SECRET)
    await page.press('Alt+P')
    const dialog = page.the('dialog', '')
    expect(dialog.textContent).toContain('asked for each time it runs: passphrase, path')
    expect(dialog.querySelectorAll('table')).toHaveLength(0) // `path` is not kept either
    await later(500)
    await page.press('Ctrl+Enter')
    expect(JSON.stringify(page.asked)).not.toContain(SECRET)
    expect(page.the('.run-form', '').querySelectorAll<HTMLInputElement>('input[type=password]')[0]?.value).toBe(SECRET)
  })
  it('takes the place of a preset only when that is asked for, and says what is gone', async () => {
    const answer = ({ body }: Asked) => ((body as { replace?: boolean }).replace ? { ...SAVED, name: 'folders' } : refused(409, 'PRESET_EXISTS', 'there is a preset `folders` here already', 'Pick another name.'))
    const page = await show('storage.create', { [looked]: COMMAND, [`POST ${LEVEL}/presets`]: answer })
    await page.fill('scope', 'raw')
    await page.press('Alt+P')
    await page.fill('Name', 'folders')
    await page.press('Ctrl+Enter')
    await page.press('Ctrl+Enter') // again: refused again
    expect(page.the('dialog', '').textContent).toContain('toft keeps no copy of that')
    await page.fill('Name', 'folders2')
    expect(page.all('dialog button').map((button) => button.textContent).join()).not.toContain('Replace it')
    await page.fill('Name', 'folders')
    await later(500)
    await page.press('Alt+Y')
    expect(saves(page).map((body) => (body as { replace?: boolean }).replace)).toEqual([undefined, undefined, true])
    expect(notice(page)).toContain('Replaced the preset folders')
    expect(notice(page)).not.toContain('Undo')
  })
  it('is not offered a replacement for what else keeps it from being saved', async () => {
    const page = await show('storage.create', { [looked]: COMMAND, [`POST ${LEVEL}/presets`]: refused(409, 'PRESET_EXISTS', 'there is one', 'Pick another.') })
    await page.fill('scope', 'raw')
    await page.press('Alt+P')
    await page.fill('Name', 'folders')
    const offered = () => page.all('dialog button').some((button) => button.textContent?.includes('Replace it'))
    expect(offered()).toBe(false)
    await page.press('Ctrl+Enter')
    expect(offered()).toBe(true)
    page.answers[`POST ${LEVEL}/presets`] = refused(422, 'SECRET_IN_TEXT', 'its name holds a secret', 'Leave it out.')
    await later(500)
    await page.press('Alt+Y')
    expect(page.the('dialog', '').textContent).toContain('its name holds a secret')
    expect(offered()).toBe(false) // it would be refused again
  })
  it('is copied as a command, which stands until the form changes', async () => {
    const copied: string[] = []
    vi.stubGlobal('navigator', { clipboard: { writeText: async (text: string) => void copied.push(text) } })
    const page = await show('storage.create', { [looked]: COMMAND })
    const line = () => page.the('.run-form .command code', '').textContent
    expect(line()).toBe('toft storage create SCOPE')
    await page.fill('scope', 'raw')
    await page.press('Alt+G')
    expect(page.of('/command', 'POST').map(({ body }) => body)).toEqual([{ params: { scope: 'raw' } }])
    expect(copied).toEqual([COMMAND.command])
    expect(line()).toBe(COMMAND.command)
    await page.fill('scope', 'other')
    expect(line()).toBe('toft storage create SCOPE')
  })
  it('of an archived level is not saved', async () => {
    const page = await show('storage.create', { '/api/start': { ...REAL.start, levels: [level('acme', 2, 'blue', { status: 'archived', current: true })] } })
    await page.press('Alt+P')
    expect(page.button('Save as preset').textContent).toContain('acme is archived')
    expect(page.of('/command', 'POST')).toEqual([])
  })
})
