// Screen 29: the list of a level's artifacts, its filters, its saved views, and Global's counts.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, close, focused, later, open, refused, settled, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const ANSWERS: Answers = {
  [`${LEVEL}/artifacts`]: REAL.artifacts, [`${LEVEL}/artifacts/counts`]: REAL.artifact_counts,
  [`${LEVEL}/artifacts/words`]: REAL.words, [`${LEVEL}/views`]: REAL.views,
}
type Page = Awaited<ReturnType<typeof open>>
const list = (query = '', more: Answers = {}, text = '') => open(`/l/acme/artifacts${query}`, { ...ANSWERS, ...more }, text ? { text } : {})
const names = (page: Page) => page.all('.artifacts tbody a').map((e) => e.textContent)
const asked = (page: Page) => page.of('/artifacts').at(-1)?.query
const line = (name: string, more = {}) => ({ ...REAL.artifacts.artifacts[0], id: name, name, broken: false, ...more })

describe('the list', () => {
  it('shows the level’s artifacts and personal’s, with the columns of the design', async () => {
    const page = await list()
    expect(asked(page)).toEqual({ level: 'all', limit: '50' })
    expect(names(page)).toEqual(REAL.artifacts.artifacts.map((one) => one.name))
    const heads = page.all('th').map((e) => e.textContent?.replace(/[↑↓]|Enter/g, '').trim())
    expect(heads).toEqual(['Name', 'Type', 'Kind', 'Stage', 'Status', 'Classification', 'Tags', 'Links', 'Updated'])
    const sales = page.the('tbody tr', 'broken link')
    expect(sales.textContent).toContain('sales')
    expect(sales.textContent).toContain('building')
    const mine = page.the('tbody tr', 'personal:snippets')
    expect(mine.querySelector('.lock')).not.toBeNull()
    expect(mine.querySelector('a')?.getAttribute('href')).toMatch(/^\/l\/acme\/artifacts\/personal%3A/)
  })
  it('says how many there are by each filter, and one narrows it', async () => {
    const page = await list()
    await page.click(page.the('[aria-label=Filters] label', 'scope'))
    expect(location.search).toBe('?type=scope')
    expect(asked(page)).toMatchObject({ type: 'scope' })
    expect(page.of('/artifacts/counts').map((a) => a.query)).toContainEqual({ type: 'scope', level: 'all' })
    await page.click(page.button('#orders/eu'))
    expect(asked(page)).toMatchObject({ tags: 'orders/eu' })
    await page.press('Alt+X')
    expect(location.search).toBe('')
  })
  it('says over the list what the whole level has, whatever the filters', async () => {
    const none = { counts: [{ filter: 'total', value: null, artifacts: 0 }] }
    const page = await list('', { [`${LEVEL}/artifacts/counts`]: ({ query }: Asked) => (query.text ? none : REAL.artifact_counts) })
    const said = page.the('main h1 + .muted', '').textContent
    expect(said).toMatch(/^[1-9]\d* artifacts? in acme, plus [1-9]\d* from Personal/)
    expect(page.of('/artifacts/counts').filter(({ query }) => Object.keys(query).join() === 'level')).toHaveLength(1) // asked once for both
    await page.fill('Filter artifacts', 'zzzz')
    await later(500)
    expect(page.the('main h1 + .muted', '').textContent).toBe(said)
    close()
    const again = await list('', { [`${LEVEL}/artifacts/counts`]: page.answers[`${LEVEL}/artifacts/counts`] ?? {} }, 'zzzz')
    expect(again.the('main h1 + .muted', '').textContent).toBe(said)
  })
  it('says how many All is of a filter that not every artifact has, or nothing', async () => {
    const count = (page: Page, filter: string, value: string) =>
      page.the(`[aria-label=Filters] [aria-label=${filter}] label`, value).querySelector('.count')?.textContent
    const page = await list()
    expect(count(page, 'Stage', 'building')).toBe('1')
    expect(count(page, 'Stage', 'All')).toBe(String(REAL.artifact_counts.counts[0]?.artifacts))
    await page.click(page.the('[aria-label=Stage] label', 'building'))
    expect(count(page, 'Stage', 'All')).toBeUndefined()
  })
  it('shows no count before it is told one', async () => {
    const page = await list('?type=scope', { [`${LEVEL}/artifacts/counts`]: () => new Promise(() => undefined) })
    expect(page.all('[aria-label=Filters] .count')).toEqual([])
  })
  it.each([
    ['Alt+Y', 'type', 'scope'], ['Alt+S', 'stage', 'building'], ['Alt+L', 'level', 'tenant'], ['Alt+W', 'since', '1d'],
    ['Alt+U', 'status', 'superseded'],
  ])('%s goes to the filter %s, and the arrows pick', async (keys, filter, value) => {
    const page = await list()
    await page.press(keys)
    const on = document.activeElement as HTMLInputElement // the one picked: from it the browser's arrows go
    expect([on.type, on.checked]).toEqual(['radio', true])
    await page.click(page.all<HTMLInputElement>(`input[name="${on.name}"]`)[1] as HTMLElement)
    expect(new URLSearchParams(location.search).get(filter)).toBe(value)
  })
  it('a filter’s key goes to the value that is picked', async () => {
    const page = await list('?type=scope')
    await page.press('Alt+Y')
    expect((document.activeElement as HTMLInputElement).value).toBe('scope')
  })
  it('sorts by a column, the other way the second time, and says so to a reader', async () => {
    const page = await list()
    expect(page.the('th', 'Updated').getAttribute('aria-sort')).toBe('descending')
    await page.click(page.the('th button', 'Name'))
    expect(asked(page)).toMatchObject({ sort: 'name' })
    expect(page.the('th', 'Name').getAttribute('aria-sort')).toBe('ascending')
    await page.click(page.the('th button', 'Name'))
    expect(asked(page)).toMatchObject({ sort: '-name' })
  })
  it('shows other columns, kept in the address, with no question to the server', async () => {
    const page = await list()
    await page.press('Alt+O')
    const before = page.of('/artifacts').length
    await page.click(page.the('[aria-label="Columns to show"] label', 'Kind').querySelector('input') as HTMLElement)
    await page.click(page.the('[aria-label="Columns to show"] label', 'Module').querySelector('input') as HTMLElement)
    expect(page.all('th').map((e) => e.textContent).join()).not.toContain('Kind')
    expect(page.the('tbody tr', 'broken link').textContent).toContain('storage')
    expect(new URLSearchParams(location.search).get('columns')).toContain('module')
    expect(page.of('/artifacts')).toHaveLength(before)
  })
  it('gives more, and keeps them while it is asked again', async () => {
    const all = Array.from({ length: 130 }, (_, n) => line(`a${n}`))
    const page = await list('', { [`${LEVEL}/artifacts`]: ({ query }: Asked) => ({ artifacts: all.slice(0, Number(query.limit)), more: Number(query.limit) < 130 }) })
    expect(names(page)).toHaveLength(50)
    await page.press('Alt+M')
    expect(names(page)).toHaveLength(100)
    await later(30_000)
    expect(names(page)).toHaveLength(100)
    await page.press('Alt+M')
    expect(names(page)).toHaveLength(130)
    expect(page.text).not.toContain('More artifacts')
  })
  it('keeps its rows, each in its place, while it is asked again and when an answer fails', async () => {
    const page = await list()
    const row = page.the('tbody tr', 'broken link')
    await later(10_000)
    expect(page.the('tbody tr', 'broken link')).toBe(row) // not made anew
    page.answers[`${LEVEL}/artifacts`] = refused(503, 'LEVEL_BUSY', 'busy', 'Wait a moment.')
    await later(15_000)
    expect(page.the('tbody tr', 'broken link')).toBe(row)
    expect(page.the('[role=alert]', '').textContent).toContain('Wait a moment.')
  })
  it('names and tags are text, whatever they hold', async () => {
    const page = await list('', { [`${LEVEL}/artifacts`]: { artifacts: [line('<img src=x onerror=alert(1)>\u202egpj', { tags: '<b>x</b>' })], more: false } })
    expect(page.all('main img, .tag b')).toEqual([])
    expect(names(page)[0]).toContain('<img src=x')
    expect(names(page)[0]).not.toContain('\u202e')
  })
})

describe('with nothing to show', () => {
  const none = { [`${LEVEL}/artifacts`]: { artifacts: [], more: false } }
  it('says it is asking', async () => {
    const page = await list('', { [`${LEVEL}/artifacts`]: () => new Promise(() => undefined) })
    expect(page.the('main', '').textContent).toContain('Asking for the artifacts of acme…')
    expect(page.all('.empty')).toEqual([])
  })
  it('says what to do in a level that has none', async () => {
    const page = await list('', none)
    expect(page.the('.empty', '').textContent).toContain('No artifacts in acme yet')
    expect(page.link('Create a scope').getAttribute('href')).toBe('/l/acme/commands/storage.create')
  })
  it('says that the filters left none', async () => {
    const page = await list('', none, 'zzz')
    expect(page.the('.empty', '').textContent).toContain('No artifacts match these filters')
  })
  it('says a failure with its fix, and not that there are none', async () => {
    const page = await list('?sort=nmae', { [`${LEVEL}/artifacts`]: refused(400, 'INVALID_PARAMS', 'no column `nmae`', 'Did you mean `name`?') })
    expect(page.the('[role=alert]', '').textContent).toContain('Did you mean `name`?')
    expect(page.all('.empty')).toEqual([])
  })
})

describe('saved views', () => {
  /** A server that keeps views. */
  function keeping(...first: object[]) {
    const kept = new Map(first.map((view) => [(view as { name: string }).name, view]))
    const [views] = REAL.views.views
    const took = (body: unknown) => body as { name: string }
    /** Do it; an undo gives back what was there, unless it was changed since. */
    const doing = (name: string, to: object | null) => {
      const was = kept.get(name)
      if (to) kept.set(name, to)
      else kept.delete(name)
      return undoneBy(() => {
        if (kept.get(name) !== (to ?? undefined)) return refused(409, 'CHANGED_SINCE', `the view ${name} was changed since`, 'Change it.', { over: true })
        if (was) kept.set(name, was)
        else kept.delete(name)
        return {}
      }, { operation: 'artifacts.views' })
    }
    return {
      kept,
      answers: {
        [`${LEVEL}/views`]: () => ({ views: [...kept.values()], pins: [], recent: [] }),
        [`POST ${LEVEL}/views/save`]: ({ body }: Asked) => {
          const pinned = (kept.get(took(body).name) as { pinned?: boolean } | undefined)?.pinned ?? false
          return doing(took(body).name, { ...views, ...took(body), pinned })
        },
        [`POST ${LEVEL}/views/delete`]: ({ body }: Asked) => doing(took(body).name, null),
        [`POST ${LEVEL}/views/pin`]: ({ body }: Asked) => doing(took(body).name, { ...kept.get(took(body).name), pinned: true }),
        [`POST ${LEVEL}/views/unpin`]: ({ body }: Asked) => doing(took(body).name, { ...kept.get(took(body).name), pinned: false }),
      } as Answers,
    }
  }
  const view = (name: string, more = {}) => ({ name, filter: {}, columns: [], sort: null, pinned: false, artifacts: 1, ...more })
  const chips = (page: Page) => page.all('[aria-label="Views"] .chip-name').map((e) => e.textContent)
  const chip = (page: Page, name: string) => page.the('[aria-label="Views"] button:has(.chip-name)', name)
  async function save(page: Page, name: string): Promise<void> {
    await page.press('Alt+E')
    await page.fill('The view’s name', name)
    await page.press('Enter')
  }

  it('keep the filter, the columns and the sort, and give them back', async () => {
    const { kept, answers } = keeping()
    const page = await list('?type=scope&tags=orders,q3&sort=-name&columns=kind,tags', answers)
    await save(page, 'mine')
    expect(kept.get('mine')).toMatchObject({ filter: { type: 'scope', tags: 'orders,q3', level: 'all' }, columns: ['name', 'kind', 'tags'], sort: '-name' })
    expect(page.the('[role=status] , .notice', 'Saved the view').textContent).toContain('Saved the view mine')
    expect(focused()).toContain('Save current view')
    await page.click(page.button('All'))
    expect(location.search).toBe('')
    await page.click(chip(page, 'mine'))
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ type: 'scope', tags: 'orders,q3', sort: '-name', columns: 'kind,tags' })
    expect(chip(page, 'mine').getAttribute('aria-current')).toBe('true')
    expect(chip(page, 'mine').getAttribute('aria-pressed')).toBeNull() // pressing it again takes nothing back
    const steps = window.history.length
    await page.click(chip(page, 'mine'))
    expect(window.history.length).toBe(steps) // and is no step
  })
  it('one that shows everything does, whatever the list was left with', async () => {
    const all = view('everything', { filter: { level: 'all' }, pinned: true })
    const page = await list('?type=scope', { ...keeping(all).answers, [`${LEVEL}/screens/artifacts`]: { kept: { type: 'scope' }, names: {}, gone: [] } })
    for (const openIt of [
      () => page.click(chip(page, 'everything')),
      async () => { await page.press('Ctrl+K'); await settled(); await page.click(page.the('[role=option]', 'everything')) },
    ]) {
      await openIt()
      expect([location.pathname, location.search, page.all('.as-left').length]).toEqual(['/l/acme/artifacts', '', 0])
      await page.click(page.link('Vault'))
    }
  })
  it('one with words of its own opens with them, and puts them in no address', async () => {
    const words = view('found', { filter: { text: 'zebra', name: 'cross*', type: 'scope', level: 'all' }, pinned: true })
    const page = await list('?type=scope', keeping(words).answers) // the view's own address
    const seen = addressesSeen()
    for (const openIt of [
      () => page.click(chip(page, 'found')),
      async () => { await page.press('Ctrl+K'); await settled(); await page.click(page.the('[role=option]', 'found')) },
    ]) {
      await openIt()
      expect([location.search, window.history.state.typed]).toEqual(['?type=scope', { text: 'zebra', name: 'cross*' }])
      expect(page.of('/artifacts').at(-1)?.query).toMatchObject({ text: 'zebra', name: 'cross*', type: 'scope' })
      expect(chip(page, 'found').getAttribute('aria-current')).toBe('true')
      await page.click(page.link('Artifacts')) // in the navigation: with what was picked, and none of the words
      expect([location.search, window.history.state.typed]).toEqual(['?type=scope', undefined])
    }
    expect(seen()).not.toMatch(/zebra|cross/)
    vi.restoreAllMocks()
  })
  it('one that is open is pinned and deleted by its keys, each with an Undo', async () => {
    const { kept, answers } = keeping(view('q3', { filter: { text: 'q3', level: 'all' } }))
    const page = await list('', answers, 'q3')
    await page.press('Alt+P')
    expect(kept.get('q3')).toMatchObject({ pinned: true })
    await page.press('Alt+Z')
    expect(kept.get('q3')).toMatchObject({ pinned: false })
    await later(500) // two in one go are one
    await page.press('Delete')
    expect([kept.size, chips(page)]).toEqual([0, []])
    await page.press('Alt+Z')
    expect(kept.get('q3')).toMatchObject({ filter: { text: 'q3', level: 'all' } })
    expect(chips(page)).toEqual(['q3'])
  })
  it('deleting one leaves the focus beside where it was', async () => {
    const page = await list('', keeping(view('q3', { filter: { text: 'q3', level: 'all' } })).answers, 'q3')
    page.button('Delete it').focus()
    await page.click(page.button('Delete it'))
    expect(chips(page)).toEqual([])
    expect(focused()).toContain('Save current view')
  })
  it.each([['Alt+P', 'pin'], ['Delete', 'delete']])('changes once for two quick presses, and keeps its Undo (%s)', async (keys, what) => {
    const { answers } = keeping(view('q3', { filter: { text: 'q3', level: 'all' } }))
    const page = await list('', answers, 'q3')
    void page.press(keys)
    await page.press(keys)
    await later(60)
    await page.press(keys)
    expect(page.of(`/views/${what}`, 'POST')).toHaveLength(1)
    expect(page.of('/views/unpin', 'POST')).toHaveLength(0)
    expect(page.the('.notice', '').textContent).toContain('Undo')
  })
  it('Undo of one saved again gives the one before', async () => {
    const { kept, answers } = keeping(view('mine', { filter: { type: 'lake' }, pinned: true }))
    const page = await list('?type=scope', answers)
    await save(page, 'mine')
    expect(kept.get('mine')).toMatchObject({ filter: { type: 'scope', level: 'all' } })
    await page.press('Alt+Z')
    expect(kept.get('mine')).toMatchObject({ filter: { type: 'lake' }, pinned: true })
  })
  it('Undo changes nothing when the view was changed since, and says so', async () => {
    const { kept, answers } = keeping()
    const page = await list('?type=scope', answers)
    await save(page, 'mine')
    kept.set('mine', view('mine', { filter: { type: 'lake' } })) // in a notebook, meanwhile
    await page.press('Alt+Z')
    expect(kept.get('mine')).toMatchObject({ filter: { type: 'lake' } })
    expect(page.text).toContain('The view mine was changed since')
  })
  it('one this toft can’t run says ?, and the others show', async () => {
    const { answers } = keeping(view('old', { artifacts: null }), view('new'))
    const page = await list('', answers)
    expect(chip(page, 'old').textContent).toContain('?')
    expect(chips(page)).toHaveLength(2)
  })
})

describe('the ready-made views', () => {
  const of = (page: Page) => page.all('[aria-label="Views"] .ready').map((e) => e.textContent?.replace(/\s+/g, ' ').replace(/ ?Enter/, '').trim())
  const counts = ({ query }: Asked) => {
    const total = query.broken ? 2 : query.since ? 5 : REAL.artifact_counts.counts[0]?.artifacts
    return { counts: [{ filter: 'total', value: null, artifacts: total }, ...REAL.artifact_counts.counts.slice(1)] }
  }
  it('are those of the design, each with how many it shows', async () => {
    const page = await list('?type=lake', { [`${LEVEL}/artifacts/counts`]: counts })
    expect(of(page)).toEqual(['All 4', 'Building 1', 'Lake tables 0', 'Changed this week 5', 'Broken links 2'])
  })
  it.each([
    ['Building', '?stage=building'], ['Lake tables', '?type=lake_table'], ['Changed this week', '?since=7d'], ['Broken links', '?broken=true'],
    ['All', ''],
  ])('%s narrows the list, and says that it is the one shown', async (name, address) => {
    const page = await list('', { [`${LEVEL}/artifacts/counts`]: counts }, 'q3')
    await page.click(page.the('[aria-label="Views"] .ready', name))
    expect(location.search).toBe(address)
    expect(page.all('[aria-label="Views"] [aria-current=true]').map((e) => e.textContent)).toHaveLength(1)
    expect(page.the('[aria-label="Views"] [aria-current=true]', '').textContent).toContain(name)
  })
})

it('broken links alone are a filter, which a view keeps, and their button leads to what Doctor found of them', async () => {
  const page = await list('?type=scope')
  await page.press('Alt+B')
  expect(asked(page)).toMatchObject({ type: 'scope', broken: 'true' })
  expect(page.button('With a broken link').getAttribute('aria-pressed')).toBe('true')
  await page.press('Alt+E')
  await page.fill('The view’s name', 'torn')
  await page.press('Enter')
  expect(page.of('/views/save', 'POST')[0]?.body).toMatchObject({ filter: { type: 'scope', broken: 'true', level: 'all' } })
  await page.press('Alt+B')
  expect(location.search).toBe('?type=scope')
  expect(page.link('Broken links in Doctor').getAttribute('href')).toBe('/l/acme/storage/doctor?of=artifacts')
})

it('in Global says how many each level has, and never a name', async () => {
  const counts = (artifacts: number) => ({ counts: [{ filter: 'total', value: null, artifacts }] })
  const page = await open('/global/artifacts', {
    [`${LEVEL}/artifacts/counts`]: counts(1), '/api/levels/borealis/artifacts/counts': counts(0), '/api/levels/personal/artifacts/counts': counts(7),
  })
  expect(page.all('.level').map((e) => e.textContent)).toEqual(['Personal7 artifacts', 'acme1 artifact', 'borealis0 artifacts'])
  expect(page.of('/artifacts')).toEqual([])
  await page.click(page.the('.level', 'acme'))
  await settled()
  expect(location.pathname).toBe('/l/acme/artifacts')
})
