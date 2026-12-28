// The places that hold the words a text was found by, in its editor: which are lit, where the cursor goes,
// and what becomes of them as somebody types (`editor/lit.ts`).
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Lit } from '../src/editor/lit'
import type * as Found from '../src/found'
import { editorNow, now, opened, pressIn, putIn, useEditors } from './hands'

/** Places with no letter, which are given with those that are found: `found.ts` gives none by itself. */
const none = vi.hoisted((): Found.Match[] => [])
vi.mock('../src/found', async (its) => {
  const real = await its<typeof Found>()
  return { ...real, matchesOf: (...given: Parameters<typeof real.matchesOf>) => [...none, ...real.matchesOf(...given)] }
})
afterEach(() => { none.length = 0 })

useEditors()
const TEXT = 'Orders first.\n\nWe keep the orders for seven years.\n\nNo reorder of orders_daily.\n'
let heard: (Lit | null)[] = []
/** The editor of `text`, with what was `typed` lit; `there`: whether the line `snippet` is in it. */
function lighted(text: string, typed: string, snippet: string | null, more = {}): { view: EditorView; there: boolean } {
  heard = []
  const view = opened(text, { lit: (its) => { heard.push(its) }, ...more })
  return { view, there: !!editorNow()?.light(typed, snippet) }
}
const lit = (view: EditorView) => [...view.contentDOM.querySelectorAll('.cm-lit')].map((one) => one.textContent)
const SEEN = 'Orders first. We keep the **orders** for seven years. No reorder of **orders**_daily. '

describe('what is lit', () => {
  it('is every place of the words, the cursor at the one that the hit showed', () => {
    const { view, there } = lighted(TEXT, 'orders', SEEN)
    expect([there, now(view).slice(27, 34)]).toEqual([true, '¦orders'])
    expect(lit(view)).toEqual(['Orders', 'orders', 'orders'])
    expect(heard.at(-1)).toEqual({ count: 3, at: 2 })
    expect(view.contentDOM.querySelector('.cm-lit-now')?.textContent).toBe('orders')
  })
  it('is at the start when that line is not there, and says so, though the word is', () => {
    const { view, there } = lighted(`${TEXT}¦`, 'orders', SEEN.replace('keep', 'drop'))
    expect([there, view.state.selection.main.head, heard.at(-1)]).toEqual([false, 0, { count: 3, at: 1 }])
  })
  it('stands where it stood when the text was open before', () => {
    const { view } = lighted('Orders first.\n¦Orders last.\n', 'last', null)
    expect([now(view).indexOf('¦'), heard.at(-1)]).toEqual([14, { count: 1, at: null }])
  })
  it('is at its place in a text whose lines end as on Windows', () => {
    const { view, there } = lighted('One.\r\n\r\nTwo.\r\nThe orders.\r\n', 'orders', 'One. Two. The **orders**. ')
    expect([there, lit(view), view.state.sliceDoc(view.state.selection.main.head)]).toEqual([true, ['orders'], 'orders.\n'])
  })
  it('is the current one only where the cursor is before it, not behind', () => {
    const { view } = lighted('The orders, and orders.\n', 'orders', null)
    const current = () => [...view.dom.querySelectorAll('.cm-lit-now')].length
    view.dispatch({ selection: { anchor: 4 } })
    expect(current()).toBe(1)
    view.dispatch({ selection: { anchor: 10 } })
    expect([current(), heard.at(-1)]).toEqual([0, { count: 2, at: null }])
  })
  it('is a digit with the marks of its own too', () => {
    const { view } = lighted('Step 1\ufe0f\u20e3: load the harbour.\n', 'step 1', null)
    expect(lit(view)).toEqual(['Step', '1\ufe0f\u20e3'])
  })
  it('is none that has no letter, should one ever be found: a text shows all the same', () => {
    none.push({ from: 3, to: 3, word: 0 })
    const { view } = lighted(TEXT, 'years', null)
    expect([lit(view), heard.at(-1)]).toEqual([['years'], { count: 1, at: null }])
  })
  it('is lit in a text that is read-only too', () => {
    expect(lit(lighted(TEXT, 'years', null, { readOnly: true }).view)).toEqual(['years'])
  })
})

describe('the keys', () => {
  const at = (view: EditorView) => view.state.doc.lineAt(view.state.selection.main.head).number
  it('F3 goes to the next one and around, Shift+F3 back', () => {
    const { view } = lighted(TEXT, 'orders', null)
    const went = ['F3', 'F3', 'F3', 'Shift+F3', 'Shift+F3'].map((keys) => { pressIn(view, keys); return at(view) })
    expect(went).toEqual([3, 5, 1, 5, 3])
    expect(view.state.selection.main.empty).toBe(true) // what is typed there takes nothing away
  })
  it('Esc puts them out, and is the text’s own after that', () => {
    const { view } = lighted(TEXT, 'orders', null)
    view.dispatch({ selection: { anchor: 0, head: 6 } })
    expect(pressIn(view, 'Escape')).toBe(true)
    expect([lit(view), heard.at(-1), view.state.selection.main.empty]).toEqual([[], null, false])
    pressIn(view, 'Escape')
    expect(view.state.selection.main.empty).toBe(true)
  })
  it('Esc closes the menu of / first', async () => {
    const { view } = lighted('Orders.\n\n¦', 'orders', null)
    await putIn(view, '/')
    expect(view.dom.getRootNode()).toBeInstanceOf(ShadowRoot)
    expect((view.dom.getRootNode() as ShadowRoot).querySelector('.cm-menu')).not.toBe(null)
    pressIn(view, 'Escape')
    expect([(view.dom.getRootNode() as ShadowRoot).querySelector('.cm-menu'), lit(view)]).toEqual([null, ['Orders']])
    pressIn(view, 'Escape')
    expect(lit(view)).toEqual([])
  })
  it('its own find puts them out: that one finds letters, and replaces', () => {
    const { view } = lighted(TEXT, 'orders', null)
    editorNow()?.find()
    expect([lit(view), heard.at(-1)]).toEqual([[], null])
    editorNow()?.light('years', null) // Ctrl+K found it anew
    expect([lit(view), (view.dom.getRootNode() as ShadowRoot).querySelector('.cm-search')]).toEqual([['years'], null])
  })
})

describe('while somebody types', () => {
  it('goes along with its words, and what is typed since is not lit', async () => {
    const { view } = lighted(`¦${TEXT}`, 'orders', null)
    await putIn(view, 'orders and ')
    expect(lit(view)).toEqual(['Orders', 'orders', 'orders'])
    expect(view.state.sliceDoc(0, 17)).toBe('orders and Orders')
  })
  it('is lit no more where its letters are changed', () => {
    const { view } = lighted(TEXT, 'orders', null)
    view.dispatch({ changes: { from: 29, insert: 'X' }, userEvent: 'input.type' }) // or|ders
    expect([lit(view), heard.at(-1)?.count]).toEqual([['Orders', 'orders'], 2])
    view.dispatch({ changes: { from: 0, to: 2 }, userEvent: 'delete' })
    expect(lit(view)).toEqual(['orders'])
  })
  it('is lit again where a line was taken out and comes back', () => {
    const { view } = lighted(TEXT, 'orders', null)
    view.dispatch({ selection: { anchor: 20 } })
    pressIn(view, 'Ctrl+Shift+K')
    expect([lit(view), heard.at(-1)?.count]).toEqual([['Orders', 'orders'], 2])
    pressIn(view, 'Ctrl+Z')
    expect([lit(view), heard.at(-1)?.count]).toEqual([['Orders', 'orders', 'orders'], 3])
    pressIn(view, 'Ctrl+Y')
    expect(lit(view)).toEqual(['Orders', 'orders'])
  })
  it('is looked for anew in a text that somebody else wrote', () => {
    const { view } = lighted('The orders.\n', 'orders', null)
    editorNow()?.show('Now the orders, a new line of somebody else.\nAnd orders.\n')
    expect([lit(view), heard.at(-1)]).toEqual([['orders', 'orders'], { count: 2, at: null }])
    editorNow()?.show('Nothing.\n')
    expect([lit(view), heard.at(-1)]).toEqual([[], { count: 0, at: null }]) // and the bar stays, until Esc
    editorNow()?.show('The orders.\n')
    expect(lit(view)).toEqual(['orders'])
  })
  it('stays where another text shows all but a line of it', () => {
    const { view } = lighted(TEXT, 'orders', null)
    editorNow()?.show(TEXT.replace('Orders first.\n', 'It is new.\nOrders first.\n'))
    expect(lit(view)).toEqual(['Orders', 'orders', 'orders'])
  })
})
