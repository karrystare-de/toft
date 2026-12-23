// Screen 4: search on a page of its own, with filters, and the operations that match too.
import { afterEach, describe, expect, it } from 'vitest'
import { REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const [FIRST] = REAL.search.artifacts
const hit = (name: string, more = {}) => ({ ...FIRST, id: `ID-${name}`, name, snippet: '', ...more })
const ANSWERS: Answers = { [`${LEVEL}/search`]: REAL.search, [`${LEVEL}/commands`]: { operations: REAL.operations } }
type Page = Awaited<ReturnType<typeof open>>
const search = (query = '', more: Answers = {}) => open(`/l/acme/search${query}`, { ...ANSWERS, ...more })
const names = (page: Page) => page.all('.result-name').map((e) => e.textContent)
const operations = (page: Page) => page.all('.commands a').map((e) => e.getAttribute('href')?.split('/').pop())
const said = (page: Page) => page.the('main [role=status]', '').textContent

describe('the search page', () => {
  it('shows each match with its type, its stage, where it is and why it matched', async () => {
    const page = await search('?text=sales')
    expect(page.of('/search').map((a) => a.query)).toEqual([{ text: 'sales', limit: '200', part: 'true' }]) // once
    const [card] = page.all('.result')
    expect(card?.textContent).toContain('building')
    expect(card?.textContent).toContain('acme')
    expect(card?.querySelector('.snippet')?.textContent).toBe('What the <b>sales</b> reports are made of.')
    expect(page.all('.result b')).toEqual([]) // a description's HTML is text
    expect(page.all('.result mark').map((e) => e.textContent)).toEqual(['sales', 'sales'])
    expect(page.link('sales').getAttribute('href')).toBe(`/l/acme/artifacts/${FIRST?.id}`)
    expect(said(page)).toContain('1 of 1 results at acme')
  })
  it('leads to the page made for what it found: a document’s, a task’s, else the artifact’s', async () => {
    const page = await search('?text=x', { [`${LEVEL}/search`]: { artifacts: ['document', 'task', 'scope'].map((type) => hit(type, { type })), more: false } })
    expect(page.all('.result-name').map((e) => e.getAttribute('href'))).toEqual(['/l/acme/documents/ID-document', '/l/acme/tasks/ID-task', '/l/acme/artifacts/ID-scope'])
  })
  it('narrows by a filter, and says how many each other value has', async () => {
    const all = [hit('a'), hit('b', { type: 'lake', stage: null }), hit('c', { type: 'lake', level: 'personal', read_only: true })]
    const page = await search('?text=x', { [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: all.filter((one) => !query.type || one.type === query.type), more: false }) })
    expect(names(page)).toEqual(['a', 'b', 'c'])
    await page.click(page.the('[aria-label=Filters] [aria-label=Type] label', 'lake'))
    expect(names(page)).toEqual(['b', 'c'])
    expect(page.the('[aria-label=Filters] [aria-label=Type] label', 'scope').textContent).toContain('1')
    expect(said(page)).toContain('2 of 3 results')
    expect(page.of('/search')).toHaveLength(2) // what matches without it was asked for already
    await page.press('Alt+X')
    expect(names(page)).toEqual(['a', 'b', 'c'])
    expect(location.search).toBe('?text=x')
  })
  it('a page that opens with a filter knows what matches without it too', async () => {
    const page = await search('?text=x&type=lake', { [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: query.type ? [hit('b', { type: 'lake' })] : [hit('a'), hit('b', { type: 'lake' })], more: false }) })
    expect(said(page)).toContain('1 of 2 results')
  })
  it('says that there are more than it shows', async () => {
    const page = await search('?text=x', { [`${LEVEL}/search`]: { artifacts: [hit('a'), hit('b', { stage: null })], more: true } })
    expect(said(page)).toContain('The best 2 results at acme')
    expect(page.the('[aria-label=Filters] [aria-label=Type] label', 'All').textContent).toContain('2')
  })
  it('has the stages in the order an artifact goes through them', async () => {
    const [first, second] = REAL.words.stages.slice(4) // by name they are the other way round
    const page = await search('?text=x', {
      [`${LEVEL}/search`]: { artifacts: [hit('a', { stage: second }), hit('b', { stage: second }), hit('c', { stage: first })], more: false },
      [`${LEVEL}/artifacts/words`]: REAL.words,
    })
    expect(page.all('[aria-label=Filters] [aria-label=Stage] label').map((e) => e.textContent)).toEqual(['All3', `${first}1`, `${second}2`])
  })
  it('sorts the newest first', async () => {
    const page = await search('?text=x', { [`${LEVEL}/search`]: { artifacts: [hit('old', { updated_at: '2026-01-01T00:00:00.000+00:00' }), hit('new', { updated_at: '2026-12-01T00:00:00.000+00:00' })], more: false } })
    expect(names(page)).toEqual(['old', 'new'])
    await page.click(page.the('[aria-label=Sort] label', 'Newest'))
    expect(names(page)).toEqual(['new', 'old'])
  })
  it('lists the operations beside, those that match once there is a text, and only them after a >', async () => {
    const page = await search()
    expect(operations(page)).toHaveLength(REAL.operations.length)
    expect(page.of('/search')).toEqual([])
    await page.type('Search everything', 'trash')
    expect(operations(page)).toEqual(['storage.trash'])
    await page.type('Search everything', '> vault')
    expect(operations(page)).toEqual(['vault.export'])
    expect(names(page)).toEqual([])
    expect(page.of('/search').map((a) => a.query.text)).toEqual(['trash'])
  })
  it('goes to the screens whose name matches, as Ctrl+K does', async () => {
    const page = await search('?text=runs')
    const [link, ...others] = page.all('.commands a').filter((e) => e.textContent?.startsWith('Go to'))
    expect([link?.textContent, link?.getAttribute('href'), others]).toEqual(['Go to Runs and jobsscreen 28', '/l/acme/runs', []])
    await page.fill('Search everything', '>runs')
    await later(1000)
    expect(page.all('.commands a').filter((e) => e.textContent?.startsWith('Go to'))).toEqual([])
    await page.fill('Search everything', '')
    await later(1000)
    expect(page.all('.commands a').filter((e) => e.textContent?.startsWith('Go to'))).toEqual([])
  })
  it('an answer that comes late never takes the place of a newer one', async () => {
    const waiting: Record<string, () => void> = {}
    const page = await search('', { [`${LEVEL}/search`]: ({ query }: Asked) => new Promise((done) => {
      waiting[String(query.text)] = () => done({ artifacts: [hit(`${query.text}-found`)], more: false })
    }) })
    await page.type('Search everything', 'or')
    expect(said(page)).toBe('Looking…')
    await page.type('Search everything', 'orders')
    waiting.orders?.()
    await settled()
    waiting.or?.()
    await settled()
    expect(names(page)).toEqual(['orders-found'])
  })
  it('says that nothing matches, and why', async () => {
    const none = { [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: query.type ? [] : [hit('a')], more: false }) }
    const page = await search('?text=x&type=lake', none)
    expect(page.the('.empty', '').textContent).toContain('Nothing matches with these filters')
    close()
    const other = await search('?text=zzz', { [`${LEVEL}/search`]: { artifacts: [], more: false } })
    expect(other.the('.empty', '').textContent).toContain('Nothing at acme contains “zzz”')
  })
  it('says a failure with its fix, not that nothing matches', async () => {
    const page = await search('?text=x', { [`${LEVEL}/search`]: refused(400, 'INVALID_PARAMS', 'no', 'Type less.') })
    expect(page.the('[role=alert]', '').textContent).toContain('Type less.')
    expect(page.all('.empty')).toEqual([])
  })
  it('back gives the results that were there at once', async () => {
    const page = await search('?text=sales')
    await page.click(page.link('sales'))
    page.answers[`${LEVEL}/search`] = () => new Promise(() => undefined)
    await page.press('Alt+ArrowLeft')
    expect(names(page)).toEqual(['sales'])
  })
})

it('in Global says how many match in each level, never which', async () => {
  const page = await open('/global/search', {
    '/api/levels/personal/search/matches': { artifacts: 1, more: false }, [`${LEVEL}/search/matches`]: { artifacts: 100, more: true },
    '/api/levels/borealis/search/matches': { artifacts: 0, more: false },
  })
  const levels = () => page.all('.level').map((e) => e.textContent)
  expect(levels()).toEqual(['PersonalSearch there', 'acmeSearch there', 'borealisSearch there'])
  await page.type('Search every level', 'orders')
  expect(levels()).toEqual(['Personal1 match', 'acme100 or more matches', 'borealis0 matches'])
  expect(page.of('/search')).toEqual([])
  expect(page.the('.level', 'acme').getAttribute('href')).toBe('/l/acme/search?text=orders')
})

it('nothing of one level shows in another right after it is left', async () => {
  const page = await search('?text=sales')
  await later(100)
  page.answers['/api/levels/borealis/search'] = () => new Promise(() => undefined)
  await page.press('Alt+3')
  expect(location.pathname).toBe('/l/borealis/search')
  await page.press('Ctrl+K')
  await page.fill('Search and commands', 'sales')
  await later(200)
  expect(page.all('.result, .palette-pick').map((e) => e.textContent).join()).not.toMatch(/scope|acme/)
})
