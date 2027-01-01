// Going to a screen: the letters after G, which the menu, F1 and Ctrl+K say, and Ctrl+K by a screen's
// name, its number or another word for it.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { screensLike } from '../src/goto'
import { GLOBAL, GROUPS, SCREENS } from '../src/screens'
import { REAL } from './answers'
import { type Answers, close, later, open, type ShownPage } from './page'

afterEach(close)
const design = readFileSync(join(__dirname, '../../docs/superpowers/specs/2026-12-13-toft-design.md'), 'utf-8')
const LEVEL = '/api/levels/acme'
const at = () => location.pathname

describe('the letters after G', () => {
  it('are those that the owner approved, for every screen', () => {
    const [, table = ''] = /\| Group \| After G \|\n\|[-|]+\|\n([\s\S]*?)\n\n/.exec(design) ?? []
    const rows = table.split('\n').map((row) => row.split('|').map((cell) => cell.trim()))
    const theirs = Object.fromEntries(rows.map(([, group = '', cell = '']) => [group, [...cell.matchAll(/([^*]+?) \*\*([^*]+)\*\*,? ?/g)].map(([, label, go]) => `${label}: ${go}`)]))
    const ours = [...GROUPS, { name: 'Global', screens: [GLOBAL] }].map(({ name, screens }) => [name, screens.map(({ label, go }) => `${label}: ${go ?? 'none'}`)])
    expect(Object.fromEntries(ours)).toEqual(theirs)
    expect(SCREENS.filter(({ path }) => path !== 'recent')).toHaveLength(34) // the page of everything opened lately is one of the menu's two lists
  })
  it('are each of one screen, and none begins another', () => {
    const all = SCREENS.flatMap(({ go }) => go ?? [])
    expect(all.filter((go) => !/^[A-Z0]( [A-Z])?$/.test(go))).toEqual([])
    expect(all.filter((go, place) => all.some((other, where) => where !== place && `${other} `.startsWith(`${go} `)))).toEqual([])
  })
})

/** What Ctrl+K has first for `typed`, and then the others. */
const like = (typed: string, level: string | null = 'acme') => {
  const { first, others } = screensLike(typed, level)
  return [first, others].map((some) => some.map(({ label }) => label.map(({ text }) => text).join('')))
}

describe('a screen is found', () => {
  it.each([
    ['runs and', 'Go to Runs and jobs'], ['21', 'Go to Queries'], ['sql', 'Go to Queries (sql)'],
    ['password', 'Go to Vault (password)'], ['pass', 'Go to Vault (password)'], ['log', 'Go to Runs and jobs (log)'], ['go tasks', 'Go to Tasks'], ['go to tas', 'Go to Tasks'],
    ['  go   to  new d ', 'Go to New design'], ['trash', 'Go to Trash'], ['scr', 'Go to Queries (scratch)'], ['saved', 'Go to Saved queries'], ['rúnt', 'Go to Runtimes'], // what UniKey makes of quer and runst
  ])('first by the start of its name, its number or another word: %s', (typed, label) => {
    expect(like(typed)[0]).toEqual([label])
  })
  it.each(['que', 'QUEries', 'quẻ', 'query'])('and right after it a tab that is called so too: %s', (typed) => {
    expect(like(typed)[0]).toEqual(['Go to Queries', 'Go to Saved queries'])
  })
  // each screen by the first word of its name in both its numbers, by the thing it shows, and by what else its name has
  it.each(Object.entries({
    Today: 'today', 'Weekly review': 'weekly review reviews', 'Search and commands': 'search searches command commands', Inbox: 'inbox', 'Quick capture': 'quick capture captures', Tasks: 'task tasks', Initiatives: 'initiative initiatives', 'Knowledge home': 'knowledge',
    'Document page': 'document documents', 'Daily log': 'daily', Library: 'library libraries', 'Knowledge graph': 'graph graphs', 'Design library': 'design designs',
    'New design': 'new', Lakes: 'lake lakes table tables', Queries: 'query queries sql', Pipelines: 'pipeline pipelines', Projects: 'project projects', Notebooks: 'notebook notebooks',
    Tools: 'tool tools operation operations', Runtimes: 'runtime runtimes', 'Runs and jobs': 'run runs job jobs log logs', Artifacts: 'artifact artifacts', Vault: 'vault vaults profile profiles password passwords',
    Promote: 'promote', 'Tenants and settings': 'tenant tenants setting settings', 'Storage, Doctor and backups': 'storage storages scope scopes',
    'Open sessions': 'session sessions', Presets: 'preset presets', 'Storage usage': 'usage', Doctor: 'doctor doctors', Backups: 'backup backups', Trash: 'trash',
  }).flatMap(([label, words]) => words.split(' ').map((word) => [word, label] as const)))('whole, in the singular or the plural: %s is %s', (word, label) => {
    const [first] = screensLike(word, 'acme').first
    expect(first?.label.map(({ text }) => text).join('').replace(/^Go to | \(.*/g, '')).toBe(label)
    if (!/es$/.test(word)) expect(like(word.slice(0, -1)).flat().join()).toContain(label) // and while the word is typed
  })
  it('each that is built, by its whole name', () => {
    const built = SCREENS.filter(({ pages }) => pages).map(({ label }) => label)
    expect(built.filter((label) => like(label)[0]?.[0] !== `Go to ${label}`)).toEqual([])
  })
  it('by no other ending than the plural', () => {
    expect(like('as')[0]).toEqual([]) // which is no a, with which Artifacts begins
    expect(like('querying')).toEqual([[], []])
    expect(like('dictionary')).toEqual([[], ['Go to Dictionaries']])
  })
  it('the nearest before the others', () => {
    expect(like('run')[0]).toEqual(['Go to Runs and jobs', 'Go to Runtimes'])
    expect(like('sto')[0]).toEqual(['Go to Storage, Doctor and backups', 'Go to Storage usage'])
    expect(like('p')[0]).toEqual(['Go to Promote', 'Go to Projects', 'Go to Pipelines', 'Go to Presets', 'Go to Vault (password)'])
    expect(like('l')[0]).toEqual(['Go to Lakes', 'Go to Library', 'Go to Runs and jobs (log)'])
    expect(like('6')[0]).toEqual(['Go to Tasks'])
    expect(screensLike('2', 'acme').first.map(({ hint }) => hint.split(' · ')[0])).toEqual([2, 21, 22, 24, 25, 26, 27, 28, 29].map((at) => `screen ${at}`)) // 20 and 23 are not built
  })
  it('after the rest by another part of its name, and while it is not built', () => {
    expect(like('page design')).toEqual([[], ['Go to Design page']])
    expect(like('sources')).toEqual([[], ['Go to Sources']])
    expect(screensLike('sources', 'acme').others[0]?.hint).toBe('not built yet')
  })
  it('all of them by “go”, and none by nothing or by the words of “go to” alone', () => {
    expect(like('go').map((some) => some?.length)).toEqual([0, 42])
    expect(like('go to')).toEqual(like('go'))
    expect(like('')).toEqual([[], []])
    expect(like('o').flat().join()).not.toContain('Vault')
  })
  it('in Global where Global shows it', () => {
    expect(screensLike('que', null).first.map(({ to }) => to)).toEqual(['/global/scratch'])
    expect(like('trash', null)).toEqual([[], []]) // Global has the screen alone
    expect(screensLike('glo', 'acme').first.map(({ to }) => to)).toEqual(['/global'])
    expect(screensLike('glo', 'acme').others).toEqual([])
  })
  it('and each opens its own page', async () => {
    for (const [name, way] of screensLike('go', 'acme').others.entries()) {
      const page = await open(way.to as string)
      expect(page.text, `${name} ${way.key}`).not.toContain('There is no page')
      close()
    }
  })
})

describe('Ctrl+K', () => {
  const hit = (name: string, more = {}) => ({ ...REAL.search.artifacts[0], id: `ID-${name}`, name, snippet: '', ...more })
  const ANSWERS: Answers = {
    [`${LEVEL}/views`]: REAL.views, [`${LEVEL}/pages`]: REAL.pages, [`${LEVEL}/commands`]: { operations: REAL.operations }, [`${LEVEL}/search`]: { artifacts: [hit('queries of May'), hit('query', { type: 'scope' })], more: false },
  }
  const groups = (page: ShownPage) => page.all('.palette-group').map((one) => one.textContent)
  async function look(page: ShownPage, text: string, ms = 100): Promise<void> {
    await page.fill('Search and commands', text)
    await later(ms)
  }
  const marked = (page: ShownPage) => page.all('.palette [aria-selected=true]').map((one) => one.textContent ?? '').join()

  it.each([['que', '/l/acme/scratch'], ['query', '/l/acme/scratch'], ['saved', '/l/acme/queries'], ['job', '/l/acme/runs'], ['21', '/l/acme/scratch'], ['password', '/l/acme/vault'], ['log', '/l/acme/runs'], ['go tasks', '/l/acme/tasks']])('%s and Enter opens %s, whatever else has that in its name', async (typed, address) => {
    const page = await open('/l/acme/sessions', ANSWERS)
    await page.press('Ctrl+K')
    await look(page, typed)
    expect(groups(page).slice(0, 2)).toEqual(['Go to', 'Artifacts'])
    expect(page.the('.palette [aria-selected=true]', '').textContent).toMatch(typed === 'saved' ? /^Go to Saved queriesscreen 21$/ : /^Go to .*screen \d+ · G /)
    await page.press('Enter')
    expect(at()).toBe(address)
    expect(document.activeElement?.id).toBe('main')
  })
  it('opens it before any artifact has come: nothing can come above it', async () => {
    const page = await open('/l/acme/sessions', { ...ANSWERS, [`${LEVEL}/search`]: () => new Promise(() => undefined) })
    await page.press('Ctrl+K')
    await look(page, 'que', 0)
    expect(marked(page)).toContain('Go to Queries')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/scratch')
  })
  it('has what was used last first while nothing is typed, and an artifact while no screen starts so', async () => {
    const page = await open('/l/acme/sessions', ANSWERS)
    await page.press('Ctrl+K')
    expect(groups(page)).toEqual(['Pinned', 'Recent', 'Saved views', 'On this page'])
    await look(page, 'may')
    expect(groups(page)[0]).toBe('Artifacts')
  })
  it('lets a screen come last whose name only holds it', async () => {
    const page = await open('/l/acme/sessions', ANSWERS)
    await page.press('Ctrl+K')
    await look(page, 'home')
    expect(groups(page)[0]).toBe('Artifacts')
    expect(groups(page).at(-1)).toBe('Screens')
  })
})
