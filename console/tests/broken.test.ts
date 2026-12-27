// The links of a document that lead nowhere, in its Links panel: why each does, and what a press on a fix
// changes, which is that link alone, in the text that the list was made from.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { without } from '../src/screens/documents/broken'
import { keepers } from '../src/screens/documents/keeper'
import type { Broken, BrokenLinks, Document, Fix } from '../src/screens/documents/shapes'
import { REAL } from './answers'
import { typeIn } from './hands'
import { type Answers, close, focused, later, open, refused, settled, type ShownPage, undoneBy } from './page'

const { documents: DOCS } = REAL
const LEVEL = '/api/levels/acme'
const ID = DOCS.document.id
const EDIT = DOCS.document.edit
const TEXT = 'First.\n\nSee [[Ordrs|them]], [[Ordrs|them]] and [[Zebra]].\n'
const toOrders: Fix = { link: '[[Orders|them]]', id: 'O', name: 'Orders', type: 'document', kind: 'design', level: 'tenant' }
const wrong = (letter: number, link: string, more: Partial<Broken> = {}): Broken =>
  ({ line: 3, letter, link, before: 'See ', after: ' and more.', why: 'nobody', of: null, section: null, fixes: [], new: null, ...more })
const LIST: BrokenLinks = {
  edit: EDIT, more: 0,
  places: [wrong(4, '[[Ordrs|them]]', { fixes: [toOrders] }), wrong(20, '[[Ordrs|them]]', { fixes: [toOrders] }), wrong(39, '[[Zebra]]', { new: 'Zebra' })],
}
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})
async function show(list: unknown, more: Answers = {}, { text = TEXT, isOpen = true, doc = {} } = {}): Promise<{ page: ShownPage; view: EditorView }> {
  const page = await open(`/l/acme/documents/${ID}`, {
    [`${LEVEL}/documents/words`]: DOCS.words,
    [`${LEVEL}/documents/${ID}`]: { ...DOCS.document, text, draft: false, ...doc } as Document,
    [`${LEVEL}/artifacts/${ID}`]: DOCS.linked,
    [`POST ${LEVEL}/artifacts/${ID}/visit`]: {},
    [`${LEVEL}/documents/${ID}/broken_links`]: list as object,
    ...more,
  })
  const find = () => EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); expect(find()).toBeTruthy() }, { timeout: 5000 })
  if (isOpen) await page.click(page.the('.segment', 'Links'))
  return { page, view: find() as EditorView }
}
const list = (page: ShownPage) => page.all('.broken-links li')
const says = (row: Element | undefined) => row?.querySelector('.tight .grow')?.textContent?.trim()
const presses = (page: ShownPage, at: number) => [...list(page)[at]?.querySelectorAll<HTMLElement>('.button.small') ?? []]
const wordsOf = (one: Element) => (one.textContent ?? '').replace(/Enter$/, '').trim() // which its key says besides
const textOf = (view: EditorView) => view.state.doc.toString()
const count = (page: ShownPage) => page.the('.segment', 'Links').querySelector('.count')?.textContent
const notice = (page: ShownPage) => page.the('.notice', '').textContent

describe('the list', () => {
  it('is counted on the tab as the page opens, and says each link with its sentence, its line and why', async () => {
    const { page } = await show(LIST, {}, { isOpen: false })
    expect(count(page)).toBe('3 broken')
    await page.click(page.the('.segment', 'Links'))
    expect(list(page).map((row) => row.querySelector('.place')?.textContent)).toEqual(['See [[Ordrs|them]] and more.', 'See [[Ordrs|them]] and more.', 'See [[Zebra]] and more.'])
    expect(list(page).map((row) => row.querySelector('mark')?.textContent)).toEqual(['[[Ordrs|them]]', '[[Ordrs|them]]', '[[Zebra]]'])
    expect(says(list(page)[0])).toBe('Nothing has that name here.')
    expect(presses(page, 0).map(wordsOf)).toEqual(['Orders design in its place, line 3'])
    expect(presses(page, 2).map(wordsOf)).toEqual(['New note “Zebra”'])
  })
  it('is the server’s own words, by each reason', async () => {
    const { page } = await show({ ...DOCS.broken, edit: EDIT })
    expect(list(page).map(says)).toEqual([
      'Nothing has that name here.', 'Keep orders has no section “Kept” any more.', 'Nothing has that name here.', 'Old <i>x</i> is in the trash.', 'The library has no file of that name.',
    ])
    expect(presses(page, 1).map((one) => wordsOf(one).replace(/ in its place.*/, ''))).toEqual(['Keep orders › Keep decision', 'Keep orders decision'])
    expect(presses(page, 3).map((one) => wordsOf(one).replace(/ in its place.*/, ''))).toEqual(['Restore “Old <i>x</i>”', 'On <i>call</i> note'])
    expect(presses(page, 4)).toEqual([])
  })
  it('is not there when no link is broken, and the tab has no count', async () => {
    const { page } = await show({ edit: EDIT, places: [], more: 0 })
    expect(count(page)).toBeUndefined()
    expect(page.all('.broken-links')).toEqual([])
  })
  it('counts those that it doesn’t show', async () => {
    const { page } = await show({ ...LIST, more: 40 })
    expect(count(page)).toBe('43 broken')
    expect(page.the('.broken-links', '').textContent).toContain('These are the first 3')
  })
  it('of another text than the editor’s is not shown', async () => {
    const { page } = await show({ ...LIST, edit: EDIT + 1 })
    expect(page.all('.broken-links')).toEqual([])
    close()
    let say: () => void = () => undefined
    const late = await show(() => new Promise((ok) => { say = () => { ok(LIST) } }))
    await typeIn(late.view, 'x') // not kept yet: the edit is the same
    say()
    await settled()
    expect(late.page.all('.broken-links')).toEqual([])
  })
  it('is asked for once while nothing is changed, and once more after what was typed is kept', async () => {
    let [edit, text] = [EDIT, TEXT]
    const { page, view } = await show(() => ({ ...LIST, edit }), {
      [`${LEVEL}/documents/${ID}`]: () => ({ ...DOCS.document, text, edit, draft: edit > EDIT }),
      [`POST ${LEVEL}/documents/${ID}/draft`]: () => { text = `x${TEXT}`; return { ...DOCS.drafted, edit: (edit += 1) } },
    }, { isOpen: false })
    view.dispatch({ selection: { anchor: 0 } })
    const asked = () => page.of('/broken_links').length
    await later(10 * 60_000)
    expect(asked()).toBe(1)
    await typeIn(view, 'x')
    await later(10_000)
    expect([edit, asked()]).toEqual([EDIT + 1, 2])
    await later(10 * 60_000)
    expect(asked()).toBe(2)
    await page.click(page.the('.segment', 'Links')) // what it names may have come or gone since
    expect(asked()).toBe(3)
    await later(61_000)
    expect(asked()).toBe(4)
  })
  it('that took long is asked for less often, and is never given up for the next', async () => {
    let edit = EDIT
    const says: (() => void)[] = []
    const { page, view } = await show(() => new Promise((ok) => { says.push(() => { ok({ ...LIST, edit }) }) }), { [`POST ${LEVEL}/documents/${ID}/draft`]: () => ({ ...DOCS.drafted, edit: (edit += 1) }) }, { isOpen: false })
    const asked = () => page.of('/broken_links').length
    await typeIn(view, 'x')
    await later(5000) // it is kept, and the first answer isn't there yet
    expect([edit, asked()]).toEqual([EDIT + 1, 1])
    says[0]?.()
    await later(14_000)
    expect(asked()).toBe(1)
    await later(2000)
    expect(asked()).toBe(2)
    says[1]?.()
    await settled()
    expect(count(page)).toBe('3 broken')
  })
  it('that can’t be made says why there', async () => {
    const { page } = await show(refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.'))
    expect(page.the('.document-panel [role=alert]', '').textContent).toContain('another call runs')
    close()
    let now: object = refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.')
    const later = await show(() => now, {}, { isOpen: false })
    now = LIST
    await later.page.click(later.page.the('.segment', 'Links'))
    expect(list(later.page)).toHaveLength(3)
  })
  it('has no button that changes anything in a text that is read-only', async () => {
    const { page } = await show(LIST, {}, { doc: { status: 'trashed' } })
    expect(list(page)).toHaveLength(3)
    expect([0, 1, 2].flatMap((at) => presses(page, at)).map(wordsOf)).toEqual([])
  })
  it('leads to the place in the text', async () => {
    const { page, view } = await show(LIST)
    await page.click(list(page)[2]?.querySelector('.button.link') as HTMLElement)
    expect(view.state.sliceDoc(view.state.selection.main.head).startsWith('[[Zebra]]')).toBe(true)
  })
})

describe('a fix', () => {
  it('changes that link alone, not the same one beside it, and the next is where it is by then', async () => {
    const { page, view } = await show(LIST)
    await page.click(presses(page, 0)[0] as HTMLElement)
    expect(textOf(view)).toBe(TEXT.replace('[[Ordrs|them]]', '[[Orders|them]]'))
    expect(notice(page)).toContain('Put [[Orders|them]] in the place of [[Ordrs|them]].')
    expect(list(page)).toHaveLength(2)
    await page.click(presses(page, 0)[0] as HTMLElement)
    expect(textOf(view)).toBe(TEXT.replaceAll('[[Ordrs|them]]', '[[Orders|them]]'))
  })
  it('is taken back by its Undo, and what was typed since stays', async () => {
    const { page, view } = await show(LIST)
    await page.click(presses(page, 1)[0] as HTMLElement)
    view.dispatch({ changes: { from: 0, insert: 'Before. ' } })
    await page.click(page.button('Undo'))
    await settled()
    expect(textOf(view)).toBe(`Before. ${TEXT}`)
  })
  it('that was changed since is not taken back', async () => {
    const { page, view } = await show(LIST)
    await page.click(presses(page, 0)[0] as HTMLElement)
    view.dispatch({ changes: { from: textOf(view).indexOf('Orders'), to: textOf(view).indexOf('Orders') + 1, insert: 'o' } })
    const now = textOf(view)
    await page.click(page.button('Undo'))
    await settled()
    expect(textOf(view)).toBe(now)
    expect(notice(page)).toContain('that link was changed again')
  })
  it('gives the focus to the next one, and to the tab after the last', async () => {
    const { page } = await show({ ...LIST, places: LIST.places.slice(0, 2) })
    const press = async () => { const one = presses(page, 0)[0] as HTMLElement; one.focus(); await page.click(one); await settled() }
    await press()
    expect(focused()).toContain('Orders')
    await press()
    expect(window.document.activeElement).toBe(page.the('.segment', 'Links'))
  })
  it('gives it to the one behind the fixed one, and not to the first', async () => {
    const { page } = await show(LIST)
    const second = presses(page, 1)[0] as HTMLElement
    second.focus()
    await page.click(second)
    await settled()
    expect(list(page)).toHaveLength(2)
    expect(focused()).toContain('Zebra')
  })
  it('with a sign that may start code in it is the last by that list: together with the next it could end a link', async () => {
    const odd: Fix = { ...toOrders, link: '[[Or`ders|them]]', name: 'Or`ders' }
    const { page, view } = await show({ ...LIST, places: [wrong(4, '[[Ordrs|them]]', { fixes: [odd] }), wrong(20, '[[Ordrs|them]]', { fixes: [odd] })] })
    await page.click(presses(page, 0)[0] as HTMLElement)
    const once = TEXT.replace('[[Ordrs|them]]', '[[Or`ders|them]]')
    expect(textOf(view)).toBe(once)
    await page.click(presses(page, 0)[0] as HTMLElement)
    expect(textOf(view)).toBe(once)
    expect(notice(page)).toContain('nothing was put in')
  })
  it('of what is shown keeps its sign, and says the section that it puts there', async () => {
    const shown: Fix = { ...toOrders, link: '![[Orders#First part]]', section: 'First part' }
    const { page, view } = await show({ ...LIST, places: [wrong(4, '![[Orders#Frist part]]', { why: 'section', of: { id: 'O', type: 'document', name: 'Orders', kind: 'design', status: 'active' }, section: 'Frist part', fixes: [shown], line: 1 })] }, {}, { text: 'See ![[Orders#Frist part]].\n' })
    expect(wordsOf(presses(page, 0)[0] as HTMLElement)).toContain('Orders › First part')
    await page.click(presses(page, 0)[0] as HTMLElement)
    expect(textOf(view)).toBe('See ![[Orders#First part]].\n')
  })
  it('puts nothing in once the text is another, and the list is made anew when that is kept', async () => {
    const { page, view } = await show(LIST)
    view.dispatch({ selection: { anchor: 0 } })
    await typeIn(view, 'x')
    const asked = page.of('/broken_links').length
    await page.click(presses(page, 0)[0] as HTMLElement)
    expect(textOf(view)).toBe(`x${TEXT}`)
    expect(notice(page)).toContain('The text was changed since: nothing was put in.')
    await later(10_000)
    expect(page.of('/broken_links').length).toBeGreaterThan(asked)
  })
})

describe('what is not there', () => {
  it('is made as a note of the Inbox, by one press, with an Undo, and the text stays', async () => {
    let now: BrokenLinks = LIST
    let trashed = 0
    const { page, view } = await show(() => now, {
      [`POST ${LEVEL}/documents/new`]: () => { now = { ...LIST, places: LIST.places.slice(0, 2) }; return { ...DOCS.made, id: 'Z', title: 'Zebra', ...undoneBy(() => { trashed += 1; now = LIST }) } },
    })
    await page.click(presses(page, 2)[0] as HTMLElement)
    expect(page.of('/documents/new', 'POST').map(({ body }) => body)).toEqual([{ title: 'Zebra', kind: 'note', unsorted: true }])
    expect(notice(page)).toContain('Made the note “Zebra” in acme’s Inbox: the link leads there now (docs.new).')
    expect([list(page).length, textOf(view)]).toEqual([2, TEXT])
    await page.click(page.button('Undo'))
    await settled()
    expect([trashed, list(page).length]).toEqual([1, 3])
  })
  it('is had back from the trash, a document or a file; not Personal’s from inside a tenant', async () => {
    const of = (id: string, type: string) => ({ id, type, name: `The ${id}`, kind: null, status: 'archived' })
    const gone = [['D', 'document'], ['F', 'library_file'], ['personal:P', 'document'], ['Q', 'query']] as const
    const { page } = await show({ ...LIST, places: gone.map(([id, type], at) => wrong(at, `[[${id}]]`, { why: 'trash', of: of(id, type) })) }, {
      [`POST ${LEVEL}/documents/D/restore`]: undoneBy(), [`POST ${LEVEL}/library/F/restore`]: undoneBy(),
    })
    expect(list(page).map(says)).toEqual(['The D is in the trash.', 'The F is in the trash.', 'The personal:P is in the trash.', 'The Q was deleted.'])
    expect(page.all('.broken-links .button.small').map(wordsOf)).toEqual(['Restore “The D”', 'Restore “The F”'])
    await page.click(page.button('Restore “The D”'))
    expect(notice(page)).toContain('“The D” is back: the link leads there again (docs.restore).')
    await page.click(page.button('Restore “The F”'))
    expect(notice(page)).toContain('(docs.library_restore).')
    expect(page.of('/library/F/restore', 'POST')).toHaveLength(1)
  })
})

it('a place that is behind a fix on its line moves with it, and no other does', () => {
  const [first, second, third] = LIST.places as [Broken, Broken, Broken]
  const below = { ...third, line: 4, letter: 50 }
  expect(without({ places: [first, second, below] }, second, 20).places).toEqual([first, below])
  expect(without({ places: [first, second, below] }, first, 20).places).toEqual([{ ...second, letter: 26 }, below])
})
