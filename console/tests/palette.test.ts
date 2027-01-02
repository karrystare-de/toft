// Ctrl+K: any artifact, operation or screen from the keyboard alone.
import { afterEach, describe, expect, it } from 'vitest'
import { REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled } from './page'
import { kept, Level } from './pinned'

afterEach(close)
const LEVEL = '/api/levels/acme'
const ANSWERS: Answers = {
  [`${LEVEL}/views`]: REAL.views, [`${LEVEL}/pages`]: REAL.pages, [`${LEVEL}/commands`]: { operations: REAL.operations }, [`${LEVEL}/search`]: REAL.search,
}
const hit = (name: string, more = {}) => ({ ...REAL.search.artifacts[0], id: `ID-${name}`, name, snippet: '', ...more })
type Page = Awaited<ReturnType<typeof open>>
/** All but the last line, which is always a new note (`begins.test.ts`). */
const picks = (page: Page) => page.all('.palette-list [role=option]').map((e) => e.textContent?.replace(/\s+/g, ' ').trim())
const marked = (page: Page) => page.all('.palette [aria-selected=true]').map((e) => e.textContent ?? '').join()
async function look(page: Page, text: string, ms = 100): Promise<void> {
  await page.fill('Search and commands', text)
  await later(ms)
}
const at = () => location.pathname + location.search

describe('Ctrl+K', () => {
  it('shows the two lists of the menu first, and opens one with the arrows and Enter', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await page.press('Ctrl+K')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Search and commands')
    expect(page.all('.palette-group').map((e) => e.textContent)).toEqual(['Pinned', 'Recent', 'Saved views', 'On this page'])
    expect(picks(page).slice(0, 6)).toEqual(['rawscope · G 1', 'Runs: salesfiltered list · G 2', 'Runs: Failedfiltered list', 'salesscope', 'All of them2 opened lately', 'minesaved view'])
    expect(marked(page)).toContain('raw')
    await page.press('ArrowDown')
    expect(marked(page)).toContain('Runs: sales')
    await page.press('ArrowUp')
    await page.press('ArrowUp') // around the end
    expect(marked(page)).toContain('New note')
    while (!marked(page).startsWith('sales')) await page.press('ArrowDown')
    const field = document.activeElement
    expect(document.getElementById(field?.getAttribute('aria-activedescendant') ?? '')?.textContent).toContain('sales')
    await page.press('Enter')
    expect(at()).toBe(`/l/acme/storage/scopes/${REAL.pages.recent.find(({ type }) => type === 'scope')?.name}`)
    expect(page.all('dialog')).toEqual([])
    expect(document.activeElement?.id).toBe('main')
  })
  it('has the sheet of keys for whoever looks for it, and it says those of the page, not of this search', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    const before = page.link('Open sessions')
    before.focus()
    await page.press('Ctrl+K')
    for (const text of ['shortcuts', 'help', 'keyboard']) {
      await look(page, text)
      expect(picks(page), text).toContain('Keys of this pageF1')
    }
    while (!marked(page).startsWith('Keys of this page')) await page.press('ArrowDown')
    await page.press('Enter')
    expect(page.all('dialog.palette')).toEqual([])
    expect(page.the('.key-sheet', '').textContent).toContain('To the filter')
    await page.press('Escape')
    expect(document.activeElement).toBe(before)
  })
  it('applies a pinned view', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await page.press('Ctrl+K')
    await page.click(page.the('[role=option]', 'saved view'))
    expect(at()).toBe('/l/acme/artifacts?tags=orders&level=tenant')
  })
  it('has what the menu has in both lists, and leads to all that was opened', async () => {
    const its = new Level({
      pins: [kept('runs?status=failed', 'Runs and jobs: Status failed'), kept('document:DOC1', 'Kế hoạch quý'), kept('document:DOC2', 'Old plan', { gone: true, status: 'missing' })],
      recent: [kept('runs', 'Runs and jobs'), ...Array.from({ length: 11 }, (_, n) => kept(`document:R${n}`, `Note ${n}`))],
    })
    const page = await open('/l/acme/runs', { ...ANSWERS, ...its.answers })
    const inMenu = page.all('nav .quick-line .nav-label').map((one) => one.textContent)
    await page.press('Ctrl+K')
    await settled()
    const [pins, recent] = page.all('.palette-list [role=group]')
    const labels = (group: HTMLElement | undefined) => [...group?.querySelectorAll('.palette-label') ?? []].map((one) => one.textContent)
    expect([...labels(pins), ...labels(recent)]).toEqual([...inMenu, 'All of them'])
    expect(labels(recent)).not.toContain('Runs and jobs') // it is open now
    await page.click(page.the('[role=option]', 'Old plan'))
    expect([at(), its.sent, page.all('.notice').map((one) => one.textContent).join()]).toEqual(['/l/acme/runs', [['unpin', { id: 'DOC2' }]], expect.stringContaining('“Old plan” is gone')])
    await page.press('Ctrl+K')
    await page.click(page.the('[role=option]', 'All of them'))
    expect(at()).toBe('/l/acme/recent')
  })
  describe('once one types', () => {
    const level = () => new Level({
      pins: [kept('queries', 'Queries'), kept('runs?status=failed', 'Runs and jobs: Status failed', { own_name: 'Night' }), kept('document:DOC1', 'Kế hoạch quý')],
      recent: [...Array.from({ length: 9 }, (_, n) => kept(`tasks/T${n}`, `Plan ${n}`)), kept('runs/R1', 'storage.create'), kept('document:DOC2', 'Night watch'), kept('document:DOC1', 'Kế hoạch quý')],
    })
    const show = async (found: readonly string[][] = [], more: Answers = {}) => {
      const its = level()
      const page = await open('/l/acme/runs', { ...ANSWERS, ...its.answers, [`${LEVEL}/search`]: { artifacts: found.map(([id, name]) => hit(name ?? '', { id })), more: false }, ...more })
      await page.press('Ctrl+K')
      return page
    }
    const groups = (page: Page) => page.all('.palette-list [role=group]').map((one) => [one.querySelector('.palette-group')?.textContent, [...one.querySelectorAll('.palette-label')].map((label) => label.textContent)])
    it('finds a pin and what was opened lately by its name, before the artifacts, each once', async () => {
      const page = await show([['DOC2', 'Night watch'], ['DOC3', 'The night before']])
      await look(page, 'night')
      expect(groups(page).slice(0, 3)).toEqual([['Pinned', ['Night']], ['Recent', ['Night watch']], ['Artifacts', ['The night before']]])
      expect(picks(page)[0]).toBe('NightRuns and jobs: Status failed · filtered list · G 2')
      expect(page.all('.palette mark').map((one) => one.textContent)).toEqual(['Night', 'Night', 'night'])
      await page.press('Enter')
      expect(at()).toBe('/l/acme/runs?status=failed')
    })
    it('finds a pin by what it is a name for, and any name without its marks', async () => {
      const page = await show()
      await look(page, 'status failed')
      expect(groups(page)[0]).toEqual(['Pinned', ['Night']])
      await look(page, 'ke hoach')
      expect(groups(page)).toEqual([['Pinned', ['Kế hoạch quý']]])
      await look(page, 'plan 8') // the menu shows eight of those, and this is the ninth
      expect(groups(page)[0]).toEqual(['Recent', ['Plan 8']])
      await look(page, '> night')
      expect(groups(page)).toEqual([])
    })
    it('leaves an operation to who types its name, though a run of it was opened lately', async () => {
      const page = await show()
      await look(page, 'storage.create')
      const [first] = groups(page)
      expect(first).toEqual(['Operations', [expect.stringMatching(/^storage\.createCreate a scope/)]])
      expect(groups(page)[1]).toEqual(['Recent', ['storage.create']])
      await page.press('Enter')
      expect(at()).toBe('/l/acme/commands/storage.create')
    })
    it('opens a pin at once, whatever the level still looks for', async () => {
      const page = await show([], { [`${LEVEL}/search`]: () => new Promise(() => undefined) })
      await page.fill('Search and commands', 'night')
      await settled()
      expect(marked(page)).toContain('Night')
      await page.press('Enter')
      expect(at()).toBe('/l/acme/runs?status=failed')
    })
  })
  it.each([['Escape'], ['Ctrl+K']])('goes away with %s, and the focus is where it was', async (keys) => {
    const page = await open('/l/acme/runs', ANSWERS)
    const before = page.link('Open sessions')
    before.focus()
    await page.press('Ctrl+K')
    await look(page, 'sal')
    await page.press(keys)
    expect(page.all('dialog')).toEqual([])
    expect(document.activeElement).toBe(before)
  })
  it.each([
    '/l/acme/runs', '/l/acme/runs/X', '/l/acme/sessions', '/l/acme/artifacts', '/l/acme/artifacts/X', '/l/acme/search',
    '/l/acme/commands/storage.create', '/l/acme/vault', '/global', '/global/artifacts', '/l/gone/runs',
  ])('opens from %s', async (address) => {
    const page = await open(address, ANSWERS)
    await page.press('Ctrl+K')
    expect(page.all('dialog.palette')).toHaveLength(1)
  })
  it('shows what matches as it is typed, with where, and marks it as text', async () => {
    const page = await open('/l/acme/runs', { ...ANSWERS, ...new Level().answers })
    await page.press('Ctrl+K')
    await look(page, 'sales')
    expect(page.of('/search').map((a) => a.query)).toEqual([{ text: 'sales', part: 'true', limit: '8' }])
    expect(picks(page)[0]).toContain('What the <b>sales</b> reports are made of.')
    expect(page.all('.palette b')).toEqual([]) // a description's HTML is text
    expect(page.all('.palette mark').map((e) => e.textContent)).toEqual(['sales', 'sales'])
  })
  it('finds an operation by part of its name, and Enter opens its form', async () => {
    const page = await open('/l/acme/runs', { ...ANSWERS, [`${LEVEL}/search`]: { artifacts: [], more: false } })
    await page.press('Ctrl+K')
    await look(page, 'age.cre')
    expect(picks(page)).toHaveLength(1)
    await page.press('Enter')
    expect(at()).toBe('/l/acme/commands/storage.create')
  })
  it('lists operations only after a >, and asks for no artifact', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await page.press('Ctrl+K')
    await look(page, '>')
    expect(picks(page)).toHaveLength(REAL.operations.length)
    await look(page, '> trash')
    expect(picks(page)).toHaveLength(1)
    expect(page.of('/search')).toEqual([])
  })
  it('goes to a screen by its name', async () => {
    const page = await open('/l/acme/runs', { ...ANSWERS, [`${LEVEL}/search`]: { artifacts: [], more: false } })
    await page.press('Ctrl+K')
    await look(page, 'open vault', 1000)
    expect(page.text).toContain('Nothing matches “open vault”')
    await look(page, 'vaul')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/vault')
  })
})

describe('an answer that comes late', () => {
  /** A search that answers when the test says so. */
  function slow() {
    const waiting: Record<string, () => void> = {}
    const answer = ({ query }: Asked) => new Promise((done) => {
      waiting[String(query.text)] = () => done({ artifacts: [hit(`${query.text}-found`)], more: false })
    })
    return { waiting, answers: { ...ANSWERS, [`${LEVEL}/search`]: answer } }
  }
  it('never takes the place of a newer one', async () => {
    const { waiting, answers } = slow()
    const page = await open('/l/acme/runs', answers)
    await page.press('Ctrl+K')
    await look(page, 'or')
    await look(page, 'orders')
    waiting.orders?.()
    await settled()
    expect(picks(page)[0]).toContain('orders-found')
    waiting.or?.()
    await settled()
    expect(picks(page).join()).not.toContain('or-found')
    expect(picks(page)[0]).toContain('orders-found')
  })
  it('asks once for what is typed in one go', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await page.press('Ctrl+K')
    for (const text of ['s', 'sa', 'sal']) await look(page, text, 30)
    await later(200)
    expect(page.of('/search').map((a) => a.query.text)).toEqual(['sal'])
  })
  it('Enter before it came opens the first of what was typed, not of what is still shown', async () => {
    const { waiting, answers } = slow()
    const page = await open('/l/acme/runs', answers)
    await page.press('Ctrl+K')
    await look(page, 'old')
    waiting.old?.()
    await settled()
    expect(marked(page)).toContain('old-found')
    await look(page, 'other', 0) // with which no screen starts: such a one would be first and there
    await page.press('Enter')
    expect(at()).toBe('/l/acme/runs')
    waiting.other?.()
    await settled()
    expect(at()).toBe('/l/acme/storage/scopes/other-found')
  })
})

describe('the marked row', () => {
  /** Answers that come when the test says so: `now(end)` lets those of an address come. */
  function held(more: Answers = {}) {
    const waiting: [string, () => void][] = []
    const answers: Answers = { ...ANSWERS, ...more }
    for (const end of ['views', 'commands', 'search']) {
      const answer = answers[`${LEVEL}/${end}`]
      answers[`${LEVEL}/${end}`] = () => new Promise((done) => waiting.push([end, () => done(answer)]))
    }
    const now = async (end: string) => {
      for (const [of, done] of waiting.splice(0)) if (of === end) done(); else waiting.push([of, done])
      await settled()
    }
    return { answers, now }
  }
  const one = { artifacts: [hit('storage-notes')], more: false }

  it('is none while the artifacts are looked for, and Enter opens the first once they are there', async () => {
    const { answers, now } = held({ [`${LEVEL}/search`]: one })
    const page = await open('/l/acme/runs', answers)
    await page.press('Ctrl+K')
    await now('views')
    await now('commands')
    await look(page, 'age')
    expect(picks(page).join()).toContain('storage.create')
    expect(marked(page)).toBe('')
    expect(document.activeElement?.getAttribute('aria-activedescendant')).toBeNull()
    expect(page.the('.palette', '').textContent).toContain('Looking…')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/runs')
    await now('search')
    expect(at()).toBe('/l/acme/storage/scopes/storage-notes')
  })
  it('stays the one that was picked when the artifacts come above it, and is what Enter opens', async () => {
    const { answers, now } = held({ [`${LEVEL}/search`]: one })
    const page = await open('/l/acme/runs', answers)
    await page.press('Ctrl+K')
    await now('views')
    await now('commands')
    await look(page, 'age')
    await page.press('ArrowDown')
    const before = marked(page)
    expect(before).toContain('storage.')
    await now('search')
    expect(picks(page)[0]).toContain('storage-notes')
    expect(marked(page)).toBe(before)
    await page.press('Enter')
    expect(at()).toContain('/l/acme/commands/storage.')
  })
  it('is none while the operations are not there yet, and does not move when they come', async () => {
    const { answers, now } = held({ [`${LEVEL}/search`]: { artifacts: [], more: false } })
    const page = await open('/l/acme/runs', { ...answers, ...new Level().answers }) // a pin that is called so would stand first
    await page.press('Ctrl+K')
    await look(page, 'e')
    await now('search')
    expect(picks(page).length).toBeGreaterThan(0) // screens
    expect(marked(page)).toBe('')
    await now('views')
    await now('commands')
    expect(marked(page)).toContain('runtimes.explain')
  })
  it('is never one of what was found before for another text', async () => {
    const { answers, now } = held({ [`${LEVEL}/search`]: one })
    const page = await open('/l/acme/runs', answers)
    await page.press('Ctrl+K')
    await now('views')
    await now('commands')
    await look(page, 'age')
    await now('search')
    expect(marked(page)).toContain('storage-notes')
    await look(page, 'age.')
    expect(marked(page)).toBe('')
    await page.press('ArrowDown')
    expect(marked(page)).toContain('storage.')
    expect(marked(page)).not.toContain('storage-notes')
  })
  it('is the first of the rest when the artifacts can’t be looked for, and an earlier Enter opens none of them', async () => {
    const { answers, now } = held({ [`${LEVEL}/search`]: refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.') })
    const page = await open('/l/acme/runs', answers)
    await page.press('Ctrl+K')
    await now('views')
    await now('commands')
    await look(page, 'age')
    await page.press('Enter')
    await now('search')
    expect(at()).toBe('/l/acme/runs')
    expect(marked(page)).toContain('storage.')
  })
})

it('shows what is not written in the open for what it is', async () => {
  const bad = 'x\u202Ey'
  const views = { views: [{ ...REAL.views.views[0], name: bad, pinned: true }] }
  const pages = { pins: [], recent: [hit(bad, { type: bad })], opened: 1 }
  const page = await open('/l/acme/runs', { ...ANSWERS, [`${LEVEL}/views`]: views, [`${LEVEL}/pages`]: pages, [`${LEVEL}/search`]: { artifacts: [hit(bad, { kind: bad })], more: false } })
  await page.press('Ctrl+K')
  expect(page.the('.palette', '').textContent).toContain('x⟨202E⟩y')
  expect(page.shown).not.toContain('\u202E')
  await look(page, bad)
  expect(picks(page)).toHaveLength(1)
  expect(page.shown).not.toContain('\u202E')
  page.answers[`${LEVEL}/search`] = { artifacts: [], more: false }
  await look(page, `${bad}z`, 1000)
  expect(page.shown).toContain('Nothing matches')
  expect(page.shown).not.toContain('\u202E')
})

it('says that nothing matches, and what to try', async () => {
  const page = await open('/l/acme/runs', { ...ANSWERS, [`${LEVEL}/search`]: { artifacts: [], more: false } })
  await page.press('Ctrl+K')
  await look(page, 'zzz', 1000)
  expect(page.the('.palette', '').textContent).toContain('Nothing matches “zzz”. Try part of a name')
})

it('finds a document by its text, shows where, and opens it', async () => {
  const said = hit('Plan', { id: 'D', type: 'document', kind: 'decision', snippet: 'we keep the **orders** <b>for</b> ever' })
  const page = await open('/l/acme/runs', { ...ANSWERS, [`${LEVEL}/search`]: { artifacts: [said], more: false } })
  await page.press('Ctrl+K')
  await look(page, 'orders')
  expect(picks(page)[0]).toBe('Planwe keep the orders <b>for</b> everdecision')
  expect(page.all('.palette-under mark').map((e) => e.textContent)).toEqual(['orders'])
  await page.press('Enter')
  expect(at()).toBe('/l/acme/documents/D')
})

it('shows what one of the two searches found, and that the other’s is missing', async () => {
  const missing = { code: 'SEARCH_INDEX_STALE', message: 'this list is without the documents that say it in their text', hint: 'Run: toft docs doctor --repair' }
  const answers = { ...ANSWERS, [`${LEVEL}/search`]: { artifacts: [hit('Plan')], more: false, warnings: [missing] } }
  const page = await open('/l/acme/runs', answers)
  await page.press('Ctrl+K')
  await look(page, 'plan')
  expect(picks(page)[0]).toContain('Plan')
  expect(page.the('.palette-besides', '').textContent).toContain('without the documents that say it in their text')
  expect(page.the('.palette-besides', '').textContent).toContain('toft docs doctor --repair')
  close()
  const whole = await open('/l/acme/search', answers, { text: 'plan' })
  expect(whole.the('.result', 'Plan')).toBeTruthy()
  expect(whole.text).toContain('without the documents that say it in their text')
})

it('says a failure where the reader is, with its fix', async () => {
  const page = await open('/l/acme/runs', { ...ANSWERS, [`${LEVEL}/search`]: refused(400, 'INVALID_PARAMS', 'too long', 'Type less.') })
  await page.press('Ctrl+K')
  await look(page, 'x')
  expect(page.the('.palette [role=alert]', '').textContent).toContain('Type less.')
  expect(page.all('[role=alert]')).toHaveLength(1)
})

it('from a tenant, opens personal’s under its name there', async () => {
  const page = await open('/l/acme/runs', { ...ANSWERS, [`${LEVEL}/search`]: { artifacts: [hit('personal:notes', { id: 'personal:P', read_only: true })], more: false } })
  await page.press('Ctrl+K')
  await look(page, 'notes')
  expect(picks(page)[0]).toContain('personal:notes')
  await page.press('Enter')
  expect(at()).toBe('/l/acme/storage/scopes/personal%3Anotes')
})

it('in Global says how many match in each level, never which, and asks for no name', async () => {
  const page = await open('/global', {
    '/api/levels/personal/search/matches': { artifacts: 1, more: false }, [`${LEVEL}/search/matches`]: { artifacts: 100, more: true },
  })
  await page.press('Ctrl+K')
  await look(page, 'orders', 500)
  expect(picks(page)).toEqual(['Personal1 match', 'acme100 or more matches', 'borealis0 matches'])
  expect(page.of('/search')).toEqual([])
  expect(page.of('/search/matches').map((a) => a.query.level)).toEqual(['personal', 'tenant', 'tenant'])
  await page.press('ArrowDown')
  await page.press('Enter')
  expect([at(), window.history.state.typed]).toEqual(['/l/acme/search', { text: 'orders' }])
})

it('in Global, opens a level’s page there also when it was asked for beside', async () => {
  const page = await open('/global', ANSWERS)
  await page.press('Ctrl+K')
  await page.press('ArrowDown')
  await page.press('Alt+Enter')
  expect(at()).toBe('/l/acme/artifacts')
  expect(page.all('.beside-page')).toEqual([])
})

// Written on the box as it was before it looked into SQL, tasks and columns, began things and listed what
// the page can do: who types a name and presses Enter gets what they always got. What is begun in plain words
// (“new document”, “back up”) opened an operation's page until then, and is in `begins.test.ts`. Today is a
// page since, the first one of a level: “today” and the name of a level open it. One letter finds the
// screen whose name it begins: “g” is Global since that has a page, and was the graph before.
describe('Enter opens what it did', () => {
  const CALLED = ['orders', 'order notes', 'customer ledger', 'personal:diary', 'new prices', 'today']
  const called = ({ query }: Asked) => ({ artifacts: CALLED.filter((name) => name.includes(String(query.text))).map((name) => hit(name, { id: name.startsWith('personal:') ? `personal:${name}` : name })), more: false })
  const operation = (name: string, help: string) => ({ name, help, tier: 'S1', in: 'main' })
  const operations = [
    ...REAL.operations, operation('artifacts.link', 'Link an artifact to another one.'), operation('backup.create', 'Back up the level: its catalogs, its files and its secrets.'),
    operation('docs.add', 'Make a document of a text file from outside toft.'), operation('docs.archive', 'Hide a document from lists.'),
    operation('docs.daily', 'Open today’s daily log.'), operation('docs.new', 'Write a new document.'), operation('work.create', 'Add a task: what is to be done.'),
  ]
  it.each([
    ['orders', '/storage/scopes/orders'], ['order', '/storage/scopes/orders'], ['customer led', '/storage/scopes/customer ledger'],
    ['diary', '/storage/scopes/personal:diary'], ['notes', '/storage/scopes/order notes'], ['new p', '/storage/scopes/new prices'], ['today', '/today'],
    ['queries', '/scratch'], ['query', '/scratch'], ['run', '/runs'], ['tasks', '/tasks'], ['task', '/tasks'], ['daily', '/daily'], ['new', '/designs/new'], ['new design', '/designs/new'],
    ['backup', '/storage/backups'], ['back', '/storage/backups'], ['vault', '/vault'], ['profile', '/vault'], ['graph', '/graph'], ['gr', '/graph'], ['g', '/global'], ['7', '/schedule'], ['trash', '/storage/trash'],
    ['doctor', '/storage/doctor'], ['save', '/queries'], ['design', '/designs'], ['tenant', '/tenants'],
    ['storage.create', '/commands/storage.create'], ['age.cre', '/commands/storage.create'], ['docs.new', '/commands/docs.new'], ['work.create', '/commands/work.create'],
    ['> trash', '/commands/storage.trash'], ['link', '/commands/artifacts.link'], ['archive', '/commands/docs.archive'], ['add', '/commands/docs.add'],
    ['create', '/commands/storage.create'], ['files', '/commands/storage.create'], ['boreal', '/l/borealis/tasks'], ['zzz', '/tasks'],
  ])('for “%s”', async (typed, there) => {
    const page = await open('/l/acme/tasks', { ...ANSWERS, [`${LEVEL}/commands`]: { operations }, [`${LEVEL}/search`]: called })
    await page.press('Ctrl+K')
    await look(page, typed, 1000)
    await page.press('Enter')
    expect(decodeURIComponent(at())).toBe(/^\/(l\/|global)/.test(there) ? there : `/l/acme${there}`)
  })
})
