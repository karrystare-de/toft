// A look at what a `[[link]]` of a text leads to (`peek.ts`): when it opens and closes, and that it takes
// nothing from who writes. `¦` is the cursor.
import { type EditorView, showTooltip } from '@codemirror/view'
import { beforeEach, describe, expect, it } from 'vitest'
import type { Look } from '../src/editor/peek'
import { editorNow, opened, pressIn, typeIn, useEditors } from './hands'

useEditors()
const AFTER = 460 // ms: somewhat more than it waits for
const look = (title: string, more: Partial<Look> = {}): Look => ({ title, about: 'note', text: 'First.', code: false, note: '', ...more })
let asked: string[] = []
let signals: AbortSignal[] = []
let followed: (string | null)[] = []
let shows: boolean[] = []
let answer: (link: string) => Promise<Look>
beforeEach(() => {
  [asked, signals, followed, shows] = [[], [], [], []]
  answer = async (link) => look(link)
})
const box = (text: string, more = {}) => opened(text, {
  follow: (link) => followed.push(link),
  peeks: {
    look: (link, signal) => { asked.push(link); signals.push(signal); return answer(link) },
    shows: (is) => shows.push(is),
  },
  ...more,
})
const later = (ms = 5) => new Promise((ok) => { setTimeout(ok, ms) })
const linkIn = (view: EditorView, no = 0) => view.dom.querySelectorAll('.cm-mention')[no] as HTMLElement
const move = (on: Element, type = 'pointermove', pointerType = 'mouse') => on.dispatchEvent(new PointerEvent(type, { bubbles: true, composed: true, pointerType }))
const seen = (view: EditorView) => view.dom.querySelector<HTMLElement>('.cm-peek')
const said = (view: EditorView) => [...seen(view)?.children ?? []].map((one) => one.textContent)
async function rested(text: string, more = {}, no = 0): Promise<EditorView> {
  const view = box(text, more)
  move(linkIn(view, no))
  await later(AFTER)
  return view
}
const KEY = ['Enter', { ctrlKey: true, shiftKey: true }] as const

describe('on hover', () => {
  it('it opens once the pointer has rested on the link, and says what the link leads to', async () => {
    const view = box('See [[Plan]].¦')
    move(linkIn(view))
    await later(100)
    expect([asked, seen(view)]).toEqual([[], null])
    move(linkIn(view))
    await later(AFTER - 100)
    expect(asked).toEqual(['Plan'])
    expect(said(view)).toEqual(['Plan', 'note', 'First.', 'A click opens it, as Ctrl+click on the link does and Ctrl+Enter in it.'])
    expect(seen(view)?.getAttribute('role')).toBe('tooltip')
    expect(shows).toEqual([true])
  })
  it('no letter in it turns the reading round unseen', async () => {
    answer = async () => look('a\u202eb', { text: 'c\u202ed' })
    expect(said(await rested('See [[Plan]].¦')).slice(0, 3)).toEqual(['a⟨202E⟩b', 'note', 'c⟨202E⟩d'])
  })
  it('of one that leads nowhere it offers no click, and a click does nothing', async () => {
    answer = async () => look('Plan', { about: '', text: '', note: 'Nothing has that name here.', nowhere: true })
    const view = await rested('See [[Plan]].¦')
    expect(said(view)).toEqual(['Plan', 'Nothing has that name here.'])
    seen(view)?.click()
    expect(followed).toEqual([])
  })
  it('asks nothing for one that the pointer only passes, and nothing on a touch', async () => {
    const view = box('[[Plan]] and [[Other]] here¦')
    move(linkIn(view))
    move(view.contentDOM)
    await later(AFTER)
    move(linkIn(view), 'pointermove', 'touch')
    await later(AFTER)
    expect(asked).toEqual([])
  })
  it('closes a moment after the pointer left, but not while it is on the preview', async () => {
    const view = await rested('[[Plan]] here¦')
    move(view.contentDOM)
    move(seen(view) as Element, 'pointerenter')
    await later(300)
    expect(seen(view)).toBeTruthy()
    move(seen(view) as Element, 'pointerleave')
    await later(300)
    expect(seen(view)).toBeNull()
    expect(shows).toEqual([true, false])
  })
  it('goes from one link to the next, and an answer that comes too late shows nothing', async () => {
    const view = await rested('[[Plan]] and [[Other]]¦')
    move(linkIn(view, 1))
    await later(AFTER)
    expect(said(view)[0]).toBe('Other')
    let come: (one: Look) => void = () => undefined
    answer = () => new Promise((ok) => { come = ok })
    move(linkIn(view))
    await later(AFTER)
    expect(asked.at(-1)).toBe('Plan')
    move(view.contentDOM)
    await later(300)
    expect(signals.at(-1)?.aborted).toBe(true)
    come(look('Plan'))
    await later()
    expect(seen(view)).toBeNull()
  })
  it.each([
    ['over the line that is written in', '[[Plan]]\nnow ¦', true, true], ['under it when nobody writes there', '[[Plan]]\nnow ¦', false, false],
    ['under it when the line that is written in is its own', '[[Plan]] ¦', true, false], ['or over it', 'now ¦\n[[Plan]]', true, false],
  ])('stands %s', async (_what, text, writes, above) => {
    const view = box(text)
    if (!writes) view.contentDOM.blur()
    expect(view.hasFocus).toBe(writes)
    move(linkIn(view))
    await later(AFTER)
    expect(view.state.facet(showTooltip).filter(Boolean).map((one) => one?.above)).toEqual([above])
  })
})

describe('on its key', () => {
  it('it opens for the link that the cursor is in, and a screen reader hears it; pressed again, it closes', async () => {
    answer = async () => look('Plan', { about: 'decision', text: 'One.\n\nTwo.', note: 'It is in the trash.' })
    const view = box('See [[Pl¦an]].')
    expect(pressIn(view, ...KEY)).toBe(true)
    await later()
    expect(said(view)).toEqual(['Plan', 'decision', 'One.\n\nTwo.', 'It is in the trash.', 'A click opens it, as Ctrl+click on the link does and Ctrl+Enter in it.'])
    expect(view.dom.querySelector('.cm-announced')?.textContent).toBe('Plan, decision. It is in the trash. One. Two.')
    expect(view.state.doc.toString()).toBe('See [[Plan]].')
    pressIn(view, ...KEY)
    expect([seen(view), asked.length]).toEqual([null, 1])
  })
  it('works in a read-only text, says when the cursor is in no link, and leaves the pointer alone', async () => {
    const none: null[] = []
    const view = box('[[Pl¦an]] x', { readOnly: true, peeks: { look: async (link: string) => look(link), shows: () => undefined, none: () => none.push(null) } })
    pressIn(view, ...KEY)
    await later()
    move(view.contentDOM)
    await later(300)
    expect(said(view)[0]).toBe('Plan')
    view.dispatch({ selection: { anchor: 10 } })
    expect(seen(view)).toBeNull()
    pressIn(view, ...KEY)
    expect(none).toEqual([null])
  })
})

describe('it closes', () => {
  it('with Esc, alone, and stays closed while the pointer is still there', async () => {
    const view = await rested('| a |\n| --- |\n| [[Plan]] ¦|\n')
    expect(pressIn(view, 'Escape')).toBe(true)
    expect(seen(view)).toBeNull()
    move(linkIn(view))
    await later(AFTER)
    expect([seen(view), asked]).toEqual([null, ['Plan']])
    move(view.contentDOM)
    move(linkIn(view))
    await later(AFTER)
    expect(seen(view)).toBeTruthy()
    editorNow()?.unpeek()
    expect(seen(view)).toBeNull()
  })
  it('as a letter is typed, which goes into the text, and when the text is another', async () => {
    const view = await rested('[[Plan]] here¦')
    await typeIn(view, 'x')
    expect([view.state.doc.toString(), seen(view)]).toEqual(['[[Plan]] herex', null])
    move(view.contentDOM)
    move(linkIn(view))
    await later(AFTER)
    editorNow()?.show('Other text')
    expect(seen(view)).toBeNull()
  })
  it('and a letter while it is asked for stops that', async () => {
    let come: (one: Look) => void = () => undefined
    answer = () => new Promise((ok) => { come = ok })
    const view = await rested('[[Plan]] here¦')
    await typeIn(view, 'x')
    come(look('Plan'))
    await later()
    expect(seen(view)).toBeNull()
  })
})

it('a click on it opens the link, and takes no focus', async () => {
  const view = await rested('![[plan.png]]¦')
  const down = new MouseEvent('mousedown', { bubbles: true, cancelable: true })
  seen(view)?.dispatchEvent(down)
  seen(view)?.click()
  expect([down.defaultPrevented, followed, seen(view)]).toEqual([true, ['![[plan.png]]'], null])
})
it('shows what it is told as text, and code as code', async () => {
  answer = async () => look('<b>Plan</b>', { text: '<img src=x>', code: true })
  const view = await rested('[[Plan]]¦')
  expect(said(view).slice(0, 3)).toEqual(['<b>Plan</b>', 'note', '<img src=x>'])
  expect(seen(view)?.querySelector('b, img')).toBeNull()
  expect(seen(view)?.querySelector('pre')?.className).toBe('is-code')
})
it('a text whose page has none leaves the key alone, and its links say how one opens', () => {
  const view = opened('[[Pl¦an]]', { follow: () => undefined })
  expect(linkIn(view).title).toBe('Ctrl+Enter or Ctrl+click opens it')
  expect(linkIn(box('[[Pl¦an]]')).title).toBe('') // the preview says it
})
