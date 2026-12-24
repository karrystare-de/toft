// "Use here": the button on each page that shows something of personal's in a tenant, the box that
// takes the copy, and what the copy's page says of the original.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { artifactOf, REAL } from './answers'
import { type Answers, type Asked, close, focused, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const AT = '/api/levels/acme'
const { use: said } = REAL
const FETCH = said.look.from
const theirs = { ...REAL.preset, id: FETCH, name: 'personal:fetch-rates' }
const PRESET: Answers = {
  [`${AT}/presets/personal%3Afetch-rates`]: theirs, [`POST ${AT}/use/look`]: said.look, [`POST ${AT}/use`]: said.copy,
  [`${AT}/presets/fetch-rates`]: { ...theirs, id: said.copy.id, name: 'fetch-rates' },
}
const openPreset = (more: Answers = {}) => open('/l/acme/presets/personal%3Afetch-rates', { ...PRESET, ...more })
const box = (page: ShownPage) => page.the('dialog[open]', '')
const field = (page: ShownPage) => page.all<HTMLInputElement>('dialog[open] input')[0]
const copies = (page: ShownPage) => page.of('/use', 'POST').map(({ body }) => body)
const notice = (page: ShownPage) => page.all('.notice').map((e) => e.textContent?.replace(/\s+/g, ' ')).join()
const isOff = (page: ShownPage, name: string) => page.button(name).getAttribute('aria-disabled') === 'true'
/** An answer that comes when the test says so. */
function slow(): { answer: (asked: Asked) => Promise<unknown>; come: (value: unknown) => Promise<void> } {
  let come: (value: unknown) => void = () => undefined
  const coming = new Promise((resolve) => { come = resolve })
  return { answer: () => coming, come: async (value) => { come(value); await settled() } }
}

describe('the box', () => {
  it('says what a copy would be before there is one, and opens the copy once it is there', async () => {
    const page = await openPreset()
    await page.press('Alt+U')
    expect(page.of('/use/look', 'POST').map(({ body }) => body)).toEqual([{ of: FETCH }])
    expect(copies(page)).toEqual([])
    expect(box(page).getAttribute('aria-label')).toBe('Use personal:fetch-rates in acme')
    const text = box(page).textContent ?? ''
    expect(text).toContain('acme gets its own preset, a copy of Personal’s')
    expect(text).toContain('It names what acme doesn’t have, and that does not come along:')
    expect(page.link('Personal has one').getAttribute('href')).toBe('/l/acme/queries/personal%3Arates')
    expect(text).toContain('the profile bank: toft --tenant acme vault add bank --platform PLATFORM')
    expect(text).toContain('toft --tenant acme use personal:fetch-rates')
    expect([field(page)?.value, document.activeElement]).toEqual(['fetch-rates', field(page)])
    await page.press('Enter')
    expect(copies(page)).toEqual([{ of: FETCH, to: 'fetch-rates' }])
    expect(window.location.pathname).toBe('/l/acme/presets/fetch-rates')
    expect(page.all('dialog')).toEqual([])
    expect(notice(page)).toContain('Copied personal:fetch-rates into acme as fetch-rates (tenant.use_here).')
    expect(notice(page)).toContain('the copy names what acme doesn\'t have: the query rates, the profile bank')
  })
  it('begins with a free name when its own is taken, and says which copies there are', async () => {
    const page = await openPreset({ [`POST ${AT}/use/look`]: said.again })
    await page.press('Alt+U')
    expect(field(page)?.value).toBe('fetch-rates-2')
    expect(box(page).textContent).toContain('acme has a preset named fetch-rates already: fetch-rates-2 is free.')
    expect(box(page).textContent).toContain('acme has a copy of it already')
    expect(page.the('dialog a', 'fetch-rates').getAttribute('href')).toBe('/l/acme/presets/fetch-rates')
    expect(box(page).textContent).toContain('use personal:fetch-rates --to fetch-rates-2')
    await page.press('Enter')
    expect(copies(page)).toEqual([{ of: FETCH, to: 'fetch-rates-2' }])
  })
  it('shows why there is no copy beside the name, which stays as it was typed', async () => {
    const page = await openPreset({ [`POST ${AT}/use`]: () => refused(409, said.taken.error.code, said.taken.error.message, said.taken.error.hint ?? '') })
    await page.press('Alt+U')
    await page.fill('Its name here', '  mine ')
    await page.press('Enter')
    expect(copies(page)).toEqual([{ of: FETCH, to: 'mine' }])
    expect(page.the('dialog .error', 'USE_NAME_TAKEN').textContent).toContain('fetch-rates-2 is free.')
    expect(field(page)?.value).toBe('  mine ')
    page.answers[`POST ${AT}/use`] = { ...said.copy, name: 'mine' }
    await vi.advanceTimersByTimeAsync(500)
    await page.press('Enter')
    expect(copies(page)).toHaveLength(2)
    expect(window.location.pathname).toBe('/l/acme/presets/mine')
  })
  it('copies nothing before it is known what that would be, and keeps what was typed meanwhile', async () => {
    const look = slow()
    const page = await openPreset({ [`POST ${AT}/use/look`]: look.answer })
    await page.press('Alt+U')
    expect(box(page).textContent).toContain('Looking at what it names…')
    await page.fill('Its name here', 'mine')
    await page.press('Enter')
    expect(copies(page)).toEqual([])
    await look.come(said.again)
    expect(field(page)?.value).toBe('mine')
    expect(isOff(page, 'Copy it into acme')).toBe(false)
    await page.fill('Its name here', '  ')
    expect(isOff(page, 'Copy it into acme')).toBe(true)
  })
  it('copies nothing that the tenant would refuse, or that can’t be looked at', async () => {
    const page = await openPreset({ [`POST ${AT}/use/look`]: { ...said.look, problem: 'no such operation' } })
    await page.press('Alt+U')
    expect(page.the('dialog .error', 'COPY_REFUSED').textContent).toContain('acme would not take it: no such operation')
    await page.press('Enter')
    await page.press('Escape')
    expect(focused()).toContain('Use here')
    page.answers[`POST ${AT}/use/look`] = () => refused(409, 'USE_NOT_ACTIVE', 'it is archived', 'Make it active again first.')
    await page.click(page.button('Use here'))
    expect(page.the('dialog .error', 'USE_NOT_ACTIVE').textContent).toContain('Make it active again first.')
    await page.press('Enter')
    expect(copies(page)).toEqual([])
  })
  it('makes one copy of two quick presses', async () => {
    const copy = slow()
    const page = await openPreset({ [`POST ${AT}/use`]: copy.answer })
    await page.press('Alt+U')
    await page.press('Enter')
    await page.press('Enter')
    await page.click(page.button('Copy it into acme'))
    expect(copies(page)).toHaveLength(1)
    await copy.come(said.copy)
    expect(window.location.pathname).toBe('/l/acme/presets/fetch-rates')
  })
  it('that was closed meanwhile takes the reader nowhere, and a notice says what came of it', async () => {
    const copy = slow()
    const page = await openPreset({ [`POST ${AT}/use`]: copy.answer })
    await page.press('Alt+U')
    await page.press('Enter')
    await page.press('Escape')
    await page.press('Alt+U') // another one, which the answer of the first must leave alone
    await copy.come(said.copy)
    expect(window.location.pathname).toBe('/l/acme/presets/personal%3Afetch-rates')
    expect(page.all('dialog[open]')).toHaveLength(1)
    expect(notice(page)).toContain('Copied personal:fetch-rates into acme')
    await page.press('Escape')
    await page.press('Alt+D')
    expect(window.location.pathname).toBe('/l/acme/presets/fetch-rates')
  })
  it('that was closed says in a notice why there is no copy', async () => {
    const copy = slow()
    const page = await openPreset({ [`POST ${AT}/use`]: copy.answer })
    await page.press('Alt+U')
    await page.press('Enter')
    await page.press('Escape')
    await copy.come(refused(409, 'USE_NAME_TAKEN', 'the name is taken', 'Type another name.'))
    expect(notice(page)).toContain('personal:fetch-rates was not copied: the name is taken')
  })
  it('is taken back with Undo, which archives the copy and goes back to the original', async () => {
    const page = await openPreset({ [`POST ${AT}/artifacts/${said.copy.id}/status`]: {} })
    await page.press('Alt+U')
    await page.press('Enter')
    await page.press('Alt+Z')
    expect(page.of(`${said.copy.id}/status`, 'POST').map(({ body }) => body)).toEqual([{ status: 'archived' }])
    expect(window.location.pathname).toBe('/l/acme/presets/personal%3Afetch-rates')
  })
})

describe('the button', () => {
  const query = { ...REAL.queries.query['personal:days'] }
  const linked = artifactOf('linked')
  const one = (type: string, more = {}) => ({ ...linked, artifact: { ...linked.artifact, id: 'personal:X', name: 'personal:x', type, ...more } })
  const artifact = (type: string, more = {}) => open('/l/acme/artifacts/personal%3AX', { [`${AT}/artifacts/personal%3AX`]: one(type, more), [`${AT}/artifacts/words`]: REAL.words, [`POST ${AT}/use/look`]: said.look })
  const document = { ...REAL.documents.document, id: 'personal:P', level: 'personal', title: 'personal:House rules', read_only: true }
  const openDocument = (more: Answers = {}) => open('/l/acme/documents/personal%3AP', {
    [`${AT}/documents/personal%3AP`]: document, [`${AT}/documents/words`]: REAL.documents.words, [`${AT}/documents/personal%3AP/versions`]: { versions: REAL.documents.versions.versions, more: true },
    [`${AT}/artifacts/personal%3AP`]: linked, [`POST ${AT}/use/look`]: { ...said.look, type: 'document', name: 'House rules', revision: '3', names: [] }, [`POST ${AT}/use`]: said.document, ...more,
  })

  it('is on a query’s page', async () => {
    const page = await open('/l/acme/queries/personal%3Adays', { [`${AT}/query/personal%3Adays`]: query, [`POST ${AT}/use/look`]: { ...said.look, type: 'query', name: 'days', revision: '1', names: [] }, [`POST ${AT}/use`]: { ...said.query, name: 'days' } })
    await page.press('Alt+U')
    expect(page.of('/use/look', 'POST')[0]?.body).toEqual({ of: query.query.id })
    expect(query.query.id).toMatch(/^personal:/)
    expect(box(page).textContent).toContain('(rev 1)')
    await page.press('Enter')
    expect(window.location.pathname).toBe('/l/acme/queries/days')
  })
  it('is on a document’s page, beside the keys of its panels', async () => {
    const page = await openDocument()
    await page.press('Alt+I')
    expect(page.button('Older versions').getAttribute('aria-keyshortcuts')).toBe('Alt+N')
    await page.press('Alt+U')
    expect(box(page).textContent).toContain('(version 3)')
    expect(field(page)?.labels?.[0]?.textContent).toBe('Its title here')
    expect(box(page).textContent).toContain('toft --tenant acme use personal:P')
    await page.press('Enter')
    expect(copies(page)).toEqual([{ of: 'personal:P', to: 'House rules' }])
    expect(window.location.pathname).toBe(`/l/acme/documents/${said.document.id}`)
  })
  it('opens the copy of a design on the page of a design', async () => {
    const page = await openDocument({ [`${AT}/documents/personal%3AP`]: { ...document, kind: 'design' }, [`${AT}/designs/personal%3AP`]: REAL.designs.design })
    await page.press('Alt+U')
    await page.press('Enter')
    expect(window.location.pathname).toBe(`/l/acme/design/${said.document.id}`)
  })
  it('is on the artifact’s page of each type that is copied, and of no other', async () => {
    for (const type of ['query', 'pipeline', 'preset', 'document']) {
      expect(isOff(await artifact(type), 'Use here')).toBe(false)
      close()
    }
    for (const type of ['project', 'task', 'lake_table', 'scope']) {
      const page = await artifact(type)
      expect(page.text).toContain('Personal · read-only in acme.')
      expect(page.all('button').map((button) => button.textContent).join()).not.toContain('Use here')
      close()
    }
  })
  it('can’t be pressed for what is archived, or in a tenant that is', async () => {
    let page = await artifact('preset', { status: 'archived' })
    expect(isOff(page, 'Use here')).toBe(true)
    await page.press('Alt+U')
    expect(page.of('/use/look', 'POST')).toEqual([])
    close()
    page = await openPreset({ '/api/start': { ...START, levels: START.levels.map((level) => (level.name === 'acme' ? { ...level, status: 'archived' } : level)) } })
    expect(page.button('Use here').textContent).toContain('tenant unarchive acme')
    await page.press('Alt+U')
    expect(page.all('dialog')).toEqual([])
  })
  it('is on nothing at the Personal level, nor on what is the tenant’s own', async () => {
    const at = '/api/levels/personal'
    let page = await open('/l/personal/presets/fetch-rates', { [`${at}/presets/fetch-rates`]: { ...theirs, name: 'fetch-rates' } })
    expect(page.text).not.toContain('Use here')
    expect(page.of(`/made-from/${FETCH}`)).toEqual([])
    close()
    page = await open('/l/acme/presets/fetch-rates', PRESET)
    expect(page.text).not.toContain('Use here')
  })
})

describe('the page of a copy', () => {
  const orders = REAL.queries.query.orders
  const show = (original: object | null, more: Answers = {}) => open('/l/acme/queries/orders', { [`${AT}/query/orders`]: orders, [`${AT}/made-from/${orders.query.id}`]: { original }, ...more })
  const line = (page: ShownPage) => page.the('.small', 'Copied from').textContent?.replace(/\s+/g, ' ').trim()

  it('says what it was made of, and at which revision', async () => {
    const page = await show(said.of_unchanged.original)
    expect(line(page)).toBe('Copied from personal:rates, rev 1.')
    expect(page.link('personal:rates').getAttribute('href')).toBe('/l/acme/queries/personal%3Arates')
  })
  it('says that the original has changed, with the way to what changed', async () => {
    const page = await show(said.of_query.original)
    expect(line(page)).toBe('Copied from personal:rates, rev 1. It changed there since, and this copy stays as it is: see the change.')
    expect(page.link('see the change').getAttribute('href')).toBe('/l/acme/queries/personal%3Arates?tab=revisions&from=1&to=2')
  })
  it('compares the versions of a document where it is', async () => {
    const { original } = said.of_document
    const id = REAL.documents.document.id
    const page = await open(`/l/acme/documents/${id}`, {
      [`${AT}/documents/${id}`]: REAL.documents.document, [`${AT}/documents/words`]: REAL.documents.words, [`${AT}/made-from/${id}`]: said.of_document,
      [`${AT}/documents/${encodeURIComponent(original?.id ?? '')}/diff`]: REAL.documents.diff,
    })
    await page.click(page.button('See the change'))
    expect(page.the('dialog[open]', '').getAttribute('aria-label')).toBe('personal:House rules: version 1 → version 2')
    expect(page.of('/diff').map(({ query }) => query)).toEqual([{ a: '1', b: '2', context: '0' }])
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
  })
  it('says when a preset of personal’s was saved again, and what became of one that is put away or gone', async () => {
    const preset = said.of_preset.original
    let page = await show({ ...preset, newest: '2026-12-22T15:00:00.000+00:00', changed: true })
    expect(line(page)).toMatch(/It changed there since, and this copy stays as it is: as it was saved .+/)
    close()
    page = await show({ ...said.of_query.original, status: 'archived', newest: null, changed: false })
    expect(line(page)).toContain('That one is archived now.')
    expect(page.link('personal:rates').getAttribute('href')).toBe(`/l/acme/artifacts/${encodeURIComponent(said.of_query.original?.id ?? '')}`)
    close()
    page = await show({ ...said.of_query.original, type: null, name: null, status: 'missing', newest: null, changed: false })
    expect(line(page)).toBe('Copied from something of Personal’s that is gone now.')
  })
  it('of nothing says nothing, and personal’s is not asked for', async () => {
    const page = await show(null)
    expect(page.text).not.toContain('Copied from')
    close()
    const theirs = await open('/l/acme/queries/personal%3Adays', { [`${AT}/query/personal%3Adays`]: REAL.queries.query['personal:days'] })
    expect(theirs.asked.filter(({ path }) => path.includes('/made-from/'))).toEqual([])
  })
})
