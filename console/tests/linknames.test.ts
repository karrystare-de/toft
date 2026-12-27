// What a `[[` offers in a text (`linknames.ts`), and what each choice writes. `¦` is the cursor.
import type { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Made, Offered } from '../src/editor/linknames'
import { editorNow, now, opened, pressIn, putIn, typeIn, useEditors } from './hands'

useEditors()
const NAMES = ['Orders', 'Orders by month', 'Đối soát', 'Stock']
const offered = (names: string[], title: string | null = null): Offered => ({ names: names.map((name) => ({ name, sign: 'note', link: name })), new: title === null ? null : { title, link: title } })
let asked: [string, boolean][] = []
let makes: [string, Made][] = []
let answer: (typed: string) => Promise<Offered>
beforeEach(() => {
  asked = []
  makes = []
  answer = async (typed) => offered(NAMES.filter((name) => name.toLowerCase().includes(typed.toLowerCase())), NAMES.includes(typed) || !typed ? null : typed)
})
afterEach(() => { vi.useRealTimers() })
const box = (text: string, more = {}) => opened(text, {
  naming: {
    find: (typed, shown) => { asked.push([typed, shown]); return answer(typed) },
    make: (title, link) => { makes.push([title, link]) },
  },
  ...more,
})
const rows = (view: EditorView) => [...view.dom.querySelectorAll('.cm-links [role=option]')].map((row) => row.firstChild?.textContent)
const chosen = (view: EditorView) => view.dom.querySelector('.cm-links [aria-selected=true]')?.firstChild?.textContent ?? null
const came = () => new Promise((ok) => { setTimeout(ok, 90) })
async function typed(text: string, letters: string, more = {}): Promise<EditorView> {
  const view = box(text, more)
  await typeIn(view, letters)
  await came()
  return view
}

describe('it opens', () => {
  it('at two brackets, with what there is, the first of them marked, and says so to a screen reader', async () => {
    const view = await typed('see ¦', '[[')
    expect(rows(view)).toEqual(NAMES)
    expect(chosen(view)).toBe('Orders')
    expect(view.contentDOM.getAttribute('aria-activedescendant')).toBe('cm-links-0')
    expect(view.dom.querySelector('#cm-links')?.getAttribute('aria-label')).toBe('What to link to')
  })
  it('and is narrowed by what is typed, a sentence too', async () => {
    const view = await typed('¦', '[[orders by')
    expect(rows(view)).toEqual(['Orders by month', 'New note “orders by”'])
    expect(asked.at(-1)).toEqual(['orders by', false])
  })
  it('asks once for letters that are typed at one go', async () => {
    const view = await typed('¦', '[[')
    asked = []
    await typeIn(view, 'orders')
    await came()
    expect(asked.map(([one]) => one)).toEqual(['orders'])
  })
  it('while an input method makes a word too, which has its keys: a name in Vietnamese is found as it is made', async () => {
    const view = box('¦')
    await typeIn(view, '[[')
    view.contentDOM.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
    await putIn(view, 'đối')
    await came()
    expect([rows(view), chosen(view)]).toEqual([['Đối soát', 'New note “đối”'], 'Đối soát'])
    pressIn(view, 'Enter', { keyCode: 229, isComposing: true } as KeyboardEventInit)
    pressIn(view, 'ArrowDown', { keyCode: 229, isComposing: true } as KeyboardEventInit)
    expect([now(view), chosen(view)]).toEqual(['[[đối¦', 'Đối soát'])
    view.contentDOM.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true }))
  })
  it('with the letters bold that a name was found by', async () => {
    const view = await typed('¦', '[[ord')
    expect([...view.dom.querySelectorAll('.cm-links b')].map((one) => one.textContent)).toEqual(['Ord', 'Ord'])
  })
  it('behind ![[ it asks for files', async () => {
    await typed('¦', '![[pl')
    expect(asked.at(-1)).toEqual(['pl', true])
  })
  it.each([
    ['in a block of code', '```\n¦\n```', '[['], ['in a word of code', '`a ¦`', '[['], ['in one that has no end yet', 'run `a ¦', '[['], ['behind a backslash', '\\¦', '[['], ['for a blank behind it', '¦', '[[ '],
    ['for three brackets', '¦', '[[['], ['once it has its end', '¦', '[[orders]]'], ['for one bracket', '¦', '[a'],
  ])('not %s', async (_what, text, letters) => {
    expect(rows(await typed(text, letters))).toEqual([])
  })
  it('not for brackets that are there, pasted, or in a read-only text', async () => {
    const view = box('a [[¦ b')
    view.dispatch({ selection: { anchor: 0 } })
    view.dispatch({ selection: { anchor: 4 } })
    view.dispatch({ changes: { from: 0, insert: '[[' }, selection: { anchor: 2 }, userEvent: 'input.paste' })
    await came()
    expect([rows(view), asked]).toEqual([[], []])
    editorNow()?.close()
    const fixed = box('¦', { readOnly: true })
    pressIn(fixed, '[')
    await came()
    expect(asked).toEqual([])
  })
  it('also where the / menu writes the brackets', async () => {
    const view = await typed('¦', '/link')
    pressIn(view, 'Enter')
    await came()
    expect([now(view), rows(view)]).toEqual(['[[¦', NAMES])
  })
  it('and goes with Escape, the cursor and the focus; the brackets stay', async () => {
    const view = await typed('¦', '[[ord')
    expect(pressIn(view, 'Escape')).toBe(true)
    expect([rows(view), now(view)]).toEqual([[], '[[ord¦'])
    await typeIn(view, ' [[')
    await came()
    expect(rows(view)).toEqual(NAMES)
    view.dispatch({ selection: { anchor: 0 } })
    expect(rows(view)).toEqual([])
    await typeIn(view, '[[')
    await came()
    view.contentDOM.dispatchEvent(new FocusEvent('blur'))
    expect(rows(view)).toEqual([])
  })
})

describe('what is chosen', () => {
  it('writes the link that leads there, in one step to take back', async () => {
    answer = async () => ({ names: [{ name: 'Orders', sign: 'query', link: 'query:Orders' }], new: null })
    const view = await typed('see ¦ now', '[[ord')
    pressIn(view, 'Enter')
    expect(now(view)).toBe('see [[query:Orders]]¦ now')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('see [[ord¦ now')
  })
  it('is a step of its own, also when its reader types on at once', async () => {
    const view = await typed('see ¦', '[[orders')
    pressIn(view, 'Enter')
    await typeIn(view, 's of May')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('see [[Orders]]¦')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('see [[orders¦')
  })
  it.each([
    ['| ¦ | x |', '| [[a\\|b]]¦ | x |'], ['x | ¦', 'x | [[a\\|b]]¦'], ['[[Stock|it]] and ¦', '[[Stock|it]] and [[a|b]]¦'], ['¦', '[[a|b]]¦'],
  ])('ends no cell of the row it stands in: %s', async (text, then) => {
    answer = async () => ({ names: [{ name: 'a|b', sign: 'note', link: 'a|b' }], new: null })
    const view = await typed(text, '[[a')
    pressIn(view, 'Enter')
    expect(now(view)).toBe(then)
  })
  it('is what the arrows marked, or what is clicked', async () => {
    const view = await typed('¦', '[[')
    for (const key of ['ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowUp', 'ArrowUp']) pressIn(view, key)
    expect(chosen(view)).toBe('Stock')
    pressIn(view, 'Enter')
    expect(now(view)).toBe('[[Stock]]¦')
    await typeIn(view, ' [[')
    await came()
    ;(view.dom.querySelectorAll('.cm-links [role=option]')[2] as HTMLElement).click()
    expect(now(view)).toBe('[[Stock]] [[Đối soát]]¦')
  })
  it('is never what was found for other letters: Enter waits for the answer, and not for ever', async () => {
    const view = await typed('¦', '[[ord')
    let say: (now: Offered) => void = () => undefined
    answer = () => new Promise((ok) => { say = ok })
    await typeIn(view, 'x')
    expect(pressIn(view, 'Enter')).toBe(true)
    expect(now(view)).toBe('[[ordx¦')
    await came()
    say(offered(['Ordx']))
    await came()
    pressIn(view, 'Enter')
    expect(now(view)).toBe('[[Ordx]]¦')
    await typeIn(view, ' [[y')
    vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 5000)
    pressIn(view, 'Enter')
    expect(now(view)).toBe('[[Ordx]] [[y\n¦')
  })
  it('of an older question that comes late is nothing', async () => {
    const says: ((now: Offered) => void)[] = []
    answer = () => new Promise((ok) => { says.push(ok) })
    const view = await typed('¦', '[[a')
    await typeIn(view, 'b')
    await came()
    says.at(-1)?.(offered(['ab']))
    says.at(-2)?.(offered(['a']))
    await came()
    expect(rows(view)).toEqual(['ab'])
  })
  it('says why when nothing could be asked, and Enter is a line end then', async () => {
    answer = async () => { throw new Error('the console does not answer') }
    const view = await typed('¦', '[[or')
    expect(view.dom.querySelector('.cm-links .cm-menu-foot')?.textContent).toBe('What there is could not be asked for: the console does not answer')
    pressIn(view, 'Enter')
    expect(now(view)).toBe('[[or\n¦')
  })
})

describe('what more can be typed', () => {
  const foot = (view: EditorView) => view.dom.querySelector('.cm-links .cm-menu-foot')?.textContent
  it('is said under the names: a heading, other words; for a file, or a new note alone, nothing', async () => {
    expect(foot(await typed('¦', '[[ord'))).toBe('# link a heading, | show other text')
    expect(foot(await typed('¦', '[[Ora plan'))).toBe('')
    expect(foot(await typed('¦', '![[ord'))).toBe('')
  })
})

describe('a new document', () => {
  it('is linked as the server says, not as it was typed', async () => {
    answer = async () => ({ names: [], new: { title: 'Q3 [draft]', link: 'Q3 \\[draft\\]' } })
    const view = await typed('for ¦', '[[Q3 [draft]')
    expect(rows(view)).toEqual(['New note “Q3 [draft]”'])
    pressIn(view, 'Enter')
    expect(now(view)).toBe('for [[Q3 \\[draft\\]]]¦')
    expect([makes[0]?.[0], makes[0]?.[1].stands()]).toEqual(['Q3 [draft]', true])
    view.dispatch({ changes: { from: 0, to: 6 } })
    expect(makes[0]?.[1].stands()).toBe(false)
  })
  it('is the last thing offered, linked at once and made by the page', async () => {
    const view = await typed('for ¦', '[[Ora plan')
    expect(rows(view)).toEqual(['New note “Ora plan”'])
    expect(makes).toEqual([])
    pressIn(view, 'Enter')
    expect(now(view)).toBe('for [[Ora plan]]¦')
    expect(makes.map(([title]) => title)).toEqual(['Ora plan'])
  })
  it('that is taken back leaves its words: the brackets go, wherever the link stands by now, and come again', async () => {
    const view = await typed('for ¦', '[[Ora plan')
    pressIn(view, 'Enter')
    view.dispatch({ changes: { from: 0, insert: 'All ' } })
    expect(makes[0]?.[1].out()).toBe(true)
    expect(view.state.doc.toString()).toBe('All for Ora plan')
    makes[0]?.[1].again() // the document could not be taken back
    expect(view.state.doc.toString()).toBe('All for [[Ora plan]]')
  })
  it('is not taken out of a text that has the link in another way by now, is read-only or closed', async () => {
    const view = await typed('¦', '[[Ora plan')
    pressIn(view, 'Enter')
    const link = makes[0]?.[1] as Made
    view.dispatch({ changes: { from: 10, insert: '|the plan' } })
    expect([link.out(), view.state.doc.toString()]).toEqual([false, '[[Ora plan|the plan]]'])
    view.dispatch({ changes: { from: 10, to: 19 } })
    editorNow()?.fix(true)
    expect([link.out(), view.state.doc.toString()]).toEqual([false, '[[Ora plan]]'])
    editorNow()?.fix(false)
    editorNow()?.close()
    expect(link.out()).toBe(false)
  })
  it.each([['taken back in the text', (view: EditorView) => { pressIn(view, 'Ctrl+Z') }], ['deleted', (view: EditorView) => { view.dispatch({ changes: { from: 0, to: 12 } }) }]])('whose link was %s has nothing to take out', async (_how, then) => {
    const view = await typed('¦', '[[Ora plan')
    pressIn(view, 'Enter')
    then(view)
    const was = view.state.doc.toString()
    expect([makes[0]?.[1].out(), view.state.doc.toString()]).toEqual([true, was])
  })
  it('is not made twice by a second quick press', async () => {
    const view = await typed('¦', '[[Ora')
    pressIn(view, 'Enter')
    pressIn(view, 'Enter')
    expect([makes.length, now(view)]).toEqual([1, '[[Ora]]¦'])
  })
})
