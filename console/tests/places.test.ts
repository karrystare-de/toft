// Where a document opens, and what has the focus then: the cursor where it was last, today's log at the
// end of its Log, a new one under its first heading; and what the page tells the server of it.
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { going } from '../src/shell/going'
import { REAL } from './answers'
import { pressIn, typeIn } from './hands'
import { type Answers, close, later, open, refused, settled, type ShownPage } from './page'

const { documents: DOCS, daily: DAILY } = REAL
const AT = '/api/levels/acme'
const ID = DOCS.document.id
const HERE = `/l/acme/documents/${ID}`
const TEXT = '## Problem\n\nWhy it is slow.\n\n## Goals\n\nFast.\n'
const document_ = (more: Partial<Document>): Document => ({ ...DOCS.document, text: TEXT, draft: false, place: null, ...more })

const served = (its: Partial<Document> = {}, more: Answers = {}): Answers => ({
  [`${AT}/documents`]: DOCS.list, [`${AT}/documents/words`]: DOCS.words, [`${AT}/documents/${ID}`]: document_(its),
  [`${AT}/artifacts/${ID}`]: { ...DOCS.linked, links: [] }, [`POST ${AT}/artifacts/${ID}/visit`]: {}, [`POST ${AT}/documents/${ID}/place`]: {},
  [`POST ${AT}/documents/${ID}/draft`]: { ...DOCS.drafted, edit: 9 }, [`POST ${AT}/documents/${ID}/save`]: { ...DOCS.saved, edit: 9 }, ...more,
})
const editor = (page: ShownPage, nth = 0): EditorView => {
  const view = EditorView.findFromDOM(page.all('.editor')[nth]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
const ready = async (page: ShownPage, nth = 0) => vi.waitFor(async () => { await settled(); editor(page, nth) }, { timeout: 5000 })
async function show(its?: Partial<Document>, more?: Answers, at = HERE): Promise<ShownPage> {
  const page = await open(at, served(its, more))
  await ready(page)
  return page
}
/** The text with `¦` at its cursor. */
const now = (page: ShownPage, nth = 0) => {
  const { doc, selection } = editor(page, nth).state
  return `${doc.sliceString(0, selection.main.head)}¦${doc.sliceString(selection.main.head)}`
}
const isIn = (page: ShownPage, nth = 0) => editor(page, nth).hasFocus
const told = (page: ShownPage) => page.of('/place', 'POST').map(({ body }) => body)

/** An answer that comes once it is let go. */
function holds(answer: () => unknown): [() => Promise<unknown>, () => void] {
  let go = () => {}
  const until = new Promise<void>((over) => { go = over })
  return [() => until.then(answer), go]
}

beforeEach(() => { vi.spyOn(document, 'hasFocus').mockReturnValue(true) })
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})

it('a document opens where its cursor was last, in the text', async () => {
  const page = await show({ place: { line: 3, letter: 4 } })
  expect([now(page), isIn(page)]).toEqual([TEXT.replace('it is', '¦it is'), true])
  await later(10_000)
  expect(told(page)).toEqual([]) // nothing moved
})
it('one that nobody opened yet, under its first heading', async () => {
  const page = await show()
  expect([now(page), isIn(page)]).toEqual([TEXT.replace('Problem\n', 'Problem\n¦'), true])
})
it('today’s log at the end of its Log, and an older one where it was', async () => {
  const text = '## Plan\n\n## Log\n\n- 9:00 one\n\n## Open questions\n'
  const day = DAILY.offered
  const its = { id: day.id as string, kind: 'daily log', text, place: { line: 1, letter: 0 } }
  const more = (one: object) => ({ [`${AT}/daily/today`]: one, [`${AT}/documents/${day.id}`]: document_(its), [`POST ${AT}/artifacts/${day.id}/visit`]: {} })
  const page = await show({}, more(day), '/l/acme/daily')
  expect([now(page), isIn(page)]).toEqual([text.replace('one\n', 'one¦\n'), true])
  for (const keeper of [...keepers]) keeper.drop()
  close()
  expect(now(await show({}, more({ ...day, today: '2026-12-15' }), '/l/acme/daily'))).toBe(`¦${text}`)
})

it('tells the server once the cursor rests, as numbers and nothing else, and only where it is then', async () => {
  const page = await show()
  const view = editor(page)
  for (const anchor of [1, 2, 13]) { view.dispatch({ selection: { anchor } }); await later(500) }
  expect(told(page)).toEqual([])
  await later(2000)
  expect(told(page)).toEqual([{ line: 3, letter: 1 }])
  await typeIn(view, 'x\ny')
  await later(2000)
  expect(told(page).at(-1)).toEqual({ line: 4, letter: 1 })
})
it('as the page is left too, and opens there before the server has answered', async () => {
  const [held, let_] = holds(() => refused(503, 'STOPPED', 'it stopped', 'Start it.'))
  const page = await show({}, { [`POST ${AT}/documents/${ID}/place`]: held })
  editor(page).dispatch({ selection: { anchor: 13 } })
  await page.click(page.link('Knowledge base'))
  expect(told(page)).toEqual([{ line: 3, letter: 1 }])
  for (const keeper of [...keepers]) keeper.drop()
  await page.click(page.all('a').find((one) => one.getAttribute('href') === HERE) as HTMLElement)
  await ready(page)
  expect([now(page), isIn(page)]).toEqual([TEXT.replace('Why', 'W¦hy'), true])
  let_()
  await settled()
  expect(page.all('.notice')).toEqual([]) // it is worth no word
})
it('and as the browser closes it', async () => {
  const page = await show()
  editor(page).dispatch({ selection: { anchor: 13 } })
  window.dispatchEvent(new Event('pagehide'))
  await settled()
  expect(told(page)).toEqual([{ line: 3, letter: 1 }])
  window.dispatchEvent(new Event('pagehide'))
  await later(5000)
  expect(told(page)).toHaveLength(1)
})
it('a text that can’t be changed opens there too, tells nothing and leaves the keys to the page', async () => {
  const page = await show({ status: 'trashed', place: { line: 3, letter: 4 } })
  expect([now(page), isIn(page)]).toEqual([TEXT.replace('it is', '¦it is'), false])
  editor(page).dispatch({ selection: { anchor: 0 } })
  await later(5000)
  expect(told(page)).toEqual([])
})
it('what the server writes into it moves no cursor that is kept', async () => {
  const page = await show()
  for (const keeper of keepers) keeper.seen(document_({ text: `new\n${TEXT}`, edit: DOCS.document.edit + 1 }))
  await later(5000)
  expect([editor(page).state.doc.line(1).text, told(page)]).toEqual(['new', []])
})

it('the Enter that opened it writes nothing, pressed twice or held', async () => {
  const page = await show({ place: { line: 3, letter: 4 } })
  const was = now(page)
  for (const how of [{}, { repeat: true }, { repeat: true }]) {
    editor(page).contentDOM.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true, cancelable: true, composed: true, ...how } as KeyboardEventInit))
  }
  expect(now(page)).toBe(was)
  expect(page.of('/draft', 'POST')).toEqual([])
})
it('letters typed before the text is there are not in it, nor the rest of the word', async () => {
  const [held, let_] = holds(() => document_({}))
  const page = await open(HERE, served({}, { [`${AT}/documents/${ID}`]: held }))
  await page.press('H', document.body)
  let_()
  await ready(page)
  await page.press('E', document.body)
  expect(isIn(page)).toBe(false)
  await later(300)
  await page.press('Y', document.body)
  await later(499)
  expect(isIn(page)).toBe(false)
  await later(2)
  expect([isIn(page), editor(page).state.doc.toString()]).toEqual([true, TEXT])
})
it('nor is a page’s key among them, and who pressed one for elsewhere is let go', async () => {
  for (const [keys, isLast, goes] of [['G R', true, null], ['F2 A', false, null], ['Escape', true, null], ['Escape G', false, '']] as const) {
    const [held, let_] = holds(() => document_({}))
    const page = await open(HERE, served({}, { [`${AT}/documents/${ID}`]: held }))
    for (const key of keys.split(' ')) await page.press(key, document.body)
    let_()
    await ready(page)
    await later(1000)
    expect([keys, window.location.pathname, going.value, isIn(page), editor(page).state.doc.toString()]).toEqual([keys, HERE, goes, isLast, TEXT])
    for (const keeper of [...keepers]) keeper.drop()
    close()
  }
})
it('who goes into it by its key while it waits writes there at once, Enter too', async () => {
  const [held, let_] = holds(() => document_({}))
  const page = await open(HERE, served({}, { [`${AT}/documents/${ID}`]: held }))
  await page.press('H', document.body)
  let_()
  await ready(page)
  await page.press('Alt+E', document.body)
  expect(isIn(page)).toBe(true)
  await later(600)
  pressIn(editor(page), 'Enter')
  expect(editor(page).state.doc.lines).toBe(TEXT.split('\n').length + 1)
})
it.each<[string, Answers]>([
  ['that can’t be changed', { [`${AT}/documents/${ID}`]: document_({ status: 'trashed' }) }],
  ['that is not there', { [`${AT}/documents/${ID}`]: refused(404, 'DOCUMENT_NOT_FOUND', 'no such document', 'Look at the list.') }],
])('a text %s takes no letter from the page', async (_what, more) => {
  const page = await open(HERE, served({}, more))
  await later(1000)
  await page.press('G', document.body)
  await page.press('R', document.body)
  expect([window.location.pathname, page.all('.editor').length < 2]).toEqual(['/l/acme/runs', true])
})
it('what the reader went to meanwhile keeps the focus', async () => {
  const [held, let_] = holds(() => document_({}))
  const page = await open(HERE, served({}, { [`${AT}/documents/${ID}`]: held }))
  const link = page.link('Knowledge home')
  link.focus()
  let_()
  await ready(page)
  await later(1000)
  expect([isIn(page), document.activeElement === link]).toEqual([false, true])
})
it('a page that is come back to has its cursor, and one beside another leaves the focus alone', async () => {
  const page = await show()
  editor(page).dispatch({ selection: { anchor: 13 } })
  await page.click(page.link('Knowledge base'))
  await page.press('Alt+ArrowLeft', document.body)
  await ready(page)
  expect([now(page), isIn(page)]).toEqual([TEXT.replace('Why', 'W¦hy'), true])
  editor(page).contentDOM.blur()
  await page.press('Alt+J', document.body)
  await ready(page, 1)
  await later(1000)
  expect([isIn(page, 0), isIn(page, 1)]).toEqual([false, page.all('.beside-page')[0]?.contains(document.activeElement)])
})
