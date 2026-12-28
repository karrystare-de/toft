// The Knowledge home finds in texts too: under the documents whose title has what is typed stand those whose
// text has it, each with its line, in one list for the keys, under the same filters.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keepers } from '../src/screens/documents/keeper'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, close, keptByBrowser, later, open, refused, settled, type ShownPage } from './page'

const { documents: DOCS } = REAL
const AT = '/api/levels/acme'
const ID = DOCS.document.id
const LINES = DOCS.list.documents
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})
const [REALLY] = DOCS.texts.documents
const text = (id: string, more: object = {}) => ({ ...REALLY, id, title: `Text ${id}`, kind: 'note', snippet: `We keep the **orders** of ${id}.`, ...more })
const titled = (count: number, more = false): Answers => ({ [`${AT}/documents`]: ({ query }: Asked) => ({ documents: query.title ? LINES.slice(0, count) : LINES, more }) })
const texts = (...documents: object[]): Answers => ({ [`${AT}/documents/texts`]: { documents, more: false } })
const home = (more: Answers = {}, at = '') => open(`/l/acme/knowledge${at}`, { [`${AT}/documents/words`]: DOCS.words, [`${AT}/artifacts/counts`]: { counts: [] }, ...titled(1), ...texts(text('A'), text('B')), ...more })
const type = (page: ShownPage, typed: string) => page.type('Filter documents', typed)
const found = (page: ShownPage) => page.all('.in-texts [data-row]').map((one) => one.querySelector('a')?.textContent)
const where = () => document.activeElement?.closest('[data-row]')?.getAttribute('data-row') ?? document.activeElement?.getAttribute('aria-label')

describe('what stands there', () => {
  it('is those whose title has it, and under them those whose text has it, each with its line', async () => {
    const page = await home()
    expect([page.all('.in-texts').length, page.of('/documents/texts').length]).toEqual([0, 0]) // nothing is typed
    await type(page, 'orders')
    expect(page.all('tbody tr')).toHaveLength(1)
    expect(found(page)).toEqual(['Text A', 'Text B'])
    expect(page.all('.in-texts .snippet').map((one) => one.textContent)).toEqual(['We keep the orders of A.', 'We keep the orders of B.'])
    expect(page.all('.in-texts mark').map((one) => one.textContent)).toEqual(['orders', 'orders'])
    expect(page.the('.in-texts h2', '').textContent).toContain('In their text')
    expect(page.of('/documents/texts').map(({ query }) => query)).toEqual([{ text: 'orders', limit: '50' }])
  })
  it('is held by every filter of the list', async () => {
    const page = await home({}, '?kind=note&stage=designed&level=tenant&status=all&tags=q3&sort=title')
    await type(page, 'orders')
    expect(page.of('/documents/texts').at(-1)?.query).toEqual({ text: 'orders', kind: 'note', stage: 'designed', level: 'tenant', status: 'all', tags: 'q3', limit: '50' })
  })
  it('is never a document that stands above it, also when one of the two answers is older', async () => {
    const page = await home(texts(text('A'), text(LINES[0]?.id ?? '')))
    await type(page, 'orders')
    expect(found(page)).toEqual(['Text A'])
  })
  it('says a level, a kind and a status of each, and Personal’s name without its level', async () => {
    const page = await home(texts(text('personal:P', { title: 'personal:Rust', level: 'personal', kind: 'runbook', status: 'archived' })))
    await type(page, 'orders')
    const [row] = page.all('.in-texts [data-row]')
    expect(row?.querySelector('a')?.textContent).toBe('Rust')
    expect(row?.textContent).toMatch(/runbook.*archived/)
    expect(row?.querySelector('a')?.getAttribute('href')).toBe('/l/acme/documents/personal%3AP')
  })
  it('is not looked for by a single letter, nor by signs alone', async () => {
    const page = await home()
    await type(page, 'o')
    expect(page.text).toContain('What stands in a text is looked for from two letters on')
    await type(page, '- …')
    expect([page.all('.in-texts').length, page.of('/documents/texts').length]).toEqual([0, 0])
    await type(page, 'or')
    expect(page.text).not.toContain('from two letters on')
  })
  it('is nothing in the trash, and the page says why', async () => {
    const page = await home({}, '?status=trashed')
    await type(page, 'orders')
    expect(page.of('/documents/texts')).toEqual([])
    expect(page.text).toContain('What stands in a text is not looked for in the trash')
  })
  it('is asked for again while it shows, and stops where a list does', async () => {
    const page = await home({ [`${AT}/documents/texts`]: { documents: [text('A')], more: true } })
    await type(page, 'orders')
    const asked = () => page.of('/documents/texts').map(({ query }) => query.limit)
    await later(30_100)
    expect(asked()).toEqual(['50', '50'])
    const more = () => page.all<HTMLButtonElement>('.in-texts button').find((one) => one.textContent?.includes('More found in texts'))
    for (let button = more(); button; button = more()) await page.click(button)
    expect(asked().at(-1)).toBe('1000')
    expect(page.the('.in-texts', '').textContent).toContain('The list stops at 1000')
  })
  it('is counted by itself: the line beside the filter tells how many have it in their title', async () => {
    const page = await home()
    expect(page.the('[data-rest]', '').textContent).toContain('shown')
    await type(page, 'orders')
    expect(page.the('[data-rest]', '').textContent).toBe('1 by title')
  })
  it('says that the trash is empty only when it is', async () => {
    const trash = (typed: string) => home({ [`${AT}/documents`]: { documents: [], more: false } }, `?status=trashed${typed}`)
    expect((await trash('')).text).toContain('Nothing is in the trash')
    close()
    const page = await trash('&kind=note')
    expect(page.text).toContain('Nothing in the trash matches these filters')
    expect(page.text).not.toContain('Nothing is in the trash')
  })
})

describe('when there is little or nothing', () => {
  it('says that no title has it, over the texts that do', async () => {
    const page = await home(titled(0))
    await type(page, 'orders')
    expect(page.text).toContain('No title has it.')
    expect(page.all('.empty')).toEqual([])
    expect(found(page)).toHaveLength(2)
  })
  it('says that no other text has it', async () => {
    const page = await home(texts())
    await type(page, 'orders')
    expect(page.the('.in-texts', '').textContent).toContain('No other document has it in its text, where a word is found from its start on.')
    expect(page.all('.empty')).toEqual([])
  })
  it('says once that neither has it', async () => {
    const page = await home({ ...titled(0), ...texts() })
    await type(page, 'orders')
    expect(page.all('.empty').map((one) => one.querySelector('b')?.textContent)).toEqual(['No title and no text has that, with these filters'])
    expect(page.text).not.toContain('No title has it.')
  })
  it('says what is wrong with the index there, and the titles stand', async () => {
    const page = await home({ [`${AT}/documents/texts`]: refused(409, 'SEARCH_INDEX_STALE', 'the search index is damaged', 'toft doctor --repair makes it again.') })
    await type(page, 'orders')
    expect(page.the('.in-texts .error', '').textContent).toContain('SEARCH_INDEX_STALE')
    expect(page.the('.in-texts .error', '').textContent).toContain('toft doctor --repair')
    expect([page.all('.error').length, page.all('tbody tr').length]).toEqual([1, 1]) // and nowhere else
    expect(page.text).not.toContain('No other document')
    expect(page.the('.in-texts h2', '').textContent).not.toContain('Looking')
  })
  it('says that it waits, and that no title has it, before the texts are there', async () => {
    let tell: (answer: object) => void = () => undefined
    const page = await home({ ...titled(0), [`${AT}/documents/texts`]: () => new Promise((ok) => { tell = ok }) })
    await type(page, 'orders')
    expect(page.text).toContain('Looking in the texts…')
    expect(page.all('.empty')).toEqual([])
    tell({ documents: [text('A')], more: false })
    await settled()
    expect(found(page)).toEqual(['Text A'])
  })
})

describe('the keys', () => {
  it('walk from the last title into the texts, and back', async () => {
    const page = await home()
    await type(page, 'orders')
    page.all('main input[type=search]')[0]?.focus()
    const been: (string | null | undefined)[] = []
    for (const keys of ['ArrowDown', 'ArrowDown', 'ArrowDown', 'Home', 'End', 'ArrowUp', 'ArrowUp', 'ArrowUp']) {
      await page.press(keys)
      been.push(where())
    }
    const first = LINES[0]?.id
    expect(been).toEqual([first, 'A', 'B', first, 'B', 'A', first, 'Filter documents'])
  })
  it('go to the titles at once, though the texts are still looked into', async () => {
    const page = await home({ [`${AT}/documents/texts`]: () => new Promise(() => undefined) })
    await type(page, 'orders')
    page.all('main input[type=search]')[0]?.focus()
    await page.press('ArrowDown')
    expect(where()).toBe(LINES[0]?.id)
  })
  it('wait for the texts while no title has it', async () => {
    let tell: (answer: object) => void = () => undefined
    const page = await home({ ...titled(0), [`${AT}/documents/texts`]: () => new Promise((ok) => { tell = ok }) })
    await type(page, 'orders')
    page.all('main input[type=search]')[0]?.focus()
    await page.press('ArrowDown')
    expect(where()).toBe('Filter documents')
    tell({ documents: [text('A')], more: false })
    await later(50)
    expect(where()).toBe('A')
  })
  it('wait for the titles first, whatever the texts said meanwhile, and then for those', async () => {
    const slow = (answer: object, ms: number) => async () => { await new Promise((ok) => { setTimeout(ok, ms) }); return answer }
    for (const [said, of, at] of [
      [{ [`${AT}/documents/texts`]: refused(409, 'SEARCH_INDEX_STALE', 'damaged', 'Repair it.') }, [LINES[0]], LINES[0]?.id],
      [{ [`${AT}/documents/texts`]: slow({ documents: [text('A')], more: false }, 600) }, [], 'A'],
      [texts(text('A')), [], 'A'],
    ] as const) {
      const page = await home({ ...said, [`${AT}/documents`]: slow({ documents: of, more: false }, 300) })
      await later(500)
      await page.fill('Filter documents', 'orders')
      await page.press('ArrowDown')
      expect(where()).toBe('Filter documents')
      await later(1000)
      expect(where()).toBe(at)
      close()
    }
  })
  it('More is of the titles while there are more of them, then of the texts', async () => {
    const many: Answers = { [`${AT}/documents/texts`]: ({ query }: Asked) => ({ documents: Array.from({ length: Number(query.limit) }, (_, at) => text(`T${at}`)), more: true }) }
    const page = await home({ ...titled(1, true), ...many })
    await type(page, 'orders')
    await page.press('Alt+M')
    expect([page.of('/documents').at(-1)?.query.limit, page.of('/documents/texts').at(-1)?.query.limit]).toEqual(['100', '50'])
    close()
    const other = await home({ ...titled(1), ...many })
    await type(other, 'orders')
    await other.press('Alt+M')
    expect(other.of('/documents/texts').at(-1)?.query.limit).toBe('100')
    expect(found(other)).toHaveLength(100)
  })
})

describe('what it opens', () => {
  const TEXT = '# Keep\n\nOne.\n\nWe keep the orders of A.\n'
  const DOCUMENT: Answers = {
    [`${AT}/documents/${ID}`]: { ...DOCS.document, title: 'Retention', text: TEXT, draft: false }, [`${AT}/artifacts/${ID}`]: { ...DOCS.linked, links: [] }, [`POST ${AT}/artifacts/${ID}/visit`]: {},
    ...texts(text(ID, { title: 'Retention', snippet: '# Keep One. We keep the **orders** of A. ' })), ...titled(0),
  }
  const editor = (page: ShownPage) => EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
  const ready = (page: ShownPage) => vi.waitFor(async () => { await settled(); expect(editor(page)).toBeTruthy() }, { timeout: 5000 })

  it('is the document at that line, and Back finds the list as it was, the words in no address', async () => {
    const page = await home(DOCUMENT)
    const seen = addressesSeen()
    await type(page, 'orders')
    await page.click(page.the('.in-texts a', 'Retention'))
    await ready(page)
    const { state } = editor(page)
    expect(state.doc.lineAt(state.selection.main.head).text).toBe('We keep the orders of A.')
    expect(seen()).not.toContain('orders')
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toContain('orders')
    window.history.back()
    await later(100)
    expect([(page.all('main input[type=search]')[0] as HTMLInputElement).value, found(page)]).toEqual(['orders', ['Retention']])
    expect(keptByBrowser()).not.toContain('We keep')
  })
})
