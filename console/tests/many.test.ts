// One change to all that is ticked, on the Knowledge home and on Artifacts: it is of those that their reader
// sees ticked and of no other, whatever the server says meanwhile, and one Undo is of all of it.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { hide, tell } from '../src/notices'
import type { Answer } from '../src/screens/artifacts/many'
import { REAL } from './answers'
import { keeping, view } from './keptviews'
import { type Answers, type Asked, close, focused, later, open, refused, settled, type ShownPage, undoneBy } from './page'

const { documents: DOCS } = REAL
const AT = '/api/levels/acme'
const [FIRST] = DOCS.list.documents
const [SCOPE] = REAL.artifacts.artifacts
afterEach(close)

type Line = NonNullable<typeof FIRST>
const doc = (title: string, more: Partial<Line> = {}): Line => ({ ...FIRST as Line, id: title, title, kind: 'note', state: null, tags: [], updated: 'T1', ...more })
/** A level whose documents may change, and what was asked for many of them. `leaves`: those it leaves, and why. */
function serving(first: Line[], more: Answers = {}, leaves: Record<string, string> = {}) {
  let lines = first
  const did: { what: string; body: Record<string, unknown> }[] = []
  const many = (what: string) => ({ body }: Asked) => {
    const { dry_run: dry, docs, ids, seen, tags = [], kind } = body as { dry_run?: boolean; docs?: string[]; ids?: string[]; seen: Record<string, string>; tags?: string[]; kind?: string }
    const its = (docs ?? ids ?? []).map((id) => {
      const line = lines.find((one) => one.id === id)
      const why = leaves[id] ?? (!line ? 'gone' : line.updated === seen[id] ? null : 'changed meanwhile')
      const [was, now] = what === 'kind' ? [line?.kind ?? null, kind ?? null] : [line?.tags.join(', ') ?? null, [...line?.tags ?? [], ...tags].join(', ')]
      return { id, name: line?.title ?? null, title: line?.title ?? null, was, tags: now, kind: now, status: 'archived', changes: !why && (what === 'archive' || was !== now), why }
    })
    const [changed, left] = [its.filter((one) => one.changes).length, its.filter((one) => one.why).length]
    const answer: Answer = { changed, left, unchanged: its.length - changed - left, [docs ? 'documents' : 'artifacts']: its }
    if (dry) return answer
    did.push({ what, body: body as Record<string, unknown> })
    const before = lines
    lines = lines.filter((line) => what !== 'archive' || !its.some((one) => one.id === line.id && one.changes))
      .map((line) => (its.some((one) => one.id === line.id && one.changes) ? { ...line, updated: 'T9', ...(what === 'kind' ? { kind: kind ?? '' } : { tags: [...line.tags, ...tags] }) } : line))
    return { ...answer, ...(changed ? undoneBy(() => { lines = before; return {} }) : { runs_made: undefined }) }
  }
  const answers: Answers = {
    [`${AT}/documents/words`]: DOCS.words, [`${AT}/documents`]: () => ({ documents: lines, more: false, warnings: [] }), [`${AT}/documents/texts`]: { documents: [], more: false },
    [`${AT}/artifacts/counts`]: REAL.artifact_counts,
    ...Object.fromEntries(['tag', 'untag', 'archive', 'kind'].map((what) => [`POST ${AT}/many/${what}`, many(what)])), ...more,
  }
  return { answers, did, turn: (to: (line: Line) => Line | null) => { lines = lines.flatMap((line) => to(line) ?? []) } }
}
const three = () => [doc('One', { tags: ['orders'] }), doc('Two'), doc('Three', { kind: 'idea', tags: ['orders', 'q3'] })]
const show = (level: ReturnType<typeof serving>, at = 'knowledge') => open(`/l/acme/${at}`, level.answers)
const tick = (page: ShownPage, name: string) => page.click(page.the('input[type=checkbox]', name))
const ticked = (page: ShownPage) => page.all<HTMLInputElement>('td.tick input').filter((one) => one.checked).map((one) => one.getAttribute('aria-label')?.replace('Select ', ''))
const bar = (page: ShownPage) => page.all('.many-bar').map((one) => one.querySelector('[role=status]')?.textContent)
const notice = (page: ShownPage) => page.all('.notice').map((one) => one.textContent?.replace(/\s+/g, ' ')).join()
const TAGS = 'Tags to add, with commas between'
/** The list is read again, as every ten seconds. */
const again = () => later(11_000)

describe('what is ticked', () => {
  it('is said, and gets its tags in one change with one Undo; nothing is ticked after it', async () => {
    const level = serving(three())
    const page = await show(level)
    expect(bar(page)).toEqual([])
    page.the('input[type=checkbox]', 'Select Two').focus()
    await tick(page, 'Select Two')
    await tick(page, 'Select Three')
    expect(bar(page)).toEqual(['2 documents selected'])
    await page.press('Alt+G')
    await page.fill(TAGS, '#q4, orders/eu')
    await page.press('Ctrl+Enter')
    expect(level.did).toEqual([{ what: 'tag', body: { ids: ['Two', 'Three'], seen: { Two: 'T1', Three: 'T1' }, tags: ['q4', 'orders/eu'] } }])
    expect(notice(page)).toContain('Tagged 2 documents with #q4, #orders/eu (artifacts.tag_many).')
    expect([bar(page), ticked(page)]).toEqual([[], []])
    expect(page.the('.documents tbody tr', 'Two').textContent).toContain('#q4')
    await page.press('Alt+Z')
    expect(page.the('.documents tbody tr', 'Two').textContent).not.toContain('#q4')
  })
  it('is ticked with Space in its row, and its reader is there again after the change', async () => {
    const page = await show(serving(three()))
    page.link('Two').focus()
    await page.press(' ')
    expect(ticked(page)).toEqual(['Two'])
    await page.press('Alt+G')
    await page.fill(TAGS, 'q4')
    await page.press('Enter')
    expect(notice(page)).toContain('Tagged “Two” with #q4')
    expect(document.activeElement?.closest('tr')?.dataset.row).toBe('Two')
  })
  it('is brought clear of the bar when it was ticked at the foot of the window, with the mouse too', async () => {
    const page = await show(serving(three()))
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) { return this.matches('.many-bar') ? 96 : 0 })
    const seen: [string | undefined, string][] = []
    HTMLElement.prototype.scrollIntoView = function (this: HTMLElement, how) {
      seen.push([this.dataset.row, page.the('.page', '').style.getPropertyValue('--foot')])
      expect(how).toMatchObject({ block: 'nearest' })
    }
    try {
      await tick(page, 'Select Three')
      expect(seen).toEqual([['Three', '96px']])
      await tick(page, 'Select every document shown') // these are not one place to go to
      await tick(page, 'Select One')
      expect(seen).toHaveLength(1)
      await page.press('Alt+C')
      expect(page.the('.page', '').style.getPropertyValue('--foot')).toBe('')
    } finally {
      Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
      vi.restoreAllMocks()
    }
  })
  it('has the notice that was there before it make way', async () => {
    const page = await show(serving(three()))
    const at = (top: number) => ({ top, bottom: top + 40, left: 0, right: 500 }) as DOMRect
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return this.matches('.notice') ? at(this.parentElement?.classList.contains('up') ? 60 : 700) : at(this.matches('.many-bar') ? 710 : -900)
    })
    const isUp = () => page.the('.notice-place', '').classList.contains('up')
    try {
      tell('Copied')
      await settled()
      expect(isUp()).toBe(false)
      await tick(page, 'Select Three')
      expect(isUp()).toBe(true)
    } finally {
      hide()
      vi.restoreAllMocks()
    }
  })
  it('is none of them any more with Select none, whose reader is at their row again', async () => {
    const page = await show(serving(three()))
    page.link('Two').focus()
    await page.press(' ')
    await page.press('Alt+G')
    await page.press('Alt+C')
    expect([ticked(page), bar(page)]).toEqual([[], []])
    expect(document.activeElement?.closest('tr')?.dataset.row).toBe('Two')
  })
  it('is nothing any more with other filters, and stays with another order', async () => {
    const page = await show(serving(three()))
    await tick(page, 'Select every document shown')
    await page.click(page.the('thead button', 'Title'))
    expect(ticked(page)).toEqual(['One', 'Two', 'Three'])
    await page.fill('Filter documents', 't')
    await later(500)
    expect([ticked(page), bar(page)]).toEqual([[], []])
  })
  it('is there again when its reader looked at one of them and comes back', async () => {
    const page = await show(serving(three()))
    await tick(page, 'Select Two')
    await page.click(page.the('.crumbs a, nav a', 'Vault'))
    expect(bar(page)).toEqual([])
    window.history.back()
    await later(100)
    expect(ticked(page)).toEqual(['Two'])
  })
  it('and so it is when they had put the list in another order first', async () => {
    const page = await show(serving(three()))
    await tick(page, 'Select Two')
    await page.click(page.the('thead button', 'Title'))
    await page.click(page.the('.crumbs a, nav a', 'Vault'))
    window.history.back()
    await later(100)
    expect(ticked(page)).toEqual(['Two'])
  })
  it('can’t be what is Personal’s, nor anything in a level that takes no changes, nor what is in the trash', async () => {
    let page = await show(serving([...three(), doc('personal:Mine', { id: 'personal:P', level: 'personal' })]))
    const mine = page.the('input[type=checkbox]', 'Mine') as HTMLInputElement
    expect([mine.disabled, mine.title]).toEqual([true, 'Personal’s is read-only in acme'])
    await tick(page, 'Select every document shown')
    expect(ticked(page)).toEqual(['One', 'Two', 'Three'])
    close()
    page = await show(serving(three()), 'knowledge?status=trashed')
    expect([page.all('.documents tbody tr').length, page.all('.documents input[type=checkbox]').length]).toEqual([3, 0])
  })
  it('is at most 200 for one change: the bar says so', async () => {
    const level = serving(Array.from({ length: 201 }, (_, at) => doc(`D${at}`)))
    const page = await show(level)
    await tick(page, 'Select every document shown')
    await page.fill(TAGS, 'q4')
    expect(page.the('.many-bar button', 'Tag 201 documents').textContent).toContain('At most 200 at once')
    expect(page.the('.many-bar [role=status]', '').parentElement?.textContent).toContain('At most 200 at once: untick 1 first.')
    await page.press('Ctrl+Enter')
    await page.click(page.the('.many-bar button', 'Archive 201 documents'))
    expect(level.did).toEqual([])
    await tick(page, 'Select D7 ')
    await page.press('Ctrl+Enter')
    expect(page.text).not.toContain('At most 200 at once: untick')
    expect(level.did.map(({ body }) => (body.ids as string[]).length)).toEqual([200])
  })
})

describe('while the list is read again', () => {
  it('one that is not there any more is not changed, and the bar says how many that are', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select every document shown')
    level.turn((line) => (line.id === 'Two' ? null : line))
    await again()
    expect(page.the('.many-bar', '').textContent).toContain('2 documents selected1 more stays ticked, but does not show: it is not changed.')
    await page.fill(TAGS, 'q4')
    await page.press('Ctrl+Enter')
    expect(level.did[0]?.body).toMatchObject({ ids: ['One', 'Three'], seen: { One: 'T1', Three: 'T1' } })
  })
  it('one that has another name or kind by now is told to the server as its reader ticked it, which leaves it', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select One')
    await tick(page, 'Select Two')
    level.turn((line) => (line.id === 'Two' ? { ...line, kind: 'decision', updated: 'T5' } : line))
    await again()
    await page.fill(TAGS, 'q4')
    await page.press('Ctrl+Enter')
    expect(level.did[0]?.body).toMatchObject({ ids: ['One', 'Two'], seen: { One: 'T1', Two: 'T1' } })
    expect(notice(page)).toContain('Tagged “One” with #q4 (artifacts.tag_many). Left as it is: “Two”.')
    expect(ticked(page)).toEqual(['Two']) // as it is now: once more, and it is done
    await later(500)
    await page.press('Ctrl+Enter')
    expect(level.did[1]?.body).toMatchObject({ ids: ['Two'], seen: { Two: 'T5' } })
  })
  it('one whose text alone was changed is still what was ticked', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select Two')
    level.turn((line) => ({ ...line, updated: 'T5' }))
    await again()
    await page.fill(TAGS, 'q4')
    await page.press('Ctrl+Enter')
    expect(level.did[0]?.body).toMatchObject({ ids: ['Two'], seen: { Two: 'T5' } })
    expect(notice(page)).toContain('Tagged “Two”')
  })
  it('the last one that went leaves the bar, which says so and changes nothing', async () => {
    const level = serving(three())
    const page = await show(level)
    page.link('Two').focus()
    await page.press(' ')
    await page.press('Alt+G')
    await page.fill(TAGS, 'q4')
    level.turn((line) => (line.id === 'Two' ? null : line))
    await again()
    expect(bar(page)).toEqual(['1 document is ticked, and does not show here'])
    for (const keys of ['Ctrl+Enter', 'Delete']) await page.press(keys)
    page.link('One').focus()
    await page.press('Delete', document.body)
    expect(level.did).toEqual([])
    for (const name of ['See what would change', 'Tag 0 documents', 'Archive 0 documents']) expect(page.the('.many-bar button', name).textContent).toContain('None that is ticked shows here')
    level.turn((line) => (line.id === 'One' ? { ...line, id: 'Two', title: 'Two' } : line)) // it is there again
    await again()
    expect([ticked(page), bar(page)]).toEqual([['Two'], ['1 document selected']])
    await page.press('Alt+C')
    expect(bar(page)).toEqual([])
  })
  it('those that another order puts further down stay ticked, and the bar with them', async () => {
    const lines = three()
    const level = serving(lines)
    const page = await show(level)
    for (const name of ['One', 'Two']) await tick(page, `Select ${name}`)
    level.turn((line) => (line.id === 'Three' ? line : null))
    await page.click(page.the('thead button', 'Title'))
    expect([ticked(page), bar(page)]).toEqual([[], ['2 documents are ticked, and none of them shows here']])
  })
})

describe('what is done to them', () => {
  it('takes off only the tags that one of them has', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select One')
    await tick(page, 'Select Three')
    await page.click(page.the('.many-bar button', 'Remove tags'))
    await page.press('ArrowDown')
    expect(page.all('.many-bar [role=option]').map((one) => one.textContent)).toEqual(['#orders', '#q3'])
    await page.press('Enter')
    await page.press('Ctrl+Enter')
    expect(level.did).toMatchObject([{ what: 'untag', body: { ids: ['One', 'Three'], tags: ['orders'] } }])
    expect(notice(page)).toContain('Took #orders off 2 documents')
  })
  it('puts on the tag that is marked in the list, with Ctrl+Enter at once', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select Two')
    await page.fill(TAGS, 'New, ORDERS/EU, ord')
    await page.press('ArrowDown')
    await page.press('Ctrl+Enter')
    expect(level.did.map(({ body }) => body.tags)).toEqual([['New', 'orders/eu', 'orders']])
  })
  it('gives them a kind: no design and no log, which each begin by themselves', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select every document shown')
    await page.click(page.the('.many-bar .segments button', 'Kind'))
    expect((document.activeElement as HTMLElement).tagName).toBe('SELECT')
    const kinds = page.all('.many-bar option').map((one) => one.textContent)
    expect(kinds).toContain('decision')
    for (const kind of ['design', 'daily log', 'weekly review']) expect(kinds).not.toContain(kind)
    await page.fill('The kind for all of them', 'decision')
    await page.press('Ctrl+Enter')
    expect(level.did).toEqual([{ what: 'kind', body: { docs: ['One', 'Two', 'Three'], seen: { One: 'T1', Two: 'T1', Three: 'T1' }, kind: 'decision' } }])
    expect(notice(page)).toContain('Changed the kind of 3 documents to decision (docs.set_kind_many).')
  })
  it('says the tags as they were saved, not as they were typed', async () => {
    const level = serving(three(), { [`POST ${AT}/many/tag`]: { changed: 1, unchanged: 0, left: 0, tags: ['orders/New'], artifacts: [{ id: 'Two', name: 'Two', was: '', tags: 'orders/New', changes: true, why: null }], ...undoneBy() } })
    const page = await show(level)
    await tick(page, 'Select Two')
    await page.fill(TAGS, 'Orders/New')
    await page.press('Ctrl+Enter')
    expect(notice(page)).toContain('Tagged “Two” with #orders/New')
  })
  it('is made with Ctrl+Enter in the bar alone: in a row that opens it in a tab', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select Two')
    await page.press('Alt+G')
    await page.fill(TAGS, 'q4')
    page.the('input[type=search]', '').focus()
    await settled()
    await page.press('Ctrl+Enter')
    page.link('One').focus()
    await page.press('Ctrl+Enter')
    expect(level.did).toEqual([])
    expect(page.all('.open-tabs a, .open-tabs button').length).toBeGreaterThan(0)
  })
  it('puts them away with Del, in a row that is ticked and in no other', async () => {
    const level = serving(three())
    const page = await show(level)
    await tick(page, 'Select Two')
    page.link('One').focus()
    await page.press('Delete')
    expect(level.did).toEqual([])
    page.link('Two').focus()
    await page.press('Delete')
    expect(level.did).toEqual([{ what: 'archive', body: { ids: ['Two'], seen: { Two: 'T1' } } }])
    expect(notice(page)).toContain('Archived “Two” (artifacts.archive_many).')
    await page.press('Alt+Z')
    expect(page.all('.documents tbody tr')).toHaveLength(3)
  })
  it('puts them all away with Del, right after the box of the head ticked them', async () => {
    const level = serving(three())
    const page = await show(level)
    const all = page.the('input[type=checkbox]', 'Select every document shown')
    all.focus()
    await page.press('Delete') // none is ticked
    await page.click(all)
    await page.press('Delete')
    expect(level.did.map(({ body }) => body.ids)).toEqual([['One', 'Two', 'Three']])
  })
  it('and no second Del is of the view that found them', async () => {
    const level = serving(three())
    const { kept, answers } = keeping([view('all here', { filter: { type: 'document', kind: 'note', level: 'all' } })])
    const page = await open('/l/acme/knowledge?kind=note', { ...level.answers, ...answers })
    await tick(page, 'Select every document shown')
    await page.press('Delete', document.body)
    expect(level.did).toHaveLength(1)
    await later(1000)
    await page.press('Delete', document.body)
    expect([...kept.keys()]).toEqual(['all here'])
    page.button('Delete it').focus() // who goes to it means it
    await settled()
    await page.press('Delete')
    expect([...kept.keys()]).toEqual([])
  })
  it('says first what would change, of those that are ticked then', async () => {
    const level = serving(three(), {}, { Three: 'in the trash' })
    const page = await show(level)
    await tick(page, 'Select every document shown')
    await page.fill(TAGS, 'orders')
    await page.click(page.button('See what would change'))
    expect(page.all('.would li').map((one) => [...one.children].map((part) => part.textContent).join(': '))).toEqual([
      'One: orders → orders, orders', 'Two: none → orders', 'Three: stays: in the trash',
    ])
    expect(page.the('.many-bar', '').textContent).toContain('2 documents would change, 1 would not. Nothing is changed yet.')
    expect(page.the('.many-bar button', 'Tag 2 documents')).toBeTruthy()
    expect(level.did).toEqual([])
    await tick(page, 'Select One')
    expect(page.all('.would')).toEqual([])
  })
  it('stays ticked when the server refuses it', async () => {
    const page = await show(serving(three(), { [`POST ${AT}/many/tag`]: refused(422, 'INVALID_PARAMS', 'a tag has no comma', 'Leave it out.') }))
    await tick(page, 'Select Two')
    await page.fill(TAGS, 'q4')
    await page.press('Ctrl+Enter')
    expect(notice(page)).toContain('a tag has no comma')
    expect([ticked(page), (page.the('.many-bar input', '') as HTMLInputElement).value]).toEqual([['Two'], 'q4'])
  })
  it('is one change at a time', async () => {
    let come: (answer: object) => void = () => undefined
    const asked: Asked[] = []
    const page = await show(serving(three(), { [`POST ${AT}/many/tag`]: (one: Asked) => { asked.push(one); return new Promise((ok) => { come = ok }) } }))
    await tick(page, 'Select Two')
    await page.fill(TAGS, 'q4')
    await page.press('Ctrl+Enter')
    await tick(page, 'Select One')
    await page.press('Ctrl+Enter')
    await page.press('Enter', page.the('.many-bar input', ''))
    expect(asked).toHaveLength(1)
    come({ changed: 1, unchanged: 0, left: 0, artifacts: [{ id: 'Two', name: 'Two', was: '', tags: 'q4', changes: true, why: null }], ...undoneBy() })
    await settled()
    expect(ticked(page)).toEqual(['One']) // ticked since: it was not in that change
  })
})

describe('on Artifacts', () => {
  const line = (name: string, more = {}) => ({ ...SCOPE, id: name, name, level: 'tenant', status: 'active', broken: false, tags: '', updated_at: 'T1', ...more })
  const list = (lines: object[], more: Answers = {}) => open('/l/acme/artifacts', {
    [`${AT}/artifacts`]: { artifacts: lines, more: false, warnings: [] }, [`${AT}/artifacts/counts`]: REAL.artifact_counts, [`${AT}/artifacts/words`]: REAL.words, [`${AT}/views`]: REAL.views, [`${AT}/documents/words`]: DOCS.words, ...more,
  })
  it('changes a kind only of documents', async () => {
    const page = await list([line('sales'), line('Plan', { type: 'document', kind: 'note' })])
    const kind = () => page.the('.many-bar .segments button', 'Kind')
    await tick(page, 'Select Plan')
    expect(kind().getAttribute('aria-disabled')).not.toBe('true')
    await page.click(kind())
    await tick(page, 'Select sales')
    expect([kind().getAttribute('aria-disabled'), kind().textContent]).toEqual(['true', expect.stringContaining('Only documents have a kind')])
    expect(page.the('.many-bar [aria-current]', '').textContent).toContain('Add tags')
  })
  it('asks before a query is archived that a pipeline runs', async () => {
    const taken: unknown[] = []
    const page = await list([line('orders_late', { type: 'query' }), line('sales')], {
      [`${AT}/pipelines/uses`]: { pipelines: [], may: [], contracts: null, queries: [], said: ['The pipeline nightly runs it.'] },
      [`POST ${AT}/many/archive`]: ({ body }: Asked) => { taken.push(body); return { changed: 2, unchanged: 0, left: 0, artifacts: [], ...undoneBy() } },
    })
    const all = page.the('input[type=checkbox]', 'Select every artifact shown')
    await page.click(all)
    all.focus()
    await page.press('Delete')
    expect(page.the('[role=alertdialog]', '').textContent).toContain('The pipeline nightly runs it.')
    expect(taken).toEqual([])
    await later(1000)
    await page.press('Enter')
    expect(taken).toEqual([{ ids: ['orders_late', 'sales'], seen: { orders_late: 'T1', sales: 'T1' } }])
  })
  it('archives what was ticked at the press, and nothing that is ticked while its pipelines are looked for', async () => {
    const [taken, looked]: [unknown[], (() => void)[]] = [[], []]
    const page = await list([line('q0', { type: 'query' }), line('q1', { type: 'query' })], {
      [`${AT}/pipelines/uses`]: () => new Promise((ok) => { looked.push(() => ok({ pipelines: [], may: [], contracts: null, queries: [], said: [] })) }),
      [`POST ${AT}/many/archive`]: ({ body }: Asked) => { taken.push(body); return { changed: 1, unchanged: 0, left: 0, artifacts: [], ...undoneBy() } },
    })
    await tick(page, 'Select q1')
    await page.press('Delete', document.body)
    await tick(page, 'Select q0')
    looked.forEach((ok) => { ok() })
    await settled()
    expect(taken).toEqual([{ ids: ['q1'], seen: { q1: 'T1' } }])
    expect(ticked(page)).toEqual(['q0'])
  })
  it('says what the server’s own answers say', async () => {
    const { artifacts } = REAL.artifacts
    const page = await list(artifacts, { [`POST ${AT}/many/untag`]: REAL.at_once.untag })
    await tick(page, 'Select sales')
    await page.click(page.the('.many-bar button', 'Remove tags'))
    await page.fill('Tags to remove, with commas between', 'orders')
    await page.click(page.button('See what would change'))
    expect(page.all('.would li').map((one) => one.textContent)).toEqual(['oldstays: it has none of them', 'salesorders, orders/eu, eu → orders/eu, eu', 'One that is gonestays: gone'])
    expect(focused()).toBeNull()
    vi.restoreAllMocks()
  })
})
