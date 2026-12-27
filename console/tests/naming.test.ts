// A `[[` in a document's text on its page: what it asks the server, what it writes, and the note that
// is made when nothing has that name (`naming.ts`).
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { REAL } from './answers'
import { typeIn } from './hands'
import { type Answers, addressesSeen, close, keptByBrowser, later, open, refused, settled, type ShownPage, undoneBy } from './page'

const { documents: DOCS } = REAL
const LEVEL = '/api/levels/acme'
const ID = DOCS.document.id
const NOTE = '01K00000000000000000000778'
const TO_NOTE = { ...DOCS.linkable.names[0], type: 'note' }

afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})
async function show(more: Answers = {}, text = 'See it.\n'): Promise<{ page: ShownPage; view: EditorView }> {
  const page = await open(`/l/acme/documents/${ID}`, {
    [`${LEVEL}/documents/words`]: DOCS.words,
    [`${LEVEL}/documents/${ID}`]: { ...DOCS.document, text, draft: false } as Document,
    [`${LEVEL}/artifacts/${ID}`]: DOCS.linked,
    [`POST ${LEVEL}/artifacts/${ID}/visit`]: {},
    [`POST ${LEVEL}/documents/${ID}/draft`]: DOCS.drafted,
    [`POST ${LEVEL}/documents/${ID}/linkable`]: DOCS.linkable,
    ...more,
  })
  const find = () => EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); expect(find()).toBeTruthy() }, { timeout: 5000 })
  return { page, view: find() as EditorView }
}
async function type(view: EditorView, letters: string): Promise<void> {
  view.dispatch({ selection: { anchor: view.state.doc.length } })
  await typeIn(view, letters)
  await later(100)
}
const rows = (view: EditorView) => [...view.dom.querySelectorAll('.cm-links [role=option]')].map((row) => [...row.childNodes].map((one) => one.textContent))
const enter = (page: ShownPage, view: EditorView) => page.press('Enter', view.contentDOM)
const posted = (page: ShownPage, end: string) => page.of(end, 'POST').map(({ body }) => body)

describe('the names behind a [[', () => {
  it('are the server’s, with the kind of each, and what is chosen is the link that leads there', async () => {
    const { page, view } = await show()
    await type(view, '[[keep')
    expect(posted(page, '/linkable').at(-1)).toEqual({ text: 'keep', shown: false })
    expect(rows(view)).toEqual([['Keep <b>orders</b>', 'decision'], ['New note “keep”', 'Inbox']])
    await enter(page, view)
    expect(view.state.doc.toString()).toBe('See it.\n[[Keep <b>orders</b>]]')
  })
  it('say what is no longer active, and show a hidden letter', async () => {
    const { view } = await show({ [`POST ${LEVEL}/documents/${ID}/linkable`]: { names: [{ ...TO_NOTE, name: 'a\u202eb', kind: null, type: 'library_file', status: 'archived' }], new: null } })
    await type(view, '[[a')
    expect(rows(view)).toEqual([['a⟨202E⟩b', 'library file · archived']])
  })
  it('stand in no address and in nothing the browser keeps', async () => {
    const seen = addressesSeen()
    const { view } = await show()
    await type(view, '[[Zebra')
    expect(seen() + keptByBrowser()).not.toContain('Zebra')
  })
  it('that can’t be asked for say why in their place, and no notice comes over the text', async () => {
    const { page, view } = await show({ [`POST ${LEVEL}/documents/${ID}/linkable`]: refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.') })
    await type(view, '[[keep')
    expect(view.dom.querySelector('.cm-links')?.textContent).toBe('What there is could not be asked for: another call runs')
    expect(page.all('.notice')).toEqual([])
  })
})

describe('a new note', () => {
  const NEW = `POST ${LEVEL}/documents/new`
  const none = { [`POST ${LEVEL}/documents/${ID}/linkable`]: { names: [], new: { title: 'Ora plan', link: 'Ora plan' } } }
  const made = (back?: () => unknown) => ({ ...DOCS.made, id: NOTE, title: 'Ora plan', ...undoneBy(back) })

  it('is made by the press, in the Inbox, the page stays, and one Undo takes back the note and the link', async () => {
    let trashed = 0
    const { page, view } = await show({ ...none, [NEW]: () => made(() => { trashed += 1 }) })
    await type(view, '[[Ora plan')
    expect(posted(page, '/documents/new')).toEqual([])
    await enter(page, view)
    await settled()
    expect(posted(page, '/documents/new')).toEqual([{ title: 'Ora plan', kind: 'note', unsorted: true }])
    expect(view.state.doc.toString()).toBe('See it.\n[[Ora plan]]')
    expect(window.location.pathname).toBe(`/l/acme/documents/${ID}`)
    expect(page.the('.notice', '').textContent).toContain('Made the note “Ora plan” in acme’s Inbox, and linked it (docs.new).')
    await page.click(page.button('Undo'))
    await settled()
    expect([trashed, view.state.doc.toString()]).toEqual([1, 'See it.\nOra plan'])
  })
  it('that somebody wrote in stays, and so does its link', async () => {
    const { page, view } = await show({ ...none, [NEW]: () => made(() => refused(409, 'CHANGED_SINCE', 'it was written in since', 'Delete it on its page.')) })
    await type(view, '[[Ora plan')
    await enter(page, view)
    await settled()
    await page.click(page.button('Undo'))
    await settled()
    expect(view.state.doc.toString()).toBe('See it.\n[[Ora plan]]')
    expect(page.the('.notice', '').textContent).toContain('It was written in since')
  })
  it('whose link was changed since stays too, and the notice says what to do', async () => {
    let trashed = 0
    const { page, view } = await show({ ...none, [NEW]: () => made(() => { trashed += 1 }) })
    await type(view, '[[Ora plan')
    await enter(page, view)
    await settled()
    view.dispatch({ changes: { from: view.state.doc.length - 2, insert: '|the plan' } })
    await page.click(page.button('Undo'))
    await settled()
    expect([trashed, view.state.doc.toString()]).toEqual([0, 'See it.\n[[Ora plan|the plan]]'])
    expect(page.the('.notice', '').textContent).toContain('Take the link out of the text')
  })
  it('whose link was taken out before it was made is not said to be linked', async () => {
    let make: () => void = () => undefined
    const { page, view } = await show({ ...none, [NEW]: () => new Promise((ok) => { make = () => { ok(made()) } }) })
    await type(view, '[[Ora plan')
    await enter(page, view)
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: 'Else.' } })
    make()
    await settled()
    expect(page.the('.notice', '').textContent).toContain('Made the note “Ora plan” in acme’s Inbox. The link to it was changed meanwhile (docs.new).')
  })
  it('that can’t be made says why; the words stay as a link to nothing yet', async () => {
    const { page, view } = await show({ ...none, [NEW]: refused(500, 'DISK_FULL', 'the disk is full', 'Make room.') })
    await type(view, '[[Ora plan')
    await enter(page, view)
    await settled()
    expect(page.the('.notice', '').textContent).toContain('the disk is full')
    expect(view.state.doc.toString()).toBe('See it.\n[[Ora plan]]')
  })
})
