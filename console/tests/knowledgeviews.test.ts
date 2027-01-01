// The Knowledge home's saved views, which are those of Artifacts of documents alone, and beside its list
// what is pinned in the level and what was opened last.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { View } from '../src/screens/artifacts/shapes'
import { type Filters, filtersOf, viewOf } from '../src/screens/documents/views'
import { REAL } from './answers'
import cases from './documentviews.json'
import { keeping, view } from './keptviews'
import { addressesSeen, type Answers, type Asked, close, focused, later, open, settled, type ShownPage } from './page'

const { documents: DOCS } = REAL
const AT = '/api/levels/acme'
afterEach(close)
const home = (more: Answers = {}, at = '', title = '') => open(`/l/acme/knowledge${at}`, {
  [`${AT}/documents/words`]: DOCS.words, [`${AT}/artifacts/counts`]: { counts: [] }, [`${AT}/documents`]: DOCS.list, [`${AT}/documents/texts`]: { documents: [], more: false }, ...more,
}, title ? { title } : {})
const chips = (page: ShownPage) => page.all('[aria-label="Views"] .chip-name').map((one) => one.textContent)
const chip = (page: ShownPage, name: string) => page.the('[aria-label="Views"] button:has(.chip-name)', name)
const notice = (page: ShownPage) => page.all('.notice').map((one) => one.textContent).join()
const ofDocuments = (name: string, filter = {}, more = {}) => view(name, { filter: { type: 'document', level: 'all', ...filter }, ...more })
async function save(page: ShownPage, name: string): Promise<void> {
  await page.press('Alt+E')
  await page.fill('The view’s name', name)
  await page.press('Enter')
}

describe('the views of the Knowledge home', () => {
  it('keep what the list shows, as Artifacts would find it, and give it back', async () => {
    const { kept, answers } = keeping([])
    const page = await home(answers, '?kind=decision&stage=designed&level=tenant&status=all&tags=orders,q3&sort=title', 'zebra rows')
    await save(page, 'mine')
    expect(kept.get('mine')).toMatchObject({
      filter: { type: 'document', kind: 'decision', stage: 'designed', level: 'tenant', status: 'all', tags: 'orders,q3', name: 'zebra rows' }, columns: [], sort: 'name',
    })
    expect(notice(page)).toContain('Saved the view mine (artifacts.views).')
    expect(focused()).toContain('Save current view')
    await page.press('Alt+X')
    await page.click(page.the('thead button', 'Updated'))
    expect([location.search, chip(page, 'mine').getAttribute('aria-current')]).toEqual(['', null])
    const seen = addressesSeen()
    await page.click(chip(page, 'mine'))
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ kind: 'decision', stage: 'designed', level: 'tenant', status: 'all', tags: 'orders,q3', sort: 'title' })
    expect(page.of('/documents').at(-1)?.query).toMatchObject({ kind: 'decision', title: 'zebra rows', sort: 'title' })
    expect(chip(page, 'mine').getAttribute('aria-current')).toBe('true')
    expect(seen()).not.toContain('zebra') // typed words go in no address
    vi.restoreAllMocks()
  })
  it('are those that this list can show whole, and no other', async () => {
    const others = [
      view('scopes', { filter: { type: 'scope', level: 'all' } }), view('of all', { filter: { level: 'all' } }), ofDocuments('by text', { text: 'q3' }), ofDocuments('of a week', { since: '7d' }),
      ofDocuments('unsorted', { unsorted: 'true' }), ofDocuments('from a later toft', { mood: 'blue' }), ofDocuments('two kinds', { kind: 'note,idea' }), ofDocuments('no notes', { without_kind: 'note' }), ofDocuments('oldest', {}, { sort: 'created_at' }),
    ]
    const page = await home(keeping([...others, ofDocuments('ideas', { kind: ['idea'] }), ofDocuments('newest', {}, { sort: '-updated_at', columns: ['name', 'stage'] })]).answers)
    expect(chips(page)).toEqual(['ideas', 'newest'])
  })
  it('one that is open is pinned and deleted by its keys, each with an Undo', async () => {
    const { kept, answers } = keeping([ofDocuments('ideas', { kind: 'idea' })])
    const page = await home(answers, '?kind=idea')
    await page.press('Alt+P')
    expect(kept.get('ideas')).toMatchObject({ pinned: true })
    await page.press('Alt+Z')
    expect(kept.get('ideas')).toMatchObject({ pinned: false })
    await later(500)
    await page.press('Delete')
    expect(chips(page)).toEqual([])
    await page.press('Alt+Z')
    expect(chips(page)).toEqual(['ideas'])
  })
  it('are never saved over one of other things, which does not show here', async () => {
    const scopes = view('mine', { filter: { type: 'scope' } })
    const { kept, answers } = keeping([scopes])
    const page = await home(answers, '?kind=idea')
    await save(page, 'mine')
    expect([kept.get('mine'), page.of('/views/save', 'POST')]).toEqual([scopes, []])
    expect(notice(page)).toContain('Nothing was saved: Artifacts has a view mine already, of other things. Take another name.')
    expect(page.the('input[aria-label="The view’s name"]', '')).toBeTruthy() // it is still there to be changed
  })
  it('and so it is however the name’s marks are written: the level writes them one way', async () => {
    const { answers } = keeping([view('caf\u00e9', { filter: { type: 'scope' } })])
    const page = await home(answers, '?kind=idea')
    await save(page, 'cafe\u0301')
    expect(page.of('/views/save', 'POST')).toEqual([])
    expect(notice(page)).toContain('Artifacts has a view caf\u00e9 already')
  })
  it('are counted as this list shows them: without the trash, which Artifacts’ list has', async () => {
    const page = await home(keeping([]).answers)
    expect(page.of('/views').at(-1)?.query).toMatchObject({ counted: 'true', trash: 'false' })
    close()
    const other = await open('/l/acme/artifacts', keeping([]).answers)
    expect(other.of('/views').at(-1)?.query).not.toHaveProperty('trash')
  })
  it.each([['?status=trashed', 'A view finds nothing in the trash'], ['', 'Pick a filter or an order first: this is the whole list']])('are none of what no view can say (%s)', async (at, why) => {
    const page = await home({}, at)
    const button = page.button('Save current view')
    expect([button.getAttribute('aria-disabled'), button.textContent]).toEqual(['true', expect.stringContaining(why)])
    await page.press('Alt+E')
    expect(page.all('input[aria-label="The view’s name"]')).toEqual([])
  })
  it('open from Ctrl+K where they were saved: here, or on Artifacts with their columns', async () => {
    const { answers } = keeping([ofDocuments('zebra here', { kind: 'idea' }, { pinned: true }), ofDocuments('zebra there', { kind: 'idea' }, { pinned: true, columns: ['name', 'stage'] })])
    for (const [name, address] of [['zebra here', '/l/acme/knowledge?kind=idea'], ['zebra there', '/l/acme/artifacts?type=document&kind=idea&columns=stage']] as const) {
      const page = await open('/l/acme/vault', answers)
      await page.press('Ctrl+K')
      await settled()
      await page.click(page.the('[role=option]', name))
      const [path, query = ''] = address.split('?')
      expect([location.pathname, Object.fromEntries(new URLSearchParams(location.search))], name).toEqual([path, Object.fromEntries(new URLSearchParams(query))])
      close()
    }
  })
})

describe('a view and the filters', () => {
  const none: Filters = { title: '', kind: '', without_kind: '', stage: '', level: '', status: '', tags: '', sort: '' }
  const back = (filters: Partial<Filters>, level = 'acme') => filtersOf(viewOf({ ...none, ...filters }), level)
  it('say the same both ways', () => {
    for (const some of [{ kind: 'idea' }, { title: 'a b', sort: 'title' }, { level: 'tenant' }, { level: 'personal' }, { status: 'superseded', tags: 'a,b/c' }]) expect(back(some)).toEqual({ ...none, ...some })
  })
  it('are what the server finds the same documents by', () => { // its half: tests/unit/console/test_documents_screen.py
    for (const { list, view: its } of cases.same) {
      expect(viewOf({ ...none, ...list })).toEqual({ ...its, columns: [] })
      expect(filtersOf(its, 'acme')).toEqual({ ...none, ...list })
    }
  })
  it('one that names no level is of its own, as in a terminal; in Personal that is all there is', () => {
    const own: Pick<View, 'filter' | 'sort'> = { filter: { type: 'document' }, sort: null }
    expect([filtersOf(own, 'acme')?.level, filtersOf(own, 'personal')?.level]).toEqual(['tenant', ''])
    expect(back({ level: '' }, 'personal')).toEqual(none)
  })
  it('one that says active says what the list shows anyway', () => {
    expect(filtersOf({ filter: { type: ['document'], status: 'active', level: 'all' }, sort: null }, 'acme')).toEqual(none)
  })
})

describe('beside the list', () => {
  const thing = (id: string, more = {}) => ({ id, type: 'document', page: null, name: `Thing ${id}`, status: 'active', kind: 'note', gone: false, at: '2026-12-22T09:00:00+00:00', ...more })
  const card = (page: ShownPage) => page.the('aside.activity', '')
  const lines = (page: ShownPage) => page.all('aside.activity h2').map((head) => [head.textContent, ...[...head.nextElementSibling?.querySelectorAll('a') ?? []].map((one) => one.textContent)])
  const kept = (pins: object[], recent: object[] = []): Answers => ({ [`${AT}/pages`]: { pins, recent, all: recent.length } })

  it('stand what is pinned and what was opened last, of any type, each once', async () => {
    const [a, b, c] = [thing('A'), thing('B', { type: 'query', name: 'orders', kind: null }), thing('C', { kind: 'design' })]
    const page = await home(kept([a, b], [c]))
    expect(lines(page)).toEqual([['Pinned', 'Thing A', 'orders'], ['Opened last', 'Thing C']])
    expect(page.all<HTMLAnchorElement>('aside.activity a').map((one) => one.getAttribute('href'))).toEqual(['/l/acme/documents/A', '/l/acme/queries/orders', '/l/acme/design/C'])
    expect(card(page).textContent).toMatch(/orders\s*query/)
    expect(page.text).not.toContain('Recently changed')
  })
  it('stand Personal’s by their name with the mark of it, one that is archived with that word, and none that is gone', async () => {
    const page = await home(kept([thing('personal:P', { name: 'personal:Rust' }), thing('D', { status: 'archived' }), thing('G', { type: '-', name: '(gone)', status: 'missing', kind: null })], [thing('H', { type: '-', name: '(gone)', status: 'missing', kind: null })]))
    expect(lines(page)).toEqual([['Pinned', 'Rust', 'Thing D']])
    const [rust, archived] = page.all('aside.activity li')
    expect(rust?.querySelector('a')?.getAttribute('href')).toBe('/l/acme/documents/personal%3AP')
    expect([rust?.textContent?.includes('Personal'), archived?.textContent?.includes('archived')]).toEqual([true, true])
  })
  it('stands one that is gone for good with that word, which Ctrl+K has too', async () => {
    const page = await home(kept([thing('D', { status: 'archived', gone: true })]))
    const said = page.all('aside.activity li').map((one) => one.textContent?.replace(/\s+/g, ' ').trim())
    expect(said).toEqual([expect.stringMatching(/ gone$/)])
    await page.press('Ctrl+K')
    await settled()
    expect(page.the('[role=option]', 'Thing D').textContent).toContain('note · gone')
  })
  it('stands how to pin one while nothing is', async () => {
    const page = await home(kept([], [thing('A')]))
    expect(lines(page)).toEqual([['Pinned'], ['Opened last', 'Thing A']])
    expect(card(page).textContent).toContain('Nothing yet. Pin AltP on the page of a document')
  })
  it('stand all that are pinned, and eight of the things that were opened', async () => {
    const page = await home(kept(Array.from({ length: 12 }, (_, at) => thing(`P${at}`)), Array.from({ length: 20 }, (_, at) => thing(`R${at}`))))
    expect(lines(page).map((part) => part.length - 1)).toEqual([12, 8])
  })
  it('stands no page that is no thing, here or in Ctrl+K: the menu has those', async () => {
    const runs = { ...thing('R'), id: null, page: 'runs?status=failed', type: 'list', name: 'Runs: Failed' }
    const page = await home(kept([runs, thing('A')], [runs, thing('B')]))
    expect(lines(page)).toEqual([['Pinned', 'Thing A'], ['Opened last', 'Thing B']])
    await page.press('Ctrl+K')
    await settled()
    expect(page.all('[role=option]').filter((one) => /Runs: Failed/.test(one.textContent ?? ''))).toEqual([])
  })
  it('stand things that were opened before many pages that are none', async () => {
    const pages = [...Array.from({ length: 99 }, (_, at) => ({ ...thing(`R${at}`), id: null, page: `runs/R${at}`, type: 'run' })), thing('A')]
    const page = await home({ [`${AT}/pages`]: ({ query }: Asked) => ({ pins: [], recent: pages.slice(0, Number(query.limit ?? 20)), all: 100 }) })
    expect(lines(page)).toEqual([['Pinned'], ['Opened last', 'Thing A']])
  })
  it('Ctrl+K has each once too: what is pinned above, and under it the others that were opened', async () => {
    const page = await home(kept([thing('A')], [thing('B')]))
    await page.press('Ctrl+K')
    await settled()
    expect(page.all('[role=option]').map((one) => /Thing [AB]/.exec(one.textContent ?? '')?.[0]).filter(Boolean)).toEqual(['Thing A', 'Thing B'])
  })
  it('Ctrl+K has none that is gone either', async () => {
    const gone = thing('G', { type: '-', name: '(gone)', status: 'missing', kind: null })
    const page = await home(kept([gone, thing('A')], [gone, thing('B')]))
    await page.press('Ctrl+K')
    await settled()
    expect(page.all('[role=option]').filter((one) => /\(gone\)/.test(one.textContent ?? ''))).toEqual([])
    expect(page.the('[role=option]', 'Thing A')).toBeTruthy()
  })
})
